"""Fin des périodes : rappels par e-mail, suppression des sites gratuits expirés.

`youpii expiration` montre ce qui serait fait ; `--appliquer` le fait. Avec
YOUPII_EXPIRATION_AUTO=1, le chat le fait chaque jour tout seul.
"""

from __future__ import annotations

import datetime
import json
import logging
from dataclasses import dataclass

from . import comptes, config, offre, parcours
from .provision import OnlineSite, ProvisionConfig, ProvisionError, Provisioner

log = logging.getLogger("youpii.expiration")


@dataclass
class Action:
    site_id: str
    kind: str  # rappel_gratuit, rappel_pro, suppression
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
               "et les modifications avec Youpi.\n{contact}\n\nL'équipe Ktekdesign"),
        "en": ("Your free website expires on {fin}",
               "Hello,\n\nYour website {url} is free until {fin} ({days} days left). After that, it will be deleted.\n\n"
               "To keep it, switch to the Pro plan ({prix}/year): your own domain name, {emails} professional email addresses "
               "and edits with Youpi.\n{contact}\n\nThe Ktekdesign team"),
        "pt": ("O seu site gratuito expira a {fin}",
               "Olá,\n\nO seu site {url} é gratuito até {fin} (faltam {days} dias). Depois, será apagado.\n\n"
               "Para o manter, passe para a oferta Pro ({prix}/ano): o seu próprio domínio, {emails} e-mails profissionais "
               "e alterações com o Youpi.\n{contact}\n\nA equipa Ktekdesign"),
        "pt-BR": ("Seu site grátis expira em {fin}",
                  "Olá,\n\nSeu site {url} é grátis até {fin} (faltam {days} dias). Depois disso, ele será apagado.\n\n"
                  "Para mantê-lo, passe para o plano Pro ({prix}/ano): seu próprio domínio, {emails} e-mails profissionais "
                  "e edições com o Youpi.\n{contact}\n\nEquipe Ktekdesign"),
    },
    "rappel_pro": {
        "fr": ("Votre offre Pro se termine le {fin}",
               "Bonjour,\n\nL'offre Pro de votre site {url} se termine le {fin} (encore {days} jours). "
               "Pour la renouveler ({prix}/an) :\n{contact}\n\nL'équipe Ktekdesign"),
        "en": ("Your Pro plan ends on {fin}",
               "Hello,\n\nThe Pro plan of your website {url} ends on {fin} ({days} days left). "
               "To renew it ({prix}/year):\n{contact}\n\nThe Ktekdesign team"),
        "pt": ("A sua oferta Pro termina a {fin}",
               "Olá,\n\nA oferta Pro do seu site {url} termina a {fin} (faltam {days} dias). "
               "Para a renovar ({prix}/ano):\n{contact}\n\nA equipa Ktekdesign"),
        "pt-BR": ("Seu plano Pro termina em {fin}",
                  "Olá,\n\nO plano Pro do seu site {url} termina em {fin} (faltam {days} dias). "
                  "Para renovar ({prix}/ano):\n{contact}\n\nEquipe Ktekdesign"),
    },
    "suppression": {
        "fr": ("Votre site gratuit a été supprimé",
               "Bonjour,\n\nLa période gratuite de votre site {url} s'est terminée le {fin} : il a été supprimé. "
               "Pour remettre un site en ligne avec l'offre Pro ({prix}/an) :\n{contact}\n\nL'équipe Ktekdesign"),
        "en": ("Your free website has been deleted",
               "Hello,\n\nThe free period of your website {url} ended on {fin}: it has been deleted. "
               "To put a website back online with the Pro plan ({prix}/year):\n{contact}\n\nThe Ktekdesign team"),
        "pt": ("O seu site gratuito foi apagado",
               "Olá,\n\nO período gratuito do seu site {url} terminou a {fin}: foi apagado. "
               "Para voltar a pôr um site online com a oferta Pro ({prix}/ano):\n{contact}\n\nA equipa Ktekdesign"),
        "pt-BR": ("Seu site grátis foi apagado",
                  "Olá,\n\nO período grátis do seu site {url} terminou em {fin}: ele foi apagado. "
                  "Para colocar um site no ar de novo com o plano Pro ({prix}/ano):\n{contact}\n\nEquipe Ktekdesign"),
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
    values = {"fin": action.fin, "url": _url(action.site_id), "days": action.days, "prix": config.PRIX_AN,
              "emails": config.PRO_EMAILS, "contact": contact}
    return subject.format(**values), body.format(**values)


def delete_site(site_id: str, prov: Provisioner | None = None, progress=print) -> None:
    """Supprime l'hébergement d'un site (ISPConfig, base, DNS). Les versions Youpi restent."""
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
    finally:
        try:
            prov.ispc.logout()
        except ProvisionError:
            pass
    if site.domain.endswith("." + prov.cfg.domaine):
        prov.cf.delete_record(site.domain)
    path.unlink()  # contient des mots de passe devenus inutiles
    offre.update(site_id, formule=offre.SUPPRIME, supprime_le=datetime.date.today().isoformat())
    account = comptes.account_of(site_id)
    if account:
        comptes.remove_site(account, site_id)
    log.warning("site gratuit expiré supprimé : %s (%s)", site_id, site.domain)


def run(apply: bool = False, today: datetime.date | None = None, send=None, delete=None,
        progress=print) -> list[Action]:
    """Rappels et suppressions dus. Sans `apply`, liste seulement."""
    actions = due(today)
    send = send or (comptes.send_mail if comptes.mail_ready() else None)
    delete = delete or delete_site
    for action in actions:
        progress(f"{action.kind} : {action.site_id} (fin {action.fin}, {action.days} j)")
        if not apply:
            continue
        email = comptes.account_of(action.site_id)
        mail = mail_for(action)
        try:
            if action.kind == "suppression":
                delete(action.site_id)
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
