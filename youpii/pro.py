"""Offre Pro : domaine propre, e-mails professionnels, confirmation par e-mail.

Le passage en Pro se fait en deux temps quand le domaine n'est pas dans le compte
Cloudflare : on enregistre le paiement et on envoie au client les enregistrements DNS à
créer ; dès que le domaine pointe vers le VPS, on relance `youpii pro` qui bascule le site.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import socket
from dataclasses import dataclass, field
from pathlib import Path

from . import comptes, config, offre, parcours
from .provision import (WEB_READONLY, OnlineSite, ProvisionConfig, ProvisionError, Provisioner, clean_domain,
                        origin_cert, password, ssl_params)

log = logging.getLogger("youpii.pro")


@dataclass
class ProResult:
    url: str
    domain: str
    fin: str
    dns_a_faire: list[str] = field(default_factory=list)  # enregistrements à créer chez le registraire
    bascule: bool = False  # site déjà passé sur le domaine propre


def _state(site_id: str) -> tuple[Path, OnlineSite]:
    path = parcours.store(site_id).dir / "en_ligne.json"
    site = OnlineSite.load(path)
    if not site or "wordpress" not in site.etapes:
        raise ProvisionError(f"Le site « {site_id} » n'est pas en ligne.")
    return path, site


def extension_allowed(domain: str) -> bool:
    """Extension acceptée par l'offre Pro (YOUPII_PRO_EXTENSIONS ; vide = toutes).
    « com.bj » couvre aussi les domaines en .com.bj ; « bj » couvre tous les .bj."""
    if not config.PRO_EXTENSIONS:
        return True
    domain = domain.lower().rstrip(".")
    return any(domain.endswith("." + ext) for ext in config.PRO_EXTENSIONS)


def spf_value() -> str:
    extra = f" {config.SPF_EXTRA}" if config.SPF_EXTRA else ""
    return f"v=spf1 mx a:{config.MAIL_HOTE}{extra} ~all"


def dkim_keys() -> tuple[str, str, str]:
    """Clé DKIM (RSA 2048) : (privée PEM pour ISPConfig, publique PEM, valeur DNS « v=DKIM1; ... »)."""
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption()).decode()
    public_der = key.public_key().public_bytes(serialization.Encoding.DER,
                                               serialization.PublicFormat.SubjectPublicKeyInfo)
    public = key.public_key().public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return private, public, f"v=DKIM1; t=s; k=rsa; p={base64.b64encode(public_der).decode()}"


def mail_dns(domain: str, dkim: str = "") -> list[tuple[str, str, str]]:
    """Enregistrements de messagerie : MX, SPF, DKIM (si connu), DMARC."""
    if not config.MAIL_HOTE:
        return []
    records = [("MX", domain, config.MAIL_HOTE), ("TXT", domain, spf_value())]
    if dkim:
        records.append(("TXT", f"{config.DKIM_SELECTOR}._domainkey.{domain}", dkim))
    if config.DMARC:
        records.append(("TXT", f"_dmarc.{domain}", config.DMARC))
    return records


def dns_records(domain: str, cfg: ProvisionConfig, dkim: str = "") -> list[str]:
    records = [f"A     {domain}      -> {cfg.vps_ip}", f"A     www.{domain}  -> {cfg.vps_ip}"]
    for kind, name, value in mail_dns(domain, dkim):
        suffix = " (priorité 10)" if kind == "MX" else ""
        shown = value if kind == "MX" else f'"{value}"'
        records.append(f"{kind:<5} {name} -> {shown}{suffix}")
    return records


def _points_to(domain: str, ip: str) -> bool:
    try:
        return ip in {a[4][0] for a in socket.getaddrinfo(domain, 80)}
    except (OSError, UnicodeError):
        return False


def activate(site_id: str, domain: str, progress=print, prov: Provisioner | None = None,
             force_dns: bool = False, points_to=_points_to) -> ProResult:
    """Bascule un site payé sur son domaine propre et crée son domaine de messagerie."""
    domain = clean_domain(domain).removeprefix("www.")
    if not extension_allowed(domain):
        raise ProvisionError(f"Extension non proposée dans l'offre Pro : {domain} "
                             f"(acceptées : {', '.join('.' + e for e in config.PRO_EXTENSIONS)}).")
    path, site = _state(site_id)
    data = offre.read(site_id)
    if data.get("formule") != offre.PAYANT:
        raise ProvisionError(f"Le site « {site_id} » n'est pas en offre Pro (youpii offre {site_id} payant).")
    cfg = prov.cfg if prov else ProvisionConfig.from_env()
    prov = prov or Provisioner(cfg, progress=progress)
    result = ProResult(site.url, site.domain, data.get("fin", ""))
    if site.domain == domain:
        result.bascule = True
    for other in offre.all_sites():
        if other != site_id and domain in (offre.read(other).get("domaine"), offre.read(other).get("domaine_en_attente")):
            raise ProvisionError(f"Le domaine {domain} est déjà attribué au site « {other} ».")
    try:
        # 1. DNS : automatique si le domaine est dans le compte Cloudflare, sinon chez le client.
        zone = None if result.bascule else prov.cf.zone_for(domain)
        if zone:
            progress(f"DNS de {domain} sur Cloudflare...")
            for name in (domain, "www." + domain):
                zone.ensure_a_record(name, cfg.vps_ip)
                zone.ensure_ssl(name, config.SSL_MODE)
                zone.ensure_cache_rules(name)
                try:
                    zone.ensure_login_challenge(name)
                except ProvisionError as err:
                    progress(f"Attention : défi anti-robots de la connexion non créé ({err}).")
            for kind, name, value in mail_dns(domain):  # DKIM : ajouté avec la messagerie (étape 4)
                zone.ensure_record(kind, name, value, priority=10 if kind == "MX" else None)
        elif not result.bascule and not force_dns and not points_to(domain, cfg.vps_ip):
            result.dns_a_faire = dns_records(domain, cfg)
            offre.update(site_id, domaine_en_attente=domain)
            return result

        # 2. ISPConfig : le site web prend le nom de domaine propre, l'ancienne adresse redirige.
        if not result.bascule:
            taken = prov.ispc.web_domain_by_name(domain)
            if taken and int(taken["domain_id"]) != site.ispc_domain_id:
                raise ProvisionError(f"Le domaine {domain} existe déjà dans ISPConfig (autre client).")
        # Plafonds PHP de l'offre Pro (plus de processus et de mémoire que le site gratuit).
        if not data.get("php_pro"):
            progress("Ressources de l'offre Pro...")
            prov.apply_offer_limits(site, pro=True)
            offre.update(site_id, php_pro=True)
        old_domain, old_url = site.domain, site.url
        if not result.bascule:
            progress(f"Site web {domain} dans ISPConfig...")
            web = prov.ispc.call("sites_web_domain_get", primary_id=site.ispc_domain_id)
            params = {k: v for k, v in web.items() if k not in WEB_READONLY}
            params.update({"domain": domain, "subdomain": "www"})
            if not zone:  # pas de Cloudflare devant : certificat Let's Encrypt sur le VPS
                params.update({"ssl": "y", "ssl_letsencrypt": "y", "rewrite_to_https": "y"})
            elif config.SSL_MODE == "strict":  # Cloudflare en strict : certificat d'origine du domaine
                cert, key = origin_cert(zone, domain)
                params.update(ssl_params(domain, cert, key))
            prov.ispc.call("sites_web_domain_update", client_id=site.ispc_client_id,
                           primary_id=site.ispc_domain_id, params=params)
            prov.raise_limits(site.ispc_client_id, {"limit_web_aliasdomain": 1})
            prov.ispc.call("sites_web_aliasdomain_add", client_id=site.ispc_client_id, params={
                "server_id": cfg.ispc_server_id, "domain": old_domain, "parent_domain_id": site.ispc_domain_id,
                "type": "alias", "subdomain": "none", "redirect_type": "R=301,L",
                "redirect_path": f"https://{domain}/", "seo_redirect": "", "active": "y",
                "proxy_protocol": "n", "rewrite_rules": "",
            })

            # 3. WordPress : toutes les adresses du site passent sur le nouveau domaine.
            progress("Adresse du site dans WordPress...")
            web = prov.ispc.call("sites_web_domain_get", primary_id=site.ispc_domain_id)
            shell = prov.shell_factory()
            try:
                wp = prov.wp_command(shell, web)
                q = shlex.quote
                new_url = f"https://{domain}"
                shell.run(f"{wp} search-replace {q(old_url)} {q(new_url)} --all-tables --skip-columns=guid", timeout=600)
                shell.run(f"{wp} option update home {q(new_url)} && {wp} option update siteurl {q(new_url)}")
                shell.run(f"{wp} cache flush || true")
            finally:
                close = getattr(shell, "close", None)
                if close:
                    close()
            site.url, site.domain = f"https://{domain}", domain
            site.etapes.append("pro")
            site.save(path)
            offre.update(site_id, domaine=domain, ancien_domaine=old_domain, domaine_en_attente="")
            result.url, result.domain, result.bascule = site.url, domain, True
            if config.BANNIERE:
                # Site Pro encore joignable par son sous-domaine : jamais de bannière « gratuit ».
                from . import banniere

                try:
                    banniere.refresh(prov.cf, cfg.domaine)
                except ProvisionError as err:
                    progress(f"Attention : bannière Youpi non mise à jour ({err}).")

        # 4. Messagerie : domaine e-mail, place pour les boîtes de l'offre.
        if not offre.read(site_id).get("mail_domain_id"):
            progress(f"Messagerie @{domain} dans ISPConfig...")
            prov.raise_limits(site.ispc_client_id, {
                "limit_maildomain": 1, "limit_mailbox": config.PRO_EMAILS,
                "limit_mailquota": int(config.PRO_EMAILS * config.PRO_EMAIL_GO * 1024),
            })
            # Signature DKIM des e-mails envoyés (ISPConfig signe avec la clé privée) : sans
            # elle, Gmail et Outlook classent souvent les messages en spam.
            dkim_private, dkim_public, dkim_dns = dkim_keys()
            mail_id = prov.ispc.call("mail_domain_add", client_id=site.ispc_client_id, params={
                "server_id": cfg.mail_server_id, "domain": domain, "active": "y",
                "dkim": "y", "dkim_selector": config.DKIM_SELECTOR, "dkim_private": dkim_private,
                "dkim_public": dkim_public, "relay_host": "", "relay_user": "", "relay_pass": "",
            })
            offre.update(site_id, mail_domain_id=int(mail_id), dkim_dns=dkim_dns)
            mail_zone = None if not config.MAIL_HOTE else prov.cf.zone_for(domain)
            if mail_zone:
                mail_zone.ensure_record("TXT", f"{config.DKIM_SELECTOR}._domainkey.{domain}", dkim_dns)
            elif config.MAIL_HOTE:
                # DNS chez le registraire du client : il recevra tous les enregistrements à créer.
                result.dns_a_faire = dns_records(domain, cfg, dkim_dns)
    finally:
        try:
            prov.ispc.logout()
        except ProvisionError:
            pass
    return result


# --- Boîtes e-mail ----------------------------------------------------------------------

LOCAL_PART = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,38}[a-z0-9])?$")


class MailboxError(ValueError):
    """Erreur présentable au client (limite atteinte, adresse invalide...)."""


def mailboxes(site_id: str) -> list[str]:
    return sorted(offre.read(site_id).get("emails", {}))


def mail_domain(site_id: str) -> str:
    data = offre.read(site_id)
    if data.get("formule") != offre.PAYANT or not data.get("mail_domain_id") or data.get("suspendu_le"):
        return ""  # pas d'offre Pro, ou offre expirée (messagerie suspendue)
    return data.get("domaine", "")


def _ispc_site(site_id: str, prov: Provisioner | None) -> tuple[Provisioner, OnlineSite]:
    _, site = _state(site_id)
    return prov or Provisioner(ProvisionConfig.from_env()), site


def mailbox_params(cfg: ProvisionConfig, email: str, pwd: str, name: str) -> dict:
    local, domain = email.split("@")
    params = {
        "server_id": cfg.mail_server_id, "email": email, "login": email, "password": pwd, "name": name,
        "uid": 5000, "gid": 5000, "maildir": f"/var/vmail/{domain}/{local}", "maildir_format": "maildir",
        "homedir": "/var/vmail", "quota": int(config.PRO_EMAIL_GO * 1024 ** 3), "cc": "", "sender_cc": "",
        "forward_in_lda": "n", "autoresponder": "n", "autoresponder_subject": "", "autoresponder_text": "",
        "move_junk": "n", "purge_trash_days": 0, "purge_junk_days": 0, "custom_mailfilter": "",
        "postfix": "y", "greylisting": "n", "access": "y", "disableimap": "n", "disablepop3": "n",
        "disabledeliver": "n", "disablesmtp": "n", "disablesieve": "n", "disablelda": "n",
        "disabledoveadm": "n", "disablequota-status": "n", "disableindexer-worker": "n",
        "backup_interval": "none", "backup_copies": 1,
    }
    extra = os.environ.get("YOUPII_ISPC_MAIL_PARAMS", "")
    if extra:
        params.update(json.loads(Path(extra).read_text(encoding="utf-8")))
    return params


def create_mailbox(site_id: str, local: str, name: str = "", prov: Provisioner | None = None) -> tuple[str, str]:
    domain = mail_domain(site_id)
    if not domain:
        raise MailboxError("pas_pro")
    local = local.strip().lower().split("@")[0]
    if not LOCAL_PART.match(local):
        raise MailboxError("invalide")
    email = f"{local}@{domain}"
    boxes = offre.read(site_id).get("emails", {})
    if email in boxes:
        raise MailboxError("existe")
    if len(boxes) >= config.PRO_EMAILS:
        raise MailboxError("limite")
    prov, site = _ispc_site(site_id, prov)
    pwd = password(16)
    mail_id = prov.ispc.call("mail_user_add", client_id=site.ispc_client_id,
                             params=mailbox_params(prov.cfg, email, pwd, name or local))
    offre.update(site_id, emails={**boxes, email: int(mail_id)})
    return email, pwd


def reset_mailbox_password(site_id: str, email: str, prov: Provisioner | None = None) -> str:
    boxes = offre.read(site_id).get("emails", {})
    if email not in boxes:
        raise MailboxError("inconnue")
    prov, site = _ispc_site(site_id, prov)
    record = prov.ispc.call("mail_user_get", primary_id=boxes[email])
    pwd = password(16)
    params = {**{k: v for k, v in record.items() if k != "mailuser_id"}, "password": pwd}
    prov.ispc.call("mail_user_update", client_id=site.ispc_client_id, primary_id=boxes[email], params=params)
    return pwd


def delete_mailbox(site_id: str, email: str, prov: Provisioner | None = None) -> None:
    boxes = offre.read(site_id).get("emails", {})
    if email not in boxes:
        raise MailboxError("inconnue")
    prov, _ = _ispc_site(site_id, prov)
    prov.ispc.call("mail_user_delete", primary_id=boxes[email])
    offre.update(site_id, emails={k: v for k, v in boxes.items() if k != email})


# --- E-mail de confirmation -------------------------------------------------------------

PRO_MAIL = {
    "fr": ("Votre offre Pro Youpi est active",
           "Bonjour,\n\nMerci pour votre paiement. L'offre Pro de votre site est active jusqu'au {fin}.\n\n"
           "Adresse du site : {url}\n{dns}\nVous pouvez maintenant modifier votre site en discutant avec Youpi, "
           "et créer jusqu'à {emails} adresses e-mail professionnelles de {go} Go chacune (« Gérer mes e-mails » dans le chat).\n\n"
           "L'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)"),
    "en": ("Your Youpi Pro plan is active",
           "Hello,\n\nThank you for your payment. Your website's Pro plan is active until {fin}.\n\n"
           "Website address: {url}\n{dns}\nYou can now edit your website by chatting with Youpi, "
           "and create up to {emails} professional email addresses of {go} GB each (\"Manage my emails\" in the chat).\n\n"
           "The Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)"),
    "pt": ("A sua oferta Pro Youpi está ativa",
           "Olá,\n\nObrigado pelo seu pagamento. A oferta Pro do seu site está ativa até {fin}.\n\n"
           "Endereço do site: {url}\n{dns}\nJá pode alterar o seu site a conversar com o Youpi "
           "e criar até {emails} endereços de e-mail profissionais de {go} GB cada («Gerir os meus e-mails» no chat).\n\n"
           "A equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
    "pt-BR": ("Seu plano Pro Youpi está ativo",
              "Olá,\n\nObrigado pelo pagamento. O plano Pro do seu site está ativo até {fin}.\n\n"
              "Endereço do site: {url}\n{dns}\nAgora você pode editar seu site conversando com o Youpi "
              "e criar até {emails} e-mails profissionais de {go} GB cada (\"Gerenciar meus e-mails\" no chat).\n\n"
              "Equipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
}
DNS_TEXT = {
    "fr": "\nDernière étape : chez le fournisseur de votre nom de domaine, créez ces enregistrements DNS. "
          "Votre site passera sur {domaine} dès qu'ils seront actifs :\n{records}\n",
    "en": "\nLast step: at your domain name provider, create these DNS records. "
          "Your website will move to {domaine} as soon as they are active:\n{records}\n",
    "pt": "\nÚltimo passo: no fornecedor do seu nome de domínio, crie estes registos DNS. "
          "O seu site passará para {domaine} assim que estiverem ativos:\n{records}\n",
    "pt-BR": "\nÚltimo passo: no provedor do seu domínio, crie estes registros DNS. "
             "Seu site vai passar para {domaine} assim que eles estiverem ativos:\n{records}\n",
}


def site_lang(site_id: str) -> str:
    try:
        return json.loads((parcours.store(site_id).dir / "brief.json").read_text(encoding="utf-8")).get("langue", "fr")
    except (OSError, ValueError):
        return "fr"


def confirmation_mail(site_id: str, result: ProResult, domain: str) -> tuple[str, str]:
    lang = site_lang(site_id)
    subject, body = PRO_MAIL.get(lang, PRO_MAIL["fr"])
    dns = ""
    if result.dns_a_faire:
        dns = DNS_TEXT.get(lang, DNS_TEXT["fr"]).format(domaine=domain, records="\n".join(result.dns_a_faire))
    go = f"{config.PRO_EMAIL_GO:g}"
    return subject, body.format(fin=result.fin, url=result.url, dns=dns, emails=config.PRO_EMAILS, go=go)


def send_confirmation(site_id: str, result: ProResult, domain: str, email: str = "", send=None) -> str | None:
    """Envoie la confirmation au compte du site (ou à `email`). Renvoie l'adresse, ou None."""
    to = email or comptes.account_of(site_id)
    if not to:
        return None
    subject, body = confirmation_mail(site_id, result, domain)
    (send or comptes.send_mail)(to, subject, body)
    return to
