/* Al Cien · estadísticas propias del sitio (se guardan en nuestra base, sin servicios de terceros).
   Manda: cada página vista (de dónde llegó, campaña, zona horaria, ancho de pantalla), cada clic en ligas y botones,
   las secciones que la persona alcanza a ver y hasta qué paso llega en el formulario de escaneo (solo el nombre del
   paso), qué clase de aviso sale al picar «Escanear» (por ejemplo, «sin escribir nada»; la clase la decide la página y
   aquí solo viaja su nombre) y cuánto tiempo sigue la página a la vista. Nunca manda lo que escribes en los formularios
   ni los tokens de las ligas. */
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

  // Pasos del formulario de escaneo (_escaneo.html avisa con el evento formulario:paso). Uno de cada uno por página.
  var pasos = {};
  function paso(nombre) {
    if (!nombre || pasos[nombre]) return;
    pasos[nombre] = 1;
    enviar({ tipo: 'formulario', objetivo: nombre });
  }
  document.addEventListener('formulario:paso', function (ev) { paso(String(ev.detail || '')); });

  // Qué pasó al picar «Escanear» (_escaneo.html avisa con formulario:detalle). Uno de cada uno por página, 20 como tope.
  var detalles = {}, cuantos = 0;
  document.addEventListener('formulario:detalle', function (ev) {
    var nombre = String(ev.detail || '');
    if (!nombre || detalles[nombre] || cuantos >= 20) return;
    detalles[nombre] = 1;
    cuantos++;
    enviar({ tipo: 'form_detalle', objetivo: nombre });
  });

  // Cuánto tiempo sigue la página a la vista: 10 s, 30 s, 1 min y 3 min. Si cambian de app o de pestaña, el reloj se
  // detiene; así se distingue a quien lee sin bajar de quien se fue en el primer segundo.
  var marcas = [10, 30, 60, 180], segundos = 0;
  var reloj = setInterval(function () {
    if (document.visibilityState && document.visibilityState !== 'visible') return;
    segundos++;
    if (segundos < marcas[0]) return;
    enviar({ tipo: 'permanencia', objetivo: marcas.shift() + 's' });
    if (!marcas.length) clearInterval(reloj);
  }, 1000);

  if (!('IntersectionObserver' in window)) return;
  var formulario = document.getElementById('escanear');
  if (formulario && formulario.tagName === 'FORM') {
    var verForm = new IntersectionObserver(function (entradas) {
      if (!entradas.some(function (en) { return en.isIntersecting; })) return;
      verForm.disconnect();
      paso('vio');
    }, { threshold: 0.5 });
    verForm.observe(formulario);
  }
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
