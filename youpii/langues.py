"""Textes fixes en français, anglais et portugais : le chat et les sites générés.

Les textes écrits par l'IA (questions de l'entretien, contenu des sites) suivent la langue
du client ; ceux-ci sont les phrases écrites par le code.
"""

from __future__ import annotations

import re

# pt = portugais du Portugal (Afrique lusophone), pt-BR = portugais du Brésil.
LANGUES = ("fr", "en", "pt", "pt-BR")
LOCALES_WP = {"fr": "fr_FR", "en": "en_US", "pt": "pt_PT", "pt-BR": "pt_BR"}


def langue(code: str | None) -> str:
    """« pt-BR », « pt_br » -> « pt-BR » ; « pt-PT », « en_US »... -> « pt », « en » ; français par défaut."""
    code = (code or "").strip().replace("_", "-").lower()
    if code.startswith("pt-br"):
        return "pt-BR"
    base = code[:2]
    return base if base in LANGUES else "fr"


# --- Site généré ---------------------------------------------------------------------------

SITE = {
    "fr": {
        "accueil": "Accueil",
        "pages": "Pages",
        "contact": "Contact",
        "horaires": "Horaires",
        "droits": "Tous droits réservés.",
        "coordonnees": "Nos coordonnées",
        "ecrire_whatsapp": "Écrire sur WhatsApp",
        "envoyez_message": "Envoyez-nous un message",
        "nous_ecrire": "Nous écrire",
        "form_ok": "Merci ! Votre message est bien arrivé. Nous vous répondons très vite.",
        "form_err": "Le message n'est pas parti. Vérifiez votre nom, votre message et un moyen de vous joindre.",
        "form_nom": "Votre nom",
        "form_tel": "Téléphone ou WhatsApp",
        "form_email": "E-mail",
        "form_message": "Votre message",
        "form_placeholder": "Décrivez votre besoin en quelques mots",
        "form_envoyer": "Envoyer le message",
    },
    "en": {
        "accueil": "Home",
        "pages": "Pages",
        "contact": "Contact",
        "horaires": "Opening hours",
        "droits": "All rights reserved.",
        "coordonnees": "Get in touch",
        "ecrire_whatsapp": "Chat on WhatsApp",
        "envoyez_message": "Send us a message",
        "nous_ecrire": "Message us",
        "form_ok": "Thank you! Your message has arrived. We will reply very soon.",
        "form_err": "Your message was not sent. Please check your name, your message and a way to reach you.",
        "form_nom": "Your name",
        "form_tel": "Phone or WhatsApp",
        "form_email": "Email",
        "form_message": "Your message",
        "form_placeholder": "Tell us briefly what you need",
        "form_envoyer": "Send message",
    },
    "pt": {
        "accueil": "Início",
        "pages": "Páginas",
        "contact": "Contacto",
        "horaires": "Horário",
        "droits": "Todos os direitos reservados.",
        "coordonnees": "Os nossos contactos",
        "ecrire_whatsapp": "Escrever no WhatsApp",
        "envoyez_message": "Envie-nos uma mensagem",
        "nous_ecrire": "Fale connosco",
        "form_ok": "Obrigado! A sua mensagem chegou. Respondemos muito em breve.",
        "form_err": "A mensagem não foi enviada. Verifique o seu nome, a mensagem e um contacto.",
        "form_nom": "O seu nome",
        "form_tel": "Telefone ou WhatsApp",
        "form_email": "E-mail",
        "form_message": "A sua mensagem",
        "form_placeholder": "Descreva em poucas palavras o que precisa",
        "form_envoyer": "Enviar mensagem",
    },
    "pt-BR": {
        "accueil": "Início",
        "pages": "Páginas",
        "contact": "Contato",
        "horaires": "Horário",
        "droits": "Todos os direitos reservados.",
        "coordonnees": "Nossos contatos",
        "ecrire_whatsapp": "Fale no WhatsApp",
        "envoyez_message": "Envie uma mensagem",
        "nous_ecrire": "Fale com a gente",
        "form_ok": "Obrigado! Sua mensagem chegou. Responderemos em breve.",
        "form_err": "A mensagem não foi enviada. Confira seu nome, a mensagem e um contato.",
        "form_nom": "Seu nome",
        "form_tel": "Telefone ou WhatsApp",
        "form_email": "E-mail",
        "form_message": "Sua mensagem",
        "form_placeholder": "Conte em poucas palavras o que você precisa",
        "form_envoyer": "Enviar mensagem",
    },
}


def site_text(lang: str, key: str) -> str:
    return SITE.get(lang, SITE["fr"])[key]


# --- Chat ----------------------------------------------------------------------------------

CHAT = {
    "fr": {
        "hello_interview": "Bonjour, je veux créer mon site.",
        "email_hint": " Mon adresse e-mail : {email}.",
        "compte_question": "Bonjour, je suis Youpii ! Avez-vous déjà un compte chez nous ?",
        "oui": "Oui, j'ai déjà un compte",
        "non": "Non, c'est ma première fois",
        "renvoyer": "Renvoyer le code",
        "autre_email": "Utiliser une autre adresse",
        "sans_compte": "Continuer sans compte",
        "nouveau_site": "Créer un nouveau site",
        "modifier": "Modifier {site}",
        "trop_codes": "Trop de codes demandés pour cette adresse. Réessayez dans une heure, ou continuez sans compte.",
        "code_envoye": "Si un compte existe pour **{email}**, je viens d'y envoyer un code à 6 chiffres "
                       "(pensez aux courriers indésirables). Tapez-le ici. Il est valable {minutes} minutes.",
        "quel_email": "Quelle est l'adresse e-mail de votre compte ?",
        "email_invalide": "Cette adresse ne semble pas valide. Pouvez-vous la retaper ?",
        "code_expire": "Ce code n'est plus valable. Je peux vous en envoyer un nouveau.",
        "code_faux": "Ce code ne correspond pas. Vérifiez-le et retapez-le.",
        "compte_ok": "Merci, votre compte est vérifié !",
        "compte_ok_choix": "Merci, votre compte est vérifié ! Que voulez-vous faire ?",
        "voici_site": "Voici « {site} ». Dites-moi ce que vous voulez changer.",
        "site_en_ligne_maj": " Le site en ligne ({url}) sera mis à jour quand vous cliquerez sur « Mettre mon site en ligne ».",
        "site_pret": "Voici votre site ! Parcourez-le dans l'aperçu. Dites-moi ce que vous voulez changer "
                     "(une couleur, un texte, une photo, une page...), ou mettez-le en ligne quand il vous plaît.",
        "a_completer": "À compléter de votre côté :",
        "modif_faite": "C'est fait (version {version}). Autre chose à changer ?",
        "annule": "J'ai remis la version précédente de votre site.",
        "je_publie": "Je mets mon site en ligne !",
        "prepare": "Je prépare votre hébergement, cela prend quelques minutes...",
        "bravo": "Félicitations, votre site est en ligne !",
        "erreur": "Désolé, un problème est survenu : {err}. Vous pouvez réessayer.",
        "occupe": "Youpii travaille encore, patientez un instant.",
        "introuvable": "Conversation introuvable. Recommencez.",
        "code_acces": "Code d'accès incorrect.",
        "robot": "La vérification anti-robot a échoué. Réessayez.",
        "trop_conversations": "Trop de conversations ouvertes depuis votre connexion. Réessayez dans une heure.",
        "deja_en_ligne": "Votre site est en ligne. Ouvrez une nouvelle conversation pour un autre site.",
        "limite": "Cette conversation a atteint sa limite de messages.",
        "rien_annuler": "Rien à annuler pour l'instant.",
        "pas_pret": "Votre site n'est pas encore prêt.",
        "pas_configure": "La mise en ligne n'est pas encore configurée sur ce serveur.",
        "confidentialite": "Veuillez accepter la politique de confidentialité pour commencer.",
        "verif_code_envoye": "Pour mettre votre site en ligne, je dois vérifier votre adresse e-mail. Je viens d'envoyer un code à 6 chiffres à **{email}** (pensez aux courriers indésirables). Tapez-le ici. Il est valable {minutes} minutes.",
        "verif_quel_email": "Pour mettre votre site en ligne, je dois vérifier votre adresse e-mail. Quelle adresse voulez-vous utiliser ?",
        "verif_ok": "Merci, votre adresse est vérifiée !",
        "pub_recap": "Votre site sera publié **gratuitement pendant {mois} mois** à l'adresse **{url}**.\n\nEnsuite, il continue avec la formule à **{prix}/an** : votre propre nom de domaine (par exemple www.votrenom.com) et vos e-mails professionnels, payable par Mobile Money. Sans paiement à la fin de la période gratuite, le site s'arrête.",
        "pub_maj": 'Je vais mettre à jour votre site en ligne : **{url}**.',
        "btn_publier": 'Publier gratuitement',
        "btn_maj": 'Mettre à jour mon site',
        "btn_autre_adresse": 'Choisir une autre adresse',
        "pub_quelle_adresse": 'Quelle adresse voulez-vous ? Écrivez seulement le début (lettres, chiffres et tirets), par exemple **{exemple}**.',
        "pub_adresse_invalide": "Cette adresse n'est pas possible : utilisez de 3 à 40 lettres, chiffres ou tirets.",
        "pub_adresse_prise": "L'adresse **{url}** est déjà prise. Choisissez une autre proposition, ou écrivez une autre adresse :",
        "btn_offre_pro": "Découvrir l'offre Pro",
        "offre_pro": "**Offre Pro : {prix}/an**\n- Votre site modifiable à tout moment en discutant avec Youpii\n- Votre propre nom de domaine (ex. www.votrenom.com)\n- Vos e-mails professionnels\n\nPaiement par Mobile Money : {paiement}\nPour l'activer : {contact}. Dès le paiement reçu, vous pourrez modifier votre site ici.",
        "gratuit_admin": "À noter : une fois en ligne, un site gratuit se modifie directement dans l'administration WordPress. Avec l'offre Pro ({prix}/an), vous pouvez continuer à le modifier en discutant avec Youpii.",
        "site_gratuit_bloque": "« {site} » est un site gratuit déjà en ligne : il se modifie maintenant dans l'administration WordPress ({admin}), avec les identifiants reçus à la mise en ligne. Pour le modifier en discutant avec Youpii, passez à l'offre Pro ({prix}/an).\n\nVous pouvez aussi créer un nouveau site.",
        "gratuit_jusqu": "Votre site est gratuit jusqu'au **{fin}**. Pour garder votre site ensuite, ou pour avoir votre propre nom de domaine dès maintenant : {prix}/an.",
        "edit_aucun": "Je n'ai rien changé sur votre site. Pouvez-vous préciser ce que vous voulez modifier ?",
        "offre": "- Gratuit pendant {mois} mois : site publié à l'adresse <nom>.{domaine}.\n- Formule payante : {prix} par an, avec votre propre nom de domaine et des e-mails professionnels.\n- Après la période gratuite, le site continue seulement avec la formule payante.\n- Paiement par Mobile Money, manuel : {paiement}\n- Aide et paiement : {contact}.\n- Un site gratuit déjà en ligne se modifie dans l'administration WordPress ; seuls les sites de la formule payante se modifient avec Youpii.\n- Pour publier : bouton « Mettre mon site en ligne » ou écrire « je veux publier mon site ».",
        "paiement_defaut": 'les instructions sont envoyées sur WhatsApp',
        "contact_wa": 'WhatsApp +{numero}',
        "contact_email": 'e-mail contact@ktekdesign.com',
        "trop_codes_verif": "Trop de codes demandés pour cette adresse. Réessayez dans une heure, ou utilisez une autre adresse.",
    },
    "en": {
        "hello_interview": "Hello, I want to create my website. Please talk to me in English.",
        "email_hint": " My email address: {email}.",
        "compte_question": "Hello, I'm Youpii! Do you already have an account with us?",
        "oui": "Yes, I already have an account",
        "non": "No, it's my first time",
        "renvoyer": "Send the code again",
        "autre_email": "Use another address",
        "sans_compte": "Continue without an account",
        "nouveau_site": "Create a new website",
        "modifier": "Edit {site}",
        "trop_codes": "Too many codes requested for this address. Try again in an hour, or continue without an account.",
        "code_envoye": "If an account exists for **{email}**, I have just sent a 6-digit code to it "
                       "(check your spam folder). Type it here. It is valid for {minutes} minutes.",
        "quel_email": "What is your account's email address?",
        "email_invalide": "This address does not look valid. Could you type it again?",
        "code_expire": "This code is no longer valid. I can send you a new one.",
        "code_faux": "This code does not match. Check it and type it again.",
        "compte_ok": "Thank you, your account is verified!",
        "compte_ok_choix": "Thank you, your account is verified! What would you like to do?",
        "voici_site": "Here is “{site}”. Tell me what you would like to change.",
        "site_en_ligne_maj": " The live website ({url}) will be updated when you click “Put my website online”.",
        "site_pret": "Here is your website! Browse it in the preview. Tell me what you would like to change "
                     "(a colour, a text, a photo, a page...), or put it online whenever you like.",
        "a_completer": "For you to complete:",
        "modif_faite": "Done (version {version}). Anything else to change?",
        "annule": "I have restored the previous version of your website.",
        "je_publie": "I'm putting my website online!",
        "prepare": "I'm preparing your hosting, this takes a few minutes...",
        "bravo": "Congratulations, your website is online!",
        "erreur": "Sorry, something went wrong: {err}. You can try again.",
        "occupe": "Youpii is still working, please wait a moment.",
        "introuvable": "Conversation not found. Please start again.",
        "code_acces": "Wrong access code.",
        "robot": "The anti-robot check failed. Please try again.",
        "trop_conversations": "Too many conversations opened from your connection. Try again in an hour.",
        "deja_en_ligne": "Your website is online. Open a new conversation for another website.",
        "limite": "This conversation has reached its message limit.",
        "rien_annuler": "Nothing to undo yet.",
        "pas_pret": "Your website is not ready yet.",
        "pas_configure": "Putting websites online is not configured on this server yet.",
        "confidentialite": "Please accept the privacy policy to start.",
        "verif_code_envoye": "To put your website online, I need to verify your email address. I have just sent a 6-digit code to **{email}** (check your spam folder). Type it here. It is valid for {minutes} minutes.",
        "verif_quel_email": "To put your website online, I need to verify your email address. Which address would you like to use?",
        "verif_ok": "Thank you, your address is verified!",
        "pub_recap": 'Your website will be published **free for {mois} months** at **{url}**.\n\nAfter that, it continues with the **{prix}/year** plan: your own domain name (for example www.yourname.com) and professional email addresses, paid by Mobile Money. Without payment at the end of the free period, the website stops.',
        "pub_maj": 'I will update your live website: **{url}**.',
        "btn_publier": 'Publish for free',
        "btn_maj": 'Update my website',
        "btn_autre_adresse": 'Choose another address',
        "pub_quelle_adresse": 'Which address would you like? Type only the first part (letters, numbers and hyphens), for example **{exemple}**.',
        "pub_adresse_invalide": 'This address is not possible: use 3 to 40 letters, numbers or hyphens.',
        "pub_adresse_prise": 'The address **{url}** is already taken. Pick another suggestion, or type another address:',
        "btn_offre_pro": "See the Pro plan",
        "offre_pro": "**Pro plan: {prix}/year**\n- Edit your website anytime by chatting with Youpii\n- Your own domain name (e.g. www.yourname.com)\n- Your professional email addresses\n\nPayment by Mobile Money: {paiement}\nTo activate it: {contact}. As soon as payment is received, you can edit your website here.",
        "gratuit_admin": "Please note: once online, a free website is edited directly in the WordPress administration. With the Pro plan ({prix}/year), you can keep editing it by chatting with Youpii.",
        "site_gratuit_bloque": "“{site}” is a free website that is already online: it is now edited in the WordPress administration ({admin}), with the login details you received when it went online. To edit it by chatting with Youpii, switch to the Pro plan ({prix}/year).\n\nYou can also create a new website.",
        "gratuit_jusqu": 'Your website is free until **{fin}**. To keep it afterwards, or to get your own domain name now: {prix}/year.',
        "edit_aucun": "I didn't change anything on your website. Could you say more precisely what you would like to change?",
        "offre": '- Free for {mois} months: website published at <name>.{domaine}.\n- Paid plan: {prix} per year, with your own domain name and professional email addresses.\n- After the free period, the website only continues with the paid plan.\n- Payment by Mobile Money, handled manually: {paiement}\n- Help and payment: {contact}.\n- A free website that is already online is edited in the WordPress administration; only paid-plan websites can be edited with Youpii.\n- To publish: the “Put my website online” button, or write “I want to publish my website”.',
        "paiement_defaut": 'instructions are sent on WhatsApp',
        "contact_wa": 'WhatsApp +{numero}',
        "contact_email": 'email contact@ktekdesign.com',
        "trop_codes_verif": "Too many codes requested for this address. Try again in an hour, or use another address.",
    },
    "pt": {
        "hello_interview": "Olá, quero criar o meu site. Fale comigo em português, por favor.",
        "email_hint": " O meu e-mail: {email}.",
        "compte_question": "Olá, sou o Youpii! Já tem uma conta connosco?",
        "oui": "Sim, já tenho uma conta",
        "non": "Não, é a primeira vez",
        "renvoyer": "Reenviar o código",
        "autre_email": "Usar outro endereço",
        "sans_compte": "Continuar sem conta",
        "nouveau_site": "Criar um novo site",
        "modifier": "Alterar {site}",
        "trop_codes": "Foram pedidos demasiados códigos para este endereço. Tente daqui a uma hora, ou continue sem conta.",
        "code_envoye": "Se existir uma conta para **{email}**, acabei de enviar um código de 6 dígitos "
                       "(veja também o spam). Escreva-o aqui. É válido durante {minutes} minutos.",
        "quel_email": "Qual é o e-mail da sua conta?",
        "email_invalide": "Este endereço não parece válido. Pode escrevê-lo de novo?",
        "code_expire": "Este código já não é válido. Posso enviar-lhe um novo.",
        "code_faux": "Este código não corresponde. Verifique-o e escreva-o de novo.",
        "compte_ok": "Obrigado, a sua conta está verificada!",
        "compte_ok_choix": "Obrigado, a sua conta está verificada! O que quer fazer?",
        "voici_site": "Aqui está «{site}». Diga-me o que quer mudar.",
        "site_en_ligne_maj": " O site online ({url}) será atualizado quando clicar em «Pôr o meu site online».",
        "site_pret": "Aqui está o seu site! Veja-o na pré-visualização. Diga-me o que quer mudar "
                     "(uma cor, um texto, uma foto, uma página...), ou ponha-o online quando quiser.",
        "a_completer": "Para completar da sua parte:",
        "modif_faite": "Feito (versão {version}). Mais alguma alteração?",
        "annule": "Repus a versão anterior do seu site.",
        "je_publie": "Vou pôr o meu site online!",
        "prepare": "Estou a preparar o seu alojamento, demora alguns minutos...",
        "bravo": "Parabéns, o seu site está online!",
        "erreur": "Desculpe, ocorreu um problema: {err}. Pode tentar de novo.",
        "occupe": "O Youpii ainda está a trabalhar, aguarde um momento.",
        "introuvable": "Conversa não encontrada. Recomece.",
        "code_acces": "Código de acesso incorreto.",
        "robot": "A verificação anti-robô falhou. Tente de novo.",
        "trop_conversations": "Demasiadas conversas abertas a partir da sua ligação. Tente daqui a uma hora.",
        "deja_en_ligne": "O seu site está online. Abra uma nova conversa para outro site.",
        "limite": "Esta conversa atingiu o limite de mensagens.",
        "rien_annuler": "Nada para anular por agora.",
        "pas_pret": "O seu site ainda não está pronto.",
        "pas_configure": "A publicação online ainda não está configurada neste servidor.",
        "confidentialite": "Aceite a política de privacidade para começar.",
        "verif_code_envoye": "Para pôr o seu site online, tenho de verificar o seu e-mail. Acabei de enviar um código de 6 dígitos para **{email}** (veja também o spam). Escreva-o aqui. É válido durante {minutes} minutos.",
        "verif_quel_email": "Para pôr o seu site online, tenho de verificar o seu e-mail. Que endereço quer usar?",
        "verif_ok": "Obrigado, o seu e-mail está verificado!",
        "pub_recap": 'O seu site será publicado **gratuitamente durante {mois} meses** no endereço **{url}**.\n\nDepois, continua com a oferta de **{prix}/ano**: o seu próprio nome de domínio (por exemplo www.oseunome.com) e e-mails profissionais, pagos por Mobile Money. Sem pagamento no fim do período gratuito, o site para.',
        "pub_maj": 'Vou atualizar o seu site online: **{url}**.',
        "btn_publier": 'Publicar gratuitamente',
        "btn_maj": 'Atualizar o meu site',
        "btn_autre_adresse": 'Escolher outro endereço',
        "pub_quelle_adresse": 'Que endereço quer? Escreva só o início (letras, números e hífenes), por exemplo **{exemple}**.',
        "pub_adresse_invalide": 'Este endereço não é possível: use de 3 a 40 letras, números ou hífenes.',
        "pub_adresse_prise": 'O endereço **{url}** já está ocupado. Escolha outra sugestão, ou escreva outro endereço:',
        "btn_offre_pro": "Conhecer a oferta Pro",
        "offre_pro": "**Oferta Pro: {prix}/ano**\n- O seu site alterável a qualquer momento a conversar com o Youpii\n- O seu próprio nome de domínio (ex. www.oseunome.com)\n- Os seus e-mails profissionais\n\nPagamento por Mobile Money: {paiement}\nPara ativar: {contact}. Assim que o pagamento for recebido, pode alterar o seu site aqui.",
        "gratuit_admin": "Atenção: depois de online, um site gratuito altera-se diretamente na administração do WordPress. Com a oferta Pro ({prix}/ano), pode continuar a alterá-lo a conversar com o Youpii.",
        "site_gratuit_bloque": "«{site}» é um site gratuito já online: agora altera-se na administração do WordPress ({admin}), com os dados de acesso recebidos na publicação. Para o alterar a conversar com o Youpii, passe para a oferta Pro ({prix}/ano).\n\nTambém pode criar um novo site.",
        "gratuit_jusqu": 'O seu site é gratuito até **{fin}**. Para o manter depois, ou ter já o seu próprio domínio: {prix}/ano.',
        "edit_aucun": 'Não alterei nada no seu site. Pode dizer com mais precisão o que quer mudar?',
        "offre": '- Gratuito durante {mois} meses: site publicado em <nome>.{domaine}.\n- Oferta paga: {prix} por ano, com o seu próprio nome de domínio e e-mails profissionais.\n- Depois do período gratuito, o site só continua com a oferta paga.\n- Pagamento por Mobile Money, manual: {paiement}\n- Ajuda e pagamento: {contact}.\n- Um site gratuito já online altera-se na administração do WordPress; só os sites da oferta paga se alteram com o Youpii.\n- Para publicar: botão «Pôr o meu site online» ou escrever «quero publicar o meu site».',
        "paiement_defaut": 'as instruções são enviadas por WhatsApp',
        "contact_wa": 'WhatsApp +{numero}',
        "contact_email": 'e-mail contact@ktekdesign.com',
        "trop_codes_verif": "Foram pedidos demasiados códigos para este endereço. Tente daqui a uma hora, ou use outro endereço.",
    },
    "pt-BR": {
        "hello_interview": "Olá, quero criar meu site. Fale comigo em português do Brasil, por favor.",
        "email_hint": " Meu e-mail: {email}.",
        "compte_question": "Olá, eu sou o Youpii! Você já tem uma conta com a gente?",
        "oui": "Sim, já tenho uma conta",
        "non": "Não, é minha primeira vez",
        "renvoyer": "Reenviar o código",
        "autre_email": "Usar outro e-mail",
        "sans_compte": "Continuar sem conta",
        "nouveau_site": "Criar um novo site",
        "modifier": "Editar {site}",
        "trop_codes": "Muitos códigos pedidos para este e-mail. Tente de novo em uma hora, ou continue sem conta.",
        "code_envoye": "Se existir uma conta para **{email}**, acabei de enviar um código de 6 dígitos "
                       "(veja também o spam). Digite aqui. Ele vale por {minutes} minutos.",
        "quel_email": "Qual é o e-mail da sua conta?",
        "email_invalide": "Esse e-mail não parece válido. Pode digitar de novo?",
        "code_expire": "Esse código não vale mais. Posso enviar um novo.",
        "code_faux": "Esse código não confere. Verifique e digite de novo.",
        "compte_ok": "Obrigado, sua conta foi verificada!",
        "compte_ok_choix": "Obrigado, sua conta foi verificada! O que você quer fazer?",
        "voici_site": "Aqui está \u201c{site}\u201d. Me diga o que você quer mudar.",
        "site_en_ligne_maj": " O site no ar ({url}) será atualizado quando você clicar em \u201cColocar meu site no ar\u201d.",
        "site_pret": "Aqui está seu site! Veja na pré-visualização. Me diga o que você quer mudar "
                     "(uma cor, um texto, uma foto, uma página...), ou coloque no ar quando quiser.",
        "a_completer": "Para você completar:",
        "modif_faite": "Pronto (versão {version}). Mais alguma mudança?",
        "annule": "Voltei para a versão anterior do seu site.",
        "je_publie": "Vou colocar meu site no ar!",
        "prepare": "Estou preparando sua hospedagem, leva alguns minutos...",
        "bravo": "Parabéns, seu site está no ar!",
        "erreur": "Desculpe, deu um problema: {err}. Você pode tentar de novo.",
        "occupe": "O Youpii ainda está trabalhando, aguarde um instante.",
        "introuvable": "Conversa não encontrada. Comece de novo.",
        "code_acces": "Código de acesso incorreto.",
        "robot": "A verificação anti-robô falhou. Tente de novo.",
        "trop_conversations": "Muitas conversas abertas a partir da sua conexão. Tente de novo em uma hora.",
        "deja_en_ligne": "Seu site está no ar. Abra uma nova conversa para outro site.",
        "limite": "Esta conversa atingiu o limite de mensagens.",
        "rien_annuler": "Nada para desfazer por enquanto.",
        "pas_pret": "Seu site ainda não está pronto.",
        "pas_configure": "A publicação ainda não está configurada neste servidor.",
        "confidentialite": "Aceite a política de privacidade para começar.",
        "verif_code_envoye": "Para colocar seu site no ar, preciso verificar seu e-mail. Acabei de enviar um código de 6 dígitos para **{email}** (veja também o spam). Digite aqui. Ele vale por {minutes} minutos.",
        "verif_quel_email": "Para colocar seu site no ar, preciso verificar seu e-mail. Qual endereço você quer usar?",
        "verif_ok": "Obrigado, seu e-mail foi verificado!",
        "pub_recap": 'Seu site será publicado **de graça por {mois} meses** no endereço **{url}**.\n\nDepois, ele continua no plano de **{prix}/ano**: seu próprio domínio (por exemplo www.seunome.com) e e-mails profissionais, pagos por Mobile Money. Sem pagamento no fim do período grátis, o site sai do ar.',
        "pub_maj": 'Vou atualizar seu site no ar: **{url}**.',
        "btn_publier": 'Publicar de graça',
        "btn_maj": 'Atualizar meu site',
        "btn_autre_adresse": 'Escolher outro endereço',
        "pub_quelle_adresse": 'Qual endereço você quer? Digite só o começo (letras, números e hífens), por exemplo **{exemple}**.',
        "pub_adresse_invalide": 'Esse endereço não é possível: use de 3 a 40 letras, números ou hífens.',
        "pub_adresse_prise": 'O endereço **{url}** já está em uso. Escolha outra sugestão, ou digite outro endereço:',
        "btn_offre_pro": "Conhecer o plano Pro",
        "offre_pro": "**Plano Pro: {prix}/ano**\n- Seu site editável a qualquer momento conversando com o Youpii\n- Seu próprio domínio (ex. www.seunome.com)\n- Seus e-mails profissionais\n\nPagamento por Mobile Money: {paiement}\nPara ativar: {contact}. Assim que o pagamento for recebido, você pode editar seu site aqui.",
        "gratuit_admin": "Importante: depois de publicado, um site grátis é editado direto na administração do WordPress. Com o plano Pro ({prix}/ano), você pode continuar editando conversando com o Youpii.",
        "site_gratuit_bloque": "\u201c{site}\u201d é um site grátis que já está no ar: agora ele é editado na administração do WordPress ({admin}), com os dados de acesso que você recebeu na publicação. Para editar conversando com o Youpii, passe para o plano Pro ({prix}/ano).\n\nVocê também pode criar um novo site.",
        "gratuit_jusqu": 'Seu site é grátis até **{fin}**. Para mantê-lo depois, ou ter seu próprio domínio já: {prix}/ano.',
        "edit_aucun": 'Não mudei nada no seu site. Pode dizer com mais detalhes o que você quer mudar?',
        "offre": '- Grátis por {mois} meses: site publicado em <nome>.{domaine}.\n- Plano pago: {prix} por ano, com seu próprio domínio e e-mails profissionais.\n- Depois do período grátis, o site só continua no plano pago.\n- Pagamento por Mobile Money, manual: {paiement}\n- Ajuda e pagamento: {contact}.\n- Um site grátis que já está no ar é editado na administração do WordPress; só os sites do plano pago são editados com o Youpii.\n- Para publicar: botão “Colocar meu site no ar” ou escrever “quero publicar meu site”.',
        "paiement_defaut": 'as instruções são enviadas pelo WhatsApp',
        "contact_wa": 'WhatsApp +{numero}',
        "contact_email": 'e-mail contact@ktekdesign.com',
        "trop_codes_verif": "Muitos códigos pedidos para este e-mail. Tente de novo em uma hora, ou use outro endereço.",
    },
}


def chat_text(lang: str, key: str, **values) -> str:
    text = CHAT.get(lang, CHAT["fr"])[key]
    return text.format(**values) if values else text


def answer_key(text: str, *keys: str) -> str | None:
    """Retrouve quel bouton (dans n'importe quelle langue) le client a choisi."""
    for key in keys:
        if any(text == CHAT[lang][key] for lang in LANGUES):
            return key
    return None


# --- Étapes affichées pendant la génération et la mise en ligne ----------------------------

# Motif français -> traductions (en, pt, pt-BR) ; {x} reprend la partie variable.
STEPS = [
    (r"J'étudie le style de (.+)\.\.\.", "I'm studying the style of {0}...", "Estou a estudar o estilo de {0}...", 'Estou estudando o estilo de {0}...'),
    (r"Je n'ai pas pu ouvrir ce site : je compose un style adapté à votre activité\.",
     "I couldn't open that website: I'm designing a style suited to your business.",
     "Não consegui abrir esse site: vou criar um estilo adequado à sua atividade.", 'Não consegui abrir esse site: vou criar um estilo adequado ao seu negócio.'),
    (r"J'écris les textes et je compose vos pages\.\.\.", "I'm writing the texts and laying out your pages...",
     "Estou a escrever os textos e a compor as suas páginas...", 'Estou escrevendo os textos e montando suas páginas...'),
    (r"Je choisis des photos adaptées à chaque section\.\.\.", "I'm choosing photos for each section...",
     "Estou a escolher fotos para cada secção...", 'Estou escolhendo fotos para cada seção...'),
    (r"Je modifie votre site\.\.\.", "I'm updating your website...", "Estou a alterar o seu site...", 'Estou alterando seu site...'),
    (r"J'attends que votre site réponde sur Internet\.\.\.", "Waiting for your website to come online...",
     "À espera que o seu site responda na Internet...", 'Aguardando seu site responder na internet...'),
    (r"Je publie vos pages\.\.\.", "Publishing your pages...", "A publicar as suas páginas...", 'Publicando suas páginas...'),
    (r"Sous-domaine (.+) sur Cloudflare\.\.\.", "Subdomain {0} on Cloudflare...", "Subdomínio {0} na Cloudflare...", 'Subdomínio {0} na Cloudflare...'),
    (r"Client dans ISPConfig\.\.\.", "Creating your hosting account...", "A criar a sua conta de alojamento...", 'Criando sua conta de hospedagem...'),
    (r"Site web (.+) dans ISPConfig\.\.\.", "Website {0} on the server...", "Site {0} no servidor...", 'Site {0} no servidor...'),
    (r"Base de données MySQL\.\.\.", "Database...", "Base de dados...", 'Banco de dados...'),
    (r"Installation de WordPress sur le serveur\.\.\.", "Installing WordPress on the server...",
     "A instalar o WordPress no servidor...", 'Instalando o WordPress no servidor...'),
    (r"Mise à jour du thème du site\.\.\.", "Updating the website theme...", "A atualizar o tema do site...", 'Atualizando o tema do site...'),
]


def translate_step(lang: str, text: str) -> str:
    """Traduit une étape connue ; les autres (rares, techniques) restent en français."""
    if lang == "fr":
        return text
    for pattern, en, pt, br in STEPS:
        m = re.fullmatch(pattern, text)
        if m:
            return {"en": en, "pt": pt, "pt-BR": br}.get(lang, text).format(*m.groups())
    return text
