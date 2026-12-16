/* Al Cien · estadísticas propias del sitio (se guardan en nuestra base, sin servicios de terceros).
   Manda: cada página vista (de dónde llegó, campaña, zona horaria, ancho de pantalla), cada clic en ligas y botones,
   y las secciones que la persona alcanza a ver. Nunca manda lo que escribes en los formularios ni los tokens de las ligas. */
(function () {
  if (!window.fetch || navigator.webdriver) return;
  function enviar(datos) {
    datos.ruta = location.pathname;
    try {
      fetch('/m', { method: 'POST', body: JSON.stringify(datos), keepalive: true, credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json' } }).catch(function () {});
    } catch (e) {}
  }
  var q = new URLSearchParams(location.search), utm = {};
  ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term', 'gclid', 'fbclid', 'msclkid', 'ttclid']
    .forEach(function (k) { if (q.get(k)) utm[k] = q.get(k).slice(0, 100); });
  var zona = '';
  try { zona = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) {}
  enviar({ tipo: 'vista', referente: document.referrer, utm: utm, zona: zona, pantalla: screen.width });

  document.addEventListener('click', function (ev) {
    var el = ev.target.closest && ev.target.closest('a, button, summary, [data-medir]');
    if (!el) return;
    var nombre = el.getAttribute('data-medir') || el.getAttribute('aria-label') || el.innerText || el.value || '';
    var destino = el.getAttribute('href') || (el.form ? el.form.getAttribute('action') : '') || '';
    enviar({ tipo: 'clic', objetivo: nombre.replace(/\s+/g, ' ').trim().slice(0, 80), destino: destino });
  }, true);

  if (!('IntersectionObserver' in window)) return;
  var vistas = {};
  var mirar = new IntersectionObserver(function (entradas) {
    entradas.forEach(function (en) {
      if (!en.isIntersecting) return;
      var s = en.target;
      var id = s.id || s.getAttribute('data-seccion') || s.getAttribute('aria-labelledby') ||
               (s.className || '').toString().trim().split(/\s+/).pop();
      mirar.unobserve(s);
      if (!id || vistas[id]) return;
      vistas[id] = 1;
      enviar({ tipo: 'seccion', objetivo: id });
    });
  }, { rootMargin: '0px 0px -40% 0px' });
  document.querySelectorAll('section').forEach(function (s) { mirar.observe(s); });
})();
