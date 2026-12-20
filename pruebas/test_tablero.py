"""Pruebas del Tablero guiado: el escaneo guardado, el cobro aparte del reporte, los avisos y su página."""

from __future__ import annotations

import json
import re

import embudo
import pagos
import tablero
from pruebas.test_web import buzon, cliente, firmar, nuevo_lead, q, tiendas  # noqa: F401


def stripe_falso(monkeypatch, sesion: dict):
    """Stripe sin red: crear una sesión regresa una liga; leerla regresa `sesion`."""
    pedidos = []

    def pedir(metodo, ruta, datos_=None):
        pedidos.append((metodo, ruta, datos_))
        if metodo == "POST":
            return {"id": "cs_test_t", "url": "https://checkout.stripe.com/c/pay/cs_test_t"}
        return sesion
    monkeypatch.setattr(pagos, "CLAVE", "sk_test_123")
    monkeypatch.setattr(pagos, "_pedir", pedir)
    return pedidos


def webhook(cliente, monkeypatch, objeto: dict):
    monkeypatch.setattr(pagos, "SECRETO_WEBHOOK", "whsec_prueba")
    cuerpo = json.dumps({"type": "checkout.session.completed", "data": {"object": objeto}}).encode()
    return cliente.post("/stripe/webhook", data=cuerpo, headers={"Stripe-Signature": firmar(cuerpo, "whsec_prueba")})


def sesion_tablero(id_: str = "cs_t", correo: str = "ana@x.mx", **extra) -> dict:
    return {"id": id_, "metadata": {"producto": "tablero"}, "payment_status": "paid", "amount_total": 100000,
            "currency": "mxn", "customer_details": {"email": correo, "name": "Ana L."},
            "custom_fields": [{"key": "tienda", "text": {"value": "https://tienda.mx"}},
                              {"key": "nombre", "text": {"value": "Ana López"}}], **extra}


# ---------- T-02: el escaneo completo se guarda por folio ----------

def test_el_escaneo_completo_se_guarda_por_folio(cliente, buzon, tiendas):
    r = cliente.post("/escanear", data={"url": tiendas[0], "nombre": "Ana", "correo": "ana@x.mx", "acepto": "1"})
    assert r.status_code == 303
    lead = embudo.bd().listar()[0]
    guardado = embudo.leer_escaneo(lead["folio"])
    assert guardado["puntaje"] == lead["puntaje"] and guardado["url_final"] == lead["url"]
    assert {x["id"] for x in guardado["revisiones"]} >= {"A1", "B3", "C1", "D2"}
    assert all({"estado", "fraccion", "peso", "puntos", "hallazgo"} <= set(x) for x in guardado["revisiones"])
    assert json.loads(embudo.ruta_escaneo(lead["folio"]).read_text(encoding="utf-8")) == guardado
    assert embudo.leer_escaneo("FFFFFF") is None


# ---------- T-03: el cobro y el webhook distinguen el reporte del tablero ----------

def test_checkout_del_tablero_cobra_1000_con_su_producto(cliente, buzon, monkeypatch):
    pedidos = stripe_falso(monkeypatch, {})
    r = cliente.get("/tablero/pagar")
    assert r.status_code == 303 and r.headers["Location"] == "https://checkout.stripe.com/c/pay/cs_test_t"
    _, ruta, d = pedidos[0]
    assert ruta == "/checkout/sessions" and d["line_items[0][price_data][unit_amount]"] == "100000"
    assert d["line_items[0][price_data][currency]"] == "mxn"
    assert d["metadata[producto]"] == d["payment_intent_data[metadata][producto]"] == "tablero"
    assert {d["custom_fields[0][key]"], d["custom_fields[1][key]"]} == {"tienda", "nombre"}
    assert d["success_url"] == "https://alcien.test/tablero/gracias?session_id={CHECKOUT_SESSION_ID}"
    # El reporte cobra lo mismo que siempre, ahora con su producto dicho
    lead = nuevo_lead()
    cliente.get(f"/pagar/{q(lead)}")
    _, _, d = pedidos[1]
    assert d["line_items[0][price_data][unit_amount]"] == "19900" and d["metadata[producto]"] == "reporte"
    assert d["metadata[folio]"] == lead["folio"]


def test_sin_stripe_el_tablero_se_pide_por_whatsapp(cliente, buzon):
    r = cliente.get("/tablero/pagar")
    assert r.status_code == 302 and r.headers["Location"].startswith("https://wa.me/525500000000?text=")
    assert "Tablero%20guiado" in r.headers["Location"]


def test_webhook_distingue_reporte_y_tablero(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    assert webhook(cliente, monkeypatch, sesion_tablero()).status_code == 200
    compra, = tablero.compras()
    assert (compra["referencia"], compra["folio"], compra["centavos"]) == ("cs_t", lead["folio"], 100000)
    assert (compra["tienda"], compra["nombre"], compra["correo"]) == ("https://tienda.mx", "Ana López", "ana@x.mx")
    lead = embudo.bd().obtener(lead["folio"])
    # El tablero incluye el reporte: queda pagado por el tablero, con su sesión, y ya no se le recuerda
    assert lead["pagado_en"] and lead["pago_origen"] == "tablero" and lead["stripe_sesion"] == "cs_t"
    assert lead["recordatorio1_en"]
    # El mismo evento otra vez no se anota dos veces
    webhook(cliente, monkeypatch, sesion_tablero())
    assert len(tablero.compras()) == 1

    otro, viejo, raro = nuevo_lead(), nuevo_lead(), nuevo_lead()
    pago = {"payment_status": "paid", "amount_total": 19900, "currency": "mxn"}
    webhook(cliente, monkeypatch, {"id": "cs_r", "metadata": {"folio": otro["folio"], "producto": "reporte"}, **pago})
    assert embudo.bd().obtener(otro["folio"])["pagado_en"]
    # Una sesión de antes, sin producto, es el reporte de siempre
    webhook(cliente, monkeypatch, {"id": "cs_v", "metadata": {"folio": viejo["folio"]}, **pago})
    assert embudo.bd().obtener(viejo["folio"])["pagado_en"]
    # Un producto que no conocemos no entrega nada
    webhook(cliente, monkeypatch, {"id": "cs_x", "metadata": {"folio": raro["folio"], "producto": "otro"}, **pago})
    assert not embudo.bd().obtener(raro["folio"])["pagado_en"] and len(tablero.compras()) == 1
    # Sin pagar todavía (OXXO), no se anota
    webhook(cliente, monkeypatch, sesion_tablero("cs_oxxo", payment_status="unpaid"))
    assert len(tablero.compras()) == 1


def test_regreso_de_stripe_confirma_solo_sesiones_del_tablero(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    stripe_falso(monkeypatch, {"id": "cs_test_t", "metadata": {"folio": lead["folio"], "producto": "reporte"},
                               "payment_status": "paid"})
    r = cliente.get("/tablero/gracias?session_id=cs_test_t")
    assert "Estamos confirmando tu pago" in r.get_data(as_text=True) and tablero.compras() == []
    stripe_falso(monkeypatch, sesion_tablero("cs_test_t", metadata={"producto": "tablero"}))
    # /pagado solo acepta sesiones del reporte; el tablero libera el reporte por su propio regreso
    cliente.get(f"/pagado/{q(lead)}&session_id=cs_test_t")
    assert not embudo.bd().obtener(lead["folio"])["pagado_en"]
    r = cliente.get("/tablero/gracias?session_id=cs_test_t")
    assert r.status_code == 200 and "Te contactamos en un día hábil" in r.get_data(as_text=True)
    assert len(tablero.compras()) == 1 and embudo.bd().obtener(lead["folio"])["pago_origen"] == "tablero"
    assert r.headers["Cache-Control"] == "no-store" and "noindex" in r.headers["X-Robots-Tag"]
    assert cliente.get("/tablero/gracias?session_id=../../v1/charges").status_code == 200


# ---------- avisos al pagar el tablero ----------

def test_al_pagar_el_tablero_avisa_al_duenio_y_confirma_al_cliente(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    webhook(cliente, monkeypatch, sesion_tablero())
    aviso, confirmacion, reporte, aviso_pago = buzon  # el tablero incluye el reporte: también sale, con su aviso
    assert reporte["para"] == "ana@x.mx" and aviso_pago["para"] == "dueno@gmail.com"
    assert "ya se le liberó" in aviso["texto"]
    assert aviso["para"] == "dueno@gmail.com" and aviso["asunto"].startswith("Cliente de Tablero guiado: contactar hoy")
    assert aviso["responder_a"] == "ana@x.mx"
    for dato in (f"Folio: {lead['folio']}", "Tienda: https://tienda.mx", "Correo: ana@x.mx", "Nombre: Ana López"):
        assert dato in aviso["texto"], dato
    assert confirmacion["para"] == "ana@x.mx" and "día hábil" in confirmacion["asunto"]
    for parte in ("texto", "html"):
        assert "Te contactamos en un día hábil" in confirmacion[parte]
        assert "contraseñas ni accesos" in confirmacion[parte]
        assert "Tu reporte completo va incluido: te llega en otro correo" in confirmacion[parte]
        assert "dentro de los 7 días siguientes a tu pago" in confirmacion[parte]
        assert "Después ya no hay reembolso" in confirmacion[parte]
    # Stripe repite el evento: no salen otra vez
    webhook(cliente, monkeypatch, sesion_tablero())
    assert len(buzon) == 4


def test_compra_sin_escaneo_previo_avisa_sin_folio(cliente, buzon, monkeypatch):
    webhook(cliente, monkeypatch, sesion_tablero("cs_nuevo", correo="otra@y.mx"))
    aviso, confirmacion = buzon
    assert "Folio: sin folio" in aviso["texto"] and confirmacion["para"] == "otra@y.mx"
    assert "márcalo como pagado en el panel" in aviso["texto"]
    assert "te lo mandamos en cuanto escaneemos tu tienda" in confirmacion["texto"]
    assert tablero.compras()[0]["folio"] is None and len(buzon) == 2  # sin folio no truena y no manda reporte


# ---------- la página /tablero ----------

def test_pagina_del_tablero(cliente, buzon, monkeypatch):
    r = cliente.get("/tablero")
    assert r.status_code == 200 and "X-Robots-Tag" not in r.headers
    html = r.get_data(as_text=True)
    assert "$1,000 MXN" in html and "IVA incluido" in html and 'href="/tablero/pagar"' in html
    for parte in ("Tu reporte completo, incluido", "dentro de los 7 días siguientes a tu pago", "ya no hay reembolso", "Tu ruta de arreglos, en orden", "Revisamos contigo cada cambio", "Medimos el avance con nuevos escaneos",
                  "30 días de acompañamiento", "te contactamos en un día hábil"):
        assert parte in html, parte
    # Es un servicio que hoy se entrega a mano: nada de panel, sesión ni escaneos automáticos, y nunca contraseñas
    texto = re.sub(r"<(style|script)[^>]*>.*?</\1>", "", html, flags=re.S).lower()
    for promesa in ("panel", "inicia sesión", "iniciar sesión", "inicio de sesión", "automátic", "garantiza"):
        assert promesa not in texto, promesa
    assert 'type="password"' not in html and "nunca te pedimos contraseñas ni accesos a tu tienda" in html
    datos = json.loads(html.split('<script type="application/ld+json">')[1].split("</script>")[0])
    assert datos["@type"] == "Service" and datos["offers"]["price"] == "1000.00"
    assert datos["offers"]["priceCurrency"] == "MXN" and datos["provider"]["@id"] == "https://alcien.test/#organizacion"
    assert '<link rel="canonical" href="https://alcien.test/tablero">' in html
    # Precio y días salen de la configuración
    monkeypatch.setattr(embudo.cfg, "tablero_dias", 45)
    monkeypatch.setattr(embudo.cfg, "tablero_precio", 1200)
    html = cliente.get("/tablero").get_data(as_text=True)
    assert "45 días de acompañamiento" in html and "$1,200 MXN" in html


def test_tablero_en_sitemap_y_robots(cliente, buzon):
    assert "<loc>https://alcien.test/tablero</loc>" in cliente.get("/sitemap.xml").get_data(as_text=True)
    from escaner_agentico.robots import analizar
    robots = analizar(cliente.get("/robots.txt").get_data(as_text=True))
    assert robots.permite("OAI-SearchBot", "/tablero") and not robots.permite("OAI-SearchBot", "/tablero/pagar")
    assert 'href="/tablero"' in cliente.get("/productos/reporte-completo").get_data(as_text=True)


def test_un_cliente_que_ya_pago_su_reporte_no_lo_recibe_dos_veces(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    embudo.registrar_pago(lead["folio"], "stripe", "cs_r")
    buzon.clear()
    webhook(cliente, monkeypatch, sesion_tablero())
    lead = embudo.bd().obtener(lead["folio"])
    assert lead["pago_origen"] == "stripe" and lead["stripe_sesion"] == "cs_r" and len(buzon) == 2


# ---------- textos legales: dos productos y el reembolso del tablero ----------

def test_paginas_legales_hablan_de_los_dos_productos(cliente, buzon):
    for ruta in ("/terminos", "/envios-y-devoluciones", "/carrito", "/llms.txt"):
        texto = cliente.get(ruta).get_data(as_text=True)
        assert "un solo producto" not in texto, ruta
        assert "Tablero guiado" in texto and "$1,000 MXN" in texto, ruta
        assert "7 días siguientes" in texto and "ncluye el reporte completo" in texto, ruta
        assert "no hay reembolso" in texto, ruta


def test_tablero_describe_mejoras_tecnicas_sin_prometer_resultados_de_agentes(cliente, buzon):
    html = cliente.get("/tablero").get_data(as_text=True)
    datos = json.loads(html.split('<script type="application/ld+json">')[1].split("</script>")[0])
    assert "mejorar las señales técnicas" in html
    assert "no prometemos ventas" in html.lower()
    assert "Aicien Connect se define y cotiza por proyecto" in html
    assert "medir la evolución de señales técnicas" in datos["description"]
    assert "no garantiza recomendaciones de asistentes" in datos["description"]


def test_tablero_seguimiento_operativo_y_panel_admin(cliente, buzon, monkeypatch):
    from pruebas.test_web import ADMIN

    lead = nuevo_lead()
    webhook(cliente, monkeypatch, sesion_tablero("cs_operacion", "ana@x.mx"))
    compra, = tablero.compras()
    assert compra["estado"] == "nuevo"
    assert compra["nota"] == ""

    panel = cliente.get("/admin/tablero", headers=ADMIN)
    assert panel.status_code == 200
    assert "Operación del Tablero guiado".encode() in panel.data
    assert b"Por contactar" in panel.data

    actualizacion = cliente.post(
        "/admin/tablero/cs_operacion/estado",
        data={"estado": "contactado", "nota": "Se habló con la tienda; diagnóstico agendado."},
        headers=ADMIN,
    )
    assert actualizacion.status_code == 303
    compra, = tablero.compras()
    assert compra["estado"] == "contactado"
    assert compra["nota"] == "Se habló con la tienda; diagnóstico agendado."
    assert compra["actualizado_en"]

    invalido = cliente.post(
        "/admin/tablero/cs_operacion/estado",
        data={"estado": "inventado", "nota": "No debe guardarse"},
        headers=ADMIN,
    )
    assert invalido.status_code == 404
    assert tablero.compras()[0]["estado"] == "contactado"
