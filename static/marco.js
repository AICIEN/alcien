/* El marco de escaneo de Al Cien: un solo objeto de 4 esquinas que recorre la landing.
   Sale de los corchetes del logo del menú, se cierra sobre el formulario, encuadra en cada sección lo único que
   se está midiendo y al final vuelve a ser los corchetes del logo grande del cierre.
   Solo se mueve cuando la persona hace algo: baja por la página, abre el formulario, escanea, pasa el cursor o
   elige un nivel. Nada flota ni respira solo. Con prefers-reduced-motion salta de lugar sin animarse.
   Sin JavaScript se ven los marcos fijos de cada sección (.marco-fijo). */
(() => {
  'use strict';
  const doc = document, raiz = doc.documentElement;
  if (!window.requestAnimationFrame || !window.matchMedia || !doc.querySelector('[data-escena]')) return;

  const mqQuieto = matchMedia('(prefers-reduced-motion: reduce)');
  let quieto = mqQuieto.matches;
  if (mqQuieto.addEventListener) mqQuieto.addEventListener('change', e => { quieto = e.matches; });
  const fino = matchMedia('(hover: hover) and (pointer: fine)').matches;

  const COLOR = {tinta: [17, 17, 17], grana: [158, 27, 27], cempa: [244, 196, 48], agave: [30, 107, 75], claro: [247, 244, 236]};
  const mueve = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);  // power3.inOut, como en el video
  const sale = t => (t >= 1 ? 1 : 1 - Math.pow(2, -10 * t));                        // expo.out
  const lerp = (a, b, t) => a + (b - a) * t;
  const ahora = () => performance.now();

  // ---------- la capa con las 4 esquinas ----------
  const capa = doc.createElement('div');
  capa.className = 'marco-capa';
  capa.setAttribute('aria-hidden', 'true');
  const esq = [1, 2, 3, 4].map(i => { const s = doc.createElement('span'); s.className = 'me e' + i; capa.appendChild(s); return s; });
  doc.body.appendChild(capa);
  raiz.classList.add('marco-vivo');

  const angosto = () => innerWidth < 600;
  const colorDe = el => COLOR[el && el.dataset.marcoColor] || (el && el.closest('.oscura, .banda-carbon') ? COLOR.claro : COLOR.tinta);

  // Caja del marco alrededor de un elemento, en coordenadas de la pantalla (se mide en cada cuadro: va pegado).
  function caja(el) {
    const r = el.getBoundingClientRect();
    const forma = el.dataset.marcoForma;
    let g;
    if (forma === 'logo') {           // los corchetes del logo: 165.57 × 100 en el viewBox, brazo 34.25, trazo 8.5
      const b = r.width * 0.2069;
      g = {x: r.left, y: r.top, w: r.width, h: r.height, bx: b, by: b, s: Math.max(1.5, r.width * 0.05134)};
    } else if (forma === 'espera') {  // el marco de la pantalla de progreso (_escaneo.html) en su arranque
      g = {x: r.left, y: r.top, w: r.width, h: r.height, bx: r.width * 0.16, by: r.height * 0.22, s: 8};
    } else {
      const pad = el.dataset.marcoPad !== undefined ? +el.dataset.marcoPad : (angosto() ? 10 : 14);
      const w = r.width + pad * 2, h = r.height + pad * 2;
      const b = Math.max(14, Math.min(angosto() ? 40 : 56, Math.min(w, h) * 0.3));
      g = {x: r.left - pad, y: r.top - pad, w, h, bx: b, by: b, s: angosto() ? 5 : 6};
    }
    g.c = colorDe(el);
    return g;
  }
  const mezcla = (A, B, k) => ({x: lerp(A.x, B.x, k), y: lerp(A.y, B.y, k), w: lerp(A.w, B.w, k), h: lerp(A.h, B.h, k),
    bx: lerp(A.bx, B.bx, k), by: lerp(A.by, B.by, k), s: lerp(A.s, B.s, k), c: A.c.map((v, i) => lerp(v, B.c[i], k))});

  function pinta(g, op) {
    capa.style.opacity = op.toFixed(3);
    if (!g || op <= 0) return;
    const bx = Math.min(g.bx, g.w / 2), by = Math.min(g.by, g.h / 2), s = g.s;
    const c = 'rgb(' + g.c.map(Math.round).join(',') + ')';
    const pos = [[g.x, g.y], [g.x + g.w - bx, g.y], [g.x, g.y + g.h - by], [g.x + g.w - bx, g.y + g.h - by]];
    const bordes = [`${s}px 0 0 ${s}px`, `${s}px ${s}px 0 0`, `0 0 ${s}px ${s}px`, `0 ${s}px ${s}px 0`];
    esq.forEach((e, i) => {
      const st = e.style;
      st.transform = `translate3d(${pos[i][0].toFixed(1)}px,${pos[i][1].toFixed(1)}px,0)`;
      st.width = bx.toFixed(1) + 'px';
      st.height = by.toFixed(1) + 'px';
      st.borderWidth = bordes[i];
      st.borderColor = c;
    });
  }

  // ---------- escenas: cada sección dice qué está encuadrado ahora ----------
  const escenas = [...doc.querySelectorAll('[data-escena]')];
  const activo = new Map();
  const form = doc.getElementById('escanear');
  const ganchos = [];  // revisiones por cuadro (p. ej. la escena que se salta si ya pasó)

  function objetivo(esc) {
    if (esc.dataset.escena === 'inicio' && form) return form.classList.contains('abierto') ? form : form.querySelector('.paso1');
    return activo.get(esc) || esc.querySelector('[data-marco]');
  }

  // El marco recorre las cuatro dimensiones: en una fila sigue el centro horizontal; apiladas,
  // sigue el elemento más cercano al centro vertical. Conserva el soporte para la plantilla anterior.
  const revisa = doc.querySelector('[data-escena="revisamos"]');
  function paradaActiva(vh) {
    if (!revisa) return null;
    const items = [...revisa.querySelectorAll('.core-item, .parada-cab')];
    if (!items.length) return null;
    const rs = items.map(el => el.getBoundingClientRect());
    let i = 0, d = Infinity;
    const enFila = Math.abs(rs[0].top - rs[rs.length - 1].top) < 40;
    rs.forEach((r, j) => {
      const centro = enFila ? (r.left + r.right) / 2 : (r.top + r.bottom) / 2;
      const distancia = Math.abs(centro - (enFila ? innerWidth * 0.5 : vh * 0.45));
      if (distancia < d) { d = distancia; i = j; }
    });
    return items[i];
  }

  let destino = null;
  function elegir(vh) {
    if (revisa) activo.set(revisa, paradaActiva(vh));
    let mejor = null, dm = Infinity, dActual = Infinity;
    for (const esc of escenas) {
      const el = objetivo(esc);
      if (!el) continue;
      const r = el.getBoundingClientRect();
      if (!r.width || r.bottom < vh * 0.1 || r.top > vh * 0.9) continue;
      const d = Math.abs((r.top + r.bottom) / 2 - vh * 0.45);
      if (el === destino) dActual = d;
      if (d < dm) { dm = d; mejor = el; }
    }
    if (destino && dActual - dm < 70) return destino;  // no brinca por unos pixeles
    return mejor;
  }

  // ---------- estado y animación ----------
  const st = {
    fDesde: null, fHacia: null, hacia: null, t: 1, t0: 0, dur: 550,
    op: 0, opDesde: 0, opHacia: 0, opT0: 0, opDur: 1,
    entra: 0,            // momento en que empezó a cerrarse sobre un objetivo (entrada desde invisible)
    ultima: null,        // última caja pintada
  };
  const fuente = el => () => caja(el);
  const opacidad = (valor, dur) => { st.opDesde = st.op; st.opHacia = valor; st.opT0 = ahora(); st.opDur = quieto ? Math.min(dur, 160) : dur; };

  const logoGrande = doc.getElementById('cierre-logo');
  const enMarco = new Set();
  function marcaEnMarco(el) {
    enMarco.forEach(x => x.classList.remove('en-marco'));
    enMarco.clear();
    if (!el) return;
    const p = el.closest('.parada');
    [el, p].forEach(x => { if (x) { x.classList.add('en-marco'); enMarco.add(x); } });
  }

  let esperaMarco = null, primera = false;
  function cambiar(nuevo, t) {
    if (logoGrande && logoGrande.classList.contains('tomado')) { logoGrande.classList.remove('tomado'); st.op = 1; st.opHacia = 1; }
    destino = nuevo;
    marcaEnMarco(nuevo);
    if (!nuevo) { opacidad(0, 180); return; }                 // nada que medir aquí: se apaga en su lugar
    if (!st.hacia || st.op < 0.05) {                           // estaba apagado: aparece cerrándose sobre lo nuevo
      st.fDesde = null; st.fHacia = fuente(nuevo); st.hacia = nuevo; st.t = 1;
      st.entra = quieto ? 0 : t;
      opacidad(1, 260);
      return;
    }
    if (st.t < 1 && st.fDesde) {                               // a medio viaje: sale desde donde va, sin brincar
      const a = st.fDesde, b = st.fHacia, k = mueve(st.t);
      st.fDesde = () => mezcla(a(), b(), k);
    } else {
      st.fDesde = st.fHacia;
    }
    st.fHacia = fuente(nuevo); st.hacia = nuevo;
    st.t0 = t; st.t = quieto ? 1 : 0;
    st.dur = primera ? 850 : 550;
    primera = false;
    if (st.opHacia < 1) opacidad(1, 200);
  }

  let corriendo = false, hasta = 0, pausa = 0;
  function despierta(ms) { hasta = Math.max(hasta, ahora() + (ms || 260)); if (!corriendo) { corriendo = true; requestAnimationFrame(cuadro); } }

  function cuadro(t) {
    const vh = innerHeight;
    ganchos.forEach(g => g(vh));
    if (t >= pausa) {
      const elegido = esperaMarco || elegir(vh);
      if (elegido !== destino) cambiar(elegido, t);
    }
    if (st.t < 1) st.t = Math.min(1, (t - st.t0) / st.dur);
    const u = Math.min(1, (t - st.opT0) / st.opDur);
    st.op = lerp(st.opDesde, st.opHacia, sale(u));

    let g = null;
    if (st.fHacia) {
      g = st.fHacia();
      if (st.fDesde && st.t < 1) g = mezcla(st.fDesde(), g, mueve(st.t));
      if (st.entra) {                                          // se cierra: empieza 8 % más grande y se ajusta
        const e = Math.min(1, (t - st.entra) / 450), k = 1 + 0.08 * (1 - sale(e));
        g = {...g, x: g.x - g.w * (k - 1) / 2, y: g.y - g.h * (k - 1) / 2, w: g.w * k, h: g.h * k};
        if (e >= 1) st.entra = 0;
      }
      if (st.t >= 1) st.fDesde = null;
    }
    // Al llegar al logo del cierre, el logo toma sus corchetes y el marco se va: termina siendo la marca.
    let op = st.op;
    if (logoGrande && destino && destino.closest('#cierre-logo') && st.t >= 1 && !st.entra && st.op > 0.98) {
      logoGrande.classList.add('tomado');
    }
    if (logoGrande && logoGrande.classList.contains('tomado')) op = 0;
    // En la pantalla de progreso, cuando llega a su marco se lo cede.
    if (esperaMarco && destino === esperaMarco && st.t >= 1 && st.opHacia > 0) opacidad(0, 220);

    pinta(g, op);
    const sigue = t < hasta || st.t < 1 || u < 1 || st.entra;
    if (sigue) requestAnimationFrame(cuadro); else corriendo = false;
  }

  // ---------- lo que hace la persona ----------
  addEventListener('scroll', () => despierta(), {passive: true});
  addEventListener('resize', () => despierta(400));
  if ('ResizeObserver' in window) new ResizeObserver(() => despierta()).observe(doc.body);
  if (doc.fonts && doc.fonts.ready) doc.fonts.ready.then(() => despierta());
  addEventListener('load', () => despierta());

  // El formulario: al abrir el segundo paso, el marco crece para encuadrarlo (lo detecta elegir()).
  if (form) {
    new MutationObserver(() => despierta()).observe(form, {attributes: true, attributeFilter: ['class']});
    form.addEventListener('focusin', () => despierta());
  }
  // Al escanear: el marco crece hasta la pantalla de progreso y le cede su lugar.
  doc.addEventListener('escaneo:espera', () => {
    const m = doc.getElementById('espera-marco');
    if (!m) return;
    m.dataset.marcoForma = 'espera';
    m.dataset.marcoColor = 'claro';
    capa.style.zIndex = '61';
    esperaMarco = m;
    despierta(900);
  });
  doc.addEventListener('escaneo:cerrada', () => {
    esperaMarco = null;
    capa.style.zIndex = '';
    st.op = 0; st.opHacia = 0; destino = null;
    despierta(400);
  });

  // La lectura de la ficha: el marco va campo por campo y cada lectura aparece cuando la encuadra; cierra en el 41.
  const escena = doc.getElementById('escena');
  if (escena) {
    const sec = escena.closest('[data-escena]');
    const de = n => escena.querySelector(`[data-marco="${n}"]`);
    const filas = [...escena.querySelectorAll('.lectura li')];
    const veredicto = escena.querySelector('.veredicto');
    const pasos = [['nombre', [0]], ['precio', [1, 2]], ['envio', [3, 4]], ['boton', [5]], ['puntaje', []]];
    let estado = 'espera';
    const resalta = fs => filas.forEach((f, j) => f.classList.toggle('en-marco', fs.includes(j)));
    const termina = () => {
      filas.forEach(f => f.classList.add('leido'));
      if (veredicto) veredicto.classList.add('leido');
      escena.classList.remove('por-leer');
      resalta([]);
      activo.set(sec, de('puntaje'));
      estado = 'leida';
      despierta();
    };
    if (quieto || !('IntersectionObserver' in window)) {
      termina();
    } else {
      activo.set(sec, de('ficha'));
      const io = new IntersectionObserver(vistas => {
        if (!vistas.some(v => v.isIntersecting) || estado !== 'espera') return;
        io.disconnect();
        estado = 'leyendo';
        let i = 0;
        const paso = () => {
          if (estado !== 'leyendo') return;
          if (i >= pasos.length) { termina(); return; }
          const [n, fs] = pasos[i++];
          activo.set(sec, de(n));
          despierta();
          setTimeout(() => {
            fs.forEach(j => filas[j].classList.add('leido'));
            resalta(fs);
            if (n === 'puntaje' && veredicto) veredicto.classList.add('leido');
          }, 360);
          setTimeout(paso, n === 'puntaje' ? 600 : 850);
        };
        paso();
      }, {threshold: 0.6});
      io.observe(de('ficha'));
      // Si la persona ya bajó más allá sin verla, se muestra completa.
      ganchos.push(() => { if (estado === 'espera' && escena.getBoundingClientRect().bottom < 0) termina(); });
    }
    if (fino) {
      filas.forEach(f => f.addEventListener('mouseenter', () => {
        if (estado !== 'leida') return;
        filas.forEach(x => x.classList.toggle('en-marco', x === f));
        activo.set(sec, de(f.dataset.objetivo));
        despierta();
      }));
      const lista = escena.querySelector('.lectura');
      if (lista) lista.addEventListener('mouseleave', () => {
        if (estado !== 'leida') return;
        resalta([]);
        activo.set(sec, de('puntaje'));
        despierta();
      });
    }
  }

  // Los cinco niveles: todos llevan su color; el elegido se levanta y lleva el marco.
  const escala = doc.querySelector('.escala');
  if (escala) {
    const sec = escala.closest('[data-escena]');
    sec.classList.add('niveles-vivo');
    const bs = [...escala.querySelectorAll('.nivel')];
    const elige = b => { bs.forEach(x => x.setAttribute('aria-pressed', String(x === b))); activo.set(sec, b); despierta(); };
    elige(bs.find(b => b.getAttribute('aria-pressed') === 'true') || bs[bs.length - 1]);
    bs.forEach(b => {
      b.addEventListener('click', () => elige(b));
      b.addEventListener('focus', () => elige(b));
      if (fino) b.addEventListener('mouseenter', () => elige(b));
    });
  }

  // ---------- el momento al cargar: los corchetes del logo del menú salen y se cierran sobre el formulario ----------
  const navC = doc.getElementById('nav-corchetes');
  if (navC && scrollY < 80 && !quieto && !location.hash) {
    st.fHacia = fuente(navC); st.hacia = navC; destino = navC; st.t = 1;
    st.op = st.opDesde = st.opHacia = 1;
    pausa = ahora() + 450;   // primero se enfoca el título; luego sale el marco
    primera = true;
    despierta(1500);
  } else {
    despierta(400);
  }
})();
