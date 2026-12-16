"""Correos de Al Cien por SMTP (Gmail con contraseña de aplicación).

Variables de entorno:
  ESCANER_SMTP_USUARIO   Cuenta que inicia sesión (david@aicien.com.mx).
  ESCANER_SMTP_REMITENTE Dirección que ve el cliente, si es otra (hola@aicien.com.mx, alias de la cuenta).
  ESCANER_SMTP_CLAVE     Contraseña de aplicación de Google (16 letras). La pone el dueño en Railway; nunca en el código.
  ESCANER_SMTP_HOST      smtp.gmail.com por defecto.  ESCANER_SMTP_PUERTO  465 (SSL) por defecto.
  ESCANER_CORREO_AVISOS  A quién avisar de cada escaneo y cada pago (por defecto, la misma cuenta que manda).
"""

from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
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


def enviar(para: str, asunto: str, texto: str, html: str | None = None, marca: str = "Al Cien",
           responder_a: str | None = None, adjuntos: list[tuple[str, bytes, str]] | None = None) -> None:
    """Manda un correo. Lanza CorreoNoConfigurado si faltan las credenciales, o el error de SMTP si falla."""
    if not configurado():
        raise CorreoNoConfigurado("Faltan ESCANER_SMTP_USUARIO / ESCANER_SMTP_CLAVE.")
    msg = EmailMessage()
    msg["From"] = formataddr((marca, REMITENTE))
    msg["To"] = para
    msg["Subject"] = asunto
    msg["Message-ID"] = make_msgid(domain=REMITENTE.split("@")[-1])
    if responder_a:
        msg["Reply-To"] = responder_a
    msg.set_content(texto)
    if html:
        msg.add_alternative(html, subtype="html")
    for nombre, contenido, tipo in adjuntos or []:
        principal, _, secundario = tipo.partition("/")
        msg.add_attachment(contenido, maintype=principal, subtype=secundario, filename=nombre)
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
            partes += [x for x in (s.get("firma"), s.get("cargo"), s.get("correo"),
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
