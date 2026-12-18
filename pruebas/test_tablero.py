"""Pruebas del Tablero guiado: el escaneo guardado, el cobro aparte del reporte, los avisos y su página."""

from __future__ import annotations

import json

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
    assert not lead["pagado_en"] and lead["recordatorio1_en"]  # el tablero no entrega el reporte ni lo recuerda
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
    # Una sesión del tablero no desbloquea el reporte de $199
    cliente.get(f"/pagado/{q(lead)}&session_id=cs_test_t")
    assert not embudo.bd().obtener(lead["folio"])["pagado_en"]
    r = cliente.get("/tablero/gracias?session_id=cs_test_t")
    assert r.status_code == 200 and "Te contactamos en un día hábil" in r.get_data(as_text=True)
    assert len(tablero.compras()) == 1
    assert r.headers["Cache-Control"] == "no-store" and "noindex" in r.headers["X-Robots-Tag"]
    assert cliente.get("/tablero/gracias?session_id=../../v1/charges").status_code == 200


# ---------- avisos al pagar el tablero ----------

def test_al_pagar_el_tablero_avisa_al_duenio_y_confirma_al_cliente(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    webhook(cliente, monkeypatch, sesion_tablero())
    aviso, confirmacion = buzon
    assert aviso["para"] == "dueno@gmail.com" and aviso["asunto"].startswith("Cliente de Tablero guiado: contactar hoy")
    assert aviso["responder_a"] == "ana@x.mx"
    for dato in (f"Folio: {lead['folio']}", "Tienda: https://tienda.mx", "Correo: ana@x.mx", "Nombre: Ana López"):
        assert dato in aviso["texto"], dato
    assert confirmacion["para"] == "ana@x.mx" and "día hábil" in confirmacion["asunto"]
    for parte in ("texto", "html"):
        assert "Te contactamos en un día hábil" in confirmacion[parte]
        assert "contraseñas ni accesos" in confirmacion[parte]
    # Stripe repite el evento: no salen otra vez
    webhook(cliente, monkeypatch, sesion_tablero())
    assert len(buzon) == 2


def test_compra_sin_escaneo_previo_avisa_sin_folio(cliente, buzon, monkeypatch):
    webhook(cliente, monkeypatch, sesion_tablero("cs_nuevo", correo="otra@y.mx"))
    aviso, confirmacion = buzon
    assert "Folio: sin folio" in aviso["texto"] and confirmacion["para"] == "otra@y.mx"
    assert tablero.compras()[0]["folio"] is None
