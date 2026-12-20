"""El embudo de Al Cien después del escaneo: correos, recordatorios, pago y entrega del reporte.

  1. Escaneo gratis   → correo al cliente con su puntaje + aviso al dueño.
  2. Reporte completo → el cliente paga (Stripe) y le llega por correo; aviso al dueño.
  3. Llamada          → el gancho grande: agenda en Google Calendar para implementar.

Recordatorios automáticos (se revisan cada 5 minutos, nunca se mandan dos veces):
  - 24 h sin pagar:          "tu reporte completo ya está listo".
  - 72 h sin pagar ni agendar: "¿te ayudamos a subir tu puntaje?" (empuja la llamada).
  - 48 h después de pagar, sin agendar: "¿implementamos las mejoras?".
  Nadie recibe recordatorios si se dio de baja. Los recordatorios de la sesión agendada los manda Google Calendar.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import correos
import datos
from escaner_agentico import marca
from escaner_agentico.reporte import CTA_LLAMADA, CTA_LLAMADA_CORTO, _color, _fondo, a_json

log = logging.getLogger("alcien")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)


def _entero(valor: str | None, defecto: int | None) -> int | None:
    try:
        return int(str(valor).replace("$", "").replace(",", "").strip())
    except (TypeError, ValueError):
        return defecto


class Config:
    """Se lee del entorno al arrancar. Las pruebas cambian atributos directamente."""

    def __init__(self, e=os.environ):
        self.marca = e.get("ESCANER_MARCA", "Tu marca")
        self.contacto = e.get("ESCANER_CONTACTO", "")              # liga de WhatsApp
        self.cta = e.get("ESCANER_CTA") or None
        self.aviso = e.get("ESCANER_AVISO_PRIVACIDAD", "/privacidad")
        self.responsable = e.get("ESCANER_RESPONSABLE", "")
        self.correo_privacidad = e.get("ESCANER_CORREO_PRIVACIDAD", "")
        self.admin_clave = e.get("ESCANER_ADMIN_CLAVE", "")
        self.leads = Path(e.get("ESCANER_LEADS", "leads.csv"))    # la base y los reportes viven junto a este archivo
        # 30 por hora: en celular (Telcel, AT&T) mucha gente sale a internet con la misma IP
        self.limite_hora = _entero(e.get("ESCANER_LIMITE_HORA"), 30)
        # Una misma tienda: cuántas veces al día se escanea (la quinta vez ya no aporta nada nuevo).
        self.limite_tienda_dia = _entero(e.get("ESCANER_LIMITE_TIENDA_DIA"), 3)
        # Un mismo correo: cuántas tiendas distintas en 30 días (quien maneja varias tiendas, hasta 3).
        self.tiendas_por_correo = _entero(e.get("ESCANER_TIENDAS_POR_CORREO"), 3)
        # Correos sin estos dos topes (el del dueño, para probar), separados por comas.
        self.sin_limite = {c.strip().lower() for c in e.get("ESCANER_SIN_LIMITE", "").split(",") if c.strip()}
        self.simultaneos = max(1, _entero(e.get("ESCANER_SIMULTANEOS"), 4) or 1)  # escaneos a la vez por proceso
        self.correo_seguridad = e.get("ESCANER_CORREO_SEGURIDAD", "").strip()   # para /.well-known/security.txt
        self.permitir_local = e.get("ESCANER_PERMITIR_LOCAL") == "1"
        self.url_publica = e.get("ESCANER_URL_PUBLICA", "").rstrip("/")
        self.agenda_url = e.get("ESCANER_AGENDA_URL", "")         # página de citas de Google Calendar
        self.precio = _entero(e.get("ESCANER_PRECIO"), 199)       # pesos
        antes = _entero(e.get("ESCANER_PRECIO_ANTES"), 225)
        self.precio_antes = antes if antes and antes > self.precio else None
        # Un precio "de antes" solo se muestra con la fecha en que termina la oferta (Profeco, arts. 32 y 48).
        self.precio_hasta = e.get("ESCANER_PRECIO_HASTA", "").strip()        # "31 de enero de 2027"
        # Quién vende (Profeco, art. 76 Bis): sale en el pie, en /carrito, en /terminos y en los datos estructurados.
        self.domicilio = e.get("ESCANER_DOMICILIO", "").strip()     # calle y número, colonia, CP, ciudad, estado
        self.ciudad = e.get("ESCANER_CIUDAD", "").strip()           # "Ciudad de México" (para el pie)
        self.correo = e.get("ESCANER_CORREO", "").strip()           # hola@ del dominio, solo cuando ya recibe
        self.correo_facturas = e.get("ESCANER_CORREO_FACTURAS", "").strip()
        self.instagram = e.get("ESCANER_INSTAGRAM", "").strip()     # liga https del perfil
        self.perfiles = [p.strip() for p in e.get("ESCANER_PERFILES", "").split(",") if p.strip()]  # otras ligas https
        # "Quién está detrás" en la landing y en /ig: sale solo si hay nombre. Nada inventado.
        self.fundador = e.get("ESCANER_FUNDADOR", "").strip()            # "David Razo"
        self.fundador_bio = e.get("ESCANER_FUNDADOR_BIO", "").strip()    # una o dos líneas de experiencia
        self.fundador_foto = e.get("ESCANER_FUNDADOR_FOTO", "").strip()  # URL https de la foto (cuadrada)
        self.fundador_liga = e.get("ESCANER_FUNDADOR_LIGA", "").strip()  # LinkedIn u otra liga https
        self.tablero_precio = _entero(e.get("ESCANER_TABLERO_PRECIO"), 1000)   # Tablero guiado, pesos con IVA
        self.tablero_dias = _entero(e.get("ESCANER_TABLERO_DIAS"), 30)         # días de acompañamiento
        self.asincrono = True                                     # en pruebas: False (manda en el mismo hilo)
        self.intervalo = 300                                      # segundos entre revisiones de recordatorios

    @property
    def carpeta(self) -> Path:
        return self.leads.parent

    @property
    def reportes(self) -> Path:
        return self.carpeta / "reportes"


cfg = Config()



# ---------- base de datos ----------

_bases: dict[Path, datos.Base] = {}
_candado_bd = threading.Lock()


def bd() -> datos.Base:
    ruta = cfg.carpeta / "alcien.db"
    with _candado_bd:
        if ruta not in _bases:
            base = datos.Base(ruta)
            if cfg.leads.suffix == ".csv":
                n = base.importar_csv(cfg.leads)
                if n:
                    log.info("importados %d contactos del CSV anterior", n)
            _bases[ruta] = base
        return _bases[ruta]


# ---------- precios y ligas ----------

def pesos(n: int | None) -> str | None:
    return f"${n:,}" if n else None


def precio_txt() -> str:
    return pesos(cfg.precio)


def precio_antes_txt() -> str | None:
    """El precio tachado, solo si la oferta tiene fecha de término."""
    return pesos(cfg.precio_antes) if cfg.precio_hasta else None


def telefono() -> str | None:
    """El número de la liga de WhatsApp, escrito para personas: +52 55 1234 5678."""
    m = re.match(r"https://(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\d{12})\b", cfg.contacto)
    if not m or not m.group(1).startswith("52"):
        return None
    d = m.group(1)
    return f"+52 {d[2:4]} {d[4:8]} {d[8:]}"


def vendedor() -> dict:
    """Quién vende, con lo que ya hay configurado. Lo que falta no sale: nunca se publica un corchete."""
    nombre = cfg.fundador or cfg.responsable
    return {"nombre": nombre, "domicilio": cfg.domicilio, "ciudad": cfg.ciudad, "correo": cfg.correo,
            "correo_facturas": cfg.correo_facturas or cfg.correo, "telefono": telefono(),
            "whatsapp": cfg.contacto if cfg.contacto.startswith("https://") else "",
            "instagram": cfg.instagram if cfg.instagram.startswith("https://") else ""}


def url_base() -> str:
    if cfg.url_publica:
        return cfg.url_publica
    try:
        from flask import has_request_context, request
        if has_request_context():
            return request.url_root.rstrip("/")
    except ImportError:
        pass
    return ""


def liga(lead: dict, ruta: str) -> str:
    """Liga personal del cliente (resultado, pagar, reporte, agenda, baja), con su token."""
    return f"{url_base()}/{ruta}/{lead['folio']}?t={lead['token']}"


def whatsapp(mensaje: str) -> str:
    """Liga de contacto; si es de WhatsApp, con el mensaje ya escrito."""
    c = cfg.contacto
    if c.startswith(("https://wa.me/", "https://api.whatsapp.com/")):
        return f"{c}{'&' if '?' in c else '?'}text={quote(mensaje)}"
    return c


def destino_agenda(lead: dict) -> str:
    """A dónde manda "Agenda una llamada": Google Calendar si está configurado; si no, WhatsApp."""
    if cfg.agenda_url:
        return cfg.agenda_url
    return whatsapp(f"Hola, quiero agendar una llamada para implementar las mejoras en {lead['tienda']} "
                    f"(folio {lead['folio']}).")


def nombre_corto(lead: dict) -> str:
    return (lead.get("nombre") or "").split(" ")[0] or "Hola"


# ---------- archivos de reportes ----------

def ruta_reporte(folio: str, tipo: str = "completo") -> Path:
    return cfg.reportes / (f"{folio}.html" if tipo == "completo" else f"{folio}-{tipo}.html")


def guardar_reporte(folio: str, html: str, tipo: str = "completo") -> None:
    cfg.reportes.mkdir(parents=True, exist_ok=True)
    ruta_reporte(folio, tipo).write_text(html, encoding="utf-8")


def ruta_escaneo(folio: str) -> Path:
    return cfg.reportes / f"{folio}-escaneo.json"


def guardar_escaneo(folio: str, resultado) -> None:
    """El resultado completo del escaneo (las 18 revisiones con su hallazgo), para que el tablero lo lea sin volver
    a escanear la tienda."""
    cfg.reportes.mkdir(parents=True, exist_ok=True)
    ruta_escaneo(folio).write_text(a_json(resultado), encoding="utf-8")


def leer_escaneo(folio: str) -> dict | None:
    archivo = ruta_escaneo(folio)
    try:
        return json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None
    except ValueError:
        log.error("el escaneo guardado del folio %s no se pudo leer", folio)
        return None


# ---------- correos ----------

def _boton(etiqueta: str, destino: str, principal: bool = False) -> dict:
    return {"etiqueta": etiqueta, "liga": destino, "principal": principal}


def _identidad() -> dict:
    """Logo, sitio y contacto para el encabezado y el pie de los correos."""
    base = url_base()
    return dict(logo_url=f"{base}{marca.LOGO_CORREO}" if base.startswith("https://") else None,
                sitio=base or None, contacto=cfg.contacto if cfg.contacto.startswith("https://") else None)


def correo_de_contacto() -> str:
    """A dónde escribe el cliente: la cuenta que manda si es del dominio de la marca (david@), si no ESCANER_CORREO."""
    dominio = cfg.correo.rpartition("@")[2].lower()
    if dominio and correos.REMITENTE.lower().endswith("@" + dominio):
        return correos.REMITENTE
    return cfg.correo


def _carta() -> dict:
    """Despedida de persona a persona al final de cada correo al cliente."""
    correo, whatsapp = correo_de_contacto(), cfg.contacto if cfg.contacto.startswith("https://") else ""
    canales = " o ".join(x for x in ("contesta este correo" if correo else "", "escríbeme por WhatsApp" if whatsapp
                                     else "") if x)
    parrafos = [f"Gracias por darte el tiempo de revisar tu tienda con nosotros. {cfg.marca} es una herramienta "
                "nueva y la mejoramos cada semana con lo que nos cuentan quienes la usan."]
    if canales:
        parrafos.append(f"Si tienes un comentario, una duda o una queja, {canales}. Lo leo yo y te contesto "
                        "personalmente.")
    parrafos.append("Queremos que cualquier comercio, chico o grande, pueda venderle a la gente que ya compra con "
                    "ayuda de la inteligencia artificial. Para eso estamos, y nos da gusto que tu tienda sea parte.")
    return {"carta": True, "parrafos": parrafos, "correo": correo or None,
            "whatsapp": whatsapp or None, "telefono": telefono()}


def _al_cliente(lead: dict, asunto: str, titulo: str, secciones: list[dict], con_puntaje: bool = False,
                adjuntos=None, con_baja: bool = True, preheader: str | None = None) -> None:
    secciones = [*secciones, _carta()]
    pie = [f"Folio {lead['folio']} · {lead['tienda']}",
           f"Recibes este correo porque escaneaste tu tienda en {cfg.marca}."]
    baja = liga(lead, "baja") if con_baja else None
    puntaje = lead.get("puntaje") if con_puntaje else None
    contexto = dict(marca=cfg.marca, titulo=titulo, secciones=secciones, pie=pie, baja=baja,
                    puntaje=puntaje, nivel=lead.get("nivel"), color=_color(puntaje), fondo=_fondo(puntaje),
                    precio=precio_txt(), precio_antes=precio_antes_txt(), precio_hasta=cfg.precio_hasta,
                    preheader=preheader, **_identidad())
    texto = correos.texto_plano(titulo, secciones, pie, puntaje=puntaje, nivel=lead.get("nivel"),
                                precio=precio_txt(), precio_antes=precio_antes_txt(), precio_hasta=cfg.precio_hasta,
                                baja=baja)
    correos.enviar(lead["correo"], asunto, texto, correos.html_correo(**contexto), marca=cfg.marca,
                   responder_a=correo_de_contacto() or correos.AVISOS or None, adjuntos=adjuntos)


def _al_dueno(asunto: str, titulo: str, lineas: list[str], botones: list[dict], responder_a: str | None) -> None:
    if not correos.AVISOS:
        return
    secciones = [{"parrafos": lineas, "botones": botones}]
    texto = correos.texto_plano(titulo, secciones, ["Aviso automático de tu escáner."])
    html = correos.html_correo(marca=cfg.marca, titulo=titulo, secciones=secciones,
                               pie=["Aviso automático de tu escáner."], baja=None, puntaje=None, **_identidad())
    correos.enviar(correos.AVISOS, asunto, texto, html, marca=cfg.marca, responder_a=responder_a)


def _seccion_reporte(lead: dict, principal: bool = True) -> dict:
    return {"titulo": "¿Deseas recibir el reporte completo?",
            "parrafos": ["Estar listo para lo que viene empieza por saber qué te falta. El reporte completo te "
                         "detalla las tres prioridades, las 18 revisiones y las solicitudes HTTP con identificadores de rastreadores "
                         "de IA que el sitio permitió leer.",
                         "Te llega a tu correo en cuanto pagas."],
            "precio": True,
            "botones": [_boton("Quiero mi reporte completo", liga(lead, "pagar"), principal)]}


def _seccion_llamada(lead: dict, principal: bool = False) -> dict:
    return {"titulo": "¿Quieres profundizar el diagnóstico o implementar mejoras?", "parrafos": [cfg.cta or CTA_LLAMADA_CORTO],
            "botones": [_boton("Agenda una llamada", liga(lead, "agenda"), principal)], "oscura": True}


def correo_puntaje(lead: dict) -> None:
    _al_cliente(
        lead, f"Tu puntaje: {lead['puntaje']}/100 · {lead['tienda']}",
        f"{nombre_corto(lead)}, este es el puntaje de {lead['tienda']}",
        [{"parrafos": ["Este puntaje resume señales técnicas observables de acceso, catálogo, confianza e información "
                       "relacionada con la compra. No mide si ChatGPT, Gemini o Perplexity recomendarán tu tienda "
                       "ni prueba una compra real."],
          "botones": [_boton("Ver mi puntaje en línea", liga(lead, "resultado"))]},
         {"valor": "completo"}, _seccion_reporte(lead), _seccion_llamada(lead)],
        con_puntaje=True,
        preheader=f"{lead['tienda']} obtuvo {lead['puntaje']}/100 en las revisiones técnicas. Consulta qué se pudo evaluar y qué conviene revisar.")


def correo_reporte(lead: dict) -> None:
    archivo = ruta_reporte(lead["folio"])
    adjuntos = [(f"reporte-completo-{lead['folio']}.html", archivo.read_bytes(), "text/html")] if archivo.exists() else None
    _al_cliente(
        lead, f"Tu reporte completo de {lead['tienda']}",
        f"Gracias, {nombre_corto(lead)}. Aquí está tu reporte completo",
        [{"parrafos": [f"Recibimos tu pago de {precio_txt()} MXN. Folio de tu compra: {lead['folio']}.",
                       "Ábrelo con el botón o con el archivo adjunto (se abre en tu navegador).",
                       "Empieza por las tres prioridades: son las que más puntos te suman."],
          "botones": [_boton("Ver mi reporte completo", liga(lead, "reporte"), True)]},
         _seccion_llamada(lead)],
        con_puntaje=True, adjuntos=adjuntos, con_baja=False)


def correo_recordatorio1(lead: dict) -> None:
    dias = max((datetime.now(timezone.utc) - datos.a_fecha(lead["fecha"])).days, 1)
    cuando = "Ayer" if dias == 1 else f"Hace {dias} días"
    _al_cliente(
        lead, f"Tu reporte completo de {lead['tienda']} ya está listo",
        f"{nombre_corto(lead)}, tu reporte completo te espera",
        [{"parrafos": [f"{cuando} escaneamos {lead['tienda']} y sacó {lead['puntaje']} de 100.",
                       "Ya está listo tu reporte automatizado: detalla las 18 revisiones, la cobertura del análisis y las prioridades "
                       "técnicas que conviene revisar. Te llega a tu correo en cuanto pagas."],
          "precio": True,
          "botones": [_boton("Quiero mi reporte completo", liga(lead, "pagar"), True)]},
         {"valor": "breve"}, _seccion_llamada(lead)])


def correo_recordatorio2(lead: dict) -> None:
    _al_cliente(
        lead, f"¿Quieres mejorar las señales técnicas de {lead['tienda']}?",
        f"{nombre_corto(lead)}, ¿te ayudamos con {lead['tienda']}?",
        [{"parrafos": [f"{lead['tienda']} obtuvo {lead['puntaje']}/100 en las revisiones técnicas disponibles. "
                       "El resultado ayuda a priorizar mejoras del sitio; no predice si un asistente recomendará "
                       "la tienda ni confirma que un agente pueda comprar.",
                       cfg.cta or CTA_LLAMADA],
          "botones": [_boton("Agenda una llamada", liga(lead, "agenda"), True)]},
         {"titulo": "¿Prefieres hacerlo tú?",
          "parrafos": ["El reporte completo te dice qué arreglar primero."], "precio": True,
          "botones": [_boton("Quiero mi reporte completo", liga(lead, "pagar"))]}])


def correo_seguimiento(lead: dict) -> None:
    _al_cliente(
        lead, f"¿Implementamos las mejoras de {lead['tienda']}?",
        f"{nombre_corto(lead)}, ¿pudiste revisar tu reporte?",
        [{"parrafos": ["Hace un par de días te mandamos el reporte completo de " + lead["tienda"] + ".",
                       "Aicien Audit puede profundizar en los hallazgos y priorizar los cambios. Si necesitas implementación, "
                       "Aicien Connect se define por proyecto. Agenda una llamada para acordar el alcance, "
                       "los tiempos y los costos."],
          "botones": [_boton("Agenda una llamada", liga(lead, "agenda"), True),
                      _boton("Ver mi reporte completo", liga(lead, "reporte"))]}])


def aviso_escaneo(lead: dict) -> None:
    competidor = (f"Competidor: {lead['competidor']} ({lead['puntaje_competidor']}/100)"
                  if lead.get("competidor") else "Sin competidor")
    _al_dueno(
        f"Nuevo escaneo: {lead['tienda']} · {lead['puntaje']}/100 · {lead['nombre']}",
        f"Nuevo escaneo de {lead['tienda']}",
        [f"{lead['nombre']} · {lead['correo']}" + (f" · WhatsApp {lead['whatsapp']}" if lead.get("whatsapp") else ""),
         f"{lead['url']} · {lead['puntaje']}/100 · {lead['nivel']}", competidor, f"Folio {lead['folio']}",
         "Responde este correo para escribirle directo."],
        [_boton("Abrir el panel", f"{url_base()}/admin", True),
         _boton("Ver su reporte completo", f"{url_base()}/admin/reportes/{lead['folio']}")],
        responder_a=lead.get("correo"))


def aviso_pago(lead: dict) -> None:
    _al_dueno(
        f"Pagado: {lead['tienda']} · folio {lead['folio']} · {precio_txt()}",
        f"{lead['nombre']} compró su reporte completo",
        [f"{lead['tienda']} · {lead['puntaje']}/100 · folio {lead['folio']}",
         f"Pago: {lead.get('pago_origen') or '—'}. El reporte ya se le mandó (o se reintenta solo).",
         "Es buen momento para escribirle y ofrecer la implementación."],
        [_boton("Abrir el panel", f"{url_base()}/admin", True)],
        responder_a=lead.get("correo"))


ENVIOS = {
    "correo_puntaje_en": correo_puntaje,
    "aviso_dueno_en": aviso_escaneo,
    "correo_reporte_en": correo_reporte,
    "aviso_pago_en": aviso_pago,
    "recordatorio1_en": correo_recordatorio1,
    "recordatorio2_en": correo_recordatorio2,
    "seguimiento_en": correo_seguimiento,
}


def enviar(folio: str, campo: str) -> bool:
    """Manda el correo de `campo` una sola vez (lo reclama primero). Si falla, lo suelta para reintentar."""
    if not correos.configurado():
        return False
    base = bd()
    if not base.reclamar(folio, campo):
        return False
    lead = base.obtener(folio)
    try:
        ENVIOS[campo](lead)
    except Exception:
        base.soltar(folio, campo)
        log.exception("no se pudo mandar %s del folio %s", campo, folio)
        return False
    log.info("correo %s mandado (folio %s)", campo, folio)
    return True


def despachar(folio: str, *campos: str) -> None:
    """Manda en segundo plano para no hacer esperar al visitante."""
    def trabajo():
        for campo in campos:
            enviar(folio, campo)
    if cfg.asincrono:
        threading.Thread(target=trabajo, daemon=True).start()
    else:
        trabajo()


def registrar_pago(folio: str, origen: str, sesion: str | None = None) -> bool:
    """Marca pagado (una vez) y manda el reporte al cliente y el aviso al dueño."""
    nuevo = bd().marcar_pagado(folio, origen, sesion)
    if nuevo:
        log.info("pago registrado folio %s (%s)", folio, origen)
    despachar(folio, "correo_reporte_en", "aviso_pago_en")
    return nuevo


# ---------- recordatorios ----------

def pendientes(lead: dict, ahora: datetime) -> list[str]:
    """Qué correos le tocan hoy a este contacto."""
    if not lead.get("correo"):
        return []
    fecha = datos.a_fecha(lead["fecha"])
    edad = ahora - fecha
    pagado = datos.a_fecha(lead["pagado_en"]) if lead.get("pagado_en") else None
    baja = bool(lead.get("baja_en"))
    toca = []
    # Reintentos de lo que debió salir al momento
    if not lead["correo_puntaje_en"] and edad < timedelta(hours=2) and not baja:
        toca.append("correo_puntaje_en")
    if not lead["aviso_dueno_en"] and edad < timedelta(days=1):
        toca.append("aviso_dueno_en")
    if pagado:
        if not lead["correo_reporte_en"] and ahora - pagado < timedelta(days=7):
            toca.append("correo_reporte_en")
        if not lead["aviso_pago_en"] and ahora - pagado < timedelta(days=7):
            toca.append("aviso_pago_en")
        if (not baja and not lead["seguimiento_en"] and not lead["agenda_clic_en"]
                and timedelta(hours=48) <= ahora - pagado < timedelta(days=14)):
            toca.append("seguimiento_en")
        return toca
    if baja:
        return toca
    if not lead["recordatorio1_en"] and timedelta(hours=24) <= edad < timedelta(days=7):
        toca.append("recordatorio1_en")
    if (lead["recordatorio1_en"] and not lead["recordatorio2_en"] and not lead["agenda_clic_en"]
            and timedelta(hours=72) <= edad < timedelta(days=10)):
        toca.append("recordatorio2_en")
    return toca


def procesar(ahora: datetime | None = None) -> int:
    """Revisa todos los contactos y manda lo que toque. Devuelve cuántos correos salieron."""
    if not correos.configurado():
        return 0
    ahora = ahora or datetime.now(timezone.utc)
    mandados = 0
    leads = bd().todos()
    # Un solo seguimiento por correo y tienda en 30 días, aunque haya pagado la misma tienda varias veces.
    seguidos = {_clave_seguimiento(l) for l in leads
                if l.get("seguimiento_en") and _reciente(l["seguimiento_en"], ahora, timedelta(days=30))}
    for lead in leads:
        for campo in pendientes(lead, ahora):
            if campo == "seguimiento_en":
                if _clave_seguimiento(lead) in seguidos:
                    continue
                if enviar(lead["folio"], campo):
                    seguidos.add(_clave_seguimiento(lead))
                    mandados += 1
                continue
            mandados += enviar(lead["folio"], campo)
    return mandados


def _clave_seguimiento(lead: dict) -> tuple[str, str]:
    return ((lead.get("correo") or "").strip().lower(), (lead.get("tienda") or "").strip().lower())


def _reciente(cuando: str, ahora: datetime, ventana: timedelta) -> bool:
    try:
        return ahora - datos.a_fecha(cuando) < ventana
    except (TypeError, ValueError):
        return True  # una marca que no se entiende cuenta como enviada: mejor no repetir


_hilo: threading.Thread | None = None


def _espera() -> float:
    """Segundos hasta la siguiente revisión, sin pasarse de la hora del reporte diario: así sale en punto."""
    try:
        import redes
        return max(1.0, min(float(cfg.intervalo), redes.segundos_para_reporte() + 0.5))
    except Exception:  # noqa: BLE001
        return float(cfg.intervalo)


def iniciar_tareas() -> None:
    """Arranca el revisor de recordatorios (lo llama gunicorn en cada proceso; un candado evita que choquen)."""
    global _hilo
    if _hilo and _hilo.is_alive():
        return

    def ciclo():
        time.sleep(20)
        while True:
            try:
                cfg.carpeta.mkdir(parents=True, exist_ok=True)
                with open(cfg.carpeta / ".tareas.lock", "w") as candado:
                    try:
                        fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        pass  # otro proceso está revisando
                    else:
                        try:  # primero el reporte de las 9:00, para que salga en punto; luego Meta cada 10 min
                            import redes
                            redes.tal_vez_reporte(bd())
                            redes.tal_vez_sincronizar(bd())
                        except Exception:
                            log.exception("falló la lectura de redes o el reporte diario")
                        n = procesar()
                        if n:
                            log.info("recordatorios: %d correos", n)
            except Exception:
                log.exception("falló la revisión de recordatorios")
            time.sleep(_espera())

    _hilo = threading.Thread(target=ciclo, daemon=True, name="recordatorios")
    _hilo.start()
