"""Estadísticas del sitio: quién visita, cuántos, de dónde llegan y a qué le pican.

Todo vive en la misma base SQLite (tablas visitas y eventos de datos.py), sin servicios de terceros.

- El navegador manda cada página vista, cada clic y cada sección que alcanza a ver (static/medir.js → POST /m),
  y hasta qué paso llega en el formulario de escaneo (tipo "formulario", PASOS_FORMULARIO): solo el nombre del
  paso, nunca la tienda, el correo ni el nombre que se escriben. Al picar «Escanear» manda también si fue con el botón o
  con el teclado, qué error salió y qué clase de liga pusieron (tipo "form_detalle", DETALLES_FORMULARIO: el navegador
  clasifica lo escrito y no lo manda), y cuánto tiempo sigue la página a la vista (tipo "permanencia", PERMANENCIA).
- El servidor anota los pasos del embudo que no dependen del navegador: intento de escaneo, apertura del pago
  y clic en la agenda desde un correo.
- Los bots y agentes de IA (GPTBot, ClaudeBot, Googlebot…) casi nunca corren JavaScript: se anotan desde el
  servidor cuando piden una página, con tipo "bot", y no cuentan como visitantes.
- Los revisores de anuncios de Meta sí corren JavaScript y se presentan como teléfonos comunes: se reconocen por
  la red de donde llegan (la de Meta, AS32934) y también cuentan como bot.

Cada navegador recibe una cookie propia (ac_v) con un identificador al azar: así contamos visitantes únicos y,
cuando alguien escanea, ligamos sus visitas a su folio. No guardamos la IP: solo se mira, al momento, si es de la
red de Meta. Nada de esto puede tumbar el sitio:
si falla, se registra en el log y la página sigue.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import secrets
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from flask import request

import datos

log = logging.getLogger("alcien.medicion")

COOKIE = "ac_v"
DURACION_COOKIE = 365 * 24 * 3600
CORTE_SESION = timedelta(minutes=30)
MEXICO = timezone(timedelta(hours=-6), "CDMX")  # el centro de México ya no cambia de horario
UTM = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")
_ID = re.compile(r"^[A-Za-z0-9_-]{16,40}$")
_FOLIO_EN_RUTA = re.compile(r"^/(resultado|pagar|pagado|reporte|agenda|baja)/([A-Fa-f0-9]{6})(?:/|$)")
_RUTAS_DE_CORREO = re.compile(r"^/(resultado|pagar|pagado|reporte|agenda|baja)/")
_SIN_MEDIR = ("/static/", "/salud", "/admin", "/m", "/stripe/")
# Pasos del formulario de escaneo, en orden. Solo se aceptan estos nombres: nada de lo que la persona escribe.
PASOS_FORMULARIO = [("vio", "Vieron el formulario"), ("tienda", "Escribieron su tienda"),
                    ("paso2", "Pasaron al paso 2 (correo y nombre)"), ("acepto", "Aceptaron el aviso de privacidad"),
                    ("envio", "Enviaron el formulario")]
_PASOS = {p for p, _ in PASOS_FORMULARIO}
# Qué pasa al picar «Escanear» (tipo "form_detalle"): cómo mandaron, qué error les salió y qué clase de liga pusieron.
# Solo estos nombres; el navegador clasifica lo escrito y nunca lo manda.
DETALLES_FORMULARIO = [
    ("intento_boton", "Picaron el botón «Escanear»"), ("intento_teclado", "Mandaron con la tecla «Ir» del teclado"),
    ("error_vacio", "Error: mandaron sin escribir nada"),
    ("error_espacios", "Error: escribieron palabras con espacios (un nombre, no una dirección)"),
    ("error_sin_punto", "Error: una sola palabra, sin .com"), ("error_arroba", "Error: escribieron un @usuario"),
    ("error_telefono", "Error: escribieron un teléfono"), ("error_otro", "Error: otra cosa que no parece dirección"),
    ("liga_tienda", "Pusieron la dirección de una tienda"),
    ("liga_red_social", "Pusieron una liga de Facebook, Instagram, TikTok o WhatsApp"),
    ("liga_plataforma", "Pusieron una liga de Mercado Libre, Amazon u otra plataforma"),
    ("error_correo", "Paso 2, error: correo vacío o mal escrito"), ("error_nombre", "Paso 2, error: sin nombre"),
    ("error_aviso", "Paso 2, error: no aceptaron el aviso de privacidad"),
]
_DETALLES = {d for d, _ in DETALLES_FORMULARIO}
# Cuánto tiempo sigue la página a la vista (tipo "permanencia"); el reloj se detiene si cambian de app o de pestaña.
PERMANENCIA = [("10s", "10 segundos o más"), ("30s", "30 segundos o más"), ("60s", "1 minuto o más"),
               ("180s", "3 minutos o más")]
_PERMANENCIA = {m for m, _ in PERMANENCIA}
_PERMITIDOS = {"formulario": _PASOS, "form_detalle": _DETALLES, "permanencia": _PERMANENCIA}

# ---------- bots y agentes de IA ----------

BOTS = [  # (pedazo del User-Agent, nombre, tipo)
    ("ChatGPT-User", "ChatGPT (al responder a alguien)", "IA"),
    ("OAI-SearchBot", "ChatGPT Search", "IA"),
    ("GPTBot", "GPTBot (OpenAI)", "IA"),
    ("Claude-User", "Claude (al responder a alguien)", "IA"),
    ("Claude-SearchBot", "Claude Search", "IA"),
    ("ClaudeBot", "ClaudeBot (Anthropic)", "IA"),
    ("Perplexity-User", "Perplexity (al responder a alguien)", "IA"),
    ("PerplexityBot", "PerplexityBot", "IA"),
    ("Google-CloudVertexBot", "Google Vertex AI", "IA"),
    ("meta-externalagent", "Meta AI", "IA"),
    ("MistralAI-User", "Mistral", "IA"),
    ("DuckAssistBot", "DuckAssist", "IA"),
    ("Amazonbot", "Amazonbot", "IA"),
    ("Bytespider", "Bytespider (TikTok)", "IA"),
    ("CCBot", "Common Crawl", "IA"),
    ("cohere-ai", "Cohere", "IA"),
    ("Googlebot", "Googlebot", "buscador"),
    ("bingbot", "Bingbot", "buscador"),
    ("Applebot", "Applebot", "buscador"),
    ("DuckDuckBot", "DuckDuckGo", "buscador"),
    ("YandexBot", "Yandex", "buscador"),
    ("WhatsApp", "Vista previa de WhatsApp", "vista previa"),
    ("facebookexternalhit", "Vista previa de Facebook o Instagram", "vista previa"),
    ("Twitterbot", "Vista previa de X", "vista previa"),
    ("LinkedInBot", "Vista previa de LinkedIn", "vista previa"),
    ("TelegramBot", "Vista previa de Telegram", "vista previa"),
    ("Slackbot", "Vista previa de Slack", "vista previa"),
    ("Discordbot", "Vista previa de Discord", "vista previa"),
    ("AhrefsBot", "Ahrefs", "SEO"),
    ("SemrushBot", "Semrush", "SEO"),
]
_GENERICO = re.compile(r"bot\b|bot/|crawl|spider|slurp|headless|python-requests|python-urllib|curl/|wget|httpx|"
                       r"go-http-client|scrapy|node-fetch|axios|okhttp|java/|lighthouse|pingdom|uptime", re.I)


# Redes de Meta (AS32934). Cada vez que un anuncio se crea, se edita o se vuelve a revisar, Meta abre la página
# desde aquí con teléfonos simulados: corren JavaScript, recorren las secciones y le pican a los botones. El 16 de
# diciembre de 2026 fueron 24 «visitas» en cinco minutos, ninguna de una persona. La lista sale del registro público
# de rutas; para actualizarla: whois -h whois.radb.net -- '-i origin AS32934' | grep ^route
RED_META = tuple(ipaddress.ip_network(n) for n in (
    "31.13.24.0/21", "31.13.64.0/18", "45.64.40.0/22", "57.141.0.0/19", "57.141.32.0/22", "57.144.0.0/14",
    "66.220.144.0/20", "69.63.176.0/20", "69.171.224.0/19", "74.119.76.0/22", "102.132.96.0/20", "103.4.96.0/22",
    "129.134.0.0/16", "147.75.208.0/20", "157.240.0.0/16", "163.70.128.0/17", "163.77.128.0/17", "173.252.64.0/18",
    "179.60.192.0/22", "185.60.216.0/22", "185.89.216.0/22", "204.15.20.0/22",
    "2401:db00::/32", "2620:0:1c00::/40", "2803:6080::/29", "2a03:2880::/31", "2a03:2887:ff2c::/47",
    "2a03:83e0::/30", "2a10:f781:10:cee0::/64"))
REVISOR_META = ("Revisión de anuncios de Meta", "revisor")


def de_meta(ip: str | None) -> bool:
    """True si la IP es de la red de Meta: ahí no navegan personas, solo sus robots y revisores."""
    try:
        direccion = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    return any(direccion in red for red in RED_META)


def ip_cliente() -> str:
    """IP del visitante. Detrás del proxy de Railway, la última entrada de X-Forwarded-For la agrega el
    proxy; las anteriores las puede inventar el visitante para saltarse el límite."""
    reenviado = request.headers.get("X-Forwarded-For", "")
    if reenviado.strip():
        return reenviado.split(",")[-1].strip()
    return request.remote_addr or "?"


def robot(ua: str, ip: str | None = None) -> tuple[str, str] | None:
    """(nombre, tipo) si quien pide es un bot por su User-Agent o por llegar desde la red de Meta."""
    return es_bot(ua) or (REVISOR_META if de_meta(ip) else None)


def es_bot(ua: str) -> tuple[str, str] | None:
    """(nombre, tipo) si el User-Agent es de un bot o agente; None si parece una persona."""
    if not ua:
        return ("Sin identificar", "otro")
    for pedazo, nombre, tipo in BOTS:
        if pedazo.lower() in ua.lower():
            return (nombre, tipo)
    if _GENERICO.search(ua):
        return ("Otro bot", "otro")
    return None


# ---------- dispositivo ----------

def dispositivo(ua: str) -> str:
    if re.search(r"iPad|Tablet|Android(?!.*Mobile)", ua):
        return "Tableta"
    if re.search(r"Mobi|iPhone|iPod|Android", ua):
        return "Celular"
    return "Computadora"


def navegador(ua: str) -> str:
    for patron, nombre in ((r"Instagram", "Instagram (app)"), (r"FBAN|FBAV|FB_IAB", "Facebook (app)"),
                           (r"LinkedInApp", "LinkedIn (app)"), (r"TikTok|musical_ly|BytedanceWebview", "TikTok (app)"),
                           (r"Edg/|EdgA/|EdgiOS/", "Edge"), (r"OPR/|Opera", "Opera"), (r"SamsungBrowser", "Samsung"),
                           (r"CriOS|Chrome/", "Chrome"), (r"FxiOS|Firefox/", "Firefox"), (r"Safari/", "Safari")):
        if re.search(patron, ua):
            return nombre
    return "Otro"


def sistema(ua: str) -> str:
    for patron, nombre in ((r"iPhone|iPad|iPod", "iOS"), (r"Android", "Android"), (r"Windows", "Windows"),
                           (r"CrOS", "ChromeOS"), (r"Mac OS X|Macintosh", "macOS"), (r"Linux", "Linux")):
        if re.search(patron, ua):
            return nombre
    return "Otro"


ZONAS = {
    "America/Mexico_City": "Centro y sur de México", "America/Monterrey": "Monterrey y noreste",
    "America/Merida": "Yucatán", "America/Cancun": "Quintana Roo", "America/Tijuana": "Baja California",
    "America/Mazatlan": "Sinaloa, Nayarit y BCS", "America/Hermosillo": "Sonora", "America/Chihuahua": "Chihuahua",
    "America/Ciudad_Juarez": "Ciudad Juárez", "America/Matamoros": "Tamaulipas (frontera)",
    "America/Bahia_Banderas": "Bahía de Banderas", "America/Ojinaga": "Ojinaga",
    "America/Bogota": "Colombia", "America/Lima": "Perú", "America/Santiago": "Chile",
    "America/Argentina/Buenos_Aires": "Argentina", "America/Guatemala": "Guatemala", "Europe/Madrid": "España",
    "America/New_York": "EE. UU. (este)", "America/Chicago": "EE. UU. (centro)",
    "America/Denver": "EE. UU. (montaña)", "America/Phoenix": "EE. UU. (Arizona)",
    "America/Los_Angeles": "EE. UU. (oeste)",
}


def zona_legible(zona: str | None) -> str:
    return ZONAS.get(zona or "", zona or "Sin dato")


# ---------- de dónde llegan ----------

_REFERENTES = [
    (r"^(chatgpt\.com|chat\.openai\.com)$", "ChatGPT", "IA"),
    (r"(^|\.)perplexity\.ai$", "Perplexity", "IA"),
    (r"^claude\.ai$", "Claude", "IA"),
    (r"^(gemini|bard)\.google\.com$", "Gemini", "IA"),
    (r"^copilot\.microsoft\.com$", "Copilot", "IA"),
    (r"^mail\.google\.com$", "Gmail", "correo"),
    (r"(^|\.)outlook\.(live|office|office365)\.com$", "Outlook", "correo"),
    (r"^mail\.yahoo\.com$", "Yahoo Mail", "correo"),
    (r"(^|\.)google\.[a-z.]+$", "Google", "búsqueda"),
    (r"(^|\.)bing\.com$", "Bing", "búsqueda"),
    (r"(^|\.)duckduckgo\.com$", "DuckDuckGo", "búsqueda"),
    (r"(^|\.)yahoo\.com$", "Yahoo", "búsqueda"),
    (r"(^|\.)ecosia\.org$", "Ecosia", "búsqueda"),
    (r"(^|\.)(facebook\.com|fb\.com|fb\.me|messenger\.com)$", "Facebook", "social"),
    (r"(^|\.)instagram\.com$", "Instagram", "social"),
    (r"^(t\.co|(.*\.)?twitter\.com|(.*\.)?x\.com)$", "X", "social"),
    (r"(^|\.)(linkedin\.com|lnkd\.in)$", "LinkedIn", "social"),
    (r"(^|\.)tiktok\.com$", "TikTok", "social"),
    (r"(^|\.)(youtube\.com|youtu\.be)$", "YouTube", "social"),
    (r"(^|\.)(whatsapp\.com|wa\.me)$", "WhatsApp", "social"),
    (r"(^|\.)reddit\.com$", "Reddit", "social"),
    (r"(^|\.)threads\.(net|com)$", "Threads", "social"),
    (r"(^|\.)pinterest\.[a-z.]+$", "Pinterest", "social"),
]
# Sitios por los que el cliente pasa dentro del embudo (pago, agenda): no son "de dónde llegó".
_DE_PASO = re.compile(r"(^|\.)(stripe\.com|stripe\.network|calendar\.app\.google|calendar\.google\.com)$")
_APPS = [(r"Instagram", "Instagram"), (r"FBAN|FBAV|FB_IAB", "Facebook"), (r"LinkedInApp", "LinkedIn"),
         (r"TikTok|musical_ly|BytedanceWebview", "TikTok"), (r"Twitter", "X"), (r"Snapchat", "Snapchat")]
_NOMBRES_UTM = {
    "google": "Google", "googleads": "Google", "adwords": "Google", "facebook": "Facebook", "fb": "Facebook",
    "meta": "Facebook", "instagram": "Instagram", "ig": "Instagram", "whatsapp": "WhatsApp", "wa": "WhatsApp",
    "linkedin": "LinkedIn", "tiktok": "TikTok", "twitter": "X", "x": "X", "youtube": "YouTube", "bing": "Bing",
    "correo": "Correo", "email": "Correo", "mail": "Correo", "newsletter": "Correo", "chatgpt": "ChatGPT",
    "chatgpt.com": "ChatGPT", "openai": "ChatGPT", "perplexity": "Perplexity", "claude": "Claude",
    "gemini": "Gemini", "copilot": "Copilot", "msg": "Messenger", "messenger": "Messenger",
    "an": "Audience Network", "threads": "Threads",
}
_MEDIO_DE = {f: m for _, f, m in _REFERENTES} | {"Correo": "correo"}


def _host(url: str | None) -> str:
    try:
        host = (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _medio_utm(medio: str) -> str:
    m = medio.lower()
    if re.search(r"cpc|ppc|paid|pagad|ads?$|anuncio|display|cpm", m):
        return "anuncio"
    if re.search(r"e-?mail|correo|newsletter", m):
        return "correo"
    if re.search(r"social|post|story|historia|bio|reel", m):
        return "social"
    if "referral" in m or "referido" in m:
        return "referido"
    return m[:30]


def _mios(propio) -> set[str]:
    return {h.lower().removeprefix("www.") for h in ([propio] if isinstance(propio, str) else propio) if h}


def _propios() -> set[str]:
    """Hosts de este sitio: el de la petición y el de ESCANER_URL_PUBLICA (pueden ser distintos)."""
    import embudo
    return _mios({_host(request.host_url), _host(embudo.cfg.url_publica)})


def fuente(referente: str | None, propio, utm: dict, ua: str = "", ruta: str = "/",
           clics: dict | None = None) -> tuple[str, str] | None:
    """(fuente, medio) de una página vista. None si viene del mismo sitio o de un paso del embudo (Stripe,
    la agenda): esa página sigue la visita que ya estaba en curso."""
    clics = clics or {}
    if utm.get("utm_source"):
        crudo = utm["utm_source"].strip()[:60]
        nombre = _NOMBRES_UTM.get(crudo.lower()) or next(
            (f for p, f, _ in _REFERENTES if re.search(p, crudo.lower())), crudo)
        medio = _medio_utm(utm["utm_medium"]) if utm.get("utm_medium") else _MEDIO_DE.get(nombre, "campaña")
        return (nombre, medio)
    if clics.get("gclid"):
        return ("Google", "anuncio")
    if clics.get("msclkid"):
        return ("Bing", "anuncio")
    if clics.get("ttclid"):
        return ("TikTok", "anuncio")
    host = _host(referente)
    if host:
        if host in _mios(propio) or _DE_PASO.search(host):
            return None
        for patron, nombre, medio in _REFERENTES:
            if re.search(patron, host):
                return (nombre, medio)
        return (host, "referido")
    for patron, nombre in _APPS:  # navegadores dentro de apps que no mandan de dónde vienes
        if re.search(patron, ua):
            return (nombre, "social")
    if clics.get("fbclid"):
        return ("Facebook", "social")
    if _RUTAS_DE_CORREO.match(ruta):  # ligas personales: solo viajan en nuestros correos
        return ("Correo de Al Cien", "correo")
    return ("Directo", "directo")


def etiqueta(fuente_: str | None, medio: str | None) -> str:
    """"Google · búsqueda", "Instagram · social", "Directo"."""
    if not fuente_:
        return "Sin dato"
    if not medio or medio == "directo" or medio.lower() in fuente_.lower():
        return fuente_
    return f"{fuente_} · {medio}"


# ---------- registrar ----------

def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _iso(fecha: datetime) -> str:
    return fecha.isoformat(timespec="seconds")


def _bd() -> datos.Base:
    import embudo
    return embudo.bd()


def visitante() -> str | None:
    v = request.cookies.get(COOKIE, "")
    return v if _ID.match(v) else None


def _folio(ruta: str) -> str | None:
    m = _FOLIO_EN_RUTA.match(ruta or "")
    return m.group(2).upper() if m else None


def _texto(valor, largo: int) -> str | None:
    if valor is None:
        return None
    valor = re.sub(r"\s+", " ", str(valor)).strip()
    return valor[:largo] or None


def _ruta(valor) -> str:
    ruta = _texto(valor, 200) or "/"
    ruta = ruta.split("?")[0].split("#")[0]
    return ruta if ruta.startswith("/") else "/"


def destino_limpio(href: str | None, propio) -> str | None:
    """A dónde lleva un clic, sin parámetros (las ligas personales llevan el token en ?t=)."""
    href = (href or "").strip()[:500]
    if not href or href.lower().startswith("javascript:"):
        return None
    if href.startswith("#"):
        return href[:80]
    try:
        partes = urlsplit(href)
    except ValueError:
        return None
    if partes.scheme and partes.scheme not in ("http", "https"):
        return partes.scheme.lower()  # mailto, tel, whatsapp
    host = (partes.hostname or "").lower().removeprefix("www.")
    camino = partes.path or "/"
    if not host or host in _mios(propio):
        return (camino + (f"#{partes.fragment}" if partes.fragment else ""))[:200]
    return (host + (camino if camino != "/" else ""))[:200]


def _ultima_vista(bd: datos.Base, visitante_: str | None) -> dict | None:
    if not visitante_:
        return None
    filas = bd.consultar("SELECT fecha, sesion, fuente, medio FROM visitas WHERE visitante = ? AND tipo = 'persona' "
                         "ORDER BY fecha DESC, id DESC LIMIT 1", (visitante_,))
    return filas[0] if filas else None


def _sigue(ultima: dict | None, ahora: datetime) -> bool:
    return bool(ultima) and ahora - datos.a_fecha(ultima["fecha"]) < CORTE_SESION


def _sesion_actual(bd: datos.Base, visitante_: str | None, ahora: datetime) -> str | None:
    ultima = _ultima_vista(bd, visitante_)
    return ultima["sesion"] if _sigue(ultima, ahora) else None


_ritmo: dict[str, list[float]] = {}
_candado = threading.Lock()


def _a_tiempo(ip: str, maximo: int = 300, ventana: float = 600) -> bool:
    """Tope de mensajes por IP para que nadie llene la base a propósito."""
    ahora = time.time()
    with _candado:
        if len(_ritmo) > 5000:
            _ritmo.clear()
        recientes = [t for t in _ritmo.get(ip, []) if ahora - t < ventana]
        if len(recientes) >= maximo:
            _ritmo[ip] = recientes
            return False
        recientes.append(ahora)
        _ritmo[ip] = recientes
        return True


def recibir(ip: str):
    """POST /m desde static/medir.js. Siempre responde 204; pone la cookie del visitante si no la tenía."""
    from flask import Response
    respuesta = Response(status=204)
    try:
        if (request.content_length or 0) > 4096 or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return respuesta
        origen = request.headers.get("Origin")
        if origen and _host(origen) != _host(request.host_url):
            return respuesta
        ua = request.headers.get("User-Agent", "")
        datos_ = request.get_json(silent=True, force=True)
        if not isinstance(datos_, dict) or robot(ua, ip) or not _a_tiempo(ip):
            return respuesta
        tipo = datos_.get("tipo")
        if tipo not in ("vista", "clic", "seccion", *_PERMITIDOS):
            return respuesta
        if tipo in _PERMITIDOS and datos_.get("objetivo") not in _PERMITIDOS[tipo]:
            return respuesta
        v = visitante() or secrets.token_urlsafe(16)
        bd = _bd()
        ahora = _ahora()
        ruta = _ruta(datos_.get("ruta"))
        if tipo == "vista":
            _anotar_vista(bd, v, ahora, ruta, datos_, ua)
        else:
            bd.anotar("eventos", {
                "fecha": _iso(ahora), "visitante": v, "sesion": _sesion_actual(bd, v, ahora), "tipo": tipo,
                "ruta": ruta, "objetivo": _texto(datos_.get("objetivo"), 80),
                "destino": None if tipo in _PERMITIDOS else destino_limpio(datos_.get("destino"), _propios()),
                "folio": _folio(ruta),
            })
        respuesta.set_cookie(COOKIE, v, max_age=DURACION_COOKIE, httponly=True, samesite="Lax",
                             secure=request.is_secure, path="/")
    except Exception:  # la medición nunca debe romper el sitio
        log.exception("no se pudo anotar la visita")
    return respuesta


def _anotar_vista(bd: datos.Base, v: str, ahora: datetime, ruta: str, d: dict, ua: str) -> None:
    utm = {k: _texto((d.get("utm") or {}).get(k), 100) for k in UTM} if isinstance(d.get("utm"), dict) else {}
    clics = {k: (d.get("utm") or {}).get(k) for k in ("gclid", "fbclid", "msclkid", "ttclid")} \
        if isinstance(d.get("utm"), dict) else {}
    nueva = fuente(_texto(d.get("referente"), 500), _propios(), utm, ua, ruta, clics)
    ultima = _ultima_vista(bd, v)
    # Solo una fuente explícita (otro sitio, una campaña) corta la visita en curso; lo deducido no.
    deducida = nueva is None or nueva[1] == "directo" or nueva == ("Correo de Al Cien", "correo")
    if _sigue(ultima, ahora) and (deducida or nueva == (ultima["fuente"], ultima["medio"])):
        sesion, (fuente_, medio) = ultima["sesion"], (ultima["fuente"], ultima["medio"])
    else:
        sesion, (fuente_, medio) = secrets.token_hex(6), (nueva or ("Directo", "directo"))
    pantalla = d.get("pantalla")
    bd.anotar("visitas", {
        "fecha": _iso(ahora), "visitante": v, "sesion": sesion, "tipo": "persona", "ruta": ruta, "folio": _folio(ruta),
        "fuente": fuente_, "medio": medio, "referente": _host(_texto(d.get("referente"), 500)) or None, **utm,
        "dispositivo": dispositivo(ua), "navegador": navegador(ua), "sistema": sistema(ua),
        "idioma": _texto(request.headers.get("Accept-Language", "").split(",")[0], 20),
        "zona": _texto(d.get("zona"), 40),
        "pantalla": int(pantalla) if isinstance(pantalla, (int, float)) and 0 < pantalla < 10000 else None,
    })


def poner_cookie(respuesta):
    """Al servir una página a una persona sin cookie, le asigna su identificador desde ya: así la página vista,
    las secciones y los clics (que el navegador manda casi al mismo tiempo) quedan con el mismo visitante."""
    try:
        if (respuesta.status_code == 200 and respuesta.mimetype == "text/html" and not visitante()
                and not request.path.startswith(_SIN_MEDIR)
                and not robot(request.headers.get("User-Agent", ""), ip_cliente())):
            respuesta.set_cookie(COOKIE, secrets.token_urlsafe(16), max_age=DURACION_COOKIE, httponly=True,
                                 samesite="Lax", secure=request.is_secure, path="/")
    except Exception:
        log.exception("no se pudo poner la cookie")
    return respuesta


def anotar_bot() -> None:
    """Antes de cada GET: si quien pide la página es un bot o agente de IA, lo anota (no corre JavaScript)."""
    try:
        if request.method != "GET" or request.path.startswith(_SIN_MEDIR):
            return
        bot = robot(request.headers.get("User-Agent", ""), ip_cliente())
        if not bot:
            return
        _bd().anotar("visitas", {
            "fecha": _iso(_ahora()), "tipo": "bot", "ruta": _ruta(request.path), "fuente": bot[0], "medio": bot[1],
            "referente": _host(request.referrer) or None,
        })
    except Exception:
        log.exception("no se pudo anotar el bot")


def evento(tipo: str, objetivo: str | None = None, folio: str | None = None) -> None:
    """Paso del embudo visto desde el servidor (intento de escaneo, apertura del pago, agenda)."""
    try:
        if robot(request.headers.get("User-Agent", ""), ip_cliente()):
            return
        bd = _bd()
        v = visitante()
        ahora = _ahora()
        bd.anotar("eventos", {"fecha": _iso(ahora), "visitante": v, "sesion": _sesion_actual(bd, v, ahora),
                              "tipo": tipo, "ruta": _ruta(request.path), "objetivo": _texto(objetivo, 80),
                              "folio": folio})
    except Exception:
        log.exception("no se pudo anotar el evento %s", tipo)


def origen_de(visitante_: str | None) -> str | None:
    """De dónde llegó esta persona: la primera fuente que no fue "Directo" (si todas lo fueron, "Directo")."""
    if not visitante_:
        return None
    try:
        filas = _bd().consultar("SELECT fuente, medio FROM visitas WHERE visitante = ? AND tipo = 'persona' "
                                "ORDER BY fecha, id", (visitante_,))
    except Exception:
        log.exception("no se pudo leer el origen")
        return None
    if not filas:
        return None
    primera = next((f for f in filas if f["fuente"] != "Directo"), filas[0])
    return etiqueta(primera["fuente"], primera["medio"])


# ---------- análisis para el panel ----------

PAGINAS = {"/": "Inicio", "/escanear": "Resultado del escaneo", "/privacidad": "Aviso de privacidad",
           "/resultado/…": "Su resultado (desde el correo)", "/pagado/…": "Pago confirmado",
           "/baja/…": "Darse de baja", "/reporte/…": "Reporte completo"}
SECCIONES = [("inicio", "Formulario de arriba"), ("escena-tit", "Lo que ve un agente"),
             ("importa", "Por qué importa"), ("revisamos", "Qué revisamos"), ("reporte", "Tu reporte"),
             ("niveles-tit", "Niveles"), ("servicios", "Servicios"), ("como-escaneamos", "Cómo escaneamos"),
             ("preguntas", "Preguntas"), ("cierre", "Cierre")]


def ruta_comun(ruta: str | None) -> str:
    return _FOLIO_EN_RUTA.sub(lambda m: f"/{m.group(1)}/…", ruta or "/")


def _dia(iso: str):
    return datos.a_fecha(iso).astimezone(MEXICO).date()


def _hora_mx(iso: str) -> str:
    return datos.a_fecha(iso).astimezone(MEXICO).strftime("%d/%m %H:%M")


_MESES = "ene feb mar abr may jun jul ago sep oct nov dic".split()


def _fecha_corta(dia) -> str:
    return f"{dia.day} {_MESES[dia.month - 1]}"


def _es_agenda(e: dict) -> bool:
    if e["tipo"] == "agenda":
        return True
    destino = e.get("destino") or ""
    return e["tipo"] == "clic" and ((e.get("objetivo") or "").lower().startswith("agenda")
                                    or "calendar" in destino or destino.startswith("/agenda/"))


def _pct(n: int, total: int) -> str:
    return f"{round(100 * n / total)}%" if total else "—"


def resumen(bd: datos.Base, dias: int = 30) -> dict:
    ahora = _ahora()
    desde = _iso(ahora - timedelta(days=dias))
    vistas = bd.consultar("SELECT * FROM visitas WHERE fecha >= ? ORDER BY fecha, id", (desde,))
    eventos = bd.consultar("SELECT * FROM eventos WHERE fecha >= ? ORDER BY fecha, id", (desde,))
    leads = bd.consultar("SELECT folio, fecha, nombre, tienda, visitante, origen, pagado_en, agenda_clic_en FROM leads")
    personas = [v for v in vistas if v["tipo"] == "persona"]
    bots = [v for v in vistas if v["tipo"] == "bot"]
    nuevos = [l for l in leads if (l["fecha"] or "") >= desde]
    pagos = [l for l in leads if (l["pagado_en"] or "") >= desde and l["pagado_en"]]
    visitantes = {v["visitante"] for v in personas}
    sesiones = {v["sesion"] for v in personas}
    por_visitante = {l["visitante"]: l for l in sorted(leads, key=lambda l: l["fecha"] or "") if l["visitante"]}

    agenda = set()
    for e in eventos:
        if _es_agenda(e):
            folio = e["folio"] or _folio(e.get("destino") or "")
            agenda.add(f"f:{folio}" if folio else f"v:{e['visitante'] or e['id']}")
    agenda |= {f"f:{l['folio']}" for l in leads if (l["agenda_clic_en"] or "") >= desde and l["agenda_clic_en"]}

    intentos = {e["visitante"] or e["id"] for e in eventos if e["tipo"] == "escaneo"}
    pago_abierto = {e["folio"] for e in eventos if e["tipo"] == "inicio_pago" and e["folio"]}
    total = len(visitantes)
    embudo_ = [("Visitantes", total), ("Intentaron escanear", len(intentos)), ("Escanearon su tienda", len(nuevos)),
               ("Abrieron el pago", len(pago_abierto)), ("Pagaron el reporte", len(pagos)),
               ("Fueron a agendar una llamada", len(agenda))]
    tope = max([n for _, n in embudo_] + [1])
    embudo_ = [dict(etiqueta=e, n=n, pct=_pct(n, total) if i else "", ancho=round(100 * n / tope))
               for i, (e, n) in enumerate(embudo_)]

    # El formulario de escaneo, paso por paso (visitantes distintos; el porcentaje es sobre quienes lo vieron)
    por_paso: dict = defaultdict(set)
    for e in eventos:
        if e["tipo"] == "formulario":
            por_paso[e["objetivo"]].add(e["visitante"] or e["id"])
    vio = len(por_paso.get("vio", ()))
    tope_f = max([len(s) for s in por_paso.values()] + [1])
    formulario = [dict(etiqueta=et, n=len(por_paso.get(p, ())), pct=_pct(len(por_paso.get(p, ())), vio) if i else "",
                       ancho=round(100 * len(por_paso.get(p, ())) / tope_f))
                  for i, (p, et) in enumerate(PASOS_FORMULARIO)]

    # Qué pasa al picar «Escanear» y cuánto se quedan (visitantes distintos)
    def _unicos(tipo: str) -> dict:
        grupos: dict = defaultdict(set)
        for e in eventos:
            if e["tipo"] == tipo:
                grupos[e["objetivo"]].add(e["visitante"] or e["id"])
        return grupos
    por_detalle = _unicos("form_detalle")
    detalles = [dict(etiqueta=et, n=len(por_detalle[d])) for d, et in DETALLES_FORMULARIO if por_detalle.get(d)]
    por_marca = _unicos("permanencia")
    permanencia = [dict(etiqueta=et, n=len(por_marca.get(m, ())), pct=_pct(len(por_marca.get(m, ())), total),
                        ancho=round(100 * len(por_marca.get(m, ())) / max(total, 1)))
                   for m, et in PERMANENCIA]

    # Visitantes por día (hora del centro de México)
    hoy = ahora.astimezone(MEXICO).date()
    dias_ = [hoy - timedelta(days=i) for i in range(dias - 1, -1, -1)]
    por_dia: dict = defaultdict(set)
    for v in personas:
        por_dia[_dia(v["fecha"])].add(v["visitante"])
    escaneos_dia = Counter(_dia(l["fecha"]) for l in nuevos)
    serie = [dict(dia=d, etiqueta=_fecha_corta(d), n=len(por_dia.get(d, ())), escaneos=escaneos_dia.get(d, 0))
             for d in dias_]

    # De dónde llegan
    grupos: dict = defaultdict(lambda: dict(visitantes=set(), sesiones=set()))
    for v in personas:
        g = grupos[etiqueta(v["fuente"], v["medio"])]
        g["visitantes"].add(v["visitante"])
        g["sesiones"].add(v["sesion"])
    origenes = Counter(l["origen"] or "Sin dato" for l in nuevos)
    fuentes = sorted(([dict(nombre=k, visitantes=len(g["visitantes"]), visitas=len(g["sesiones"]),
                            escaneos=origenes.get(k, 0), conversion=_pct(origenes.get(k, 0), len(g["visitantes"])))
                       for k, g in grupos.items()]), key=lambda f: (-f["visitantes"], f["nombre"]))

    campanas_: dict = defaultdict(set)
    for v in personas:
        if v["utm_campaign"]:
            campanas_[(v["utm_campaign"], etiqueta(v["fuente"], v["medio"]))].add(v["visitante"])
    campanas = sorted(([dict(nombre=c, fuente=f, visitantes=len(s),
                             escaneos=sum(1 for l in nuevos if l["visitante"] in s))
                        for (c, f), s in campanas_.items()]), key=lambda c: -c["visitantes"])

    # Páginas, clics y hasta dónde bajan
    paginas_: dict = defaultdict(lambda: dict(vistas=0, visitantes=set()))
    for v in personas:
        p = paginas_[ruta_comun(v["ruta"])]
        p["vistas"] += 1
        p["visitantes"].add(v["visitante"])
    paginas = sorted(([dict(nombre=PAGINAS.get(r, r), ruta=r, vistas=p["vistas"], visitantes=len(p["visitantes"]))
                       for r, p in paginas_.items()]), key=lambda p: -p["vistas"])

    clics_: dict = defaultdict(lambda: dict(clics=0, visitantes=set(), destinos=Counter()))
    for e in eventos:
        if e["tipo"] == "clic":
            ruta = ruta_comun(e["ruta"])
            c = clics_[(e["objetivo"] or "(sin texto)", PAGINAS.get(ruta, ruta))]
            c["clics"] += 1
            c["visitantes"].add(e["visitante"])
            if e["destino"]:
                c["destinos"][ruta_comun(e["destino"])] += 1
    clics = sorted(([dict(objetivo=o, pagina=p, clics=c["clics"], visitantes=len(c["visitantes"]),
                          destino=c["destinos"].most_common(1)[0][0] if c["destinos"] else "")
                     for (o, p), c in clics_.items()]), key=lambda c: (-c["clics"], c["objetivo"]))[:30]

    en_inicio = {v["visitante"] for v in personas if v["ruta"] == "/"}
    vieron: dict = defaultdict(set)
    for e in eventos:
        if e["tipo"] == "seccion" and e["ruta"] == "/":
            vieron[e["objetivo"]].add(e["visitante"])
    secciones = [dict(nombre=n, visitantes=len(vieron.get(i, ())), pct=_pct(len(vieron.get(i, ())), len(en_inicio)),
                      ancho=round(100 * len(vieron.get(i, ())) / len(en_inicio)) if en_inicio else 0)
                 for i, n in SECCIONES]

    # Quiénes son (cada visitante cuenta una vez, con su primer dato)
    primero: dict = {}
    for v in personas:
        primero.setdefault(v["visitante"], v)

    def reparto(campo, legible=lambda x: x or "Sin dato"):
        cuenta = Counter(legible(v[campo]) for v in primero.values())
        return [dict(nombre=k, n=n, pct=_pct(n, total)) for k, n in cuenta.most_common(8)]

    # Bots y agentes de IA
    bots_: dict = defaultdict(lambda: dict(visitas=0, ultima="", rutas=Counter(), tipo=""))
    for b in bots:
        g = bots_[b["fuente"]]
        g["visitas"] += 1
        g["ultima"] = b["fecha"]
        g["tipo"] = b["medio"]
        g["rutas"][b["ruta"]] += 1
    lista_bots = sorted(([dict(nombre=n, tipo=g["tipo"], visitas=g["visitas"], ultima=_hora_mx(g["ultima"]),
                               rutas=", ".join(r for r, _ in g["rutas"].most_common(3)))
                          for n, g in bots_.items()]), key=lambda b: (b["tipo"] != "IA", -b["visitas"]))

    # Últimas visitas, con nombre cuando la persona ya escaneó
    por_sesion: dict = defaultdict(list)
    for v in personas:
        por_sesion[v["sesion"]].append(v)
    clics_sesion = Counter(e["sesion"] for e in eventos if e["tipo"] == "clic")
    escaneo_sesion = {e["sesion"] for e in eventos if e["tipo"] == "escaneo" and e["objetivo"] == "ok"}
    recientes = []
    for s, filas in sorted(por_sesion.items(), key=lambda kv: kv[1][0]["fecha"], reverse=True)[:40]:
        p = filas[0]
        lead = por_visitante.get(p["visitante"])
        minutos = (datos.a_fecha(filas[-1]["fecha"]) - datos.a_fecha(p["fecha"])).total_seconds() / 60
        recientes.append(dict(
            inicio=_hora_mx(p["fecha"]), quien=f"{lead['nombre']} · {lead['tienda']}" if lead else None,
            folio=lead["folio"] if lead else None, anonimo=(p["visitante"] or "")[:6],
            fuente=etiqueta(p["fuente"], p["medio"]), equipo=f"{p['dispositivo']} · {p['navegador']}",
            zona=zona_legible(p["zona"]), paginas=len(filas), clics=clics_sesion.get(s, 0),
            minutos=round(minutos), escaneo=s in escaneo_sesion))

    fallidos = Counter(e["objetivo"] for e in eventos if e["tipo"] == "escaneo" and e["objetivo"] != "ok")
    sesiones_de: dict = defaultdict(set)
    for v in personas:
        sesiones_de[v["visitante"]].add(v["sesion"])
    vuelven = sum(1 for s in sesiones_de.values() if len(s) > 1)
    return dict(
        dias=dias, total=total, visitas=len(sesiones), paginas_vistas=len(personas), escaneos=len(nuevos),
        conversion=_pct(len(nuevos), total), pagos=len(pagos), agenda=len(agenda), vuelven=vuelven,
        hay_datos=bool(personas or bots), embudo=embudo_, formulario=formulario, hay_formulario=bool(por_paso),
        detalles=detalles, permanencia=permanencia, hay_permanencia=bool(por_marca),
        serie=serie, fuentes=fuentes, campanas=campanas,
        paginas=paginas, clics=clics, secciones=secciones, en_inicio=len(en_inicio),
        dispositivos=reparto("dispositivo"), navegadores=reparto("navegador"), sistemas=reparto("sistema"),
        zonas=reparto("zona", zona_legible), bots=lista_bots, bots_total=len(bots),
        bots_ia=sum(b["visitas"] for b in lista_bots if b["tipo"] == "IA"), recientes=recientes,
        fallidos=fallidos.most_common(8),
    )


def grafica(serie: list[dict], ancho: int = 960, alto: int = 200) -> dict:
    """Geometría de la gráfica de barras (una serie: visitantes por día)."""
    izq, arriba, abajo = 34, 24, 26
    alto_util = alto - arriba - abajo
    base = arriba + alto_util
    maximo = max([d["n"] for d in serie] + [1])
    paso = max(1, -(-maximo // 4))  # 4 rayas como mucho
    techo = paso * -(-maximo // paso)
    ranura = (ancho - izq) / max(len(serie), 1)
    grueso = max(2.0, min(28.0, ranura * 0.68))
    cada = max(1, -(-len(serie) // 10))
    i_max = max(range(len(serie)), key=lambda i: (serie[i]["n"], i)) if serie else 0
    barras = []
    for i, d in enumerate(serie):
        x = izq + ranura * i + (ranura - grueso) / 2
        h = alto_util * d["n"] / techo
        y = base - h
        r = min(4.0, grueso / 2, h)
        camino = (f"M{x:.1f},{base} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} H{x + grueso - r:.1f} "
                  f"Q{x + grueso:.1f},{y:.1f} {x + grueso:.1f},{y + r:.1f} V{base} Z") if h > 0 else ""
        ultimo = i == len(serie) - 1
        barras.append(dict(
            camino=camino, x=x, centro=x + grueso / 2, y=y, ranura_x=izq + ranura * i, ranura=ranura,
            n=d["n"], titulo=f"{d['etiqueta']}: {d['n']} visitante{'s' if d['n'] != 1 else ''}"
                             f" · {d['escaneos']} escaneo{'s' if d['escaneos'] != 1 else ''}",
            etiqueta_x=d["etiqueta"] if (len(serie) - 1 - i) % cada == 0 else "",
            valor=str(d["n"]) if d["n"] and (i == i_max or ultimo) else "",
        ))
    rayas = [dict(y=base - alto_util * k / techo, valor=k) for k in range(0, techo + 1, paso)]
    return dict(ancho=ancho, alto=alto, izq=izq, base=base, barras=barras, rayas=rayas)
