"""App web de Al Cien: landing → escaneo gratis (solo puntaje general) → reporte completo pagado → llamada.

Local:        python web.py                 → http://127.0.0.1:8000
Producción:   gunicorn web:app              (ver gunicorn.conf.py; arranca también los recordatorios)

Variables de entorno (las de correo están en correos.py, las de Stripe en pagos.py):
  ESCANER_MARCA              Tu marca (encabezados, correos).
  ESCANER_URL_PUBLICA        https://tu-dominio (para las ligas de los correos). Obligatoria en producción.
  ESCANER_CONTACTO           Liga de WhatsApp (https://wa.me/52...). Respaldo si no hay agenda o Stripe.
  ESCANER_AGENDA_URL         Página de citas de Google Calendar (botón "Agenda una llamada").
  ESCANER_PRECIO             Precio del reporte completo en pesos (199).
  ESCANER_PRECIO_ANTES       Precio tachado en pesos (225 si no existe). 0 para no mostrarlo.
  ESCANER_CTA                Texto del llamado a la llamada de implementación.
  ESCANER_AVISO_PRIVACIDAD   Liga a tu aviso de privacidad (por defecto /privacidad, borrador incluido).
  ESCANER_RESPONSABLE        Nombre o razón social del responsable de los datos (sale en /privacidad).
  ESCANER_CORREO_PRIVACIDAD  Correo para ejercer derechos ARCO (sale en /privacidad).
  ESCANER_ADMIN_CLAVE        Clave del panel /admin (usuario cualquiera). Sin ella, el panel no existe.
  ESCANER_LEADS              /data/leads.csv en Railway: la base (alcien.db) y los reportes viven en esa carpeta.
  ESCANER_LIMITE_HORA        Escaneos por IP por hora (30).
  ESCANER_LIMITE_TIENDA_DIA  Veces al día que se puede escanear una misma tienda (3). 0 = sin tope.
  ESCANER_TIENDAS_POR_CORREO Tiendas distintas por correo en 30 días (3). 0 = sin tope.
  ESCANER_SIN_LIMITE         Correos sin esos dos topes, separados por comas (el del dueño, para probar).
  ESCANER_SIMULTANEOS        Escaneos a la vez por proceso (4; gunicorn corre 2). Los demás esperan turno.
  ESCANER_CORREO_SEGURIDAD   Correo para reportar fallas de seguridad (sale en /.well-known/security.txt).
  ESCANER_FUNDADOR           Nombre de quien está detrás (bloque "Quién está detrás"; sin él no sale).
  ESCANER_FUNDADOR_BIO       Una o dos líneas de experiencia.
  ESCANER_FUNDADOR_FOTO      URL https de una foto cuadrada (opcional).
  ESCANER_FUNDADOR_LIGA      LinkedIn u otra liga https (opcional). Si es de LinkedIn, sale también en el pie.
  ESCANER_DOMICILIO          Domicilio de quien vende (pie, /carrito, /terminos, aviso). Sin él no sale.
  ESCANER_CIUDAD             Ciudad y estado para el pie ("Ciudad de México").
  ESCANER_CORREO             Correo de contacto del dominio (hola@). Ponlo solo cuando ya reciba.
  ESCANER_CORREO_FACTURAS    Correo para pedir factura (si falta, se usa ESCANER_CORREO).
  ESCANER_INSTAGRAM          Liga https del perfil de Instagram (datos estructurados y pie de página).
  ESCANER_PERFILES           Otros perfiles oficiales (LinkedIn, Google Business, Crunchbase...), ligas https
                             separadas por comas. Van con Instagram en el sameAs de los datos estructurados.
  ESCANER_PRECIO_HASTA       Fecha en que termina el precio de lanzamiento. Sin ella no sale el precio tachado.
  ESCANER_TABLERO_PRECIO     Precio del Tablero guiado en pesos, IVA incluido (1000). Ver tablero.py.
  ESCANER_TABLERO_DIAS       Días de acompañamiento del Tablero guiado que promete su página /tablero (30).
  ESCANER_PERMITIR_LOCAL     "1" solo para pruebas: permite escanear IPs locales.
  ESCANER_INDEXNOW_LLAVE     Llave de IndexNow (8 a 128 letras, números o guiones). Con ella se sirve /<llave>.txt;
                             después de desplegar corre `railway run python indexnow.py` para avisarle a Bing.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

from flask import (Flask, Response, abort, copy_current_request_context, jsonify, redirect, render_template,
                   render_template_string, request, send_file, send_from_directory)
from werkzeug.middleware.proxy_fix import ProxyFix

import correos
import embudo
import indexnow
import insights
import medicion
import pagos
import tablero
import redes
from datos import a_fecha
from embudo import cfg
from escaner_agentico.escaner import EscaneoFallido, escanear
from escaner_agentico import marca
from escaner_agentico.estudio import ESTUDIO
from escaner_agentico.reporte import html_reporte, html_reporte_gratis

PLANTILLAS = Path(__file__).parent / "escaner_agentico" / "plantillas"
app = Flask(__name__, template_folder=str(PLANTILLAS))
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=0)  # Railway termina HTTPS en su proxy
marca.registrar(app.jinja_env)

FORMULARIO = (PLANTILLAS / "landing.html").read_text(encoding="utf-8")
PRIVACIDAD = (PLANTILLAS / "privacidad.html").read_text(encoding="utf-8")
CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
FOLIO = re.compile(r"^[A-F0-9]{6}$")

_escaneos: dict[str, list[float]] = {}
_candado = threading.Lock()
# Escaneos a la vez en este proceso: cada uno abre su hilo y hasta 60 peticiones; sin tope, una ráfaga tumba el sitio.
_turnos = threading.BoundedSemaphore(cfg.simultaneos)
ESPERA_TURNO = 60  # segundos que un escaneo espera turno antes de rendirse (menos que SIN_NOTICIAS)
# Panel: intentos con clave equivocada por IP. Al llegar al tope, esa IP espera 15 minutos.
_fallos_panel: dict[str, list[float]] = {}
INTENTOS_PANEL = 10
VENTANA_PANEL = 900
_aviso_panel = {"t": 0.0}  # último correo de alerta al dueño (uno por hora como máximo)

# Encabezados de seguridad para todas las respuestas. La política de contenido permite los scripts y estilos
# escritos dentro de la página (la landing y los reportes los usan); la letra sale de /static/fuentes. Nada de fuera.
SEGURIDAD = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Content-Security-Policy": "; ".join([
        "default-src 'self'", "script-src 'self' 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline'", "font-src 'self'",
        "img-src 'self' data: https:", "media-src 'self'", "connect-src 'self'", "frame-ancestors 'none'",
        "base-uri 'self'", "object-src 'none'", "form-action 'self' https://checkout.stripe.com"]),
}
# Ligas personales (llevan token), el panel y el escaneo: ni caché, ni buscadores, ni la dirección a otros sitios.
PRIVADAS = ("/resultado/", "/pagar/", "/pagado/", "/reporte/", "/agenda/", "/baja/", "/admin", "/escanear",
            "/tablero/")  # /tablero/pagar y /tablero/gracias; la página /tablero sí es pública


class SinTurno(Exception):
    """Hay demasiados escaneos corriendo y este no alcanzó lugar."""


SIN_TURNO = "Estamos revisando muchas tiendas a la vez. Intenta de nuevo en unos minutos."


# ---------- utilidades ----------

def _ip() -> str:
    """IP del visitante (ver medicion.ip_cliente)."""
    return medicion.ip_cliente()


def _permitido(ip: str) -> bool:
    ahora = time.time()
    with _candado:
        recientes = [t for t in _escaneos.get(ip, []) if ahora - t < 3600]
        if len(recientes) >= cfg.limite_hora:
            _escaneos[ip] = recientes
            return False
        recientes.append(ahora)
        _escaneos[ip] = recientes
        return True


@contextmanager
def _turno(avisar=None):
    """Espera lugar para escanear. Si tarda, el visitante lo ve en la pantalla de espera."""
    if not _turnos.acquire(blocking=False):
        if avisar:
            avisar("entrar", "Hay varias tiendas en revisión; la tuya sigue en la fila", 0.0)
        if not _turnos.acquire(timeout=ESPERA_TURNO):
            raise SinTurno
    try:
        yield
    finally:
        _turnos.release()


def _comunes() -> dict:
    """Lo que usan la landing, /ig, /estudio y las páginas de la tienda (ficha, envíos y carrito)."""
    return dict(marca=cfg.marca, aviso=cfg.aviso, contacto=cfg.contacto, base=embudo.url_base(), estudio=ESTUDIO,
                precio=embudo.precio_txt(), precio_antes=embudo.precio_antes_txt(), agenda=_agenda_general(),
                fundador=_fundador(), organizacion_jsonld=_organizacion_jsonld(), sitio_jsonld=_sitio_jsonld(),
                precio_hasta=cfg.precio_hasta, vendedor=embudo.vendedor(),
                tablero_oferta=tablero.oferta())


def _organizacion_jsonld() -> dict:
    """Quién es Al Cien, en datos que lee un agente de IA (schema.org Organization)."""
    base = embudo.url_base()
    datos = {"@context": "https://schema.org", "@type": "Organization", "name": cfg.marca, "url": f"{base}/",
             "logo": f"{base}/static/logo-cuadrado.png", "areaServed": "MX",
             "description": "Escáner de comercio agéntico para tiendas en línea de México: revisa si ChatGPT, Gemini y "
                            "Perplexity pueden encontrar, entender y comprarle a una tienda."}
    if cfg.contacto.startswith("https://"):
        datos["contactPoint"] = {"@type": "ContactPoint", "contactType": "customer support", "url": cfg.contacto,
                                 "availableLanguage": "es"}
    v = embudo.vendedor()
    if v["correo"]:
        datos["email"] = v["correo"]
    if v["telefono"]:
        datos["telephone"] = v["telefono"].replace(" ", "")
    if v["domicilio"]:
        datos["address"] = {"@type": "PostalAddress", "streetAddress": v["domicilio"], "addressCountry": "MX"}
    if v["nombre"]:
        f = _fundador()
        persona = {"@type": "Person", "name": v["nombre"], "jobTitle": "Fundador"}
        if f["foto"]:
            persona["image"] = f["foto"]
        if f["liga"]:
            persona["sameAs"] = [f["liga"]]
        datos["founder"] = persona
    # Perfiles oficiales: ligan la marca con el dominio. Solo https, sin espacios y sin repetir.
    perfiles = [v["instagram"]] + [p for p in cfg.perfiles if p.startswith("https://") and not re.search(r"\s", p)]
    perfiles = list(dict.fromkeys(p for p in perfiles if p))
    if perfiles:
        datos["sameAs"] = perfiles
    datos["@id"] = f"{base}/#organizacion"
    # Cómo nos escriben quienes nos confunden: el logo y el dominio se leen «AI CIEN» o «aicien».
    datos["alternateName"] = ALIAS
    datos["knowsAbout"] = ["Comercio agéntico", "Agentic commerce", "Agentes de compra con IA",
                           "Preparación de tiendas en línea para agentes de IA"]
    return datos


ALIAS = ["AI CIEN", "Al 100", "aicien", "aicien.com.mx"]


def _sitio_jsonld() -> dict:
    """El nombre del sitio para Google (schema.org WebSite), para que no lo muestre como «aicien»."""
    base = embudo.url_base()
    return {"@context": "https://schema.org", "@type": "WebSite", "@id": f"{base}/#sitio", "name": cfg.marca,
            "alternateName": ALIAS, "url": f"{base}/", "inLanguage": "es-MX",
            "publisher": {"@id": f"{base}/#organizacion"}}


def _estudio_jsonld() -> dict:
    """El estudio como artículo (schema.org Article). Título y descripción son los mismos de la página (estudio.html:
    el h1 y la meta descripción); si cambian allá, cambian aquí. Fecha de la corrida: 10 dic 2026."""
    base, e = embudo.url_base(), ESTUDIO
    organizacion = {"@type": "Organization", "@id": f"{base}/#organizacion", "name": cfg.marca}
    return {
        "@context": "https://schema.org", "@type": "Article", "@id": f"{base}/estudio#articulo",
        "headline": f"Estudiamos {e['tiendas']} tiendas en línea grandes de México. "
                    f"{e['listas']} alcanzaron 85/100 o más en las revisiones técnicas.",
        "description": f"Escaneamos {e['tiendas']} tiendas en línea grandes de México. "
                       f"{e['listas']} alcanzaron 85/100 o más en las revisiones técnicas. "
                       "Los resultados no certifican recomendaciones ni compras de agentes. Cifras, método y límites.",
        "datePublished": "2026-12-10", "inLanguage": "es-MX", "url": f"{base}/estudio",
        "image": f"{base}/static/compartir.png",
        "mainEntityOfPage": {"@type": "WebPage", "@id": f"{base}/estudio"},
        "author": organizacion, "publisher": organizacion,
    }


def _producto_jsonld() -> dict:
    """El reporte completo como producto (schema.org Product), con su oferta, la entrega digital y la devolución."""
    base = embudo.url_base()
    ficha = f"{base}/productos/reporte-completo"
    return {
        "@context": "https://schema.org", "@type": "Product", "name": "Reporte completo de Al Cien",
        "description": "Reporte automatizado con 18 revisiones técnicas de acceso, catálogo, confianza e información relacionada con la compra. Incluye hallazgos, prioridades y recomendaciones iniciales. Entrega digital por correo.",
        "image": f"{base}/static/compartir.png", "sku": "ALCIEN-REPORTE-COMPLETO", "category": "Servicios digitales",
        "brand": {"@type": "Brand", "name": cfg.marca},
        "offers": {
            "@type": "Offer", "url": ficha, "price": f"{cfg.precio:.2f}", "priceCurrency": "MXN",
            "availability": "https://schema.org/InStock", "itemCondition": "https://schema.org/NewCondition",
            "seller": {"@type": "Organization", "name": cfg.marca},
            "shippingDetails": {
                "@type": "OfferShippingDetails",
                "shippingRate": {"@type": "MonetaryAmount", "value": "0", "currency": "MXN"},
                "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "MX"},
                "deliveryTime": {"@type": "ShippingDeliveryTime",
                                 "handlingTime": {"@type": "QuantitativeValue", "minValue": 0, "maxValue": 1, "unitCode": "DAY"},
                                 "transitTime": {"@type": "QuantitativeValue", "minValue": 0, "maxValue": 0, "unitCode": "DAY"}}},
            "hasMerchantReturnPolicy": {
                "@type": "MerchantReturnPolicy", "applicableCountry": "MX",
                "returnPolicyCategory": "https://schema.org/MerchantReturnNotPermitted",
                "merchantReturnLink": f"{base}/envios-y-devoluciones"},
        },
    }


def _fundador() -> dict:
    https = lambda liga: liga if liga.startswith("https://") else ""  # noqa: E731
    return {"nombre": cfg.fundador, "bio": cfg.fundador_bio, "foto": https(cfg.fundador_foto),
            "liga": https(cfg.fundador_liga)}


def _formulario(error: str | None = None, datos: dict | None = None, codigo: int = 200, campo: str | None = None):
    # Si el error viene de /ig, se queda en /ig (el formulario manda de dónde vino).
    # Con `campo` (url, correo, nombre o acepto) el error sale junto a ese campo y el foco va ahí; sin él, arriba.
    plantilla = "landing_corta.html" if request.form.get("desde") == "ig" else None
    contexto = dict(_comunes(), error=error, datos=datos or {}, campo_error=campo,
                    topes=dict(tienda_dia=cfg.limite_tienda_dia, tiendas_correo=cfg.tiendas_por_correo))
    if plantilla:
        return render_template(plantilla, **contexto), codigo
    return render_template_string(FORMULARIO, **contexto), codigo


def _agenda_general() -> str | None:
    """Liga de "Agenda una llamada" para quien todavía no escanea (sin folio)."""
    if cfg.agenda_url:
        return cfg.agenda_url
    if cfg.contacto.startswith("https://"):
        return embudo.whatsapp("Hola, quiero agendar una llamada para preparar mi tienda para los agentes de IA.")
    return None


def _pagina(titulo: str, parrafos: list[str], botones: list[dict] | None = None, codigo: int = 200,
            formulario: dict | None = None):
    return render_template("pagina.html", marca=cfg.marca, titulo=titulo, parrafos=parrafos,
                           botones=botones or [], formulario=formulario), codigo


def _lead() -> dict:
    """El contacto del folio de la URL, solo si trae su token correcto. Si no, 404 (no revela si existe)."""
    folio = (request.view_args or {}).get("folio", "").upper()
    lead = embudo.bd().obtener(folio) if FOLIO.match(folio) else None
    token = request.args.get("t", "")
    if not lead or not hmac.compare_digest(token.encode(), lead["token"].encode()):
        abort(404)
    return lead


@app.before_request
def _sin_www():
    """www.<dominio> manda a <dominio>: una sola dirección para Google, los agentes y las ligas compartidas."""
    if not cfg.url_publica:
        return None
    principal = urlsplit(cfg.url_publica).hostname or ""
    if principal and request.host.split(":")[0].lower() == "www." + principal:
        destino = cfg.url_publica + (request.full_path if request.query_string else request.path)
        return redirect(destino, 301 if request.method in ("GET", "HEAD") else 308)
    return None


@app.before_request
def _bots_y_agentes():
    medicion.anotar_bot()  # los bots no corren JavaScript: se anotan aquí


@app.after_request
def _cookie_del_visitante(respuesta):
    return medicion.poner_cookie(respuesta)


@app.after_request
def _encabezados_de_seguridad(respuesta):
    for nombre, valor in SEGURIDAD.items():
        respuesta.headers.setdefault(nombre, valor)
    if request.path.startswith(PRIVADAS):
        respuesta.headers["Cache-Control"] = "no-store"
        respuesta.headers["X-Robots-Tag"] = "noindex, nofollow"
        # same-origin y no no-referrer: con no-referrer el navegador manda «Origin: null» en los formularios del
        # panel, y el panel los rechaza. Así la liga con token nunca sale hacia otro sitio.
        respuesta.headers["Referrer-Policy"] = "same-origin"
    return respuesta


@app.errorhandler(404)
def no_encontrado(_):
    return _pagina("No encontramos esta página", ["Revisa la liga o vuelve al inicio."],
                   [{"etiqueta": "Ir al inicio", "liga": "/", "principal": True}], 404)


@app.errorhandler(405)
def metodo_no_permitido(_):
    return _pagina("Esta página no se abre así", ["Vuelve al inicio y escanea tu tienda desde ahí."],
                   [{"etiqueta": "Ir al inicio", "liga": "/", "principal": True}], 405)


@app.errorhandler(500)
def error_interno(_):
    try:
        medicion.evento("error", request.path[:80])
    except Exception:  # la página de error no debe fallar por la medición
        pass
    return _pagina("Algo falló de nuestro lado", ["Intenta de nuevo en un momento. Si ya habías escaneado tu tienda, "
                                                  "revisa tu correo: el resultado te llega ahí."],
                   [{"etiqueta": "Ir al inicio", "liga": "/", "principal": True}], 500)


# ---------- público ----------

# Dirección de tienda que puede venir en la liga (?tienda=mitienda.com.mx), p. ej. desde un correo:
# solo un dominio con ruta opcional, hasta 200 caracteres. Cualquier otra cosa se ignora.
TIENDA_EN_LIGA = re.compile(r"(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?:/[\w./%-]*)?", re.I)


def _tienda_de_liga() -> dict:
    """{"url": ...} con la tienda de ?tienda= si es válida, para dejarla escrita en el formulario; {} si no."""
    tienda = (request.args.get("tienda") or "").strip()
    if len(tienda) > 200 or not TIENDA_EN_LIGA.fullmatch(tienda):
        return {}
    return {"url": tienda}


@app.get("/")
def inicio():
    return _formulario(datos=_tienda_de_liga())


@app.get("/ig")
def landing_corta():
    """Página corta para quien llega de un reel (liga de la bio y stickers, con UTM)."""
    return render_template("landing_corta.html", **_comunes(), error=None, datos=_tienda_de_liga())


@app.get("/estudio")
def estudio():
    return render_template("estudio.html", **_comunes(), estudio_jsonld=_estudio_jsonld())


@app.get("/estudio/")
def estudio_con_diagonal():
    return redirect("/estudio", 301)


@app.get("/insights/")
def insights_con_diagonal():
    return redirect("/insights", 301)


@app.get("/insights")
def insights_index():
    """Centro editorial de Aicien: artículos y categorías de AI Commerce."""
    categoria = request.args.get("categoria", "").strip().lower()
    articulos = insights.ARTICULOS
    if categoria in insights.POR_CATEGORIA:
        articulos = [a for a in articulos if a["categoria"] == categoria]
    nombres = {c["slug"]: c["nombre"] for c in insights.CATEGORIAS}
    return render_template("insights.html", **_comunes(), articulos=articulos,
                           categorias=insights.CATEGORIAS, nombres=nombres)


@app.get("/insights/<slug>")
def insight_articulo(slug: str):
    """Artículo editorial individual con metadatos y Article JSON-LD."""
    articulo = insights.POR_SLUG.get(slug)
    if not articulo:
        abort(404)
    categoria = insights.POR_CATEGORIA[articulo["categoria"]]
    base = embudo.url_base()
    articulo_jsonld = {
        "@context": "https://schema.org", "@type": "Article",
        "headline": articulo["titulo"], "description": articulo["bajada"],
        "datePublished": articulo["fecha"], "dateModified": articulo["fecha"],
        "inLanguage": "es-MX", "mainEntityOfPage": f"{base}/insights/{slug}",
        "author": {"@type": "Organization", "name": "Aicien Insights", "url": f"{base}/insights"},
        "publisher": {"@type": "Organization", "name": cfg.marca, "url": base},
    }
    return render_template("insight_articulo.html", **_comunes(), articulo=articulo,
                           categoria=categoria, articulo_jsonld=articulo_jsonld)


@app.get("/feed.xml")
def feed_insights():
    """RSS público de los artículos de Aicien Insights."""
    from xml.sax.saxutils import escape
    base = embudo.url_base()
    items = []
    for articulo in insights.ARTICULOS:
        url = f"{base}/insights/{articulo['slug']}"
        items.append("<item><title>" + escape(articulo["titulo"]) + "</title><link>" + escape(url) +
                     "</link><guid>" + escape(url) + "</guid><description>" + escape(articulo["bajada"]) +
                     "</description><pubDate>" + datetime.strptime(articulo["fecha"], "%Y-%m-%d").strftime(
                         "%a, %d %b %Y 00:00:00 GMT") + "</pubDate></item>")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<rss version="2.0"><channel><title>Aicien Insights</title>'
           '<link>' + escape(base + "/insights") + '</link>'
           '<description>Fundamentos, estrategia, tecnología, readiness e investigación sobre AI Commerce.</description>' +
           "".join(items) + '</channel></rss>')
    return _archivo(xml, "application/rss+xml")


@app.get("/favicon.ico")
def favicon():
    """Quien pide /favicon.ico (buscadores, lectores de RSS) recibe el mismo ícono de static/icono.svg."""
    return send_from_directory(app.static_folder, "icono.svg", mimetype="image/svg+xml", max_age=86400)


@app.get("/metodologia")
def metodologia():
    """Cómo calificamos: las cuatro paradas, las 18 revisiones con su peso, los niveles y los límites."""
    return render_template("metodologia.html", **_comunes())


@app.get("/acerca")
def acerca():
    """Qué es Al Cien, en una página: para personas y para que los buscadores y las IA no nos confundan."""
    return render_template("acerca.html", **_comunes())


# ---------- la tienda de Al Cien: sus productos, cómo se entregan y cómo se compran ----------

@app.get("/productos/reporte-completo")
def ficha_reporte():
    return render_template("producto.html", **_comunes(), producto_jsonld=_producto_jsonld())


@app.get("/envios-y-devoluciones")
def envios_y_devoluciones():
    return render_template("politicas.html", **_comunes())


@app.get("/carrito")
def carrito():
    return render_template("carrito.html", **_comunes())


@app.get("/terminos")
def terminos():
    return render_template("terminos.html", **_comunes())


@app.get("/escanear")
def escanear_get():
    """Quien recarga o reabre la página del escaneo cae aquí: de vuelta al formulario."""
    return redirect("/#escanear")


@app.post("/m")
def medir():
    """Páginas vistas, clics y secciones que manda static/medir.js (ver medicion.py)."""
    return medicion.recibir(_ip())


def _fallo(motivo: str, mensaje: str, datos: dict, codigo: int, campo: str | None = None):
    medicion.evento("escaneo", motivo)
    return _formulario(mensaje, datos, codigo, campo)


def _problema(datos: dict) -> tuple[str, str, int] | None:
    """(motivo para la medición, mensaje para el visitante, código HTTP) si no se puede escanear; None si sí."""
    if not datos["url"]:
        return "Faltó la tienda o el nombre", "Escribe la dirección de tu tienda, por ejemplo tutienda.com.mx.", 400
    if not datos["nombre"]:
        return "Faltó la tienda o el nombre", "Escribe tu nombre.", 400
    if not CORREO.match(datos["correo"]):
        return "Correo con error", "Revisa tu correo.", 400
    if request.form.get("acepto") != "1":
        return "No aceptó el aviso de privacidad", "Necesitamos que aceptes el aviso de privacidad.", 400
    tope = _tope_de_tienda_o_correo(datos)
    if tope:
        return tope
    if not _permitido(_ip()):
        return "Límite de escaneos por hora", "Llegaste al límite de escaneos por hora. Intenta más tarde.", 429
    return None


def _campo_con_error(datos: dict) -> str | None:
    """El campo que falló en _problema, para poner el error junto a él. None si el error no es de un campo (topes)."""
    if not datos["url"]:
        return "url"
    if not datos["nombre"]:
        return "nombre"
    if not CORREO.match(datos["correo"]):
        return "correo"
    if request.form.get("acepto") != "1":
        return "acepto"
    return None


def _dominio(url: str) -> str:
    """El dominio de una tienda sin «www.», para contar escaneos de la misma tienda aunque cambie cómo se escribió."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def _tope_de_tienda_o_correo(datos: dict) -> tuple[str, str, int] | None:
    """Que una misma tienda no se escanee 40 veces al día y que un correo no junte tiendas sin fin.
    Volver a escanear la misma tienda con el mismo correo no cuenta como tienda nueva."""
    correo, dominio = datos["correo"].lower(), _dominio(datos["url"])
    if not dominio or correo in cfg.sin_limite or not (cfg.limite_tienda_dia or cfg.tiendas_por_correo):
        return None
    ahora = datetime.now(timezone.utc)
    filas = embudo.bd().escaneos_desde((ahora - timedelta(days=30)).isoformat(timespec="seconds"))
    hace_un_dia = (ahora - timedelta(days=1)).isoformat(timespec="seconds")
    hoy = sum(1 for f in filas if f["fecha"] >= hace_un_dia and _dominio(f["url"] or "") == dominio)
    if cfg.limite_tienda_dia and hoy >= cfg.limite_tienda_dia:
        return ("Tope de escaneos de la misma tienda",
                f"Esta tienda ya se escaneó {hoy} veces en las últimas 24 horas. El resultado más reciente está en "
                "el correo de quien la escaneó; puedes volver a escanearla mañana.", 429)
    tiendas = {_dominio(f["url"] or "") for f in filas if (f["correo"] or "").lower() == correo}
    if cfg.tiendas_por_correo and dominio not in tiendas and len(tiendas) >= cfg.tiendas_por_correo:
        return ("Tope de tiendas por correo",
                f"Con este correo ya escaneaste {len(tiendas)} tiendas distintas en los últimos 30 días. Si manejas más tiendas, "
                "escríbenos y lo vemos contigo.", 429)
    return None


@app.post("/escanear")
def escanear_tienda():
    """Con JavaScript (encabezado X-Escaneo-Vivo) el escaneo corre en segundo plano y el navegador pregunta cada
    segundo por /escanear/estado/<id>. Sin JavaScript, corre aquí mismo y al terminar redirige al resultado."""
    datos = {k: (request.form.get(k) or "").strip() for k in ("url", "competidor", "nombre", "correo", "whatsapp")}
    vivo = request.headers.get("X-Escaneo-Vivo") == "1"
    problema = _problema(datos)
    if problema:
        motivo, mensaje, codigo = problema
        campo = _campo_con_error(datos)
        if vivo:
            medicion.evento("escaneo", motivo)
            return jsonify({"error": mensaje, **({"campo": campo} if campo else {})}), codigo
        return _fallo(motivo, mensaje, datos, codigo, campo)
    visitante = medicion.visitante()

    if vivo:
        id_ = secrets.token_urlsafe(16)
        embudo.bd().crear_trabajo(id_)
        tarea = copy_current_request_context(lambda: _trabajo(id_, datos, visitante))
        if cfg.asincrono:
            threading.Thread(target=tarea, daemon=True).start()
        else:
            tarea()  # en pruebas: en el mismo hilo
        return jsonify(trabajo=id_, estado=f"/escanear/estado/{id_}"), 202

    try:
        lead = _escanear_y_guardar(datos, visitante)
    except EscaneoFallido as exc:
        return _fallo(exc.motivo, str(exc), datos, 400)
    except SinTurno:
        return _fallo("Sin turno para escanear", SIN_TURNO, datos, 503)
    # 303 a la URL propia del resultado: recargar ya no vuelve a mandar el formulario, y la liga se puede compartir.
    return redirect(embudo.liga(lead, "resultado"), 303)


def _escanear_y_guardar(datos: dict, visitante: str | None, avisar=None) -> dict:
    """Escanea la tienda (y la competencia, si la dieron), guarda el contacto y los reportes y manda los correos.
    `avisar(etapa, paso, avance)` recibe el progreso real del escáner."""
    modo_seguro = not cfg.permitir_local
    hay_competencia = bool(datos["competidor"])

    def tramo(desde: float, hasta: float, competencia: bool = False):
        if not avisar:
            return None
        if competencia:  # la tienda del visitante ya pasó las cuatro paradas: la competencia se ve en la última
            return lambda etapa, paso, f: avisar("comprar", "Tu competencia: " + paso[:1].lower() + paso[1:],
                                                 desde + (hasta - desde) * f)
        return lambda etapa, paso, f: avisar(etapa, paso, desde + (hasta - desde) * f)

    with _turno(avisar):
        principal = escanear(datos["url"], modo_seguro=modo_seguro, avance=tramo(0, 0.8 if hay_competencia else 0.97))
        resultados = [principal]
        if hay_competencia:
            try:
                resultados.append(escanear(datos["competidor"], modo_seguro=modo_seguro,
                                           avance=tramo(0.8, 0.97, True)))
            except EscaneoFallido:
                pass  # el puntaje principal sigue siendo útil
            except Exception:
                app.logger.exception("Falló el escaneo de la competencia")  # el cliente recibe el suyo igual
    if avisar:
        avisar("comprar", "Armando tu resultado", 0.99)

    lead = embudo.bd().crear({
        "visitante": visitante, "origen": medicion.origen_de(visitante),
        "nombre": datos["nombre"][:120], "correo": datos["correo"][:200], "whatsapp": datos["whatsapp"][:40],
        "url": principal.url_final, "tienda": principal.nombre_tienda,
        "puntaje": principal.puntaje, "nivel": principal.nivel,
        "competidor": resultados[1].url_final if len(resultados) > 1 else None,
        "puntaje_competidor": resultados[1].puntaje if len(resultados) > 1 else None,
    })
    embudo.guardar_escaneo(lead["folio"], principal)  # el JSON completo: de aquí parte el tablero
    # El reporte completo se genera ya y se guarda; se entrega cuando el cliente lo paga.
    embudo.guardar_reporte(lead["folio"], html_reporte(
        resultados, marca=cfg.marca, contacto=embudo.liga(lead, "agenda"), cta=cfg.cta or embudo.CTA_LLAMADA_CORTO))
    gratis = html_reporte_gratis(
        resultados, marca=cfg.marca, folio=lead["folio"], cta=cfg.cta,
        liga_reporte=embudo.liga(lead, "pagar"), liga_llamada=embudo.liga(lead, "agenda"),
        precio=embudo.precio_txt(), precio_antes=embudo.precio_antes_txt(), correo=lead["correo"],
        precio_hasta=cfg.precio_hasta, vendedor=embudo.vendedor()["nombre"],
        liga_resultado=embudo.liga(lead, "resultado"), liga_whatsapp=_whatsapp_resultado(lead), estudio=ESTUDIO)
    embudo.guardar_reporte(lead["folio"], gratis, "gratis")
    embudo.despachar(lead["folio"], "correo_puntaje_en", "aviso_dueno_en")
    medicion.evento("escaneo", "ok", lead["folio"])
    return lead


def _trabajo(id_: str, datos: dict, visitante: str | None) -> None:
    """El escaneo en segundo plano: va anotando en la base la parada y el paso en que va."""
    bd = embudo.bd()
    ultimo = {"t": 0.0, "paso": ""}

    def avisar(etapa: str, paso: str, avance: float) -> None:
        ahora = time.time()
        if paso != ultimo["paso"] or ahora - ultimo["t"] > 0.5:
            bd.actualizar_trabajo(id_, etapa=etapa, paso=paso, avance=round(avance, 3))
            ultimo.update(t=ahora, paso=paso)

    try:
        lead = _escanear_y_guardar(datos, visitante, avisar)
    except EscaneoFallido as exc:
        medicion.evento("escaneo", exc.motivo)
        bd.actualizar_trabajo(id_, estado="error", error=str(exc))
    except SinTurno:
        medicion.evento("escaneo", "Sin turno para escanear")
        bd.actualizar_trabajo(id_, estado="error", error=SIN_TURNO)
    except Exception:
        embudo.log.exception("falló el escaneo en segundo plano %s", id_)
        bd.actualizar_trabajo(id_, estado="error", error="Algo falló de nuestro lado. Intenta de nuevo en un momento.")
    else:
        bd.actualizar_trabajo(id_, estado="listo", etapa="comprar", paso="Listo", avance=1.0,
                              liga=embudo.liga(lead, "resultado"))


TRABAJO = re.compile(r"[A-Za-z0-9_-]{16,40}")
SIN_NOTICIAS = 120  # segundos sin avance: el escaneo se cayó (por ejemplo, en un despliegue)


@app.get("/escanear/estado/<id_>")
def estado_escaneo(id_: str):
    """Cómo va un escaneo en segundo plano. El navegador lo consulta cada segundo."""
    t = embudo.bd().trabajo(id_) if TRABAJO.fullmatch(id_) else None
    if not t:
        return jsonify(estado="error", error="No encontramos ese escaneo. Vuelve a intentarlo."), 404
    if t["estado"] == "corriendo":
        quieto = (datetime.now(timezone.utc) - a_fecha(t["actualizado"])).total_seconds()
        if quieto > SIN_NOTICIAS:
            t.update(estado="error", error="El escaneo se interrumpió. Vuelve a intentarlo.")
    respuesta = jsonify({k: t[k] for k in ("estado", "etapa", "paso", "avance", "liga", "error")})
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


def _whatsapp_resultado(lead: dict) -> str | None:
    liga = embudo.whatsapp(f"Hola, escaneé {lead['tienda']} en {cfg.marca} y sacó {lead['puntaje']}/100 "
                           f"(folio {lead['folio']}). Quiero saber cómo subirlo.")
    return liga if liga.startswith("https://") else None


@app.get("/resultado/<folio>")
def resultado(folio: str):
    lead = _lead()
    archivo = embudo.ruta_reporte(lead["folio"], "gratis")
    if not archivo.exists():
        abort(404)
    return send_file(archivo.resolve(), mimetype="text/html", max_age=0)


@app.get("/pagar/<folio>")
def pagar(folio: str):
    lead = _lead()
    if lead["pagado_en"]:
        return redirect(embudo.liga(lead, "reporte"))
    medicion.evento("inicio_pago", folio=lead["folio"])
    if pagos.configurado():
        exito = f"{embudo.url_base()}/pagado/{lead['folio']}?t={lead['token']}&session_id=" + "{CHECKOUT_SESSION_ID}"
        try:
            destino = pagos.crear_sesion(lead["folio"], lead["correo"], lead["tienda"], cfg.precio * 100,
                                         exito, embudo.liga(lead, "resultado"))
        except pagos.ErrorDePago as exc:
            embudo.log.error("Stripe: %s (folio %s)", exc, lead["folio"])
            return _pagina("No pudimos abrir el pago", ["Intenta de nuevo en un momento o escríbenos y lo resolvemos."],
                           _boton_whatsapp(lead), 502)
        return redirect(destino, 303)
    respaldo = embudo.whatsapp(f"Hola, quiero el reporte completo de {lead['tienda']} (folio {lead['folio']}).")
    if respaldo:
        return redirect(respaldo)
    return _pagina("Escríbenos para tu reporte completo", [f"Menciona tu folio {lead['folio']}."])


def _boton_whatsapp(lead: dict) -> list[dict]:
    liga = embudo.whatsapp(f"Hola, tuve un problema con mi pago (folio {lead['folio']}).")
    return [{"etiqueta": "Escríbenos por WhatsApp", "liga": liga, "principal": True}] if liga else []


@app.get("/pagado/<folio>")
def pagado(folio: str):
    lead = _lead()
    sesion = request.args.get("session_id", "")
    if not lead["pagado_en"] and sesion and pagos.configurado():
        try:
            if pagos.sesion_pagada(sesion, lead["folio"]):
                embudo.registrar_pago(lead["folio"], "stripe", sesion)
        except pagos.ErrorDePago as exc:
            embudo.log.error("Stripe al confirmar: %s (folio %s)", exc, lead["folio"])
        lead = embudo.bd().obtener(lead["folio"])
    if lead["pagado_en"]:
        return _pagina("¡Listo! Tu reporte completo ya va en camino",
                       [f"Te lo mandamos a {lead['correo']}. También lo puedes ver ahora mismo:",
                        embudo.CTA_LLAMADA],
                       [{"etiqueta": "Ver mi reporte completo", "liga": embudo.liga(lead, "reporte"), "principal": True},
                        {"etiqueta": "Agenda una llamada", "liga": embudo.liga(lead, "agenda")}])
    return _pagina("Estamos confirmando tu pago",
                   ["En cuanto Stripe lo confirme te mandamos el reporte a tu correo. Si pagaste en efectivo "
                    "(OXXO), puede tardar unas horas."], _boton_whatsapp(lead))


@app.get("/reporte/<folio>")
def reporte(folio: str):
    lead = _lead()
    archivo = embudo.ruta_reporte(lead["folio"])
    if not lead["pagado_en"]:
        return redirect(embudo.liga(lead, "pagar"))
    if not archivo.exists():
        abort(404)
    return send_file(archivo.resolve(), mimetype="text/html", max_age=0)


@app.post("/stripe/webhook")
def stripe_webhook():
    evento = pagos.leer_webhook(request.get_data(), request.headers.get("Stripe-Signature", ""))
    if evento is None:
        return {"error": "firma inválida"}, 400
    sesion = pagos.sesion_del_evento(evento)
    if sesion and pagos.producto_de(sesion) == "tablero":
        tablero.registrar_compra(sesion)
        return {"ok": True}
    if sesion and pagos.producto_de(sesion) != "reporte":
        embudo.log.warning("Stripe: pago de un producto desconocido (%s)", pagos.producto_de(sesion))
    pagado_ = pagos.folio_pagado(evento)  # solo sesiones del reporte (o de antes, sin producto)
    if pagado_:
        folio, sesion = pagado_
        if embudo.bd().obtener(folio):
            embudo.registrar_pago(folio.upper(), "stripe", sesion)
    return {"ok": True}


@app.get("/agenda/<folio>")
def agenda(folio: str):
    lead = _lead()
    embudo.bd().reclamar(lead["folio"], "agenda_clic_en")
    medicion.evento("agenda", folio=lead["folio"])
    destino = embudo.destino_agenda(lead)
    if destino:
        return redirect(destino)
    return _pagina("Agenda una llamada", ["Escríbenos y buscamos un horario."])


@app.get("/baja/<folio>")
def baja(folio: str):
    lead = _lead()
    if lead["baja_en"]:
        return _pagina("Ya no te mandaremos correos", ["Si cambias de opinión, escríbenos."])
    return _pagina("¿Dejar de recibir correos?",
                   [f"Ya no te mandaremos recordatorios sobre {lead['tienda']}. Si ya compraste tu reporte, lo "
                    "sigues pudiendo ver con la liga de tu correo."],
                   formulario={"accion": embudo.liga(lead, "baja"), "etiqueta": "Sí, ya no quiero correos"})


@app.post("/baja/<folio>")
def baja_confirmar(folio: str):
    lead = _lead()
    embudo.bd().reclamar(lead["folio"], "baja_en")
    return _pagina("Listo, ya no te mandaremos correos", ["Si cambias de opinión, escríbenos."])


@app.get("/salud")
def salud():
    """Para el healthcheck de Railway."""
    return {"ok": True}


# ---------- para buscadores y agentes de IA ----------

def _archivo(cuerpo: str, tipo: str = "text/plain"):
    return Response(cuerpo, mimetype=tipo, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/robots.txt")
def robots_txt():
    return _archivo(render_template("robots.txt", base=embudo.url_base(), marca=cfg.marca))


# Las páginas del sitemap. El aviso de privacidad lleva noindex y /ig apunta a / como canónica: no van aquí.
PAGINAS = {"/": inicio, "/acerca": acerca, "/metodologia": metodologia, "/estudio": estudio,
           "/insights": insights_index,
           "/productos/reporte-completo": ficha_reporte, "/envios-y-devoluciones": envios_y_devoluciones,
           "/terminos": terminos, "/tablero": tablero.pagina}
PAGINAS.update({f"/insights/{a['slug']}": (lambda slug=a["slug"]: insight_articulo(slug))
                for a in insights.ARTICULOS})


def _huellas() -> dict[str, str]:
    """Huella (SHA-256) del HTML que hoy entrega cada página: cambia si cambia su plantilla, las que incluye, los
    datos del estudio o la configuración que muestra (precio, quién vende...). Las vistas se llaman directo, sin
    pasar por los ganchos de la app, para no anotar visitas."""
    base = embudo.url_base() or "http://localhost"
    huellas = {}
    for ruta, vista in PAGINAS.items():
        with app.test_request_context(ruta, base_url=base):
            cuerpo = vista()
        cuerpo = cuerpo[0] if isinstance(cuerpo, tuple) else cuerpo
        huellas[ruta] = hashlib.sha256(cuerpo.encode("utf-8")).hexdigest()
    return huellas


def fechas_de_paginas() -> dict[str, str]:
    """Fecha del último cambio real de cada página (lastmod del sitemap). En Railway no hay git y los archivos
    llegan con la fecha del despliegue, así que la base en /data guarda la huella de cada página y el día en que
    apareció; si un despliegue no la cambia, conserva su fecha. gunicorn.conf.py la llama al arrancar."""
    return embudo.bd().fechas_paginas(_huellas(), datetime.now(timezone.utc).date().isoformat())


@app.get("/sitemap.xml")
def sitemap_xml():
    base = embudo.url_base()
    fechas = fechas_de_paginas()
    urls = [{"loc": f"{base}{ruta}", "lastmod": fechas[ruta]} for ruta in PAGINAS]
    return _archivo(render_template("sitemap.xml", urls=urls), "application/xml")


@app.get("/<nombre>.txt")
def llave_indexnow(nombre: str):
    """Archivo de verificación de IndexNow: /<llave>.txt con la llave adentro. Sin ESCANER_INDEXNOW_LLAVE no existe."""
    llave = indexnow.llave()
    if not llave or not hmac.compare_digest(nombre.encode("utf-8"), llave.encode("utf-8")):
        abort(404)
    return _archivo(llave)


@app.get("/llms.txt")
def llms_txt():
    """Resumen del sitio en Markdown para modelos de lenguaje (https://llmstxt.org)."""
    return _archivo(render_template(
        "llms.txt", base=embudo.url_base(), marca=cfg.marca, precio=embudo.precio_txt(), estudio=ESTUDIO,
        precio_antes=embudo.precio_antes_txt(), agenda=_agenda_general(), precio_hasta=cfg.precio_hasta,
        vendedor=embudo.vendedor(), contacto=cfg.contacto if cfg.contacto.startswith("https://") else None,
        tablero_oferta=tablero.oferta()))


@app.get("/.well-known/security.txt")
def security_txt():
    """A quién avisarle de una falla de seguridad (RFC 9116). Sin un contacto configurado, no existe."""
    if cfg.correo_seguridad:
        contacto = f"mailto:{cfg.correo_seguridad}"
    elif cfg.contacto.startswith("https://"):
        contacto = cfg.contacto
    else:
        abort(404)
    base = embudo.url_base()
    vence = (datetime.now(timezone.utc) + timedelta(days=180)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return _archivo(f"Contact: {contacto}\nExpires: {vence}\nPreferred-Languages: es, en\n"
                    f"Canonical: {base}/.well-known/security.txt\n")


@app.get("/privacidad")
def privacidad():
    return render_template_string(PRIVACIDAD, responsable=cfg.responsable or cfg.fundador,
                                  correo=cfg.correo_privacidad, domicilio=cfg.domicilio)


# ---------- administración ----------

def _admin_denegado():
    """None si la clave es correcta; si no, la respuesta que pide la clave. Sin clave configurada, 404."""
    if not cfg.admin_clave:
        abort(404)
    ip, ahora = _ip(), time.time()
    with _candado:
        fallos = [t for t in _fallos_panel.get(ip, []) if ahora - t < VENTANA_PANEL]
        _fallos_panel[ip] = fallos
    if len(fallos) >= INTENTOS_PANEL:
        return Response("Demasiados intentos con la clave equivocada. Espera 15 minutos.", 429,
                        {"Retry-After": str(VENTANA_PANEL)})
    auth = request.authorization
    clave = (auth.password or "") if auth else ""
    if not hmac.compare_digest(clave.encode(), cfg.admin_clave.encode()):
        if auth is not None:  # la primera visita llega sin clave: no cuenta como intento
            _fallo_en_panel(ip, ahora)
        return Response("Necesitas la clave.", 401, {"WWW-Authenticate": 'Basic realm="Al Cien"'})
    with _candado:
        _fallos_panel.pop(ip, None)
    if request.method == "POST":
        # El navegador manda la clave solo; que un sitio ajeno no pueda disparar acciones del panel.
        origen = request.headers.get("Origin") or request.headers.get("Referer") or ""
        if urlsplit(origen).netloc != request.host:
            abort(403)
    return None


def _fallo_en_panel(ip: str, ahora: float) -> None:
    with _candado:
        _fallos_panel.setdefault(ip, []).append(ahora)
        n = len(_fallos_panel[ip])
        avisar = n == INTENTOS_PANEL and ahora - _aviso_panel["t"] > 3600
        if avisar:
            _aviso_panel["t"] = ahora
    if n == INTENTOS_PANEL:
        embudo.log.warning("Panel: %s intentos con clave equivocada desde una misma IP; queda bloqueada 15 min", n)
    if avisar and correos.configurado():
        try:
            correos.enviar(correos.AVISOS, f"Intentos fallidos en el panel de {cfg.marca}",
                           f"Alguien probó {n} veces una clave equivocada en el panel. Esa conexión quedó bloqueada "
                           "15 minutos. Si no fuiste tú, cambia ESCANER_ADMIN_CLAVE en Railway.", marca=cfg.marca)
        except Exception:
            embudo.log.exception("no se pudo mandar el aviso de intentos fallidos en el panel")


def _estado() -> list[tuple[str, bool, str]]:
    return [
        ("Correo", correos.configurado(),
         f"manda desde {correos.USUARIO}" if correos.configurado() else "falta ESCANER_SMTP_CLAVE"),
        ("Stripe", pagos.configurado(),
         ("modo prueba" if pagos.modo_prueba() else "cobrando de verdad") if pagos.configurado()
         else "falta STRIPE_SECRET_KEY (el botón de pago abre WhatsApp)"),
        ("Webhook de Stripe", bool(pagos.SECRETO_WEBHOOK), "listo" if pagos.SECRETO_WEBHOOK else "falta STRIPE_WEBHOOK_SECRET"),
        ("Agenda", bool(cfg.agenda_url), "Google Calendar" if cfg.agenda_url else "falta ESCANER_AGENDA_URL (usa WhatsApp)"),
        ("URL pública", bool(cfg.url_publica), cfg.url_publica or "falta ESCANER_URL_PUBLICA"),
    ]


@app.get("/admin")
def admin():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    return render_template("admin.html", marca=cfg.marca, leads=embudo.bd().listar(), estado=_estado(),
                           mensaje=request.args.get("msg"), precio=embudo.precio_txt())


@app.post("/admin/<folio>/pagado")
def admin_pagado(folio: str):
    denegado = _admin_denegado()
    if denegado:
        return denegado
    folio = folio.upper()
    if not (FOLIO.match(folio) and embudo.bd().obtener(folio)):
        abort(404)
    embudo.registrar_pago(folio, "manual")
    return redirect(f"/admin?msg=Folio {folio} marcado como pagado; el reporte se está mandando.", 303)


@app.post("/admin/<folio>/reenviar")
def admin_reenviar(folio: str):
    denegado = _admin_denegado()
    if denegado:
        return denegado
    folio = folio.upper()
    lead = embudo.bd().obtener(folio) if FOLIO.match(folio) else None
    if not lead or not lead["pagado_en"]:
        abort(404)
    embudo.bd().soltar(folio, "correo_reporte_en")
    embudo.despachar(folio, "correo_reporte_en")
    return redirect(f"/admin?msg=Reenviando el reporte del folio {folio}.", 303)


@app.post("/admin/prueba-correo")
def admin_prueba_correo():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    try:
        correos.enviar(correos.AVISOS, f"Prueba de correo · {cfg.marca}",
                       "Si lees esto, tu escáner ya puede mandar correos.", marca=cfg.marca)
        mensaje = f"Correo de prueba enviado a {correos.AVISOS}. Revisa tu bandeja (y spam)."
    except Exception as exc:  # se muestra al dueño para que sepa qué corregir
        mensaje = f"No se pudo mandar: {type(exc).__name__}: {exc}"
    return redirect(f"/admin?msg={mensaje}", 303)


@app.get("/admin/reportes/<folio>")
def admin_reporte(folio: str):
    """Reporte completo de un escaneo (pagado o no). Misma clave que el panel."""
    denegado = _admin_denegado()
    if denegado:
        return denegado
    folio = folio.upper()
    archivo = embudo.ruta_reporte(folio)
    if not FOLIO.match(folio) or not archivo.exists():
        abort(404)
    return send_file(archivo.resolve(), mimetype="text/html", max_age=0)


@app.get("/admin/tablero")
def admin_tablero():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    return render_template("admin_tablero.html", marca=cfg.marca, compras=tablero.compras(), estados=tablero.ESTADOS,
                           mensaje=request.args.get("msg"))


@app.post("/admin/tablero/<referencia>/estado")
def admin_tablero_estado(referencia: str):
    denegado = _admin_denegado()
    if denegado:
        return denegado
    estado = request.form.get("estado", "")
    nota = request.form.get("nota", "")
    if not tablero.actualizar_estado(referencia, estado, nota):
        abort(404)
    return redirect("/admin/tablero?msg=" + quote("Seguimiento actualizado."), 303)


@app.get("/admin/analitica")
def analitica():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    dias = request.args.get("dias", "30")
    dias = int(dias) if dias in ("7", "30", "90", "365") else 30
    datos_ = medicion.resumen(embudo.bd(), dias)
    return render_template("analitica.html", marca=cfg.marca, d=datos_, g=medicion.grafica(datos_["serie"]))


@app.get("/admin/redes")
def admin_redes():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    dias = request.args.get("dias", "7")
    dias = int(dias) if dias in ("1", "7", "14", "30", "90") else 7
    r = redes.resumen(embudo.bd(), dias, precio=cfg.precio)
    return render_template("redes.html", marca=cfg.marca, r=r, g=redes.grafica(r["serie"]), base=embudo.url_base(),
                           liga_dm=redes.liga_dm, liga_cien=redes.liga_cien, mensaje=request.args.get("msg"))


@app.post("/admin/redes/actualizar")
def admin_redes_actualizar():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    if not redes.configurado():
        return redirect("/admin/redes?msg=" + quote("Falta META_TOKEN en Railway: sin la llave no se puede leer Meta."))
    ultima = redes.ultima_lectura(embudo.bd())
    hace = (datetime.now(timezone.utc) - a_fecha(ultima["fecha"])).total_seconds() if ultima else None
    if hace is not None and hace < 60:
        return redirect("/admin/redes?msg=" + quote("Se leyó hace menos de un minuto."))
    if hace is not None and (ultima.get("uso_api") or 0) >= 50 and hace < redes.pausa(ultima):
        faltan = max(1, round((redes.pausa(ultima) - hace) / 60))  # cerca del límite de Meta: no se fuerza otra lectura
        return redirect("/admin/redes?msg=" + quote(f"Meta va al {ultima['uso_api']:.0f}% de su límite de llamadas por "
                                                    f"hora: la siguiente lectura sale sola en {faltan} min."))
    threading.Thread(target=redes.sincronizar, args=(embudo.bd(),), daemon=True).start()
    return redirect("/admin/redes?msg=" + quote("Leyendo Meta: en un minuto se ven los números nuevos."))


@app.post("/admin/redes/marcar")
def admin_redes_marcar():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    folio, publicacion = request.form.get("folio", ""), request.form.get("publicacion", "")
    ok = redes.marcar(embudo.bd(), folio, None if publicacion in ("", "quitar") else publicacion,
                      quitar=publicacion == "quitar")
    dias = request.form.get("dias", "7")
    texto = (f"Listo: el escaneo {folio.upper()} ya cuenta para redes." if publicacion != "quitar" else
             f"Listo: el escaneo {folio.upper()} ya no cuenta como mensaje.") if ok else "No encontré ese escaneo."
    return redirect(f"/admin/redes?dias={dias if dias in ('1', '7', '14', '30', '90') else '7'}&msg=" + quote(texto))


@app.get("/admin/redes/publicaciones.csv")
def admin_redes_csv():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    dias = request.args.get("dias", "30")
    dias = int(dias) if dias in ("1", "7", "14", "30", "90") else 30
    r = redes.resumen(embudo.bd(), dias, precio=cfg.precio)
    return Response(redes.csv_publicaciones(r), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=publicaciones-{dias}-dias.csv"})


@app.get("/admin/<tabla>.csv")
def tabla_csv(tabla: str):
    """Datos crudos para analizar en Excel o Google Sheets: visitas.csv y eventos.csv."""
    denegado = _admin_denegado()
    if denegado:
        return denegado
    if tabla not in ("visitas", "eventos"):
        abort(404)
    return Response(embudo.bd().csv_tabla(tabla), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{tabla}-alcien.csv"',
                             "Cache-Control": "no-store"})


@app.get("/admin/contactos.csv")
def contactos():
    denegado = _admin_denegado()
    if denegado:
        return denegado
    return Response(embudo.bd().csv(), mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="contactos-alcien.csv"',
                             "Cache-Control": "no-store"})


tablero.registrar(app, comunes=_comunes)


if __name__ == "__main__":
    import os
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), debug=False)
