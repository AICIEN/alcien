# Aicien / Al Cien: AI Commerce Enablement

Aicien evalúa y ayuda a preparar ecommerce para experiencias de comercio asistidas por IA. El nombre público actual del sitio y el logotipo es Al Cien; la estrategia y el portfolio se documentan como Aicien. Mantén esta dualidad explícita y no cambies el nombre visible ni el logotipo de forma global sin una decisión de marca.

El Scanner es un diagnóstico técnico basado en señales observables: acceso HTTP, lectura del catálogo, políticas e información relacionada con la compra. No ejecuta JavaScript como navegador, no inicia sesión, no realiza compras reales, no mide si un asistente recomendará la tienda y no garantiza visibilidad. Sus 18 revisiones ponderadas y sus comprobaciones informativas son una metodología propia, no un estándar de la industria.

Modelo comercial: Scanner gratuito → reporte automatizado de autoservicio ($199 MXN de lanzamiento documentado) → servicios consultivos (Aicien Audit / Tablero guiado) → implementación por proyecto (Aicien Connect). Aicien Monitor sigue en piloto y no debe describirse como SaaS automatizado disponible en general. Este repo es la app web: landing, escáner, reporte y embudo.

## Qué hay aquí

- `web.py`: rutas Flask. `/` landing; `POST /escanear` corre el escaneo, guarda el contacto y muestra SOLO el puntaje
  general (decisión del dueño). Con el encabezado `X-Escaneo-Vivo: 1` (lo manda el formulario con JavaScript) el escaneo
  corre en segundo plano y responde 202 con un id; el navegador consulta `GET /escanear/estado/<id>` cada segundo y ve la
  parada real (entrar, entender, confiar, comprar) que reporta el escáner (`escanear(..., avance=...)`). Los trabajos
  viven en la tabla `trabajos` de SQLite porque gunicorn corre 2 procesos. Sin JavaScript, el escaneo corre en la misma
  petición como siempre. La tienda de Al Cien: `/productos/reporte-completo` (ficha con datos de producto),
  `/envios-y-devoluciones` (reembolso completo si el reporte no llega en 24 h; decisión del dueño, 12 dic 2026) y
  `/carrito` (explica que se compra desde el resultado y quién vende) y `/terminos`. Quién vende (Profeco, art. 76 Bis) sale del nombre, `ESCANER_DOMICILIO`, `ESCANER_CIUDAD`, `ESCANER_CORREO` y el teléfono de la liga de WhatsApp: lo que no está configurado no sale. La landing se lee al arrancar (`FORMULARIO`): reinicia para ver cambios. Ligas personales con token: `/resultado`, `/pagar`, `/pagado`, `/reporte`, `/agenda`,
  `/baja`. `POST /stripe/webhook`. Para buscadores y agentes: `/robots.txt`, `/sitemap.xml`, `/llms.txt`
  (plantillas del mismo nombre; `llms.txt` repite textos de la landing: si cambian allá, cámbialos ahí). Panel `/admin` (HTTP Basic, contraseña `ESCANER_ADMIN_CLAVE`; 10 intentos fallidos desde una IP la cierran 15 min
  y le avisan al dueño por correo). `/salud`, `/privacidad`, `/.well-known/security.txt` (contacto:
  `ESCANER_CORREO_SEGURIDAD`, o la liga de WhatsApp si no hay correo).
- Seguridad en `web.py`: todas las respuestas llevan sus encabezados (`SEGURIDAD`); las ligas personales, el panel y
  el escaneo van sin caché ni buscadores (`PRIVADAS`). Hay un tope de escaneos a la vez por proceso
  (`ESCANER_SIMULTANEOS`, 4): los demás esperan turno hasta 60 s. `gunicorn.conf.py` escribe los registros sin lo que va
  después del «?» (ahí viajan los tokens). `robots.txt` no menciona el panel.
- `embudo.py`: configuración, ligas, los correos del embudo y los recordatorios automáticos (hilo cada 5 min que
  arranca `gunicorn.conf.py`). Cada correo se "reclama" en la base antes de mandarse: nunca sale dos veces.
- `datos.py`: SQLite en `/data/alcien.db` (importa el `leads.csv` viejo una vez). Reportes en `/data/reportes/`.
- `medicion.py`: estadísticas propias (sin terceros). `static/medir.js` manda vistas, clics, secciones, los pasos del formulario de escaneo (`PASOS_FORMULARIO`, solo el nombre del paso), qué pasa al picar «Escanear» (`DETALLES_FORMULARIO`: botón o teclado, clase de error, clase de liga; `_escaneo.html` clasifica lo escrito y solo manda la clase) y cuánto sigue la página a la vista (`PERMANENCIA`: 10 s, 30 s, 1 min, 3 min) a `POST /m`;
  el servidor anota bots/agentes de IA y los pasos del embudo. Tablas `visitas` y `eventos`; cookie `ac_v`, sin IP.
  Lo que llega desde la red de Meta (`RED_META`, AS32934) cuenta como bot: sus revisores de anuncios corren
  JavaScript y se hacen pasar por teléfonos (24 «visitas» falsas al activar los anuncios el 16 dic 2026).
  Panel `/admin/analitica`; crudos en `/admin/visitas.csv` y `/admin/eventos.csv`. Si cambias qué se mide, actualiza `privacidad.html`.
- `redes.py`: Instagram, Facebook y los anuncios de Meta en la misma base (tablas `meta_*`). Cada 10 min el hilo de
  recordatorios lee la API de Meta con `META_TOKEN` (usuario del sistema, sin caducidad); sin la variable no corre. Solo
  cuenta los comentarios que dicen CIEN: no guarda textos ni usuarios. `/admin/redes` cruza cada publicación y cada
  anuncio con las visitas, los escaneos y los pagos del sitio por `utm_content` (anuncios: `{{ad.id}}`; mensaje de
  «Comenta CIEN» de cada publicación: su código). El mensaje automático de CIEN (uno para todas las publicaciones, en
  Meta Business Suite) lleva `utm_campaign=comenta_cien` sin código (`redes.liga_cien`) y se cuenta aparte. A las 9:00 en punto (`ESCANER_HORA_REPORTE`; el ciclo de tareas despierta justo a esa hora) manda el
  reporte de una página: lo acumulado desde el primer día con gasto, ayer, el embudo, el ranking de anuncios por campaña
  y el uso de la API. Va a `ESCANER_CORREO_REPORTE` (por defecto, `ESCANER_CORREO_AVISOS` y la cuenta que manda); a la
  cuenta que manda se le deja directo en su bandeja por IMAP, porque Gmail esconde en Enviados lo que se manda a sí
  misma. Cada lectura guarda cuánto del límite por hora de la API usó Meta (`uso_api`): arriba de 50% las lecturas se
  espacian, arriba de 90% se cortan, y el botón «Actualizar» del tablero respeta lo mismo. Si Meta cambia el nombre de
  una métrica, `metricas()` sigue con las que sí acepta.
- `campanas.py`: las campañas de Meta escritas como datos (`PLAN`: campañas, conjuntos, públicos con los
  identificadores de la API, presupuesto diario y las publicaciones de Instagram que se promueven). Se corre en local con
  `railway run -s web -- python campanas.py plan|crear|estado|ajustar|pausar [AC2]|presupuesto|activar --pagar`. Todo
  nace en pausa y nada se crea dos veces (busca cada cosa por su nombre). `ajustar` lleva a la cuenta el público, las
  plataformas y la meta de cada conjunto según `PLAN` y pausa lo que `PLAN` marca `activa=False`; nunca prende nada. `activar` gasta dinero: solo con permiso del dueño, y se
  niega si la cuenta no tiene puesto el límite de gasto (`TOPE_PESOS`). Para cambiar el plan, cambia `PLAN`, corre las
  pruebas y súbelo. La app de Meta «Al Cien panel» debe seguir publicada: con la app en desarrollo, Meta no deja crear
  anuncios.
- `correos.py`: SMTP (Gmail con contraseña de aplicación). `pagos.py`: Stripe Checkout por API directa + webhook firmado. Cada sesión lleva
  `metadata[producto]` («reporte» o «tablero»; sin él, reporte).
- `tablero.py`: el Tablero guiado ($1,000, servicio acompañado que hoy se entrega a mano: no prometer panel ni
  escaneos automáticos). Página `/tablero` (en el sitemap), pago en `/tablero/pagar`, regreso en `/tablero/gracias`.
  Cada compra queda una vez en la tabla `tablero_compras`, con aviso al dueño «Cliente de Tablero guiado: contactar hoy»
  y confirmación al cliente (lo contactamos en un día hábil).
- `escaner_agentico/`: el escáner (18 revisiones en 4 pilares, puntaje de 0 a 100, más 2 informativas que no suman).
  En modo seguro (`red.py`) solo visita http(s) en los puertos 80 y 443 hacia IPs públicas, revisa la IP otra vez al
  abrir cada conexión (contra DNS rebinding) y tiene topes de tamaño, de tiempo por respuesta y de tiempo total.
  Si una tienda https corta o rechaza el saludo TLS, lo intenta una vez más con TLS 1.2 y cifrados comunes, con las
  mismas revisiones de IP y de certificado. Si no abre, `NO_ABRIO` (`escaner.py`) le dice al visitante la causa: corte,
  https o certificado; el motivo corto queda en `/admin/analitica`. Una dirección en venta (`MARCAS_ESTACIONADA`, en
  `red.py`) no recibe puntaje: juguetron.com, por ejemplo, no es la tienda (es juguetron.mx). Plantillas en `plantillas/`:
  `landing.html`, `reporte_gratis.html` (lo que ve el visitante), `reporte.html` (reporte completo pagado y CLI),
  `correo.html`, `pagina.html`, `admin.html`, `privacidad.html` (borrador que el dueño debe revisar).
- `pruebas/`: pytest. Siempre corre `python -m pytest -q pruebas` antes de desplegar.
- `requirements.txt` lleva versiones fijas: para subir una, cámbiala ahí y corre las pruebas.

## Embudo

1. Escaneo gratis → pantalla con puntaje + correo al cliente + aviso al dueño (Reply-To al cliente).
2. Reporte completo: $199 MXN (tachado $225, precio de lanzamiento) con Stripe. Al pagar: correo con el reporte
   adjunto y liga; aviso al dueño. Sin Stripe configurado, el botón abre WhatsApp y el dueño marca pagado en `/admin`.
3. Gancho grande: "Agenda una llamada" → página de citas de Google Calendar (`ESCANER_AGENDA_URL`).
Recordatorios: 24 h sin pagar; 72 h sin pagar ni agendar; 48 h después de pagar sin agendar. Respetan la baja.

## Desarrollo en Railway

Todo el desarrollo y la publicación viven en Railway: un proyecto `alcien` con un servicio web.

### Primera vez

1. Revisa la sesión: `railway whoami`. Si no hay sesión, `railway login`.
2. Crea el proyecto y liga esta carpeta: `railway init --name alcien`.
3. Despliega: `railway up --detach`. Si pide servicio, crea uno llamado `web`.
4. Agrega un volumen al servicio web montado en `/data`, para no perder contactos entre despliegues:
   `railway volume add --mount-path /data`.
5. Variables del servicio web:
   - `ESCANER_MARCA=Al Cien`
   - `ESCANER_LEADS=/data/leads.csv`
   - `ESCANER_ADMIN_CLAVE=` una clave larga generada al azar (por ejemplo `openssl rand -base64 24`).
     Dásela al dueño: con ella descarga los contactos.
   - Cuando el dueño las tenga: `ESCANER_CONTACTO` (liga https de WhatsApp, p. ej. `https://wa.me/52...`),
     `ESCANER_RESPONSABLE` (nombre o razón social) y `ESCANER_CORREO_PRIVACIDAD` (correo para derechos ARCO).
   - `ESCANER_URL_PUBLICA` (https del dominio, para las ligas de los correos), `ESCANER_PRECIO=199`,
     `ESCANER_PRECIO_ANTES=225` (sin la variable también sale 225: para quitar el tachado, ponla en `0`),
     `ESCANER_TABLERO_PRECIO=1000` y `ESCANER_TABLERO_DIAS=30` (Tablero guiado),
     `ESCANER_AGENDA_URL` (Google Calendar).
   - Quién vende: `ESCANER_FUNDADOR` y `ESCANER_RESPONSABLE` (nombre), `ESCANER_DOMICILIO`, `ESCANER_CIUDAD`,
     `ESCANER_CORREO` (solo cuando ya recibe), `ESCANER_CORREO_FACTURAS`, `ESCANER_INSTAGRAM` y `ESCANER_FUNDADOR_BIO`.
     Sin firma dibujada: David pidió quitarla (18 dic).
   - Precio tachado: solo sale con `ESCANER_PRECIO_HASTA` (fecha en que termina el precio de lanzamiento).
     Todos los precios dicen «IVA incluido».
   - Opcionales: `ESCANER_SIMULTANEOS` (escaneos a la vez por proceso, 4) y `ESCANER_CORREO_SEGURIDAD`.
   - Meta: `META_TOKEN` (la pone el dueño) y `META_AD_ACCOUNT=act_[configurado en entorno]` (la cuenta «Al Cien anuncios» del
     portafolio; la cuenta personal (identificador omitido) no se usa). Opcionales: `META_IG_ID`, `META_PAGE_ID` (si faltan se
     descubren con la llave), `META_VERSION` (v27.0), `META_INTERVALO` (600 s), `ESCANER_HORA_REPORTE` (9) y `ESCANER_CORREO_REPORTE` (a quién va el reporte diario).
   - Correo: `ESCANER_SMTP_USUARIO` ([correo configurado fuera del repositorio]), `ESCANER_SMTP_CLAVE` (contraseña de aplicación; la pone el dueño) y `ESCANER_SMTP_REMITENTE` ([correo configurado fuera del repositorio], alias que ve el cliente; antes agrégalo en Gmail, Configuración, Cuentas, Enviar como). `ESCANER_CORREO_AVISOS` (avisos al dueño) va al Gmail personal: si fuera la misma cuenta que manda, Gmail los deja solo en Enviados.
   - Stripe: `STRIPE_SECRET_KEY` y `STRIPE_WEBHOOK_SECRET` (las pone el dueño). Webhook en Stripe:
     `https://<dominio>/stripe/webhook`, eventos `checkout.session.completed` y `checkout.session.async_payment_succeeded`.
   Ejemplo: `railway variables --set "ESCANER_MARCA=Al Cien" --set "ESCANER_LEADS=/data/leads.csv"`.
6. Genera el dominio público: `railway domain` (queda como `https://<algo>.up.railway.app`).
7. Verifica: `curl https://<dominio>/salud` debe responder `{"ok": true}`. Abre la landing y haz un escaneo
   de prueba con una tienda real.

### Cada cambio

El código vive en GitHub, en el repositorio `AICIEN/alcien`, y Railway
publica solo cada vez que llega algo a la rama `main`.

1. `python -m pytest -q pruebas`
2. `git commit` y `git push`. El push sale con la llave personal (`[correo configurado fuera del repositorio]:AICIEN/alcien.git`, cuenta
   davidrazo4040-cell, colaboradora del repo): Railway solo publica sin pedir aprobación lo que sube una cuenta
   ligada a Railway. Los commits deben usar la identidad Git configurada por el desarrollador. El alias `github-aicien` (llave
   `~/.ssh/id_ed25519_aicien`) entra como la cuenta AICIEN, para ajustes del repo.
3. `railway service status --service web` hasta `SUCCESS`, luego `curl https://aicien.com.mx/salud`

`railway up --detach` todavía funciona para una prueba rápida, pero lo que no esté en `main` se pierde en el siguiente push.

## Reglas

- No subas `leads.csv` ni `.env` (ya están en `.gitignore`).
- Railway arranca con `gunicorn web:app` (ver `railway.json`); `gunicorn.conf.py` toma el puerto de `PORT`.
- El escáner corre en modo seguro: no visita IPs privadas. Nunca pongas `ESCANER_PERMITIR_LOCAL` en Railway.
- Contactos: `https://<dominio>/admin/contactos.csv`, usuario cualquiera y contraseña `ESCANER_ADMIN_CLAVE`.
- Nunca pongas secretos (contraseña de Gmail, claves de Stripe) en el código ni los imprimas en la terminal.
- Textos en español de México, con la voz de la marca: claros, sin tecnicismos sin traducir, sin humo de IA.
- Sin señales de sitio hecho con IA: nada de etiquetas en mayúsculas, textos separados con punto medio ni flechas en ligas;
  los números grandes solo en el estudio. Cada "Escanear mi tienda gratis" de la landing lleva su línea con "porque".
- `aicien.com.mx: 94/100` en la landing es un puntaje medido con este escáner (13 dic 2026, `muestra/aicien-2026-12-13.json`).
  Si cambias la ficha, las políticas o los datos de la empresa, vuelve a escanear y actualízalo.
