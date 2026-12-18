"""Fin des périodes : rappels par e-mail, suppression des sites gratuits expirés.

`youpii expiration` montre ce qui serait fait ; `--appliquer` le fait. Avec
YOUPII_EXPIRATION_AUTO=1, le chat le fait chaque jour tout seul.
"""

from __future__ import annotations

import datetime
import json
import logging
import shutil
from dataclasses import dataclass

from . import comptes, config, offre, parcours
from .provision import OnlineSite, ProvisionConfig, ProvisionError, Provisioner

log = logging.getLogger("youpii.expiration")


@dataclass
class Action:
    site_id: str
    kind: str  # rappel_gratuit, rappel_pro, suppression, suspension, rappel_suppression_pro, suppression_pro
    days: int  # jours restants (négatif : expiré depuis)
    fin: str


def due(today: datetime.date | None = None) -> list[Action]:
    today = today or datetime.date.today()
    actions = []
    for site_id in offre.all_sites():
        data = offre.read(site_id)
        formule, fin = data.get("formule"), data.get("fin")
        if formule not in (offre.GRATUIT, offre.PAYANT) or not fin or not offre.is_online(site_id):
            continue
        days = (datetime.date.fromisoformat(fin) - today).days
        if formule == offre.GRATUIT and days < -config.GRACE_JOURS:
            actions.append(Action(site_id, "suppression", days, fin))
            continue
        if formule == offre.PAYANT and days < -config.PRO_GRACE_JOURS:
            # Offre Pro non renouvelée : suspension, rappel avant suppression, puis suppression.
            left = config.PRO_SUPPRESSION_JOURS + days  # jours restants avant la suppression
            if not data.get("suspendu_le"):
                actions.append(Action(site_id, "suspension", left, fin))
            elif left <= 0:
                actions.append(Action(site_id, "suppression_pro", left, fin))
            else:
                sent = set(data.get("rappels_suppression", []))
                reached = [d for d in config.RAPPELS_JOURS if left <= d]
                if reached and min(reached) not in sent:
                    actions.append(Action(site_id, "rappel_suppression_pro", min(reached), fin))
            continue
        sent = set(data.get("rappels", []))
        # Le plus petit seuil atteint, une seule fois (pas de rafale si la tâche a manqué des jours).
        reached = [d for d in config.RAPPELS_JOURS if days <= d]
        if reached and min(reached) not in sent and days >= 0:
            actions.append(Action(site_id, f"rappel_{'gratuit' if formule == offre.GRATUIT else 'pro'}",
                                  min(reached), fin))
    return actions


MAILS = {
    "rappel_gratuit": {
        "fr": ("Votre site gratuit expire le {fin}",
               "Bonjour,\n\nVotre site {url} est gratuit jusqu'au {fin} (encore {days} jours). Ensuite, il sera supprimé.\n\n"
               "Pour le garder, passez à l'offre Pro ({prix}/an) : votre propre nom de domaine, {emails} e-mails professionnels "
               "et les modifications avec Youpi.\n{contact}\n\nL'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)"),
        "en": ("Your free website expires on {fin}",
               "Hello,\n\nYour website {url} is free until {fin} ({days} days left). After that, it will be deleted.\n\n"
               "To keep it, switch to the Pro plan ({prix}/year): your own domain name, {emails} professional email addresses "
               "and edits with Youpi.\n{contact}\n\nThe Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)"),
        "pt": ("O seu site gratuito expira a {fin}",
               "Olá,\n\nO seu site {url} é gratuito até {fin} (faltam {days} dias). Depois, será apagado.\n\n"
               "Para o manter, passe para a oferta Pro ({prix}/ano): o seu próprio domínio, {emails} e-mails profissionais "
               "e alterações com o Youpi.\n{contact}\n\nA equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
        "pt-BR": ("Seu site grátis expira em {fin}",
                  "Olá,\n\nSeu site {url} é grátis até {fin} (faltam {days} dias). Depois disso, ele será apagado.\n\n"
                  "Para mantê-lo, passe para o plano Pro ({prix}/ano): seu próprio domínio, {emails} e-mails profissionais "
                  "e edições com o Youpi.\n{contact}\n\nEquipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
    },
    "rappel_pro": {
        "fr": ("Votre offre Pro se termine le {fin}",
               "Bonjour,\n\nL'offre Pro de votre site {url} se termine le {fin} (encore {days} jours). "
               "Pour la renouveler ({prix}/an) :\n{contact}\n\nL'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)"),
        "en": ("Your Pro plan ends on {fin}",
               "Hello,\n\nThe Pro plan of your website {url} ends on {fin} ({days} days left). "
               "To renew it ({prix}/year):\n{contact}\n\nThe Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)"),
        "pt": ("A sua oferta Pro termina a {fin}",
               "Olá,\n\nA oferta Pro do seu site {url} termina a {fin} (faltam {days} dias). "
               "Para a renovar ({prix}/ano):\n{contact}\n\nA equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
        "pt-BR": ("Seu plano Pro termina em {fin}",
                  "Olá,\n\nO plano Pro do seu site {url} termina em {fin} (faltam {days} dias). "
                  "Para renovar ({prix}/ano):\n{contact}\n\nEquipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
    },
    "suspension": {
        "fr": ("Votre site est suspendu",
               "Bonjour,\n\nL'offre Pro de votre site {url} s'est terminée le {fin} : le site et ses adresses e-mail sont suspendus. "
               "Ils seront supprimés définitivement le {suppression} si l'offre n'est pas renouvelée.\n\n"
               "Pour tout réactiver ({prix}/an) :\n{contact}\n\nL'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)"),
        "en": ("Your website is suspended",
               "Hello,\n\nThe Pro plan of your website {url} ended on {fin}: the website and its email addresses are suspended. "
               "They will be permanently deleted on {suppression} unless the plan is renewed.\n\n"
               "To reactivate everything ({prix}/year):\n{contact}\n\nThe Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)"),
        "pt": ("O seu site está suspenso",
               "Olá,\n\nA oferta Pro do seu site {url} terminou a {fin}: o site e os seus endereços de e-mail estão suspensos. "
               "Serão apagados definitivamente a {suppression} se a oferta não for renovada.\n\n"
               "Para reativar tudo ({prix}/ano):\n{contact}\n\nA equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
        "pt-BR": ("Seu site está suspenso",
                  "Olá,\n\nO plano Pro do seu site {url} terminou em {fin}: o site e os e-mails dele estão suspensos. "
                  "Eles serão apagados definitivamente em {suppression} se o plano não for renovado.\n\n"
                  "Para reativar tudo ({prix}/ano):\n{contact}\n\nEquipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
    },
    "rappel_suppression_pro": {
        "fr": ("Votre site sera supprimé le {suppression}",
               "Bonjour,\n\nVotre site {url} est suspendu depuis la fin de son offre Pro ({fin}). Il sera supprimé définitivement, "
               "avec ses adresses e-mail et leurs messages, le {suppression} (dans {days} jours).\n\n"
               "Pour le garder ({prix}/an) :\n{contact}\n\nL'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)"),
        "en": ("Your website will be deleted on {suppression}",
               "Hello,\n\nYour website {url} has been suspended since its Pro plan ended ({fin}). It will be permanently deleted, "
               "with its email addresses and their messages, on {suppression} (in {days} days).\n\n"
               "To keep it ({prix}/year):\n{contact}\n\nThe Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)"),
        "pt": ("O seu site será apagado a {suppression}",
               "Olá,\n\nO seu site {url} está suspenso desde o fim da oferta Pro ({fin}). Será apagado definitivamente, "
               "com os endereços de e-mail e as suas mensagens, a {suppression} (dentro de {days} dias).\n\n"
               "Para o manter ({prix}/ano):\n{contact}\n\nA equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
        "pt-BR": ("Seu site será apagado em {suppression}",
                  "Olá,\n\nSeu site {url} está suspenso desde o fim do plano Pro ({fin}). Ele será apagado definitivamente, "
                  "com os e-mails e as mensagens, em {suppression} (daqui a {days} dias).\n\n"
                  "Para mantê-lo ({prix}/ano):\n{contact}\n\nEquipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
    },
    "suppression_pro": {
        "fr": ("Votre site a été supprimé",
               "Bonjour,\n\nL'offre Pro de votre site {url} s'est terminée le {fin} sans être renouvelée : le site, sa base de données "
               "et ses adresses e-mail ont été supprimés.\n\nPour un nouveau site :\n{contact}\n\nL'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)"),
        "en": ("Your website has been deleted",
               "Hello,\n\nThe Pro plan of your website {url} ended on {fin} and was not renewed: the website, its database "
               "and its email addresses have been deleted.\n\nFor a new website:\n{contact}\n\nThe Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)"),
        "pt": ("O seu site foi apagado",
               "Olá,\n\nA oferta Pro do seu site {url} terminou a {fin} sem ser renovada: o site, a base de dados "
               "e os endereços de e-mail foram apagados.\n\nPara um novo site:\n{contact}\n\nA equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
        "pt-BR": ("Seu site foi apagado",
                  "Olá,\n\nO plano Pro do seu site {url} terminou em {fin} sem renovação: o site, o banco de dados "
                  "e os e-mails foram apagados.\n\nPara um novo site:\n{contact}\n\nEquipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
    },
    "suppression": {
        "fr": ("Votre site gratuit a été supprimé",
               "Bonjour,\n\nLa période gratuite de votre site {url} s'est terminée le {fin} : il a été supprimé. "
               "Pour remettre un site en ligne avec l'offre Pro ({prix}/an) :\n{contact}\n\nL'équipe Youpi\nYoupi est un produit de KTEKDESIGN (ktekdesign.com)"),
        "en": ("Your free website has been deleted",
               "Hello,\n\nThe free period of your website {url} ended on {fin}: it has been deleted. "
               "To put a website back online with the Pro plan ({prix}/year):\n{contact}\n\nThe Youpi team\nYoupi is a product of KTEKDESIGN (ktekdesign.com)"),
        "pt": ("O seu site gratuito foi apagado",
               "Olá,\n\nO período gratuito do seu site {url} terminou a {fin}: foi apagado. "
               "Para voltar a pôr um site online com a oferta Pro ({prix}/ano):\n{contact}\n\nA equipa Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
        "pt-BR": ("Seu site grátis foi apagado",
                  "Olá,\n\nO período grátis do seu site {url} terminou em {fin}: ele foi apagado. "
                  "Para colocar um site no ar de novo com o plano Pro ({prix}/ano):\n{contact}\n\nEquipe Youpi\nO Youpi é um produto da KTEKDESIGN (ktekdesign.com)"),
    },
}


def _url(site_id: str) -> str:
    try:
        return json.loads((parcours.store(site_id).dir / "en_ligne.json").read_text(encoding="utf-8"))["url"]
    except (OSError, ValueError, KeyError):
        return site_id


def mail_for(action: Action) -> tuple[str, str]:
    from .pro import site_lang

    lang = site_lang(action.site_id)
    subject, body = MAILS[action.kind].get(lang, MAILS[action.kind]["fr"])
    contact = (f"WhatsApp : https://wa.me/{config.WHATSAPP_SUPPORT}" if config.WHATSAPP_SUPPORT else "")
    if config.PAIEMENT_INFO:
        contact = (contact + "\n" if contact else "") + config.PAIEMENT_INFO
    suppression = (datetime.date.fromisoformat(action.fin)
                   + datetime.timedelta(days=config.PRO_SUPPRESSION_JOURS)).isoformat()
    values = {"fin": action.fin, "url": _url(action.site_id), "days": action.days, "prix": config.PRIX_AN,
              "suppression": suppression,
              "emails": config.PRO_EMAILS, "contact": contact}
    return subject.format(**values), body.format(**values)


def set_active(site_id: str, active: bool, prov: Provisioner | None = None, progress=print) -> None:
    """Suspend (active=False) ou réactive le site web et la messagerie d'un site dans ISPConfig.
    Rien n'est effacé : fichiers, base et e-mails restent jusqu'à la suppression."""
    from .provision import WEB_READONLY

    site = OnlineSite.load(parcours.store(site_id).dir / "en_ligne.json")
    if not site:
        return
    flag = "y" if active else "n"
    prov = prov or Provisioner(ProvisionConfig.from_env(), progress=progress)
    try:
        if site.ispc_domain_id:
            web = prov.ispc.call("sites_web_domain_get", primary_id=site.ispc_domain_id)
            params = {k: v for k, v in web.items() if k not in WEB_READONLY}
            params["active"] = flag
            prov.ispc.call("sites_web_domain_update", client_id=site.ispc_client_id,
                           primary_id=site.ispc_domain_id, params=params)
        mail_id = offre.read(site_id).get("mail_domain_id")
        if mail_id:
            mail = prov.ispc.call("mail_domain_get", primary_id=int(mail_id))
            params = {k: v for k, v in (mail or {}).items() if k not in ("domain_id",)}
            params["active"] = flag
            prov.ispc.call("mail_domain_update", client_id=site.ispc_client_id,
                           primary_id=int(mail_id), params=params)
    finally:
        try:
            prov.ispc.logout()
        except ProvisionError:
            pass
    if active:
        offre.update(site_id, suspendu_le="", rappels_suppression=[])
        log.warning("site réactivé : %s", site_id)
    else:
        offre.update(site_id, suspendu_le=datetime.date.today().isoformat())
        log.warning("site Pro expiré suspendu : %s (%s)", site_id, site.domain)


def suspend_site(site_id: str, prov: Provisioner | None = None, progress=print) -> None:
    set_active(site_id, False, prov, progress)


def resume_if_suspended(site_id: str, prov: Provisioner | None = None, progress=print) -> bool:
    """Après un paiement : réactive le site s'il était suspendu. True s'il l'a été."""
    if not offre.read(site_id).get("suspendu_le"):
        return False
    set_active(site_id, True, prov, progress)
    return True


def delete_site(site_id: str, prov: Provisioner | None = None, progress=print) -> None:
    """Supprime le site : hébergement ISPConfig (web, base, e-mails), DNS de notre zone et données Youpi."""
    st = parcours.store(site_id)
    path = st.dir / "en_ligne.json"
    site = OnlineSite.load(path)
    if not site:
        return
    prov = prov or Provisioner(ProvisionConfig.from_env(), progress=progress)
    try:
        for row in prov.ispc.call("sites_database_get", primary_id={"database_name": site.db_name}) or []:
            prov.ispc.call("sites_database_delete", primary_id=int(row["database_id"]))
        for row in prov.ispc.call("sites_database_user_get", primary_id={"database_user": site.db_user}) or []:
            prov.ispc.call("sites_database_user_delete", primary_id=int(row["database_user_id"]))
        if site.ispc_domain_id:
            prov.ispc.call("sites_web_domain_delete", primary_id=site.ispc_domain_id)
        # Offre Pro : boîtes e-mail (et leurs messages) puis domaine de messagerie.
        data = offre.read(site_id)
        for mailuser_id in (data.get("emails") or {}).values():
            prov.ispc.call("mail_user_delete", primary_id=int(mailuser_id))
        if data.get("mail_domain_id"):
            prov.ispc.call("mail_domain_delete", primary_id=int(data["mail_domain_id"]))
    finally:
        try:
            prov.ispc.logout()
        except ProvisionError:
            pass
    data = offre.read(site_id)
    # Sous-domaines de notre zone (adresse du site, ancienne adresse avant le domaine propre).
    # Le DNS du domaine propre appartient au client : on n'y touche pas.
    for name in {site.domain, data.get("ancien_domaine") or ""}:
        if name and name.endswith("." + prov.cfg.domaine):
            prov.cf.delete_record(name)
    # Données Youpi du site (versions, brief, mots de passe) : effacées avec le site, comme
    # l'annonce la politique de confidentialité. Seule la trace de la suppression reste.
    for child in list(st.dir.iterdir()):
        if child.name == "offre.json":
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    offre._write(site_id, {"formule": offre.SUPPRIME, "supprime_le": datetime.date.today().isoformat(),
                           "fin": data.get("fin", ""), "ancienne_formule": data.get("formule", "")})
    account = comptes.account_of(site_id)
    if account:
        comptes.remove_site(account, site_id)
    log.warning("site supprimé : %s (%s)", site_id, site.domain)


def run(apply: bool = False, today: datetime.date | None = None, send=None, delete=None,
        progress=print, suspend=None) -> list[Action]:
    """Rappels et suppressions dus. Sans `apply`, liste seulement."""
    actions = due(today)
    send = send or (comptes.send_mail if comptes.mail_ready() else None)
    delete = delete or delete_site
    suspend = suspend or suspend_site
    for action in actions:
        progress(f"{action.kind} : {action.site_id} (fin {action.fin}, {action.days} j)")
        if not apply:
            continue
        email = comptes.account_of(action.site_id)
        mail = mail_for(action)
        try:
            if action.kind in ("suppression", "suppression_pro"):
                delete(action.site_id)
            elif action.kind == "suspension":
                suspend(action.site_id)
            elif action.kind == "rappel_suppression_pro":
                data = offre.read(action.site_id)
                offre.update(action.site_id, rappels_suppression=sorted({*data.get("rappels_suppression", []), action.days}))
            else:
                offre.update(action.site_id, rappels=sorted({*offre.read(action.site_id).get("rappels", []), action.days}))
            if email and send:
                send(email, *mail)
        except Exception as err:  # un site en échec ne bloque pas les autres
            log.exception("expiration de %s impossible", action.site_id)
            from . import alertes

            alertes.report(err, f"{action.kind} du site {action.site_id} impossible.")
            progress(f"  échec : {err}")
    return actions
