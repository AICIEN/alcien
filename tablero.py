"""Tablero guiado: servicio acompañado de Al Cien que incluye el reporte completo. Hoy se entrega a mano.

Rutas:
  /tablero               la página del servicio, con el botón de pago (va en el sitemap). Lo describe como lo que hoy
                         es: un servicio acompañado que se entrega a mano, sin panel ni escaneos automáticos.
  /tablero/pagar         abre el pago en Stripe (sin Stripe, WhatsApp). Stripe pide el correo, la tienda y el nombre.
  /tablero/gracias       regreso de Stripe: confirma el pago contra la API y registra la compra.
El webhook (web.stripe_webhook) es la segunda vía: llama a registrar_compra() con la sesión pagada.

Cada compra se anota una sola vez en la tabla tablero_compras (misma base, alcien.db; se crea sola), aunque lleguen
el regreso y el webhook juntos o Stripe repita el evento.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager

from flask import Blueprint, redirect, render_template, request

import correos
import embudo
import pagos
from datos import ahora
from embudo import cfg

bp = Blueprint("tablero", __name__)
NOMBRE = "Tablero guiado"
ESTADOS = {
    "nuevo": "Por contactar",
    "contactado": "Contactado",
    "diagnostico": "Diagnóstico en curso",
    "plan": "Ruta enviada",
    "ejecucion": "Cambios en curso",
    "revision": "En revisión",
    "completado": "Completado",
    "pausado": "Pausado",
}
REEMBOLSO_DIAS = 7  # decisión del dueño (18 dic 2026): reembolso total dentro de 7 días desde el pago, aunque ya empezáramos; después, ninguno
_ayudas: dict = {}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS tablero_compras (
  referencia TEXT PRIMARY KEY,    -- id de la sesión de Stripe (cs_...)
  folio TEXT,                     -- el escaneo de ese cliente, si lo encontramos
  tienda TEXT,
  nombre TEXT,
  correo TEXT,
  centavos INTEGER,
  moneda TEXT,
  pagado_en TEXT NOT NULL
);
"""
_listas: set[str] = set()  # bases que ya tienen la tabla (por ruta: en las pruebas cada una estrena base)


@contextmanager
def conexion():
    ruta = str(embudo.bd().ruta)
    c = sqlite3.connect(ruta, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    try:
        if ruta not in _listas:
            c.executescript(ESQUEMA)
            # Migración compatible con las compras de Tablero ya registradas antes del seguimiento operativo.
            columnas = {r["name"] for r in c.execute("PRAGMA table_info(tablero_compras)")}
            if "estado" not in columnas:
                c.execute("ALTER TABLE tablero_compras ADD COLUMN estado TEXT NOT NULL DEFAULT 'nuevo'")
            if "nota" not in columnas:
                c.execute("ALTER TABLE tablero_compras ADD COLUMN nota TEXT NOT NULL DEFAULT ''")
            if "actualizado_en" not in columnas:
                c.execute("ALTER TABLE tablero_compras ADD COLUMN actualizado_en TEXT NOT NULL DEFAULT ''")
            _listas.add(ruta)
        yield c
    finally:
        c.close()


def registrar(app, *, comunes) -> None:
    """La única puerta desde web.py (no se importa aquí: sería circular). `comunes()` es lo que usan las páginas."""
    _ayudas.update(comunes=comunes)
    app.register_blueprint(bp)


def precio_txt() -> str:
    return embudo.pesos(cfg.tablero_precio)


def oferta() -> dict:
    """Lo que dicen del tablero las páginas legales, /carrito y llms.txt: precio, días y días para el reembolso."""
    return {"precio": precio_txt(), "dias": cfg.tablero_dias, "reembolso_dias": REEMBOLSO_DIAS}


def _pagina(titulo: str, parrafos: list[str], codigo: int = 200):
    return render_template("pagina.html", marca=cfg.marca, titulo=titulo, parrafos=parrafos, botones=[],
                           formulario=None), codigo


# ---------- la página ----------

def servicio_jsonld() -> dict:
    """El Tablero guiado como servicio con su oferta (schema.org), para buscadores y agentes de IA."""
    base = embudo.url_base()
    return {"@context": "https://schema.org", "@type": "Service", "name": f"{NOMBRE} de {cfg.marca}",
            "serviceType": "Acompañamiento para mejorar señales técnicas de ecommerce relacionadas con sistemas de IA",
            "description": "Ruta de correcciones priorizada, revisión humana de los cambios del cliente y nuevos escaneos "
                           f"para medir la evolución de señales técnicas. {cfg.tablero_dias} días de acompañamiento; no garantiza "
                           "recomendaciones de asistentes ni compras agénticas.",
            "provider": {"@id": f"{base}/#organizacion"}, "areaServed": "MX", "url": f"{base}/tablero",
            "offers": {"@type": "Offer", "url": f"{base}/tablero", "price": f"{cfg.tablero_precio:.2f}",
                       "priceCurrency": "MXN", "availability": "https://schema.org/InStock",
                       "seller": {"@type": "Organization", "name": cfg.marca}}}


@bp.get("/tablero")
def pagina():
    return render_template("tablero.html", **_ayudas["comunes"](), tablero_precio=precio_txt(),
                           dias=cfg.tablero_dias, servicio_jsonld=servicio_jsonld())


# ---------- la compra ----------

def _campo(sesion: dict, clave: str) -> str:
    for campo in sesion.get("custom_fields") or []:
        if campo.get("key") == clave:
            return ((campo.get("text") or {}).get("value") or "").strip()[:200]
    return ""


def _folio_por_correo(correo: str) -> dict | None:
    """El escaneo más reciente hecho con ese correo: casi siempre escanearon antes de contratar."""
    correo = correo.lower()
    return next((l for l in reversed(embudo.bd().todos()) if (l.get("correo") or "").lower() == correo), None)


def registrar_compra(sesion: dict) -> dict | None:
    """Anota una sesión pagada del tablero. Regresa la compra solo la primera vez (luego None: ya estaba)."""
    if pagos.producto_de(sesion) != "tablero" or not pagos.pagada(sesion) or not str(sesion.get("id", "")).startswith("cs_"):
        return None
    detalles = sesion.get("customer_details") or {}
    correo = (detalles.get("email") or sesion.get("customer_email") or "").strip()[:200]
    folio = ((sesion.get("metadata") or {}).get("folio") or "").upper()
    lead = embudo.bd().obtener(folio) if folio else (_folio_por_correo(correo) if correo else None)
    compra = dict(referencia=sesion["id"], folio=lead["folio"] if lead else None,
                  tienda=_campo(sesion, "tienda") or (lead or {}).get("url") or "",
                  nombre=_campo(sesion, "nombre") or (detalles.get("name") or "").strip()[:120] or (lead or {}).get("nombre") or "",
                  correo=correo, centavos=sesion.get("amount_total"), moneda=(sesion.get("currency") or "").lower(),
                  pagado_en=ahora())
    with conexion() as c:
        nueva = c.execute("INSERT OR IGNORE INTO tablero_compras (referencia, folio, tienda, nombre, correo, centavos, "
                          "moneda, pagado_en) VALUES (:referencia, :folio, :tienda, :nombre, :correo, :centavos, "
                          ":moneda, :pagado_en)", compra).rowcount == 1
    if not nueva:
        return None
    embudo.log.info("Tablero guiado pagado (folio %s)", compra["folio"] or "sin folio")
    if lead:  # quien ya contrató el tablero no recibe los recordatorios de «compra tu reporte»
        for campo in ("recordatorio1_en", "recordatorio2_en"):
            embudo.bd().reclamar(lead["folio"], campo)
    avisar(compra)
    if lead and not lead.get("pagado_en"):  # el tablero incluye el reporte completo: se libera y se manda ya
        embudo.registrar_pago(lead["folio"], "tablero", compra["referencia"])
    return compra


# ---------- avisos: al dueño, para contactarlo hoy, y al cliente, la confirmación ----------

def avisar(compra: dict) -> None:
    """Los dos correos de una compra nueva, en segundo plano como los del embudo. Si uno falla queda en el log."""
    if not correos.configurado():
        return

    def trabajo():
        for envio in (_aviso_dueno, _correo_cliente):
            try:
                envio(compra)
            except Exception:
                embudo.log.exception("tablero: no se pudo mandar %s (sesión %s)", envio.__name__, compra["referencia"])

    if cfg.asincrono:
        threading.Thread(target=trabajo, daemon=True).start()
    else:
        trabajo()


def _aviso_dueno(compra: dict) -> None:
    base = embudo.url_base()
    botones = [embudo._boton("Abrir el panel", f"{base}/admin", True)]
    if compra["folio"]:
        botones.append(embudo._boton("Ver su reporte completo", f"{base}/admin/reportes/{compra['folio']}"))
    pesos = embudo.pesos((compra["centavos"] or 0) // 100) or "—"
    embudo._al_dueno(
        f"Cliente de {NOMBRE}: contactar hoy · {compra['tienda'] or compra['correo']}",
        f"Cliente de {NOMBRE}: contactar hoy",
        [f"Folio: {compra['folio'] or 'sin folio (no encontramos un escaneo con ese correo)'}",
         f"Tienda: {compra['tienda'] or '—'}", f"Correo: {compra['correo'] or '—'}", f"Nombre: {compra['nombre'] or '—'}",
         f"Pagó {pesos} {compra['moneda'].upper()} con Stripe (sesión {compra['referencia']}).",
         "El tablero incluye el reporte completo: ya se le liberó y se le manda solo." if compra["folio"] else
         "El tablero incluye el reporte completo. Cuando escanee su tienda, márcalo como pagado en el panel y se le "
         "manda solo.",
         "Le dijimos que lo contactamos en un día hábil. Responde este correo para escribirle directo."],
        botones, responder_a=compra["correo"] or None)


def _correo_cliente(compra: dict) -> None:
    if not compra["correo"]:
        return
    titulo = f"{(compra['nombre'] or '').split(' ')[0] or 'Hola'}, recibimos tu pago del {NOMBRE}"
    secciones = [
        {"parrafos": [f"Gracias por contratar el {NOMBRE} de {cfg.marca}"
                      + (f" para {compra['tienda']}" if compra["tienda"] else "") + ".",
                      "Te contactamos en un día hábil para empezar. Vemos contigo tu ruta de arreglos en orden, "
                      "revisamos cada cambio que hagas y volvemos a escanear tu tienda hasta que suba tu puntaje.",
                      "Tu reporte completo va incluido: " + ("te llega en otro correo en unos minutos."
                                                             if compra["folio"] else
                                                             "te lo mandamos en cuanto escaneemos tu tienda."),
                      f"Si cambias de opinión, te devolvemos tu pago completo si lo pides dentro de los "
                      f"{REEMBOLSO_DIAS} días siguientes a tu pago, aunque ya hayamos empezado. Después ya no hay reembolso.",
                      "Nunca te vamos a pedir contraseñas ni accesos a tu tienda."]},
        embudo._carta()]
    pie = [NOMBRE + (f" · folio {compra['folio']}" if compra["folio"] else ""),
           f"Recibes este correo porque contrataste el {NOMBRE} de {cfg.marca}."]
    html = correos.html_correo(marca=cfg.marca, titulo=titulo, secciones=secciones, pie=pie, baja=None, puntaje=None,
                               **embudo._identidad())
    correos.enviar(compra["correo"], f"Recibimos tu pago del {NOMBRE}: te contactamos en un día hábil",
                   correos.texto_plano(titulo, secciones, pie), html, marca=cfg.marca,
                   responder_a=embudo.correo_de_contacto() or correos.AVISOS or None)


def compras() -> list[dict]:
    with conexion() as c:
        return [dict(r) for r in c.execute("SELECT * FROM tablero_compras ORDER BY pagado_en DESC")]


def actualizar_estado(referencia: str, estado: str, nota: str = "") -> bool:
    """Actualiza el seguimiento manual de una compra; no altera pagos ni dispara correos."""
    if estado not in ESTADOS:
        return False
    nota = (nota or "").strip()[:2000]
    with conexion() as c:
        cambiado = c.execute(
            "UPDATE tablero_compras SET estado = ?, nota = ?, actualizado_en = ? WHERE referencia = ?",
            (estado, nota, ahora(), referencia[:220])).rowcount
    return cambiado == 1


# ---------- el pago ----------

@bp.get("/tablero/pagar")
def pagar():
    if pagos.configurado():
        base = embudo.url_base()
        try:
            destino = pagos.crear_sesion_tablero(cfg.tablero_precio * 100,
                                                 f"{base}/tablero/gracias?session_id=" + "{CHECKOUT_SESSION_ID}",
                                                 f"{base}/tablero")
        except pagos.ErrorDePago as exc:
            embudo.log.error("Stripe (tablero): %s", exc)
            return _pagina("No pudimos abrir el pago", ["Intenta de nuevo en un momento o escríbenos y lo resolvemos."],
                           502)
        return redirect(destino, 303)
    respaldo = embudo.whatsapp(f"Hola, quiero contratar el {NOMBRE} de {cfg.marca}.")
    if respaldo:
        return redirect(respaldo)
    return _pagina(f"Escríbenos para contratar el {NOMBRE}", ["Te decimos cómo pagarlo y empezamos."])


@bp.get("/tablero/gracias")
def gracias():
    sesion_id = request.args.get("session_id", "")[:220]
    confirmada = False
    if sesion_id and pagos.configurado():
        try:
            sesion = pagos.leer_sesion(sesion_id)
            if sesion and pagos.producto_de(sesion) == "tablero" and pagos.pagada(sesion):
                registrar_compra(sesion)
                confirmada = True
        except pagos.ErrorDePago as exc:
            embudo.log.error("Stripe al confirmar el tablero: %s", exc)
    if confirmada:
        return _pagina("Gracias, ya contrataste tu Tablero guiado",
                       ["Te contactamos en un día hábil para empezar con tu ruta de arreglos.",
                        "Te mandamos la confirmación a tu correo."])
    return _pagina("Estamos confirmando tu pago",
                   ["En cuanto Stripe lo confirme te llega un correo, y te contactamos en un día hábil. Si pagaste en "
                    "efectivo (OXXO), puede tardar unas horas."])
