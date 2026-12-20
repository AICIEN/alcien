"""Correos de Al Cien por SMTP (Gmail con contraseña de aplicación).

Variables de entorno:
  ESCANER_SMTP_USUARIO   Cuenta de servicio que inicia sesión (configurada fuera del repositorio).
  ESCANER_SMTP_REMITENTE Dirección remitente visible para el cliente, si es distinta (alias configurado fuera del repositorio).
  ESCANER_SMTP_CLAVE     Contraseña de aplicación de Google (16 letras). La pone el dueño en Railway; nunca en el código.
  ESCANER_SMTP_HOST      smtp.gmail.com por defecto.  ESCANER_SMTP_PUERTO  465 (SSL) por defecto.
  ESCANER_CORREO_AVISOS  A quién avisar de cada escaneo y cada pago (por defecto, la misma cuenta que manda).
  ESCANER_CORREO_REPORTE A quién mandar el reporte diario, separados por coma (por defecto, los avisos y la cuenta que
                         manda). A la cuenta que manda se le deja en su bandeja de entrada por IMAP: Gmail esconde en
                         Enviados lo que una cuenta se manda a sí misma por SMTP.
"""

from __future__ import annotations

import email.policy
import imaplib
import logging
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from escaner_agentico import marca, mercado

HOST = os.environ.get("ESCANER_SMTP_HOST", "smtp.gmail.com")
PUERTO = int(os.environ.get("ESCANER_SMTP_PUERTO", "465"))
USUARIO = os.environ.get("ESCANER_SMTP_USUARIO", "")
CLAVE = os.environ.get("ESCANER_SMTP_CLAVE", "").replace(" ", "")  # Google la muestra en grupos de 4
AVISOS = os.environ.get("ESCANER_CORREO_AVISOS", "") or USUARIO
# Dirección que ve el cliente; puede ser un alias de la cuenta que inicia sesión (hola@ de david@).
REMITENTE = os.environ.get("ESCANER_SMTP_REMITENTE", "").strip() or USUARIO
IMAP = os.environ.get("ESCANER_IMAP_HOST", "imap.gmail.com")
log = logging.getLogger("alcien.correos")

_entorno = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "escaner_agentico" / "plantillas"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True, lstrip_blocks=True,
)
marca.registrar(_entorno)


class CorreoNoConfigurado(RuntimeError):
    pass


def configurado() -> bool:
    return bool(USUARIO and CLAVE)


# Con la política normal, un asunto largo con acentos se pliega justo antes de la palabra codificada y al leerlo
# queda un espacio doble («0  órdenes»). El cuerpo se arma con la política normal (se codifica como siempre) y el
# mensaje se manda con una que no pliega encabezados de menos de 998 caracteres, el máximo del estándar.
_SIN_PLEGAR = email.policy.default.clone(max_line_length=998)


def _mensaje(para: str, asunto: str, texto: str, html: str | None = None, marca: str = "Al Cien",
             responder_a: str | None = None, adjuntos: list[tuple[str, bytes, str]] | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((marca, REMITENTE))
    msg["To"] = para
    msg["Subject"] = asunto
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=REMITENTE.split("@")[-1])
    if responder_a:
        msg["Reply-To"] = responder_a
    msg.set_content(texto)
    if html:
        msg.add_alternative(html, subtype="html")
    for nombre, contenido, tipo in adjuntos or []:
        principal, _, secundario = tipo.partition("/")
        msg.add_attachment(contenido, maintype=principal, subtype=secundario, filename=nombre)
    msg.policy = _SIN_PLEGAR
    return msg


def enviar(para: str, asunto: str, texto: str, html: str | None = None, marca: str = "Al Cien",
           responder_a: str | None = None, adjuntos: list[tuple[str, bytes, str]] | None = None) -> None:
    """Manda un correo. Lanza CorreoNoConfigurado si faltan las credenciales, o el error de SMTP si falla."""
    if not configurado():
        raise CorreoNoConfigurado("Faltan ESCANER_SMTP_USUARIO / ESCANER_SMTP_CLAVE.")
    msg = _mensaje(para, asunto, texto, html, marca, responder_a, adjuntos)
    contexto = ssl.create_default_context()
    if PUERTO == 465:
        with smtplib.SMTP_SSL(HOST, PUERTO, context=contexto, timeout=30) as smtp:
            smtp.login(USUARIO, CLAVE)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(HOST, PUERTO, timeout=30) as smtp:
            smtp.starttls(context=contexto)
            smtp.login(USUARIO, CLAVE)
            smtp.send_message(msg)


def es_mi_buzon(direccion: str) -> bool:
    """¿Es la cuenta que manda (o su remitente)? Lo que Gmail recibe de sí misma por SMTP se queda en Enviados."""
    d = (direccion or "").strip().lower()
    return bool(d) and d in {USUARIO.strip().lower(), REMITENTE.strip().lower()}


def a_mi_bandeja(asunto: str, texto: str, html: str | None = None, marca: str = "Al Cien") -> None:
    """Deja el correo sin leer en la bandeja de entrada de la cuenta que manda (IMAP, con la misma contraseña)."""
    if not configurado():
        raise CorreoNoConfigurado("Faltan ESCANER_SMTP_USUARIO / ESCANER_SMTP_CLAVE.")
    msg = _mensaje(USUARIO, asunto, texto, html, marca)
    with imaplib.IMAP4_SSL(IMAP, 993, ssl_context=ssl.create_default_context(), timeout=30) as imap:
        imap.login(USUARIO, CLAVE)
        estado, _ = imap.append("INBOX", None, imaplib.Time2Internaldate(time.time()), msg.as_bytes())
    if estado != "OK":
        raise RuntimeError("Gmail no aceptó el correo en la bandeja de entrada.")


def destinatarios_reporte() -> list[str]:
    """ESCANER_CORREO_REPORTE (separados por coma) o, si no está, los avisos al dueño y la cuenta que manda."""
    lista = [d.strip() for d in os.environ.get("ESCANER_CORREO_REPORTE", "").split(",") if d.strip()]
    return list(dict.fromkeys(lista or [d for d in (AVISOS, USUARIO) if d]))


def repartir(para: list[str], asunto: str, texto: str, html: str | None = None, marca: str = "Al Cien") -> list[str]:
    """El mismo correo a cada dirección por su lado: si una falla, las demás salen. Lanza el error si ninguna sale."""
    hechos, error = [], None
    for d in dict.fromkeys(p.strip() for p in para if p and p.strip()):
        try:
            if es_mi_buzon(d):
                a_mi_bandeja(asunto, texto, html, marca=marca)
            else:
                enviar(d, asunto, texto, html, marca=marca)
            hechos.append(d)
        except Exception as e:  # noqa: BLE001  (una dirección que falla no detiene a las demás)
            log.warning("correo: no se pudo entregar a una de las direcciones (%s)", e.__class__.__name__)
            error = error or e
    if error and not hechos:
        raise error
    return hechos


def html_reporte(**contexto) -> str:
    """El reporte diario de una página (plantilla reporte_diario.html)."""
    return _entorno.get_template("reporte_diario.html").render(**contexto)


def html_correo(**contexto) -> str:
    """Plantilla base: titulo, puntaje/nivel (opcional), secciones [{titulo, parrafos, precio, botones}], pie, baja."""
    return _entorno.get_template("correo.html").render(**contexto)


def _texto_valor(completo: bool) -> list[str]:
    m = mercado.contexto()
    partes = ["POR QUÉ IMPORTA", m["titulo"], ""]
    partes += [p + "\n" for p in (m["analogia"] if completo else m["analogia"][1:])]
    for c in (m["cifras"] if completo else m["cifras"][:1]):
        partes += [f"- {c['cifra']} {c['texto']} ({c['fuente']})"]
    partes.append("")
    if completo:
        partes += [m["grafica_titulo"] + " (miles de millones de pesos, estimación):"]
        partes += [f"  {f['anio']}: {f['etiqueta']} · {f['porcentaje']} del comercio en línea" for f in m["serie"]]
        partes += ["", m["conclusion"], "", m["metodo"], ""]
    return partes


def texto_plano(titulo: str, secciones: list[dict], pie: list[str] | None = None, puntaje=None,
                nivel: str | None = None, precio: str | None = None, precio_antes: str | None = None,
                baja: str | None = None, precio_hasta: str | None = None) -> str:
    """Versión de solo texto del mismo correo (para clientes que no muestran HTML)."""
    partes = [titulo, ""]
    if puntaje is not None:
        partes += [f"Puntaje: {puntaje} de 100" + (f" · {nivel}" if nivel else ""), ""]
    for s in secciones:
        if s.get("valor"):
            partes += _texto_valor(s["valor"] == "completo")
            continue
        if s.get("titulo"):
            partes += [s["titulo"].upper(), ""]
        for p in s.get("parrafos", []):
            partes += [p, ""]
        if s.get("carta"):
            partes += [x for x in (s.get("correo"),
                                   f"WhatsApp: {s.get('telefono') or s.get('whatsapp')}" if s.get("whatsapp") else None)
                       if x] + [""]
        if s.get("precio") and precio:
            partes += [(f"Antes {precio_antes}, ahora " if precio_antes else "") + f"{precio} MXN, IVA incluido"
                       + (f". Precio de lanzamiento hasta el {precio_hasta}" if precio_antes and precio_hasta else ""), ""]
        for b in s.get("botones", []):
            partes += [f"{b['etiqueta']}: {b['liga']}", ""]
    partes += ["--"] + list(pie or [])
    if baja:
        partes.append(f"No quiero recibir más correos: {baja}")
    return "\n".join(partes).strip() + "\n"
