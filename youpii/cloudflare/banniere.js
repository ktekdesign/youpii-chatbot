// Youpi : bannière « Site créé gratuitement avec Youpi » en bas des sites gratuits.
// Ajoutée par Cloudflare (le client ne peut pas la retirer depuis WordPress). Installée et mise
// à jour par `youpii banniere` ; variables : YOUPI_URL, EXCLUS (hôtes sans bannière, séparés
// par des virgules), JOURS (la bannière fermée revient après ce délai).
// Aucun cookie, aucune donnée envoyée : le navigateur garde seulement la date de fermeture
// (localStorage « yp_banniere »).

const TEXTES = {
  fr: ["Ce site a été créé gratuitement et est hébergé par Youpi.", "Créer mon site", "Fermer"],
  en: ["This website was created for free and is hosted by Youpi.", "Create my website", "Close"],
  pt: ["Este site foi criado gratuitamente e está alojado pelo Youpi.", "Criar o meu site", "Fechar"],
  "pt-BR": ["Este site foi criado de graça e é hospedado pelo Youpi.", "Criar meu site", "Fechar"],
};

function langue(attr) {
  const v = (attr || "").replace("_", "-");
  if (/^pt-br/i.test(v)) return "pt-BR";
  const court = v.slice(0, 2).toLowerCase();
  return TEXTES[court] ? court : "fr";
}

function echappe(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function banniere(lang, url, jours) {
  const [texte, bouton, fermer] = TEXTES[lang];
  const lien = `${url}${url.includes("?") ? "&" : "?"}langue=${encodeURIComponent(lang)}`;
  return `<div id="yp-banniere" role="region" aria-label="Youpi" style="display:none;position:fixed;left:0;right:0;bottom:0;z-index:998;` +
    `align-items:center;justify-content:center;gap:12px;flex-wrap:wrap;padding:10px 44px 10px 16px;` +
    `background:#111;color:#fff;font:14px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;box-shadow:0 -2px 12px rgba(0,0,0,.25)">` +
    `<span>${echappe(texte)}</span>` +
    `<a href="${echappe(lien)}" target="_blank" rel="noopener" style="background:linear-gradient(90deg,#ff7a18,#ff3d77);` +
    `color:#fff;text-decoration:none;font-weight:600;padding:7px 16px;border-radius:999px">${echappe(bouton)}</a>` +
    `<button type="button" aria-label="${echappe(fermer)}" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);` +
    `background:none;border:0;color:#fff;font-size:22px;line-height:1;cursor:pointer;padding:6px">&times;</button></div>` +
    `<script>(function(){var b=document.getElementById("yp-banniere");if(!b)return;var k="yp_banniere",j=${Number(jours) || 30};` +
    `try{var v=+localStorage.getItem(k);if(v&&Date.now()-v<j*864e5)return}catch(e){}` +
    `b.style.display="flex";var h=b.offsetHeight;document.documentElement.style.setProperty("--yp-banniere",h+"px");` +
    `document.body.style.paddingBottom=h+"px";b.querySelector("button").onclick=function(){b.remove();` +
    `document.documentElement.style.setProperty("--yp-banniere","0px");document.body.style.paddingBottom="";` +
    `try{localStorage.setItem(k,String(Date.now()))}catch(e){}}})();</script>`;
}

export default {
  async fetch(request, env) {
    const response = await fetch(request);
    const host = new URL(request.url).hostname;
    const exclus = (env.EXCLUS || "").split(",").map((h) => h.trim()).filter(Boolean);
    const type = response.headers.get("content-type") || "";
    const path = new URL(request.url).pathname;
    if (request.method !== "GET" || response.status !== 200 || !type.includes("text/html") || exclus.includes(host)
        || /^(srv|server|serveur|vps|mx|ns|mail)[0-9]*\./.test(host)
        || /^\/(wp-admin|wp-login\.php|wp-json)/.test(path)) {
      return response;
    }
    let lang = "fr";
    return new HTMLRewriter()
      .on("html", { element(e) { lang = langue(e.getAttribute("lang")); } })
      .on("body", { element(e) { e.append(banniere(lang, env.YOUPI_URL || "https://youpihosting.com", env.JOURS), { html: true }); } })
      .transform(response);
  },
};
