/* Thème Youpi : pixels publicitaires (Meta, Google Analytics 4, Google Ads, TikTok,
 * Google Tag Manager) et événements utiles aux campagnes. Réglages dans window.YOUPII_SUIVI
 * (écrits par le thème). Rien n'est chargé avant l'accord du visiteur quand le bandeau est actif. */
(function () {
  var C = window.YOUPII_SUIVI || {};
  var KEY = 'yp_consentement';
  var loaded = false;
  var w = window, d = document;

  function store(v) { try { localStorage.setItem(KEY, v); } catch (e) {} }
  function stored() { try { return localStorage.getItem(KEY); } catch (e) { return null; } }
  function script(src) {
    var s = d.createElement('script'); s.async = true; s.src = src;
    (d.head || d.body).appendChild(s);
  }

  function load() {
    if (loaded) return;
    loaded = true;
    if (C.meta_pixel) {
      var n = w.fbq = function () { n.callMethod ? n.callMethod.apply(n, arguments) : n.queue.push(arguments); };
      if (!w._fbq) w._fbq = n;
      n.push = n; n.loaded = true; n.version = '2.0'; n.queue = [];
      script('https://connect.facebook.net/en_US/fbevents.js');
      w.fbq('init', C.meta_pixel);
      w.fbq('track', 'PageView');
    }
    if (C.google_analytics || C.google_ads) {
      w.dataLayer = w.dataLayer || [];
      w.gtag = function () { w.dataLayer.push(arguments); };
      w.gtag('consent', 'default', { ad_storage: 'granted', ad_user_data: 'granted',
        ad_personalization: 'granted', analytics_storage: 'granted' });
      w.gtag('js', new Date());
      script('https://www.googletagmanager.com/gtag/js?id=' + encodeURIComponent(C.google_analytics || C.google_ads));
      if (C.google_analytics) w.gtag('config', C.google_analytics);
      if (C.google_ads) w.gtag('config', C.google_ads);
    }
    if (C.tiktok_pixel) {
      var ttq = w.ttq = w.ttq || [];
      w.TiktokAnalyticsObject = 'ttq';
      ttq.methods = ['page', 'track', 'identify', 'instances', 'debug', 'on', 'off', 'once', 'ready', 'alias',
        'group', 'enableCookie', 'disableCookie', 'holdConsent', 'revokeConsent', 'grantConsent'];
      ttq.setAndDefer = function (t, e) { t[e] = function () { t.push([e].concat(Array.prototype.slice.call(arguments, 0))); }; };
      for (var i = 0; i < ttq.methods.length; i++) ttq.setAndDefer(ttq, ttq.methods[i]);
      ttq.instance = function (t) { var e = ttq._i[t] || []; for (var k = 0; k < ttq.methods.length; k++) ttq.setAndDefer(e, ttq.methods[k]); return e; };
      ttq.load = function (e, o) {
        var r = 'https://analytics.tiktok.com/i18n/pixel/events.js';
        ttq._i = ttq._i || {}; ttq._i[e] = []; ttq._i[e]._u = r;
        ttq._t = ttq._t || {}; ttq._t[e] = +new Date(); ttq._o = ttq._o || {}; ttq._o[e] = o || {};
        script(r + '?sdkid=' + encodeURIComponent(e) + '&lib=ttq');
      };
      ttq.load(C.tiktok_pixel);
      ttq.page();
    }
    if (C.google_tag_manager) {
      w.dataLayer = w.dataLayer || [];
      w.dataLayer.push({ 'gtm.start': new Date().getTime(), event: 'gtm.js' });
      script('https://www.googletagmanager.com/gtm.js?id=' + encodeURIComponent(C.google_tag_manager));
    }
    lead();
  }

  // Formulaire envoyé : le thème a posé un cookie yp_lead=<identifiant> (une seule fois).
  function lead() {
    var m = d.cookie.match(/(?:^|;\s*)yp_lead=([A-Za-z0-9]{6,32})/);
    if (!m) return;
    var id = m[1];
    d.cookie = 'yp_lead=; Path=/; Max-Age=0; SameSite=Lax; Secure';
    if (w.fbq) w.fbq('track', 'Lead', {}, { eventID: id });
    if (w.gtag && C.google_analytics) w.gtag('event', 'generate_lead', { transaction_id: id });
    if (w.gtag && C.google_ads && C.google_ads_conversion) {
      w.gtag('event', 'conversion', { send_to: C.google_ads + '/' + C.google_ads_conversion, transaction_id: id });
    }
    if (w.ttq && C.tiktok_pixel) w.ttq.track('SubmitForm', {}, { event_id: id });
    if (C.google_tag_manager) w.dataLayer.push({ event: 'youpi_lead', event_id: id });
  }

  // Clics vers WhatsApp, le téléphone ou l'e-mail : événement « contact ».
  d.addEventListener('click', function (e) {
    if (!loaded) return;
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!a) return;
    var h = a.getAttribute('href') || '', method = '';
    if (/^https?:\/\/(wa\.me|api\.whatsapp\.com|chat\.whatsapp\.com)\//i.test(h)) method = 'whatsapp';
    else if (/^tel:/i.test(h)) method = 'telephone';
    else if (/^mailto:/i.test(h)) method = 'email';
    if (!method) return;
    if (w.fbq) w.fbq('track', 'Contact', { content_name: method });
    if (w.gtag && C.google_analytics) w.gtag('event', 'contact', { method: method });
    if (w.ttq && C.tiktok_pixel) w.ttq.track('Contact', { content_name: method });
    if (C.google_tag_manager) w.dataLayer.push({ event: 'youpi_contact', method: method });
  }, true);

  // Accord du visiteur transmis avec le formulaire : l'envoi côté serveur n'a lieu qu'avec lui.
  d.addEventListener('submit', function (e) {
    var f = e.target;
    if (!loaded || !f || !f.classList || !f.classList.contains('yp-form') || f.querySelector('input[name="yp_ok"]')) return;
    var i = d.createElement('input'); i.type = 'hidden'; i.name = 'yp_ok'; i.value = '1'; f.appendChild(i);
  }, true);

  function banner() {
    var T = C.textes || {};
    var b = d.createElement('div');
    b.className = 'yp-consent'; b.setAttribute('role', 'dialog'); b.setAttribute('aria-live', 'polite');
    var p = d.createElement('p'); p.textContent = T.cookies || '';
    var no = d.createElement('button'); no.type = 'button'; no.className = 'yp-consent-non'; no.textContent = T.refuser || 'Refuser';
    var yes = d.createElement('button'); yes.type = 'button'; yes.className = 'yp-consent-oui'; yes.textContent = T.accepter || 'Accepter';
    no.onclick = function () { store('non'); b.remove(); };
    yes.onclick = function () { store('oui'); b.remove(); load(); };
    b.appendChild(p); b.appendChild(no); b.appendChild(yes);
    d.body.appendChild(b);
  }

  function start() {
    var v = stored();
    if (!C.bandeau || v === 'oui') load();
    else if (v !== 'non') banner();
  }
  if (d.readyState === 'loading') d.addEventListener('DOMContentLoaded', start); else start();
})();
