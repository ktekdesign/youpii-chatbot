"""Ligne de commande pour tester Youpi de bout en bout, sans interface web.

    youpii entretien --sortie brief.json
    youpii generer brief.json --site boutique-ama
    youpii modifier boutique-ama "Mets la couleur verte de mon logo"
    youpii retour boutique-ama
    youpii images boutique-ama
    youpii apercu boutique-ama
    youpii theme
    youpii publier boutique-ama --url https://exemple.bj --utilisateur admin
    youpii mettre-en-ligne boutique-ama      (ISPConfig + Cloudflare + WordPress, puis publication)
    youpii creer-site --site boutique-ama    (tout d'un coup : entretien, génération, mise en ligne)
    youpii web                               (interface web du chat : http://127.0.0.1:8000)
"""

from __future__ import annotations

import argparse

import httpx
import logging
import os
import sys
from pathlib import Path

from . import config
from .plan import Brief
from .parcours import write_theme_zip
from .preview import preview_pages


def _store(site: str):
    from .versions import VersionStore

    return VersionStore(config.VERSIONS_DIR, site)


def _latest(site: str):
    latest = _store(site).latest()
    if not latest:
        sys.exit(f"Aucune version pour « {site} ». Lancez d'abord : youpii generer brief.json --site {site}")
    return latest


def _print_missing(plan) -> None:
    if plan.a_completer:
        print("\nÀ compléter par le client :")
        for item in plan.a_completer:
            print(f"  - {item}")


def cmd_entretien(args) -> bool:
    from .ai import Interview

    interview = Interview()
    turn = interview.send("Bonjour, je veux créer mon site.")
    while True:
        print(f"\nYoupi : {turn.reply}")
        if turn.choix:
            for i, option in enumerate(turn.choix.options, 1):
                print(f"  {i}. {option}")
            hint = "un ou plusieurs numéros, ex. 1,3" if turn.choix.multiple else "un numéro"
            print(f"  ({hint}{', ou écrivez votre réponse' if turn.choix.autre else ''})")
        if turn.brief:
            Path(args.sortie).write_text(turn.brief.model_dump_json(indent=2), encoding="utf-8")
            print(f"\nBrief enregistré dans {args.sortie}")
            return True
        text = ""
        while not text:  # une ligne vide ne relance pas la question
            try:
                text = input("\nVous : ").strip()
            except EOFError:
                return False
        turn = interview.send(turn.choix.answer(text) if turn.choix else text)


def cmd_generer(args) -> None:
    from .ai import analyze_reference, choose_photo, generate_plan
    from .images import fill_stock_images, provider_name

    brief = Brief.model_validate_json(Path(args.brief).read_text(encoding="utf-8"))
    design = None
    if brief.site_reference.strip():
        print(f"Analyse du style de {brief.site_reference.strip()}...")
        design = analyze_reference(brief.site_reference.strip())
        print("Style repris du site de référence :\n" + design.describe() if design
              else "Site de référence inaccessible : style adapté à l'activité.")
    plan = generate_plan(brief, design=design)
    store = _store(args.site)
    found = fill_stock_images(plan, store.dir / "medias", choose=choose_photo, context=brief.activite)
    if not provider_name():
        print("Attention : aucune clé PIXABAY_API_KEY, le site sera sans photos (voir README).")
    elif found:
        print(f"{found} photos ajoutées depuis {provider_name()}.")
    number = store.save(plan)
    (store.dir / "brief.json").write_text(brief.model_dump_json(indent=2), encoding="utf-8")
    print(f"Version {number} créée : {len(plan.pages)} pages ({', '.join(p.titre for p in plan.pages)})")
    _print_missing(plan)


def cmd_modifier(args) -> None:
    from .ai import edit_plan

    _, plan = _latest(args.site)
    new_plan = edit_plan(plan, args.demande)
    number = _store(args.site).save(new_plan)
    print(f"Version {number} créée.")
    _print_missing(new_plan)


def cmd_retour(args) -> None:
    number, _ = _store(args.site).rollback()
    print(f"Version précédente restaurée (enregistrée comme version {number}).")


def cmd_images(args) -> None:
    from .ai import choose_photo
    from .images import fill_stock_images
    from .plan import Brief

    _, plan = _latest(args.site)
    store = _store(args.site)
    brief_path = store.dir / "brief.json"
    activity = Brief.model_validate_json(brief_path.read_text(encoding="utf-8")).activite if brief_path.exists() else ""
    found = fill_stock_images(plan, store.dir / "medias", choose=choose_photo, context=activity)
    if not found:
        print("Aucune image ajoutée (clé PIXABAY_API_KEY absente, ou rien à chercher).")
        return
    number = store.save(plan)
    print(f"{found} images ajoutées. Version {number} créée.")


def cmd_apercu(args) -> None:
    number, plan = _latest(args.site)
    out = Path(args.dossier) / args.site
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.html"):  # pages d'une version précédente qui n'existent plus
        old.unlink()
    for slug, html in preview_pages(plan).items():
        (out / f"{slug}.html").write_text(html, encoding="utf-8")
    print(f"Aperçu de la version {number} : {out / 'accueil.html'}")


def cmd_theme(args) -> None:
    """Écrit le zip du thème, à installer via Apparence > Thèmes > Ajouter > Téléverser."""
    target = Path(args.sortie)
    write_theme_zip(target)
    print(
        f"Thème écrit : {target}. Installez-le dans WordPress : Apparence > Thèmes > Ajouter > "
        "Téléverser un thème, puis activez-le."
    )


def cmd_publier(args) -> None:
    from .wordpress import WordPressClient

    password = os.environ.get("WP_APP_PASSWORD")
    if not password:
        sys.exit("Définissez WP_APP_PASSWORD (mot de passe d'application WordPress).")
    number, plan = _latest(args.site)
    client = WordPressClient(args.url, args.utilisateur, password)
    result = client.publish(plan, media_dir=_store(args.site).dir / "medias")
    print(f"Version {number} publiée : {len(result.pages)} pages sur {args.url}")
    others = client.other_published_pages(set(result.pages.values()))
    if others and args.retirer_anciennes:
        for page_id, slug in others:
            client.unpublish_page(page_id)
        print("Pages retirées du site (passées en brouillon, récupérables) : " + ", ".join(s for _, s in others))
    elif others:
        print("Ces pages publiées ne font pas partie du site généré : " + ", ".join(s for _, s in others))
        print("Pour les retirer (en brouillon), relancez avec --retirer-anciennes.")
    if not result.theme_active:
        print("Attention : le thème Youpi n'est pas actif sur ce site. Sans lui, pas d'en-tête, de pied de page, "
              "de formulaire ni de mise en forme Youpi. Créez-le avec « youpii theme », installez-le et activez-le "
              "(Apparence > Thèmes > Ajouter > Téléverser), puis publiez à nouveau.")


def cmd_mettre_en_ligne(args) -> None:
    from .parcours import go_online

    from . import comptes, offre
    from .parcours import UnverifiedEmail

    email = comptes.clean_email(getattr(args, "compte", None) or "") or ""
    if getattr(args, "compte", None) and not (email and comptes.find(email)):
        sys.exit(f"« {args.compte} » n'est pas un compte vérifié : le client doit d'abord vérifier son e-mail dans le chat.")
    owner = comptes.account_of(args.site)
    if email and owner and owner != email:
        # Un site n'appartient qu'à un compte : pas de publication pour le compte d'un autre client.
        sys.exit(f"Le site « {args.site} » appartient déjà à un autre compte : --compte refusé.")
    print(f"Mise en ligne de « {args.site} »")

    def run(account: str):
        return go_online(args.site, progress=lambda m: print("  - " + m), sous_domaine=args.sous_domaine,
                         brief_path=Path(args.brief) if args.brief else None, account_email=account)

    try:
        result = run(email)
    except UnverifiedEmail as exc:
        # Pas d'e-mail vérifié : on lance la vérification par code (e-mail du brief, ou un autre).
        email = _verify_email_interactively(args.site)
        if not email:
            sys.exit(str(exc) + " En ligne de commande : --compte <e-mail d'un compte vérifié>.")
        result = run(email)
    if email:  # le site est rangé dans le compte de l'adresse vérifiée
        comptes.add_site(email, args.site, getattr(result, "ispc_username", ""))
        if offre.read(args.site).get("formule") != offre.PAYANT:
            comptes.record_free_site(email, args.site)  # quota de sites gratuits
    print(f"\nVotre site est en ligne (version {result.version}) : {result.url}")
    print(f"Administration : {result.url}/wp-admin/ (identifiant {result.admin_user}, "
          f"mot de passe dans {result.state_file})")
    print("Attention : ce fichier contient les mots de passe du client. Ne le partagez pas.")
    _print_missing(_latest(args.site)[1])


def _verify_email_interactively(site_id: str) -> str:
    """Vérification par code envoyé par e-mail, dans le terminal. Propose l'e-mail du brief,
    ou une autre adresse. Renvoie l'adresse vérifiée, ou "" (pas de terminal, pas d'envoi
    d'e-mails configuré, abandon)."""
    from . import comptes
    from .plan import Brief

    if not sys.stdin.isatty() or not comptes.mail_ready():
        return ""
    path = _store(site_id).dir / "brief.json"
    proposed = ""
    if path.exists():
        proposed = comptes.clean_email(Brief.model_validate_json(path.read_text(encoding="utf-8")).coordonnees.email or "") or ""
    print("\nAucune adresse e-mail vérifiée pour ce site : vérification obligatoire avant publication.")
    while True:
        prompt = f"Adresse à vérifier [{proposed}] (vide pour abandonner) : " if proposed else \
            "Adresse à vérifier (vide pour abandonner) : "
        answer = input(prompt).strip()
        email = comptes.clean_email(answer) if answer else proposed
        if not email:
            if not answer:
                return ""
            print("Adresse invalide.")
            continue
        pending = comptes.new_code(email, True, comptes.send_code_email)
        print(f"Code envoyé à {email} (valable {comptes.CODE_TTL // 60} minutes).")
        while True:
            code = input("Code reçu (vide pour changer d'adresse) : ").strip()
            if not code:
                proposed = ""
                break
            ok = pending.check(code)
            if ok:
                print("Adresse vérifiée.")
                return email
            if ok is None:
                print("Code expiré ou trop d'essais.")
                proposed = email
                break
            print("Code incorrect.")


def _check_code(email: str) -> bool:
    """Envoie un code à `email` et le fait saisir dans le terminal."""
    from . import comptes

    if not sys.stdin.isatty() or not comptes.mail_ready():
        print("Vérification impossible : il faut un terminal et l'envoi d'e-mails configuré (YOUPII_SMTP_*).")
        return False
    pending = comptes.new_code(email, True, comptes.send_code_email)
    print(f"Code envoyé à {email} (valable {comptes.CODE_TTL // 60} minutes).")
    while True:
        code = input("Code reçu (vide pour abandonner) : ").strip()
        if not code:
            return False
        ok = pending.check(code)
        if ok:
            return True
        if ok is None:
            print("Code expiré ou trop d'essais.")
            return False
        print("Code incorrect.")


def cmd_web(args) -> None:
    from .web.app import serve

    host, port = args.hote or config.WEB_HOTE, args.port or config.WEB_PORT
    print(f"Youpi est ouvert sur http://{host}:{port} (Ctrl+C pour arrêter)")
    serve(host, port)


def cmd_creer_site(args) -> None:
    """Le parcours complet du client : entretien, génération, mise en ligne, adresse du site."""
    brief_path = str(_store(args.site).dir / "brief.json")
    if not cmd_entretien(argparse.Namespace(sortie=brief_path)):
        sys.exit("Entretien interrompu : rien n'a été créé.")
    print("\nYoupi prépare votre site, cela prend quelques minutes...")
    cmd_generer(argparse.Namespace(brief=brief_path, site=args.site))
    cmd_mettre_en_ligne(argparse.Namespace(site=args.site, brief=brief_path, sous_domaine=args.sous_domaine,
                                           compte=args.compte))


def cmd_compte(args) -> None:
    from . import comptes

    email = comptes.clean_email(args.email)
    if not email:
        sys.exit(f"Adresse e-mail invalide : {args.email}")
    if not _store(args.site).latest():
        sys.exit(f"Aucune version pour « {args.site} ».")
    owner = comptes.account_of(args.site)
    if owner and owner != email:
        sys.exit(f"Le site « {args.site} » appartient déjà à un autre compte.")
    if not comptes.find(email) and not _check_code(email):
        # Règle : un compte = une adresse vérifiée par code, sans exception.
        sys.exit("Adresse non vérifiée : le compte n'est pas créé.")
    comptes.add_site(email, args.site)
    print(f"Le site « {args.site} » est rangé dans le compte {email}.")


def cmd_telegram(args) -> None:
    """Trouve l'identifiant de la discussion Telegram, puis envoie une alerte de test."""
    from . import alertes, config

    if not config.TELEGRAM_TOKEN:
        sys.exit("YOUPII_TELEGRAM_TOKEN n'est pas réglé (jeton donné par @BotFather).")
    if not config.TELEGRAM_CHAT_ID:
        chats = alertes.telegram_chat_ids()
        if not chats:
            sys.exit("Aucun message reçu par le bot : écrivez-lui « bonjour » dans Telegram, puis relancez.")
        print("Discussions qui ont écrit au bot (mettez l'identifiant dans YOUPII_TELEGRAM_CHAT_ID) :")
        for chat_id, name in chats:
            print(f"  {chat_id}  {name}")
        return
    config.ALERTE_DELAI = 0
    alertes.alert("alerte de test", "Si vous lisez ceci, les alertes de Youpi arrivent bien.")
    print("Alerte de test envoyée (Telegram" + (" et e-mail" if config.ALERTE_EMAIL else "") + ").")


def cmd_email_test(args) -> None:
    from . import comptes

    if not comptes.mail_ready():
        sys.exit("YOUPII_SMTP_HOST et YOUPII_SMTP_FROM ne sont pas réglés.")
    comptes.send_code_email(args.email, "123456")
    print(f"E-mail de test (code 123456) remis au serveur d'e-mail pour {args.email}.")
    print("S'il n'arrive pas : courriers indésirables, puis journal du serveur (ex. /var/log/mail.log).")


def cmd_comptes(args) -> None:
    from . import comptes

    data = comptes._load()
    print(f"Fichier : {comptes.accounts_path()}")
    for email, account in data.items():
        print(f"- {email} : {', '.join(account.get('sites', []))}")
    if not data:
        print("Aucun compte.")


def _resume(site_id: str) -> None:
    """Paiement reçu pour un site suspendu : site et e-mails réactivés."""
    from . import expiration
    from .provision import ProvisionError

    try:
        if expiration.resume_if_suspended(site_id):
            print("Site et e-mails réactivés.")
    except ProvisionError as err:
        sys.exit(f"Réactivation impossible : {err}")


def cmd_offre(args) -> None:
    from . import offre

    if not _store(args.site).latest():
        sys.exit(f"Aucune version pour « {args.site} ».")
    if args.formule:
        try:
            offre.set_formule(args.site, args.formule, args.fin or "")
        except ValueError as err:
            sys.exit(str(err))
        if args.formule == offre.PAYANT:
            _resume(args.site)
    data = offre.read(args.site)
    print(f"{args.site} : formule {data.get('formule', 'aucune (pas encore en ligne)')}"
          + (f", jusqu'au {data['fin']}" if data.get("fin") else ""))
    print("Modifiable avec le chat : " + ("oui" if offre.chat_editable(args.site) else "non (administration WordPress)"))


def cmd_pro(args) -> None:
    """Paiement reçu : offre Pro, domaine propre, messagerie, e-mail de confirmation."""
    from . import comptes, offre, pro
    from .provision import ProvisionError

    if not _store(args.site).latest():
        sys.exit(f"Aucune version pour « {args.site} ».")
    if not pro.extension_allowed(args.domaine):
        sys.exit(f"Extension non proposée dans l'offre Pro (YOUPII_PRO_EXTENSIONS) : {args.domaine}")
    data = offre.read(args.site)
    if data.get("formule") != offre.PAYANT or args.renouveler:
        data = offre.set_formule(args.site, offre.PAYANT, args.fin or "")
        print(f"Offre Pro enregistrée jusqu'au {data['fin']}.")
        _resume(args.site)
    try:
        result = pro.activate(args.site, args.domaine, force_dns=args.forcer_dns)
    except ProvisionError as err:
        sys.exit(f"Passage sur {args.domaine} impossible : {err}")
    if result.dns_a_faire:
        print(f"{args.domaine} ne pointe pas encore vers le serveur. Enregistrements DNS à créer :")
        print("\n".join("  " + r for r in result.dns_a_faire))
        print(f"Puis relancez : youpii pro {args.site} --domaine {args.domaine}")
    else:
        print(f"Site en ligne sur {result.url}, messagerie @{args.domaine} prête.")
    if args.sans_email:
        return
    if not comptes.mail_ready():
        print("E-mail de confirmation non envoyé : YOUPII_SMTP_* non réglés.")
        return
    to = pro.send_confirmation(args.site, result, args.domaine, args.email or "")
    print(f"Confirmation envoyée à {to}." if to else "Aucun compte pour ce site : utilisez --email.")


def cmd_expiration(args) -> None:
    from . import expiration

    actions = expiration.run(apply=args.appliquer)
    if not actions:
        print("Rien à faire aujourd'hui.")
    elif not args.appliquer:
        print("Rien n'a été fait. Relancez avec --appliquer pour envoyer les rappels et supprimer.")


def cmd_banniere(args) -> None:
    """Installe (ou retire) la bannière Cloudflare des sites gratuits."""
    from . import banniere
    from .provision import Cloudflare, ProvisionConfig, ProvisionError

    cfg = ProvisionConfig.from_env()
    cf = Cloudflare(cfg.cf_token, cfg.cf_zone_id)
    try:
        if args.retirer:
            banniere.remove(cf, cfg.domaine)
            print("Bannière retirée.")
            return
        hosts = banniere.install(cf, cfg.domaine)
    except ProvisionError as err:
        sys.exit(f"Bannière impossible : {err}\nLe jeton Cloudflare doit avoir « Workers Scripts : Edit » "
                 "et « Workers Routes : Edit ».")
    print(f"Bannière active sur *.{cfg.domaine} (sauf {len(hosts)} adresses : chat, webmail, sites Pro...).")


def cmd_script_serveur(args) -> None:
    """Affiche le script root de préparation du serveur (deploy/preparer-serveur.sh le lance)."""
    from .provision import server_setup_script

    sys.stdout.write(server_setup_script())


def cmd_supprimer(args) -> None:
    """Supprime un site (essai raté, résidu de test) : base, site ISPConfig, e-mails, DNS, données Youpi."""
    import json

    from . import expiration, offre
    from .config import VERSIONS_DIR

    site_id = args.site
    if "." in site_id:  # adresse donnée : on retrouve le site
        root = Path(VERSIONS_DIR)
        matches = [p.parent.name for p in root.glob("*/en_ligne.json")
                   if json.loads(p.read_text(encoding="utf-8")).get("domain") == site_id.removeprefix("https://")]
        if not matches:
            sys.exit(f"Aucun site Youpi à l'adresse {site_id}.")
        site_id = matches[0]
    state = _store(site_id).dir / "en_ligne.json"
    if not state.exists():
        sys.exit(f"« {site_id} » n'a rien sur le serveur.")
    domain = json.loads(state.read_text(encoding="utf-8")).get("domain", "")
    if not args.oui:
        sys.exit(f"Supprimerait {domain} (site {site_id}) : base, site ISPConfig, e-mails, DNS et versions Youpi. "
                 "Irréversible : relancez avec --oui pour le faire.")
    expiration.delete_site(site_id)
    offre.update(site_id, formule=offre.SUPPRIME)
    print(f"{domain} supprimé du serveur, avec les données Youpi de « {site_id} ».")


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=os.environ.get("YOUPII_LOG", "WARNING"))
    parser = argparse.ArgumentParser(prog="youpii", description="Prototype Youpi")
    sub = parser.add_subparsers(required=True)

    p = sub.add_parser("entretien", help="Mener l'entretien guidé dans le terminal")
    p.add_argument("--sortie", default="brief.json")
    p.set_defaults(func=cmd_entretien)

    p = sub.add_parser("generer", help="Générer le plan du site à partir d'un brief")
    p.add_argument("brief")
    p.add_argument("--site", required=True, help="Identifiant du site, ex. boutique-ama")
    p.set_defaults(func=cmd_generer)

    p = sub.add_parser("modifier", help="Appliquer une demande de correction")
    p.add_argument("site")
    p.add_argument("demande")
    p.set_defaults(func=cmd_modifier)

    p = sub.add_parser("retour", help="Revenir à la version précédente")
    p.add_argument("site")
    p.set_defaults(func=cmd_retour)

    p = sub.add_parser("images", help="Compléter les images (Pixabay ou Pexels)")
    p.add_argument("site")
    p.set_defaults(func=cmd_images)

    p = sub.add_parser("apercu", help="Écrire un aperçu HTML local")
    p.add_argument("site")
    p.add_argument("--dossier", default="apercu")
    p.set_defaults(func=cmd_apercu)

    p = sub.add_parser("theme", aliases=["extension"], help="Écrire le zip du thème WordPress Youpi")
    p.add_argument("--sortie", default="youpii-theme.zip")
    p.set_defaults(func=cmd_theme)

    p = sub.add_parser("publier", help="Publier la dernière version sur WordPress")
    p.add_argument("site")
    p.add_argument("--url", required=True)
    p.add_argument("--utilisateur", required=True)
    p.add_argument("--retirer-anciennes", action="store_true",
                   help="Passer en brouillon les pages publiées qui ne sont plus dans le plan")
    p.set_defaults(func=cmd_publier)

    p = sub.add_parser("mettre-en-ligne", help="Créer client, site, base et WordPress sur le VPS, puis publier")
    p.add_argument("site")
    p.add_argument("--brief", help="Brief à utiliser (par défaut celui enregistré par « generer »)")
    p.add_argument("--sous-domaine", help="Sous-domaine voulu (par défaut l'identifiant du site)")
    p.add_argument("--compte", help="E-mail d'un compte vérifié (obligatoire si le site n'est rattaché à aucun compte)")
    p.set_defaults(func=cmd_mettre_en_ligne)

    p = sub.add_parser("creer-site", help="Parcours complet : entretien, génération, mise en ligne")
    p.add_argument("--site", required=True, help="Identifiant du site, ex. boutique-ama")
    p.add_argument("--sous-domaine")
    p.add_argument("--compte", required=True, help="E-mail d'un compte vérifié")
    p.set_defaults(func=cmd_creer_site)

    p = sub.add_parser("compte", help="Ranger un site existant dans le compte d'un client (e-mail)")
    p.add_argument("email")
    p.add_argument("--site", required=True)
    p.set_defaults(func=cmd_compte)

    p = sub.add_parser("email-test", help="Envoyer un e-mail de test avec les réglages YOUPII_SMTP_*")
    p.add_argument("email")
    p.set_defaults(func=cmd_email_test)

    p = sub.add_parser("telegram", help="Alertes Telegram : trouver l'identifiant de discussion, puis tester")
    p.set_defaults(func=cmd_telegram)

    p = sub.add_parser("comptes", help="Lister les comptes clients et leurs sites")
    p.set_defaults(func=cmd_comptes)

    p = sub.add_parser("offre", help="Voir ou changer la formule d'un site (payant après paiement reçu)")
    p.add_argument("site")
    p.add_argument("formule", nargs="?", choices=["gratuit", "payant"])
    p.add_argument("--fin", help="Date de fin AAAA-MM-JJ (payant : dans 1 an par défaut)")
    p.set_defaults(func=cmd_offre)

    p = sub.add_parser("pro", help="Paiement reçu : offre Pro, domaine propre, messagerie, e-mail de confirmation")
    p.add_argument("site")
    p.add_argument("--domaine", required=True, help="Domaine propre du client, ex. atelier-ama.com")
    p.add_argument("--fin", help="Date de fin AAAA-MM-JJ (par défaut : YOUPII_PRO_MOIS mois)")
    p.add_argument("--renouveler", action="store_true", help="Site déjà Pro : ajoute une période payée")
    p.add_argument("--forcer-dns", action="store_true", help="Basculer même si le domaine ne pointe pas vers le VPS")
    p.add_argument("--email", help="Envoyer la confirmation à cette adresse plutôt qu'au compte du site")
    p.add_argument("--sans-email", action="store_true")
    p.set_defaults(func=cmd_pro)

    p = sub.add_parser("expiration", help="Rappels, suppression des sites gratuits expirés, suspension puis suppression des sites Pro non renouvelés")
    p.add_argument("--appliquer", action="store_true", help="Sans cette option, liste seulement")
    p.set_defaults(func=cmd_expiration)

    p = sub.add_parser("banniere", help="Bannière « créé gratuitement avec Youpi » des sites gratuits (Worker Cloudflare)")
    p.add_argument("--retirer", action="store_true", help="Retirer le Worker et ses routes")
    p.set_defaults(func=cmd_banniere)

    p = sub.add_parser("script-serveur", help="Script root de préparation du serveur (WP-CLI vérifié, cron WordPress)")
    p.set_defaults(func=cmd_script_serveur)

    p = sub.add_parser("supprimer", help="Supprimer du serveur un site (essai raté, résidu de test)")
    p.add_argument("site", help="Identifiant du site ou son adresse (ex. atelier.youpihosting.com)")
    p.add_argument("--oui", action="store_true", help="Confirmer la suppression (irréversible)")
    p.set_defaults(func=cmd_supprimer)

    p = sub.add_parser("web", help="Lancer l'interface web du chat")
    p.add_argument("--hote", default="", help="défaut YOUPII_WEB_HOTE (127.0.0.1) ; 0.0.0.0 pour l'ouvrir aux autres machines")
    p.add_argument("--port", type=int, default=0)
    p.set_defaults(func=cmd_web)

    args = parser.parse_args(argv)
    from .ai import YoupiError
    from .provision import ProvisionError
    from .wordpress import WordPressError

    try:
        args.func(args)
    except (YoupiError, WordPressError, ProvisionError, ValueError, FileNotFoundError) as err:
        sys.exit(f"Erreur : {err}")
    except httpx.HTTPError as err:
        sys.exit(f"Erreur : impossible de joindre le site ({err}). Vérifiez l'adresse et que le site est démarré.")


if __name__ == "__main__":
    main()
