"""Pruebas de la app web y el embudo: escaneo → correo con puntaje → pago (Stripe) → reporte → llamada."""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import re
import runpy
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

import correos
import datos
import embudo
import medicion
import pagos
import web
from pruebas.tiendas_demo import levantar

AGENDA = "https://calendar.app.google/demo"
ENVIAR_REAL = correos.enviar


@pytest.fixture(scope="module")
def tiendas():
    nopal, mega, detener = levantar()
    yield nopal, mega
    detener()


@pytest.fixture
def buzon(tmp_path, monkeypatch):
    """App configurada como en producción, con correos capturados en una lista en vez de mandarse."""
    c = embudo.cfg
    for k, v in dict(leads=tmp_path / "datos" / "leads.csv", permitir_local=True, contacto="https://wa.me/525500000000",
                     agenda_url=AGENDA, url_publica="https://alcien.test", admin_clave="s3creta", asincrono=False,
                     marca="Al Cien", precio=199, precio_antes=225, precio_hasta="31 de enero de 2027",
                     limite_hora=100, limite_tienda_dia=0, tiendas_por_correo=0, sin_limite=set(), cta=None, correo_privacidad="", responsable="", fundador="", fundador_bio="",
                     fundador_foto="", fundador_liga="", domicilio="", ciudad="", correo="", correo_facturas="",
                     instagram="", perfiles=[]).items():
        monkeypatch.setattr(c, k, v)
    monkeypatch.setattr(embudo, "_bases", {})
    monkeypatch.setattr(web, "_escaneos", {})
    monkeypatch.setattr(correos, "USUARIO", "dueno@gmail.com")
    monkeypatch.setattr(correos, "CLAVE", "clavedeaplicacion")
    monkeypatch.setattr(correos, "AVISOS", "dueno@gmail.com")
    monkeypatch.setattr(pagos, "CLAVE", "")
    monkeypatch.setattr(pagos, "SECRETO_WEBHOOK", "")
    enviados = []

    def falso(para, asunto, texto, html=None, marca="", responder_a=None, adjuntos=None):
        enviados.append(dict(para=para, asunto=asunto, texto=texto, html=html or "", responder_a=responder_a,
                             adjuntos=adjuntos or []))
    monkeypatch.setattr(correos, "enviar", falso)

    def bandeja(asunto, texto, html=None, marca=""):  # la copia que va directo a la bandeja de la cuenta que manda
        enviados.append(dict(para=correos.USUARIO, asunto=asunto, texto=texto, html=html or "", responder_a=None,
                             adjuntos=[], bandeja=True))
    monkeypatch.setattr(correos, "a_mi_bandeja", bandeja)
    monkeypatch.delenv("ESCANER_CORREO_REPORTE", raising=False)
    return enviados


@pytest.fixture
def cliente(buzon):
    return web.app.test_client()


def nuevo_lead(horas: float = 0, **extra) -> dict:
    fecha = (datetime.now(timezone.utc) - timedelta(hours=horas)).isoformat(timespec="seconds")
    lead = embudo.bd().crear({"fecha": fecha, "nombre": "Ana López", "correo": "ana@x.mx", "url": "https://tienda.mx/",
                              "tienda": "tienda.mx", "puntaje": 62, "nivel": "Visible con fricción",
                              "correo_puntaje_en": "x", "aviso_dueno_en": "x", **extra})
    embudo.guardar_reporte(lead["folio"], "<h1>Reporte completo de prueba</h1>")
    embudo.guardar_reporte(lead["folio"], "<h1>Puntaje gratis de prueba</h1>", "gratis")
    return lead


def q(lead):
    return f"{lead['folio']}?t={lead['token']}"


ADMIN = {"Authorization": "Basic YWRtaW46czNjcmV0YQ==", "Origin": "http://localhost"}  # admin:s3creta


# ---------- escaneo y correo con el puntaje ----------

def test_escaneo_guarda_todo_y_manda_correos(cliente, buzon, tiendas):
    falta_aviso = cliente.post("/escanear", data={"url": tiendas[0], "nombre": "Ana <b>", "correo": "ana@x.mx"})
    assert falta_aviso.status_code == 400
    html = falta_aviso.get_data(as_text=True)
    assert "aceptes el aviso de privacidad" in html and "Ana &lt;b&gt;" in html
    assert cliente.post("/escanear", data={"url": tiendas[0], "nombre": "Ana", "correo": "malo"}).status_code == 400
    assert buzon == []

    r = cliente.post("/escanear", data={"url": tiendas[0], "competidor": tiendas[1], "nombre": "Ana López",
                                        "correo": "ana@x.mx", "whatsapp": "5512345678", "acepto": "1"})
    # Redirige a la URL propia del resultado: recargar no vuelve a escanear y la liga se puede compartir
    assert r.status_code == 303
    lead = embudo.bd().listar()[0]
    assert r.headers["Location"] == f"https://alcien.test/resultado/{q(lead)}"
    r = cliente.get(f"/resultado/{q(lead)}")
    assert r.status_code == 200
    gratis = r.get_data(as_text=True)
    # Solo el puntaje general, con los dos llamados y el precio tachado
    assert "Tu competidor" in gratis and "de 100" in gratis
    assert f"{lead['tienda']} sacó {lead['puntaje']} de 100" in gratis
    for detalle in ("Lo primero que arreglaría", "¿Qué bots de IA pueden entrar?", "Tu plataforma"):
        assert detalle not in gratis
    assert "Ver mi reporte completo por&nbsp;$199" in gratis and "Agenda una llamada" in gratis
    # Comparación con el estudio, WhatsApp con folio y puntaje, liga para compartir y barra fija del celular
    assert "Como referencia histórica" in gratis and "no es una comparación 1:1" in gratis
    assert "Las listas para los agentes" not in gratis
    assert f"folio%20{lead['folio']}" in gratis and "wa.me/525500000000" in gratis
    assert "https://wa.me/?text=" in gratis and 'id="barra-fija"' in gratis
    assert 'data-seccion="pago"' in gratis and 'data-seccion="llamada"' in gratis
    assert '<details class="importa">' in gratis and 'href="/"' in gratis
    assert '<s class="antes">$225</s><span>$199 MXN</span>' in gratis and "también te lo mandamos a ana@x.mx" in gratis
    # Marca, analogía con Google, gráfica de México y el llamado con costos y tiempos
    assert 'aria-label="Al Cien"' in gratis and "Lo que fue Google hace 20 años" in gratis
    assert "Compras en línea en México que podrían pasar por un agente de IA" in gratis and "2030" in gratis
    assert "Aicien Audit" in gratis and "Aicien Connect" in gratis

    lead = embudo.bd().listar()[0]
    assert lead["nombre"] == "Ana López" and lead["whatsapp"] == "5512345678" and len(lead["token"]) > 15
    assert f"https://alcien.test/pagar/{q(lead)}" in gratis and f"https://alcien.test/agenda/{q(lead)}" in gratis
    completo = embudo.ruta_reporte(lead["folio"]).read_text(encoding="utf-8")
    assert "Lo primero que arreglaría" in completo and "Lo que fue Google hace 20 años" in completo
    assert embudo.ruta_reporte(lead["folio"], "gratis").exists()

    # Correo al cliente con su puntaje + aviso al dueño (con Reply-To al cliente)
    assert [c["para"] for c in buzon] == ["ana@x.mx", "dueno@gmail.com"]
    puntaje, aviso = buzon
    assert puntaje["asunto"].startswith(f"Tu puntaje: {lead['puntaje']}/100")
    assert f"https://alcien.test/pagar/{q(lead)}" in puntaje["html"] and "$199 MXN" in puntaje["html"]
    assert f"https://alcien.test/baja/{q(lead)}" in puntaje["texto"]
    assert 'src="https://alcien.test/static/logo-correo.png"' in puntaje["html"]
    for parte in ("html", "texto"):
        assert "Lo que fue Google hace 20 años" in puntaje[parte] and "Adyen" in puntaje[parte]
    assert "Aicien Audit" in puntaje["html"] and "Aicien Connect" in puntaje["html"]
    assert aviso["responder_a"] == "ana@x.mx" and lead["folio"] in aviso["texto"]
    lead = embudo.bd().obtener(lead["folio"])
    assert lead["correo_puntaje_en"] and lead["aviso_dueno_en"]


# ---------- ligas personales ----------

def test_ligas_piden_token(cliente, buzon):
    lead = nuevo_lead()
    assert cliente.get(f"/resultado/{lead['folio']}?t=otro").status_code == 404
    assert cliente.get(f"/resultado/{lead['folio']}").status_code == 404
    assert "Puntaje gratis de prueba" in cliente.get(f"/resultado/{q(lead)}").get_data(as_text=True)
    # Sin pagar, el reporte manda a pagar; sin Stripe, pagar abre WhatsApp con el folio
    r = cliente.get(f"/reporte/{q(lead)}")
    assert r.status_code == 302 and "/pagar/" in r.headers["Location"]
    r = cliente.get(f"/pagar/{q(lead)}")
    assert r.status_code == 302 and r.headers["Location"].startswith("https://wa.me/525500000000?text=")
    assert lead["folio"] in r.headers["Location"]


def test_agenda_registra_el_clic(cliente, buzon):
    lead = nuevo_lead()
    r = cliente.get(f"/agenda/{q(lead)}")
    assert r.status_code == 302 and r.headers["Location"] == AGENDA
    assert embudo.bd().obtener(lead["folio"])["agenda_clic_en"]
    embudo.cfg.agenda_url = ""
    assert cliente.get(f"/agenda/{q(lead)}").headers["Location"].startswith("https://wa.me/")


# ---------- Stripe ----------

def stripe_falso(monkeypatch, folio_pagado: str, estado: str = "paid"):
    pedidos = []

    def pedir(metodo, ruta, datos_=None):
        pedidos.append((metodo, ruta, datos_))
        if metodo == "POST":
            return {"id": "cs_test_1", "url": "https://checkout.stripe.com/c/pay/cs_test_1"}
        return {"id": "cs_test_1", "metadata": {"folio": folio_pagado}, "payment_status": estado}
    monkeypatch.setattr(pagos, "CLAVE", "sk_test_123")
    monkeypatch.setattr(pagos, "_pedir", pedir)
    return pedidos


def test_pago_con_stripe_entrega_el_reporte(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    pedidos = stripe_falso(monkeypatch, lead["folio"])
    r = cliente.get(f"/pagar/{q(lead)}")
    assert r.status_code == 303 and r.headers["Location"] == "https://checkout.stripe.com/c/pay/cs_test_1"
    _, ruta, d = pedidos[0]
    assert ruta == "/checkout/sessions" and d["line_items[0][price_data][unit_amount]"] == "19900"
    assert d["line_items[0][price_data][currency]"] == "mxn" and d["metadata[folio]"] == lead["folio"]
    assert d["customer_email"] == "ana@x.mx"
    assert d["success_url"] == f"https://alcien.test/pagado/{q(lead)}&session_id={{CHECKOUT_SESSION_ID}}"

    r = cliente.get(f"/pagado/{q(lead)}&session_id=cs_test_1")
    assert r.status_code == 200 and "Tu reporte completo ya va en camino" in r.get_data(as_text=True)
    pagado = embudo.bd().obtener(lead["folio"])
    assert pagado["pagado_en"] and pagado["pago_origen"] == "stripe" and pagado["stripe_sesion"] == "cs_test_1"
    reporte, aviso = buzon
    assert reporte["para"] == "ana@x.mx" and reporte["asunto"] == "Tu reporte completo de tienda.mx"
    assert reporte["adjuntos"][0][0] == f"reporte-completo-{lead['folio']}.html"
    assert aviso["para"] == "dueno@gmail.com" and aviso["asunto"].startswith("Pagado:")

    # Volver a la página o pagar otra vez no duplica nada
    cliente.get(f"/pagado/{q(lead)}&session_id=cs_test_1")
    assert len(buzon) == 2
    assert cliente.get(f"/pagar/{q(lead)}").headers["Location"].endswith(f"/reporte/{q(lead)}")
    assert "Reporte completo de prueba" in cliente.get(f"/reporte/{q(lead)}").get_data(as_text=True)


def test_sesion_de_otro_folio_no_cuenta(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    stripe_falso(monkeypatch, "FFFFFF")
    r = cliente.get(f"/pagado/{q(lead)}&session_id=cs_test_1")
    assert "Estamos confirmando tu pago" in r.get_data(as_text=True)
    assert not embudo.bd().obtener(lead["folio"])["pagado_en"] and buzon == []


def firmar(cuerpo: bytes, secreto: str, t: int | None = None) -> str:
    t = t or int(time.time())
    return f"t={t},v1=" + hmac.new(secreto.encode(), f"{t}.".encode() + cuerpo, hashlib.sha256).hexdigest()


def test_webhook_de_stripe(cliente, buzon, monkeypatch):
    lead = nuevo_lead()
    monkeypatch.setattr(pagos, "SECRETO_WEBHOOK", "whsec_prueba")
    evento = {"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_test_9", "metadata": {"folio": lead["folio"]}, "payment_status": "paid"}}}
    cuerpo = json.dumps(evento).encode()
    assert cliente.post("/stripe/webhook", data=cuerpo, headers={"Stripe-Signature": firmar(cuerpo, "otro")}).status_code == 400
    assert not embudo.bd().obtener(lead["folio"])["pagado_en"]
    r = cliente.post("/stripe/webhook", data=cuerpo, headers={"Stripe-Signature": firmar(cuerpo, "whsec_prueba")})
    assert r.status_code == 200 and embudo.bd().obtener(lead["folio"])["pagado_en"]
    assert [c["para"] for c in buzon] == ["ana@x.mx", "dueno@gmail.com"]
    # Firma vieja (repetición de un evento) no se acepta
    assert pagos.leer_webhook(cuerpo, firmar(cuerpo, "whsec_prueba", int(time.time()) - 3600), "whsec_prueba") is None


# ---------- recordatorios ----------

def test_recordatorios_en_su_momento(buzon):
    ahora = datetime.now(timezone.utc)
    recien = nuevo_lead(horas=1)
    dia = nuevo_lead(horas=25)
    tres = nuevo_lead(horas=73, recordatorio1_en="x")
    baja = nuevo_lead(horas=25, baja_en="x")
    agendo = nuevo_lead(horas=73, recordatorio1_en="x", agenda_clic_en="x")
    viejo = nuevo_lead(horas=24 * 30)
    assert embudo.procesar(ahora) == 2
    asuntos = {c["asunto"] for c in buzon}
    assert asuntos == {"Tu reporte completo de tienda.mx ya está listo", "¿Quieres mejorar las señales técnicas de tienda.mx?"}
    rec1 = next(c for c in buzon if c["asunto"].endswith("ya está listo"))
    assert "Ayer escaneamos tienda.mx" in rec1["texto"] and "$199 MXN" in rec1["html"]
    assert embudo.procesar(ahora) == 0  # nunca dos veces
    for lead in (recien, baja, agendo, viejo):
        fila = embudo.bd().obtener(lead["folio"])
        assert not fila["recordatorio1_en"] or fila["recordatorio1_en"] == "x"
        assert not fila["recordatorio2_en"]
    assert embudo.bd().obtener(dia["folio"])["recordatorio1_en"]
    assert embudo.bd().obtener(tres["folio"])["recordatorio2_en"]


def test_seguimiento_despues_de_pagar(buzon):
    hace = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat(timespec="seconds")
    pago = nuevo_lead(horas=60, pagado_en=hace(49), correo_reporte_en="x", aviso_pago_en="x")
    nuevo_lead(horas=60, pagado_en=hace(49), correo_reporte_en="x", aviso_pago_en="x", agenda_clic_en="x")
    nuevo_lead(horas=30, pagado_en=hace(20), correo_reporte_en="x", aviso_pago_en="x")
    assert embudo.procesar() == 1
    assert buzon[0]["asunto"] == "¿Implementamos las mejoras de tienda.mx?"
    assert embudo.bd().obtener(pago["folio"])["seguimiento_en"]


def test_un_solo_seguimiento_por_correo_y_tienda(buzon):
    hace = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat(timespec="seconds")
    pagado = dict(correo_reporte_en="x", aviso_pago_en="x")
    a = nuevo_lead(horas=60, pagado_en=hace(50), **pagado)
    b = nuevo_lead(horas=60, pagado_en=hace(49), **pagado)  # misma tienda y correo, otro pago
    assert embudo.procesar() == 1 and len(buzon) == 1
    assert sum(bool(embudo.bd().obtener(x["folio"])["seguimiento_en"]) for x in (a, b)) == 1
    assert embudo.procesar() == 0  # en la siguiente vuelta tampoco
    c = nuevo_lead(horas=60, pagado_en=hace(49), **pagado)
    embudo.bd().poner(c["folio"], correo="OTRA@persona.mx")
    assert embudo.procesar() == 1  # otro correo sí recibe el suyo


def test_si_falla_el_correo_se_reintenta(buzon, monkeypatch):
    lead = nuevo_lead(horas=0.1, correo_puntaje_en=None, aviso_dueno_en="x")
    monkeypatch.setattr(correos, "enviar", lambda *a, **k: (_ for _ in ()).throw(OSError("sin red")))
    assert embudo.enviar(lead["folio"], "correo_puntaje_en") is False
    assert not embudo.bd().obtener(lead["folio"])["correo_puntaje_en"]  # quedó libre para reintentar
    enviados = []
    monkeypatch.setattr(correos, "enviar", lambda *a, **k: enviados.append(a))
    assert embudo.procesar() == 1 and enviados


def test_sin_correo_configurado_no_manda(buzon, monkeypatch):
    monkeypatch.setattr(correos, "CLAVE", "")
    nuevo_lead(horas=25)
    assert embudo.procesar() == 0 and buzon == []
    with pytest.raises(correos.CorreoNoConfigurado):
        ENVIAR_REAL("a@b.mx", "x", "y")


# ---------- baja ----------

def test_darse_de_baja(cliente, buzon):
    lead = nuevo_lead(horas=25)
    pagina = cliente.get(f"/baja/{q(lead)}").get_data(as_text=True)
    assert "¿Dejar de recibir correos?" in pagina and 'method="post"' in pagina
    assert not embudo.bd().obtener(lead["folio"])["baja_en"]  # abrir la liga no da de baja (lo hacen los antivirus)
    assert cliente.post(f"/baja/{q(lead)}").status_code == 200
    assert embudo.bd().obtener(lead["folio"])["baja_en"]
    assert embudo.procesar() == 0


# ---------- panel ----------

def test_panel_de_administracion(cliente, buzon):
    lead = nuevo_lead()
    assert cliente.get("/admin").status_code == 401
    panel = cliente.get("/admin", headers=ADMIN).get_data(as_text=True)
    assert lead["folio"] in panel and "ana@x.mx" in panel and "Marcar pagado y enviar" in panel
    assert "falta STRIPE_SECRET_KEY" in panel
    # Sin Origin del mismo sitio no se aceptan acciones (otro sitio no puede usar la sesión del dueño)
    assert cliente.post(f"/admin/{lead['folio']}/pagado",
                        headers={"Authorization": ADMIN["Authorization"]}).status_code == 403
    r = cliente.post(f"/admin/{lead['folio']}/pagado", headers=ADMIN)
    assert r.status_code == 303 and embudo.bd().obtener(lead["folio"])["pago_origen"] == "manual"
    assert [c["para"] for c in buzon] == ["ana@x.mx", "dueno@gmail.com"]
    cliente.post(f"/admin/{lead['folio']}/reenviar", headers=ADMIN)
    assert len(buzon) == 3 and buzon[2]["asunto"].startswith("Tu reporte completo")
    cliente.post("/admin/prueba-correo", headers=ADMIN)
    assert buzon[3]["para"] == "dueno@gmail.com"
    assert "Reporte completo de prueba" in cliente.get(f"/admin/reportes/{lead['folio']}", headers=ADMIN).get_data(as_text=True)
    assert cliente.get("/admin/reportes/..%2Fleads", headers=ADMIN).status_code == 404
    filas = list(csv.DictReader(io.StringIO(cliente.get("/admin/contactos.csv", headers=ADMIN).get_data(as_text=True))))
    assert filas[0]["correo"] == "ana@x.mx" and filas[0]["folio"] == lead["folio"] and filas[0]["pagado_en"]
    embudo.cfg.admin_clave = ""
    assert cliente.get("/admin", headers=ADMIN).status_code == 404


def test_importa_el_csv_viejo(buzon):
    embudo.cfg.leads.parent.mkdir(parents=True)
    embudo.cfg.leads.write_text("fecha,nombre,correo,whatsapp,url,puntaje,nivel,competidor,puntaje_competidor\n"
                                "2026-12-10T05:57:12,David,d@x.mx,,https://www.nike.com/,62,Visible con fricción,,\n",
                                encoding="utf-8")
    leads = embudo.bd().todos()
    assert len(leads) == 1 and leads[0]["correo"] == "d@x.mx" and leads[0]["puntaje"] == 62
    assert leads[0]["correo_puntaje_en"] == "importado"  # no se le manda el correo de bienvenida tarde
    assert embudo.procesar(datetime(2026, 12, 11, 12, tzinfo=timezone.utc)) == 1  # pero sí el recordatorio de 24 h


def test_csv_no_ejecuta_formulas(buzon):
    embudo.bd().crear({"nombre": "=HYPERLINK(1)", "correo": "a@b.mx", "tienda": "t", "puntaje": 1})
    assert "'=HYPERLINK(1)" in embudo.bd().csv()


# ---------- páginas sueltas ----------

def test_salud_privacidad_y_landing(cliente, buzon):
    assert cliente.get("/salud").get_json() == {"ok": True}
    aviso = cliente.get("/privacidad").get_data(as_text=True)
    assert "Aviso de privacidad" in aviso and "[correo de contacto]" in aviso and "Stripe" in aviso
    embudo.cfg.correo_privacidad = "privacidad@ejemplo.mx"
    assert "privacidad@ejemplo.mx" in cliente.get("/privacidad").get_data(as_text=True)
    inicio = cliente.get("/").get_data(as_text=True)
    assert "Escanear mi tienda" in inicio
    assert "Aicien Scanner" in inicio and "Aicien Audit" in inicio and "Aicien Connect" in inicio
    assert 'id="revisamos"' in inicio and 'id="ecosistema"' in inicio and 'id="servicios"' in inicio
    assert "UCP" in inicio and "ACP" in inicio and "Visa" in inicio and "Mastercard" in inicio
    assert "Aicien Monitor" not in inicio and "Tablero guiado" not in inicio
    assert "desglosamos costos y tiempos" not in inicio
    embudo.cfg.agenda_url = "https://calendar.app.google/prueba"
    assert 'href="https://calendar.app.google/prueba"' in cliente.get("/").get_data(as_text=True)
    assert cliente.get("/no-existe").status_code == 404


def test_whatsapp_con_mensaje(buzon):
    assert embudo.whatsapp("Hola, folio AB12CD") == "https://wa.me/525500000000?text=Hola%2C%20folio%20AB12CD"
    embudo.cfg.contacto = "https://calendly.com/al-cien"
    assert embudo.whatsapp("Hola") == "https://calendly.com/al-cien"


def test_precio_sin_tachado():
    c = embudo.Config({"ESCANER_PRECIO": "199", "ESCANER_PRECIO_ANTES": "0"})
    assert c.precio == 199 and c.precio_antes is None
    c = embudo.Config({"ESCANER_PRECIO": "$1,490"})
    assert c.precio == 1490 and c.precio_antes is None  # 225 < 1490: no se tacha un precio menor


# ---------- estadísticas del sitio ----------

IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Version/18.1 Mobile/15E148 Safari/604.1")
GPTBOT = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)"


def test_de_donde_llegan():
    import medicion as m
    f = m.fuente
    assert f(None, "alcien.mx", {"utm_source": "chatgpt.com"}) == ("ChatGPT", "IA")
    assert f(None, "alcien.mx", {"utm_source": "facebook", "utm_medium": "cpc"}) == ("Facebook", "anuncio")
    assert f(None, "alcien.mx", {}, clics={"gclid": "x"}) == ("Google", "anuncio")
    assert f("https://www.google.com.mx/", "alcien.mx", {}) == ("Google", "búsqueda")
    assert f("https://l.instagram.com/?u=x", "alcien.mx", {}) == ("Instagram", "social")
    assert f("https://chatgpt.com/", "alcien.mx", {}) == ("ChatGPT", "IA")
    assert f("https://netflix.com/", "alcien.mx", {}) == ("netflix.com", "referido")
    assert f(None, "alcien.mx", {}, ua="Mozilla/5.0 (iPhone) Instagram 300.0") == ("Instagram", "social")
    assert f(None, "alcien.mx", {}, ruta="/resultado/ABC123") == ("Correo de Al Cien", "correo")
    assert f(None, "alcien.mx", {}) == ("Directo", "directo")
    # Mismo sitio y pasos del embudo (pago, agenda) siguen la visita en curso
    assert f("https://www.alcien.mx/", "alcien.mx", {}) is None
    assert f("https://checkout.stripe.com/c/pay/cs_x", "alcien.mx", {}) is None
    assert m.es_bot(GPTBOT) == ("GPTBot (OpenAI)", "IA") and m.es_bot(IPHONE) is None
    assert m.es_bot("curl/8.4.0") == ("Otro bot", "otro")
    assert m.destino_limpio("https://alcien.mx/pagar/ABC123?t=secreto", "alcien.mx") == "/pagar/ABC123"
    assert m.destino_limpio("https://wa.me/5255?text=hola", "alcien.mx") == "wa.me/5255"
    assert m.destino_limpio("mailto:hola@x.mx", "alcien.mx") == "mailto"
    assert m.etiqueta("Google", "búsqueda") == "Google · búsqueda" and m.etiqueta("Directo", "directo") == "Directo"


def test_mide_visitas_clics_y_origen(cliente, buzon, tiendas):
    bd = embudo.bd()
    iphone = {"User-Agent": IPHONE}
    r = cliente.post("/m", json={"tipo": "vista", "ruta": "/", "referente": "https://www.google.com/",
                                 "zona": "America/Monterrey", "pantalla": 390, "utm": {}}, headers=iphone)
    assert r.status_code == 204 and "ac_v=" in r.headers["Set-Cookie"] and "HttpOnly" in r.headers["Set-Cookie"]
    cliente.post("/m", json={"tipo": "vista", "ruta": "/privacidad?t=x", "referente": "http://localhost/"}, headers=iphone)
    cliente.post("/m", json={"tipo": "clic", "ruta": "/", "objetivo": "  Agenda una\n llamada ",
                             "destino": "https://calendar.app.google/abc?x=1"}, headers=iphone)
    cliente.post("/m", json={"tipo": "clic", "ruta": "/escanear", "objetivo": "Quiero mi reporte completo",
                             "destino": "https://alcien.test/pagar/ABC123?t=secreto"}, headers=iphone)
    cliente.post("/m", json={"tipo": "seccion", "ruta": "/", "objetivo": "importa"}, headers=iphone)
    vistas = bd.consultar("SELECT * FROM visitas ORDER BY id")
    assert len(vistas) == 2 and vistas[0]["sesion"] == vistas[1]["sesion"]
    assert vistas[1]["ruta"] == "/privacidad" and vistas[1]["fuente"] == "Google"  # la visita sigue siendo de Google
    assert vistas[0]["dispositivo"] == "Celular" and vistas[0]["navegador"] == "Safari" and vistas[0]["zona"] == "America/Monterrey"
    eventos = bd.consultar("SELECT * FROM eventos ORDER BY id")
    assert [e["objetivo"] for e in eventos] == ["Agenda una llamada", "Quiero mi reporte completo", "importa"]
    assert eventos[0]["destino"] == "calendar.app.google/abc" and eventos[1]["destino"] == "/pagar/ABC123"
    assert all(e["sesion"] == vistas[0]["sesion"] for e in eventos)

    # Otro sitio no puede mandar datos, ni los bots por JavaScript
    cliente.post("/m", json={"tipo": "vista", "ruta": "/"}, headers={**iphone, "Sec-Fetch-Site": "cross-site"})
    cliente.post("/m", json={"tipo": "vista", "ruta": "/"}, headers={"User-Agent": GPTBOT})
    cliente.post("/m", data="no es json", headers=iphone)
    assert len(bd.consultar("SELECT id FROM visitas")) == 2
    # Los bots se anotan desde el servidor y no cuentan como personas
    cliente.get("/", headers={"User-Agent": GPTBOT})
    assert bd.consultar("SELECT fuente, medio FROM visitas WHERE tipo = 'bot'") == [{"fuente": "GPTBot (OpenAI)", "medio": "IA"}]

    # El escaneo queda ligado a sus visitas y a su fuente; los intentos fallidos también se cuentan
    cliente.post("/escanear", data={"url": tiendas[0], "nombre": "Ana", "correo": "ana@x.mx"}, headers=iphone)
    cliente.post("/escanear", data={"url": tiendas[0], "nombre": "Ana López", "correo": "ana@x.mx", "acepto": "1"},
                 headers=iphone)
    lead = bd.listar()[0]
    assert lead["visitante"] == vistas[0]["visitante"] and lead["origen"] == "Google · búsqueda"
    cliente.get(f"/pagar/{q(lead)}", headers=iphone)
    pasos = bd.consultar("SELECT tipo, objetivo, folio FROM eventos WHERE tipo IN ('escaneo', 'inicio_pago') ORDER BY id")
    assert pasos == [{"tipo": "escaneo", "objetivo": "No aceptó el aviso de privacidad", "folio": None},
                     {"tipo": "escaneo", "objetivo": "ok", "folio": lead["folio"]},
                     {"tipo": "inicio_pago", "objetivo": None, "folio": lead["folio"]}]

    # Media hora sin actividad: la siguiente página es otra visita
    bd.consultar("UPDATE visitas SET fecha = ? WHERE tipo = 'persona'",
                 ((datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat(timespec="seconds"),))
    cliente.post("/m", json={"tipo": "vista", "ruta": "/"}, headers=iphone)
    assert len({v["sesion"] for v in bd.consultar("SELECT sesion FROM visitas WHERE tipo = 'persona'")}) == 2

    # Panel de analítica y descargas
    assert cliente.get("/admin/analitica").status_code == 401
    panel = cliente.get("/admin/analitica?dias=7", headers=ADMIN).get_data(as_text=True)
    for texto in ("Visitantes únicos", "Google · búsqueda", "Agenda una llamada", "GPTBot (OpenAI)",
                  "Monterrey y noreste", "Ana López · ", "Por qué importa", "No aceptó el aviso de privacidad",
                  "Visitantes por día"):
        assert texto in panel, texto
    assert "llegó por: Google · búsqueda" in cliente.get("/admin", headers=ADMIN).get_data(as_text=True)
    visitas_csv = cliente.get("/admin/visitas.csv", headers=ADMIN).get_data(as_text=True)
    eventos_csv = cliente.get("/admin/eventos.csv", headers=ADMIN).get_data(as_text=True)
    assert visitas_csv.startswith("fecha,visitante,sesion,tipo,ruta") and "Google" in visitas_csv
    assert "calendar.app.google/abc" in eventos_csv and "secreto" not in eventos_csv + visitas_csv
    assert cliente.get("/admin/leads.csv", headers=ADMIN).status_code == 404
    assert cliente.get("/admin/visitas.csv").status_code == 401
    assert "origen" in cliente.get("/admin/contactos.csv", headers=ADMIN).get_data(as_text=True).splitlines()[0]


def test_mide_errores_del_formulario_y_permanencia(cliente, buzon):
    bd = embudo.bd()
    iphone = {"User-Agent": IPHONE}
    cliente.post("/m", json={"tipo": "vista", "ruta": "/", "utm": {}}, headers=iphone)
    for tipo, objetivo in (("form_detalle", "intento_teclado"), ("form_detalle", "error_arroba"),
                           ("form_detalle", "liga_red_social"), ("permanencia", "10s"), ("permanencia", "30s")):
        assert cliente.post("/m", json={"tipo": tipo, "ruta": "/", "objetivo": objetivo,
                                        "destino": "https://x.mx/?t=1"}, headers=iphone).status_code == 204
    # Solo nombres conocidos: nada de lo que la persona escribió puede colarse
    cliente.post("/m", json={"tipo": "form_detalle", "ruta": "/", "objetivo": "@mitienda"}, headers=iphone)
    cliente.post("/m", json={"tipo": "permanencia", "ruta": "/", "objetivo": "mitienda.com"}, headers=iphone)
    cliente.post("/m", json={"tipo": "otra_cosa", "ruta": "/", "objetivo": "10s"}, headers=iphone)
    eventos = bd.consultar("SELECT tipo, objetivo, destino FROM eventos ORDER BY id")
    assert [(e["tipo"], e["objetivo"]) for e in eventos] == [
        ("form_detalle", "intento_teclado"), ("form_detalle", "error_arroba"), ("form_detalle", "liga_red_social"),
        ("permanencia", "10s"), ("permanencia", "30s")]
    assert all(e["destino"] is None for e in eventos)
    panel = cliente.get("/admin/analitica?dias=7", headers=ADMIN).get_data(as_text=True)
    for texto in ("Mandaron con la tecla «Ir» del teclado", "Error: escribieron un @usuario",
                  "Pusieron una liga de Facebook, Instagram, TikTok o WhatsApp", "Cuánto se quedan",
                  "30 segundos o más"):
        assert texto in panel, texto
    assert "mitienda" not in panel


def test_formulario_clasifica_sin_mandar_lo_escrito(cliente, buzon):
    pagina = cliente.get("/", headers={"User-Agent": IPHONE}).get_data(as_text=True)
    medir = cliente.get("/static/medir.js").get_data(as_text=True)
    assert "formulario:detalle" in pagina and "claseError" in pagina and "claseLiga" in pagina
    assert "form_detalle" in medir and "permanencia" in medir
    # Cada clase que puede mandar la página existe en el servidor
    for nombre in ("intento_boton", "intento_teclado", "error_correo", "error_nombre", "error_aviso"):
        assert nombre in pagina, nombre
        assert nombre in {d for d, _ in medicion.DETALLES_FORMULARIO}
    for clase in ("vacio", "arroba", "telefono", "espacios", "sin_punto", "otro"):
        assert f"error_{clase}" in {d for d, _ in medicion.DETALLES_FORMULARIO}
        assert f"'{clase}'" in pagina, clase
    for clase in ("red_social", "plataforma", "tienda"):
        assert f"liga_{clase}" in {d for d, _ in medicion.DETALLES_FORMULARIO}


def test_paginas_publicas_cargan_la_medicion(cliente, buzon):
    r = cliente.get("/", headers={"User-Agent": IPHONE})
    assert '<script src="/static/medir.js" defer></script>' in r.get_data(as_text=True)
    # La cookie sale con la página: lo que el navegador mande después (casi al mismo tiempo) es del mismo visitante
    galleta = r.headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
    for tipo in ("vista", "seccion", "clic"):
        assert "Set-Cookie" not in cliente.get("/", headers={"User-Agent": IPHONE}).headers
        cliente.post("/m", json={"tipo": tipo, "ruta": "/", "objetivo": "x"}, headers={"User-Agent": IPHONE})
    bd = embudo.bd()
    assert {f["visitante"] for f in bd.consultar("SELECT visitante FROM visitas UNION ALL SELECT visitante FROM eventos")} == {galleta}
    assert len({f["sesion"] for f in bd.consultar("SELECT sesion FROM eventos")}) == 1
    # Ni a los bots ni en el panel
    assert "Set-Cookie" not in web.app.test_client().get("/", headers={"User-Agent": GPTBOT}).headers
    assert "medir.js" in cliente.get("/privacidad").get_data(as_text=True)
    assert cliente.get("/static/medir.js").status_code == 200


def test_asunto_largo_con_acentos_sin_espacio_doble():
    import email
    asunto = "Al Cien, 16 de diciembre: $25.24 en anuncios, 0 escaneos y 0 órdenes desde el 16 de diciembre"
    msg = correos._mensaje("dueno@alcien.test", asunto, "Texto con acentos: órdenes, más, año. " * 6,
                           "<p>" + "Reporte con acentos: órdenes y más. " * 40 + "</p>")
    leido = email.message_from_bytes(msg.as_bytes(), policy=email.policy.default)
    assert leido["Subject"] == asunto
    # el cuerpo se sigue codificando con renglones cortos, como siempre
    partes = [p for p in msg.walk() if not p.is_multipart()]
    assert len(partes) == 2 and all(len(r) <= 78 for p in partes for r in p.get_payload().splitlines())
    assert all(len(r) <= 998 for r in msg.as_bytes().split(b"\n"))
    assert "Reporte con acentos" in leido.get_body(("html",)).get_content()


def test_revisores_de_meta_no_cuentan_como_personas(cliente, buzon):
    """Meta revisa cada anuncio abriendo la página con teléfonos simulados desde su red: no son visitas."""
    bd = embudo.bd()
    for ip in ("57.141.0.37", "2a03:2880:f12f:83:face:b00c:0:25de"):
        desde_meta = {"User-Agent": IPHONE, "X-Forwarded-For": f"10.0.0.9, {ip}"}
        r = cliente.get("/?utm_source=fb&utm_medium=anuncio&utm_content=120255513000600722", headers=desde_meta)
        assert r.status_code == 200 and "ac_v=" not in r.headers.get("Set-Cookie", "")
        cliente.post("/m", json={"tipo": "vista", "ruta": "/", "referente": "http://m.facebook.com/",
                                 "utm": {"utm_source": "fb", "utm_medium": "anuncio"}}, headers=desde_meta)
        cliente.post("/m", json={"tipo": "clic", "ruta": "/", "objetivo": "Escanear gratis"}, headers=desde_meta)
    assert bd.consultar("SELECT id FROM visitas WHERE tipo = 'persona'") == []
    assert bd.consultar("SELECT id FROM eventos") == []
    assert [(v["fuente"], v["medio"]) for v in bd.consultar("SELECT fuente, medio FROM visitas WHERE tipo = 'bot'")] == \
        [medicion.REVISOR_META] * 2
    # La última entrada de X-Forwarded-For la pone el proxy: una persona no se vuelve revisor por inventarse otra
    persona = {"User-Agent": IPHONE, "X-Forwarded-For": "57.141.0.37, 201.141.20.5"}
    cliente.post("/m", json={"tipo": "vista", "ruta": "/", "utm": {}}, headers=persona)
    assert len(bd.consultar("SELECT id FROM visitas WHERE tipo = 'persona'")) == 1
    assert medicion.de_meta("157.240.22.35") and not medicion.de_meta("201.141.20.5") and not medicion.de_meta("?")


def test_robots_sitemap_y_llms(cliente, buzon):
    from xml.etree import ElementTree
    from escaner_agentico.escaner import BOTS
    from escaner_agentico.robots import analizar
    r = cliente.get("/robots.txt", headers={"User-Agent": GPTBOT})
    assert r.status_code == 200 and r.mimetype == "text/plain"
    robots = analizar(r.get_data(as_text=True))
    assert robots.sitemaps == ["https://alcien.test/sitemap.xml"]
    for token, *_ in BOTS:  # todos los buscadores y agentes de IA pueden leer las páginas públicas
        assert robots.permite(token, "/") and robots.permite(token, "/privacidad") and robots.permite(token, "/llms.txt")
        # el panel no se anuncia: pide clave, así que no se indexa aunque robots.txt no lo mencione
        for privada in ("/pagar/ABC123", "/resultado/ABC123", "/reporte/ABC123", "/escanear"):
            assert not robots.permite(token, privada), (token, privada)
    # Los bots que piden robots.txt quedan en la analítica
    assert embudo.bd().consultar("SELECT ruta FROM visitas WHERE tipo = 'bot'") == [{"ruta": "/robots.txt"}]

    r = cliente.get("/sitemap.xml")
    assert r.status_code == 200 and r.mimetype == "application/xml"
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    raiz = ElementTree.fromstring(r.get_data())
    assert [u.find("s:loc", ns).text for u in raiz.findall("s:url", ns)] == [
        "https://alcien.test/", "https://alcien.test/acerca", "https://alcien.test/metodologia",
        "https://alcien.test/estudio", "https://alcien.test/insights", "https://alcien.test/productos/reporte-completo",
        "https://alcien.test/envios-y-devoluciones", "https://alcien.test/terminos", "https://alcien.test/tablero",
        "https://alcien.test/insights/que-es-el-comercio-agentico-y-que-cambia-para-ecommerce",
        "https://alcien.test/insights/como-evaluar-si-tu-tienda-esta-preparada-para-agentes-de-ia",
        "https://alcien.test/insights/ucp-mcp-y-checkout-por-que-no-son-lo-mismo",
        "https://alcien.test/insights/como-priorizar-tu-roadmap-de-ai-commerce-sin-perseguir-hype",
        "https://alcien.test/insights/que-nos-dice-un-estudio-tecnico-de-tiendas-y-que-no"]
    hoy = datetime.now(timezone.utc).date().isoformat()  # primera vez: todas las páginas son nuevas
    assert all(u.find("s:lastmod", ns).text == hoy for u in raiz.findall("s:url", ns))

    r = cliente.get("/llms.txt")
    llms = r.get_data(as_text=True)
    assert r.status_code == 200 and llms.startswith("# Al Cien\n\n> ") and "{{" not in llms and "{%" not in llms
    for texto in ("AI Commerce Enablement", "Aicien Scanner", "Aicien Audit", "Aicien Connect",
                  "cuatro dimensiones", "no realiza compras reales", "UCP", "ACP",
                  "## Preguntas frecuentes", "[Aviso de privacidad](https://alcien.test/privacidad)",
                  "[AI Commerce Insights]", "[Metodología del Scanner]"):
        assert texto in llms, texto
    assert "Aicien Monitor" not in llms and "Tablero guiado" in llms and "cuesta $199 MXN" in llms
    assert ".." not in llms
    landing = cliente.get("/").get_data(as_text=True)
    for dimension in ("Acceso", "Catálogo", "Confianza", "Compra"):
        assert dimension in landing
        assert dimension.lower() in llms.lower()


# ---------- estudio, página corta para redes y errores ----------

def test_estudio_y_pagina_corta(cliente, buzon, monkeypatch):
    estudio = cliente.get("/estudio")
    html = estudio.get_data(as_text=True)
    assert estudio.status_code == 200 and "{{" not in html and "{%" not in html
    for texto in ("6 alcanzaron 85/100 o más en las revisiones técnicas", "Cómo lo medimos", "24 de 94 tiendas que respondieron",
                  "Shasa", "9 tiendas", '<link rel="canonical" href="https://alcien.test/estudio">',
                  '<meta property="og:image" content="https://alcien.test/static/compartir.png">'):
        assert texto in html, texto
    assert cliente.get("/static/compartir.png").status_code == 200

    ig = cliente.get("/ig").get_data(as_text=True)
    assert '<input type="hidden" name="desde" value="ig">' in ig and "Ejemplo: cómo un asistente puede ayudar a comparar productos" in ig
    assert '<link rel="canonical" href="https://alcien.test/">' in ig and 'name="competidor"' not in ig
    inicio = cliente.get("/").get_data(as_text=True)
    for texto in ("Escanear mi tienda gratis", "Último paso: ¿a dónde te mandamos tu resultado?", 'enterkeyhint="go"',
                  "uno o dos minutos", 'id="espera"', 'href="/estudio"',
                  '<meta property="og:title" content="Prepara tu ecommerce para el comercio con agentes de IA.">'):
        assert texto in inicio, texto
    assert "En una evaluación histórica de 100 tiendas de México" not in inicio
    assert 'name="competidor"' not in inicio and 'name="desde"' not in inicio and "en un minuto" not in inicio.lower()

    # La historia del fundador vive en /acerca, no compite con la conversión en la portada.
    assert "Hola, soy" not in inicio and "Hola, soy" not in ig and 'id="quien"' not in inicio
    for k, v in dict(fundador="Ana Pruebas", fundador_bio="Diez años vendiendo en línea.",
                     fundador_foto="http://foto.mx/a.jpg", fundador_liga="javascript:alert(1)").items():
        monkeypatch.setattr(embudo.cfg, k, v)
    ig = cliente.get("/ig").get_data(as_text=True)
    assert "Hola, soy Ana Pruebas, el del video." in ig and "Diez años vendiendo en línea." in ig
    assert "javascript:" not in ig and "foto.mx" not in ig
    acerca = cliente.get("/acerca").get_data(as_text=True)
    assert "Ana Pruebas" in acerca and "javascript:" not in acerca and "foto.mx" not in acerca
    inicio = cliente.get("/").get_data(as_text=True)
    assert 'id="quien"' not in inicio
    assert "firma-david" not in inicio
    assert "quien-firma" not in inicio and cliente.get("/static/firma-david.svg").status_code == 404

    # Un error en el formulario de /ig regresa a /ig, no a la landing larga
    r = cliente.post("/escanear", data={"url": "tienda.mx", "correo": "ana@x.mx", "desde": "ig"})
    assert r.status_code == 400 and "Ejemplo: cómo un asistente puede ayudar a comparar productos" in r.get_data(as_text=True)


def test_errores_en_espanol(cliente, buzon, monkeypatch):
    r = cliente.get("/escanear")  # quien recarga o reabre la página del escaneo
    assert r.status_code == 302 and r.headers["Location"].endswith("/#escanear")
    r = cliente.post("/estudio")
    assert r.status_code == 405 and "Esta página no se abre así" in r.get_data(as_text=True)

    def falla():
        raise RuntimeError("prueba")
    monkeypatch.setattr(web, "_comunes", falla)
    r = cliente.get("/estudio")
    assert r.status_code == 500 and "Algo falló de nuestro lado" in r.get_data(as_text=True)


def test_resultado_gratis_segun_el_caso(tiendas):
    from dataclasses import replace
    from escaner_agentico.escaner import escanear
    from escaner_agentico.estudio import ESTUDIO
    from escaner_agentico.reporte import html_reporte_gratis
    base = escanear(tiendas[0], modo_seguro=False)
    ligas = dict(liga_reporte="https://alcien.test/pagar/X", liga_llamada="https://alcien.test/agenda/X",
                 liga_whatsapp="https://wa.me/525500000000?text=hola", liga_resultado="https://alcien.test/resultado/X",
                 precio="$199", estudio=ESTUDIO)

    def html(**cambios):
        return html_reporte_gratis([replace(base, **cambios)], marca="Al Cien", **ligas)

    normal = html(puntaje=62, cobertura=100)
    assert normal.index('data-seccion="pago"') < normal.index('data-seccion="llamada"')
    assert '<span class="bf-p">62/100</span><span class="bf-b">Reporte completo por $199</span>' in normal
    assert "Hay oportunidades técnicas por priorizar" in normal
    assert "Aicien Audit puede profundizar" in normal and "Aicien Connect acompaña" in normal

    listo = html(puntaje=91, cobertura=100)
    assert listo.index('data-seccion="llamada"') < listo.index('data-seccion="pago"')
    assert "La evaluación encontró una base técnica sólida" in listo
    assert "no certifica cómo responderá un asistente" in listo

    parcial = html(puntaje=40, cobertura=30)
    assert parcial.index('data-seccion="llamada"') < parcial.index('data-seccion="pago"')
    assert "La lectura automática fue incompleta" in parcial
    assert "no podemos inferir desde aquí cómo responden otros rastreadores o asistentes desde otras redes" in parcial
    assert "probablemente también los frena" not in parcial
    assert "javascript:" not in html_reporte_gratis([base], liga_whatsapp="javascript:alert(1)", estudio=ESTUDIO)


def test_resultado_y_reporte_con_la_marca(tiendas):
    """El resultado y el reporte completo siguen las reglas de la landing (CLAUDE.md y DESIGN.md): un solo acento,
    el del nivel; sin puntos medios, flechas, etiquetas en mayúsculas ni letra monoespaciada."""
    from dataclasses import replace
    from escaner_agentico.escaner import escanear
    from escaner_agentico.estudio import ESTUDIO
    from escaner_agentico.reporte import html_reporte, html_reporte_gratis
    base = escanear(tiendas[0], modo_seguro=False)
    ligas = dict(liga_reporte="https://alcien.test/pagar/X", liga_llamada="https://alcien.test/agenda/X",
                 liga_whatsapp="https://wa.me/525500000000?text=hola", liga_resultado="https://alcien.test/resultado/X",
                 precio="$199", precio_antes="$225", estudio=ESTUDIO, folio="ABC123")
    for puntaje, acento, nivel in ((20, "grana", "Barreras críticas"), (41, "grana", "Barreras importantes"),
                                   (62, "cempa", "Con fricción técnica"), (78, "cempa", "Señales favorables"),
                                   (91, "agave", "Base técnica sólida")):
        r = replace(base, puntaje=puntaje, cobertura=100)
        for pagina in (html_reporte_gratis([r], marca="Al Cien", **ligas), html_reporte([r], marca="Al Cien")):
            assert f'class="sitio ac-{acento}"' in pagina and f'pild-{acento}">{nivel}</span>' in pagina
            otros = {"grana", "cempa", "agave"} - {acento}
            assert not any(f'pild-{o}"' in pagina or f'ac-{o}"' in pagina for o in otros)
    parcial = replace(base, puntaje=40, cobertura=30)
    for pagina in (html_reporte_gratis([parcial], **ligas), html_reporte([parcial])):
        assert 'class="sitio ac-tinta"' in pagina and "pild-neutra" in pagina
    paginas = [html_reporte_gratis([replace(base, puntaje=62, cobertura=100)], marca="Al Cien", **ligas),
               html_reporte([base, replace(base, nombre_tienda="Otra")], marca="Al Cien")]
    for pagina in paginas:
        for prohibido in (" · ", "→", "uppercase", "monospace", "JetBrains", "Menlo"):
            assert prohibido not in pagina, prohibido
        assert "Plus Jakarta Sans" in pagina and 'class="marco marco-puntaje"' in pagina


def test_www_manda_al_dominio_principal(cliente, buzon):
    r = cliente.get("/estudio?utm_source=ig", headers={"Host": "www.alcien.test"})
    assert r.status_code == 301 and r.headers["Location"] == "https://alcien.test/estudio?utm_source=ig"
    r = cliente.get("/", headers={"Host": "www.alcien.test"})
    assert r.status_code == 301 and r.headers["Location"] == "https://alcien.test/"
    r = cliente.post("/escanear", data={"url": "x"}, headers={"Host": "www.alcien.test"})
    assert r.status_code == 308  # un POST conserva método y datos
    assert cliente.get("/salud", headers={"Host": "alcien.test"}).status_code == 200  # el dominio principal no se toca
    assert cliente.get("/salud", headers={"Host": "web-production-x.up.railway.app"}).status_code == 200


# ---------- escaneo en segundo plano con progreso real ----------

VIVO = {"X-Escaneo-Vivo": "1"}


def test_escaneo_en_segundo_plano(cliente, buzon, tiendas, monkeypatch):
    bd = embudo.bd()
    anotados = []
    original = bd.actualizar_trabajo
    monkeypatch.setattr(bd, "actualizar_trabajo", lambda id_, **v: (anotados.append(v), original(id_, **v)))
    # Los errores llegan como JSON para mostrarlos en el formulario, sin escanear ni guardar nada
    r = cliente.post("/escanear", data={"url": tiendas[0], "nombre": "Ana", "correo": "malo"}, headers=VIVO)
    assert r.status_code == 400 and r.get_json() == {"error": "Revisa tu correo.", "campo": "correo"}
    assert bd.listar() == [] and buzon == []

    r = cliente.post("/escanear", data={"url": tiendas[0], "nombre": "Ana López", "correo": "ana@x.mx",
                                        "acepto": "1"}, headers=VIVO)
    assert r.status_code == 202
    estado_url = r.get_json()["estado"]
    assert estado_url == "/escanear/estado/" + r.get_json()["trabajo"]
    # El progreso que vio el navegador salió del escáner, parada por parada
    etapas = [v["etapa"] for v in anotados if "etapa" in v]
    assert etapas[0] == "entrar" and "entender" in etapas and "confiar" in etapas and etapas[-1] == "comprar"
    avances = [v["avance"] for v in anotados if "avance" in v]
    assert avances == sorted(avances) and avances[-1] == 1.0
    assert any(v.get("paso", "").startswith("Leyendo fichas de producto") for v in anotados)

    e = cliente.get(estado_url)
    assert e.status_code == 200 and e.headers["Cache-Control"] == "no-store"
    lead = bd.listar()[0]
    assert e.get_json() == {"estado": "listo", "etapa": "comprar", "paso": "Listo", "avance": 1.0,
                            "liga": f"https://alcien.test/resultado/{q(lead)}", "error": None}
    # Igual que sin JavaScript: contacto guardado, reportes listos y correos al cliente y al dueño
    assert lead["nombre"] == "Ana López" and embudo.ruta_reporte(lead["folio"], "gratis").exists()
    assert [c["para"] for c in buzon] == ["ana@x.mx", "dueno@gmail.com"]


def test_escaneo_en_vivo_respeta_limite_y_modo_seguro(cliente, buzon, tiendas, monkeypatch):
    datos_ok = {"url": tiendas[0], "nombre": "Ana", "correo": "ana@x.mx", "acepto": "1"}
    # Modo seguro: en producción no se visitan direcciones locales; el error llega por el estado
    monkeypatch.setattr(embudo.cfg, "permitir_local", False)
    r = cliente.post("/escanear", data=datos_ok, headers=VIVO)
    assert r.status_code == 202
    e = cliente.get(r.get_json()["estado"]).get_json()
    assert e["estado"] == "error" and "No pudimos abrir" in e["error"] and embudo.bd().listar() == []
    # Límite de escaneos por IP
    monkeypatch.setattr(embudo.cfg, "limite_hora", 1)
    r = cliente.post("/escanear", data=datos_ok, headers=VIVO)
    assert r.status_code == 429 and "límite de escaneos" in r.get_json()["error"]


def test_tienda_que_corta_la_conexion(cliente, buzon):
    """El visitante lee qué pasó, con y sin JavaScript, y el panel guarda el motivo. No se guarda contacto ni sale correo."""
    oyente = socket.create_server(("127.0.0.1", 0))

    def cortar():
        while True:
            try:
                conexion, _ = oyente.accept()
            except OSError:
                return
            with conexion:
                conexion.recv(65536)
    threading.Thread(target=cortar, daemon=True).start()
    datos_ok = {"url": f"https://127.0.0.1:{oyente.getsockname()[1]}/", "nombre": "Ana", "correo": "ana@x.mx", "acepto": "1"}
    iphone = {"User-Agent": IPHONE}
    try:
        r = cliente.post("/escanear", data=datos_ok, headers={**VIVO, **iphone})
        en_vivo = cliente.get(r.get_json()["estado"]).get_json()
        sin_js = cliente.post("/escanear", data=datos_ok, headers=iphone)
    finally:
        oyente.close()
    assert en_vivo["estado"] == "error" and sin_js.status_code == 400
    for texto in (en_vivo["error"], sin_js.get_data(as_text=True)):
        assert "127.0.0.1 cortó la conexión. Si en tu navegador sí abre" in texto and "error de certificado" not in texto
    assert embudo.bd().listar() == [] and buzon == []
    assert "La tienda cortó la conexión (2)" in cliente.get("/admin/analitica", headers=ADMIN).get_data(as_text=True)


def test_estado_de_escaneo_desconocido_o_interrumpido(cliente, buzon):
    assert cliente.get("/escanear/estado/corto").status_code == 404
    assert cliente.get("/escanear/estado/" + "x" * 22).status_code == 404
    bd = embudo.bd()
    bd.crear_trabajo("trabajo-de-prueba-123")
    assert cliente.get("/escanear/estado/trabajo-de-prueba-123").get_json()["estado"] == "corriendo"
    with bd._conexion() as c:  # sin noticias del escáner en mucho rato (por ejemplo, se reinició el servidor)
        c.execute("UPDATE trabajos SET actualizado = '2026-01-01T00:00:00+00:00' WHERE id = 'trabajo-de-prueba-123'")
    e = cliente.get("/escanear/estado/trabajo-de-prueba-123").get_json()
    assert e["estado"] == "error" and "se interrumpió" in e["error"]


def test_landing_sin_senales_de_sitio_hecho_con_ia(cliente, buzon):
    inicio = cliente.get("/").get_data(as_text=True)
    # Los tres lugares que invitan al Scanner explican por qué empezar por ahí.
    razones = [l for l in inicio.split('class="porque">')[1:]]
    assert len(razones) == 3 and all("porque" in r.split("</p>")[0] for r in razones)
    assert len({r.split("</p>")[0] for r in razones}) == 3
    # La portada ya no es un catálogo de productos ni un informe de mercado.
    assert "uppercase" not in inicio and " · " not in inicio and "→" not in inicio
    assert '<table class="imp-tabla">' not in inicio and "imp-dato" not in inicio
    assert "Aicien Monitor" not in inicio and "Tablero guiado" not in inicio
    # Navegación corta: la promesa, la oferta y el contenido editorial.
    for liga in ("Qué revisamos", "Cómo ayudamos", "Insights"):
        assert f">{liga}</a>" in inicio
    assert "white-space:nowrap;padding:9px 15px" in inicio
    # Lo que se lee como pregunta lleva sus dos signos
    for h in re.findall(r"<h[1-3][^>]*>([^<]*)</h[1-3]>", inicio):
        if re.match(r"(Qu[ée]|C[óo]mo|Por qu[ée]|Qui[ée]n|Cu[áa]nto|D[óo]nde|Cu[áa]l)\b", h):
            raise AssertionError(f"pregunta sin signos: {h}")


def test_la_tienda_de_al_cien(cliente, buzon):
    """El reporte completo tiene su ficha con datos de producto, su página de envíos y devoluciones y su carrito."""
    import json as _json
    ficha = cliente.get("/productos/reporte-completo").get_data(as_text=True)
    datos = _json.loads(ficha.split('<script type="application/ld+json">')[1].split("</script>")[0])
    oferta = datos["offers"]
    assert datos["@type"] == "Product" and datos["brand"]["name"] == "Al Cien" and datos["sku"]
    assert (oferta["price"], oferta["priceCurrency"], oferta["availability"]) == ("199.00", "MXN", "https://schema.org/InStock")
    assert oferta["shippingDetails"]["shippingRate"]["value"] == "0"
    assert oferta["hasMerchantReturnPolicy"]["merchantReturnLink"] == "https://alcien.test/envios-y-devoluciones"
    assert "$199 MXN" in ficha and "Comprar ahora" in ficha and '<link rel="canonical" href="https://alcien.test/productos/reporte-completo">' in ficha
    politicas = cliente.get("/envios-y-devoluciones").get_data(as_text=True)
    assert "no te llega en 24 horas" in politicas and "te devolvemos tu pago completo" in politicas
    carrito = cliente.get("/carrito").get_data(as_text=True)
    assert "Aquí no hay carrito que llenar" in carrito and "/productos/reporte-completo" in carrito
    inicio = cliente.get("/").get_data(as_text=True)
    org = _json.loads(inicio.split('<script type="application/ld+json">')[1].split("</script>")[0])
    assert org["@type"] == "Organization" and org["contactPoint"]["url"].startswith("https://wa.me/")
    # El reporte y las políticas siguen disponibles, pero no son el CTA ni la navegación principal.
    for liga in ("/productos/reporte-completo", "/envios-y-devoluciones", "/carrito"):
        assert f'href="{liga}"' not in inicio
        assert cliente.get(liga).status_code == 200
    from escaner_agentico.robots import analizar
    robots = analizar(cliente.get("/robots.txt").get_data(as_text=True))
    assert all(robots.permite("OAI-SearchBot", r) for r in ("/productos/reporte-completo", "/envios-y-devoluciones", "/carrito"))


def test_nuestro_sitio_saca_85_o_mas_en_nuestro_escaner(buzon, monkeypatch):
    """Medimos la app servida por HTTP y verificamos que alcance 85/100 en las revisiones técnicas."""
    import threading as _hilos
    from werkzeug.serving import make_server
    from escaner_agentico.escaner import escanear
    from escaner_agentico.red import Cliente
    monkeypatch.setattr(embudo.cfg, "url_publica", "")
    servidor = make_server("127.0.0.1", 0, web.app, threaded=True)
    _hilos.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        r = escanear(f"http://127.0.0.1:{servidor.server_port}/", cliente=Cliente(pausa=0))
    finally:
        servidor.shutdown()
    estados = {x.id: x.estado for x in r.revisiones}
    assert r.paginas_producto and r.plataforma is None, (r.paginas_producto, r.plataforma)
    for id_ in ("A1", "A2", "A3", "B1", "B3", "B4", "B6", "B7", "C1", "C2", "C3", "D2", "D3", "D4"):
        assert estados[id_] == "ok", (id_, [x.hallazgo for x in r.revisiones if x.id == id_])
    # Sin HTTPS en la prueba local (A5) y sin perfil UCP (D1: no hay API de compra para agentes que anunciar)
    assert r.puntaje >= 85, r.puntaje


def test_escaneo_real_en_el_inicio(cliente, buzon):
    """El inicio repite el escaneo real de aicien.com.mx (13 dic 2026, muestra/aicien-2026-12-13.json) con el diseño
    actual: sin JavaScript se ve quieto en 94, con las cuatro paradas reales; con menos movimiento no se anima."""
    import json as _json
    from pathlib import Path as _Ruta
    real = _json.load(open(_Ruta(__file__).parent.parent / "muestra" / "aicien-2026-12-13.json"))
    assert real["puntaje"] == 94 and real["pilares"] == {"acceso": 100, "catalogo": 98, "confianza": 100, "compra": 75}
    inicio = cliente.get("/").get_data(as_text=True)
    demo = inicio.split('<figure class="demo')[1].split("</figure>")[0]
    assert 'data-nivel="agave"' in demo and '>94</b>' in demo and "Base técnica sólida" in demo
    for parada, valor in (("Acceso", 100), ("Catálogo", 98), ("Confianza", 100), ("Compra", 75)):
        assert f"<span>{parada}</span>" in demo and f"<b>{valor}</b>" in demo, parada
    assert "13 de diciembre de 2026" in demo and "<video" not in inicio
    assert 'src="/static/alcien-video.mp4"' not in inicio
    assert "[[26, 100], [39.2, 98], [14, 100], [15, 75]]" in inicio  # 26 + 39.2 + 14 + 15 = 94.2
    assert "prefers-reduced-motion: reduce" in inicio
    for img in ("escaneo-aicien.jpg", "escaneo-aicien-resultado.jpg", "reporte-aicien.jpg"):
        assert cliente.get(f"/static/{img}").status_code == 200, img


def test_marco_de_escaneo_conductor(cliente, buzon):
    inicio = cliente.get("/").get_data(as_text=True)
    # Un solo marco viaja entre secciones: cada escena marca qué encuadra y el marco termina en los corchetes del logo
    assert '<script src="/static/marco.js' in inicio
    for escena in ("inicio", "revisamos", "ecosistema", "servicios", "preguntas", "cierre"):
        assert f'data-escena="{escena}"' in inicio, escena
    assert 'id="nav-corchetes"' in inicio and 'data-marco-forma="logo"' in inicio and 'id="cierre-logo"' in inicio
    # Cuatro dimensiones, tres pasos comerciales y un solo siguiente paso.
    for texto in ("Acceso", "Catálogo", "Confianza", "Compra", "Aicien Scanner", "Aicien Audit", "Aicien Connect"):
        assert texto in inicio
    js = cliente.get("/static/marco.js").get_data(as_text=True)
    assert "prefers-reduced-motion: reduce" in js and "escaneo:espera" in js and "escaneo:cerrada" in js
    assert ".core-item, .parada-cab" in js
    # El formulario avisa al marco cuando abre y cierra la pantalla de progreso
    assert "escaneo:espera" in inicio and "escaneo:cerrada" in inicio
    # Marca: Plus Jakarta Sans sola, sin desenfoques de vidrio ni gradientes
    for ruta in ("/", "/estudio", "/ig", "/productos/reporte-completo", "/envios-y-devoluciones", "/carrito"):
        html = cliente.get(ruta).get_data(as_text=True)
        assert "JetBrains" not in html and "backdrop-filter" not in html and "gradient(" not in html, ruta


def test_landing_con_nuestro_puntaje_real(cliente, buzon):
    # Medido con el escáner contra https://aicien.com.mx el 13 de diciembre de 2026 (antes: 59).
    inicio = cliente.get("/").get_data(as_text=True)
    assert "aicien.com.mx" in inicio and '>94</b>' in inicio
    assert "13 de diciembre de 2026" in inicio


# ---------- seguridad ----------

def test_encabezados_de_seguridad(cliente):
    for ruta in ("/", "/estudio", "/robots.txt", "/static/marco.js", "/no-existe"):
        e = cliente.get(ruta).headers
        assert "max-age=31536000" in e["Strict-Transport-Security"], ruta
        assert e["X-Frame-Options"] == "DENY" and "frame-ancestors 'none'" in e["Content-Security-Policy"], ruta
        assert e["X-Content-Type-Options"] == "nosniff", ruta
        assert e["Referrer-Policy"] == "strict-origin-when-cross-origin" and "camera=()" in e["Permissions-Policy"]
    politica = cliente.get("/").headers["Content-Security-Policy"]
    assert "fonts.googleapis.com" not in politica and "form-action 'self' https://checkout.stripe.com" in politica


def test_ligas_personales_sin_cache_ni_buscadores(cliente):
    lead = nuevo_lead()
    for ruta in (f"/resultado/{q(lead)}", f"/pagar/{q(lead)}", f"/baja/{q(lead)}", "/admin"):
        e = cliente.get(ruta).headers
        assert e["Cache-Control"] == "no-store" and "noindex" in e["X-Robots-Tag"], ruta
        assert e["Referrer-Policy"] == "same-origin", ruta  # la liga con token no sale hacia otro sitio
    assert "X-Robots-Tag" not in cliente.get("/").headers


def test_robots_no_anuncia_el_panel(cliente):
    robots = cliente.get("/robots.txt").get_data(as_text=True)
    assert "/admin" not in robots and "panel" not in robots
    assert "Disallow: /resultado/" in robots and "Sitemap: https://alcien.test/sitemap.xml" in robots


def test_security_txt(cliente, monkeypatch):
    monkeypatch.setattr(embudo.cfg, "correo_seguridad", "seguridad@alcien.test")
    texto = cliente.get("/.well-known/security.txt").get_data(as_text=True)
    assert "Contact: mailto:seguridad@alcien.test" in texto and "Preferred-Languages: es, en" in texto
    assert "Canonical: https://alcien.test/.well-known/security.txt" in texto
    vence = datetime.fromisoformat(re.search(r"Expires: (\S+)", texto).group(1).replace("Z", "+00:00"))
    assert timedelta(days=30) < vence - datetime.now(timezone.utc) < timedelta(days=365)
    monkeypatch.setattr(embudo.cfg, "correo_seguridad", "")
    assert "Contact: https://wa.me/525500000000" in cliente.get("/.well-known/security.txt").get_data(as_text=True)
    monkeypatch.setattr(embudo.cfg, "contacto", "")
    assert cliente.get("/.well-known/security.txt").status_code == 404


def test_panel_se_cierra_tras_intentos_fallidos(cliente, buzon, monkeypatch):
    monkeypatch.setattr(web, "_fallos_panel", {})
    monkeypatch.setattr(web, "_aviso_panel", {"t": 0.0})
    mala = {"Authorization": "Basic " + base64.b64encode(b"admin:equivocada").decode()}
    assert cliente.get("/admin").status_code == 401  # la primera visita llega sin clave: no cuenta
    assert cliente.get("/admin", headers=ADMIN).status_code == 200
    for _ in range(web.INTENTOS_PANEL):
        assert cliente.get("/admin", headers=mala).status_code == 401
    bloqueado = cliente.get("/admin", headers=ADMIN)  # ni con la clave buena, por 15 minutos
    assert bloqueado.status_code == 429 and bloqueado.headers["Retry-After"] == "900"
    avisos = [c for c in buzon if c["asunto"].startswith("Intentos fallidos en el panel")]
    assert len(avisos) == 1 and avisos[0]["para"] == "dueno@gmail.com"


def test_escaneo_espera_turno_y_se_rinde(cliente, tiendas, monkeypatch):
    monkeypatch.setattr(web, "_turnos", threading.BoundedSemaphore(1))
    monkeypatch.setattr(web, "ESPERA_TURNO", 0.2)
    datos_ = {"url": tiendas[0], "nombre": "Ana", "correo": "ana@x.mx", "acepto": "1"}
    web._turnos.acquire()  # otro escaneo ocupa el único lugar
    try:
        r = cliente.post("/escanear", data=datos_)
        assert r.status_code == 503 and "muchas tiendas a la vez" in r.get_data(as_text=True)
        r = cliente.post("/escanear", data=datos_, headers={"X-Escaneo-Vivo": "1"})
        estado = cliente.get(r.get_json()["estado"]).get_json()
        assert estado["estado"] == "error" and "muchas tiendas a la vez" in estado["error"]
    finally:
        web._turnos.release()
    assert cliente.post("/escanear", data=datos_).status_code == 303  # con lugar libre, escanea


def test_registros_sin_tokens():
    formato = runpy.run_path("gunicorn.conf.py")["access_log_format"]
    assert "%(U)s" in formato
    for atomo in ("%(r)s", "%(q)s", "%(f)s", "%(h)s", "{"):
        assert atomo not in formato, atomo


def test_la_landing_resume_las_cuatro_dimensiones_y_deriva_a_metodologia(cliente):
    landing = cliente.get("/").get_data(as_text=True)
    for dimension in ("Acceso", "Catálogo", "Confianza", "Compra"):
        assert dimension in landing
    assert "18 revisiones" not in landing
    metodologia = cliente.get("/metodologia").get_data(as_text=True)
    assert "18 revisiones" in metodologia and "robots.txt" in metodologia


def test_quien_vende_terminos_e_iva(cliente, buzon, monkeypatch):
    """Profeco: quién vende (art. 76 Bis), precio total con IVA (7 Bis), oferta con fecha (32 y 48) y términos.
    Lo que no está configurado no sale: nunca un corchete en el sitio."""
    paginas = ("/", "/productos/reporte-completo", "/envios-y-devoluciones", "/carrito", "/estudio", "/terminos")
    for ruta in paginas + ("/llms.txt",):
        cuerpo = cliente.get(ruta).get_data(as_text=True)
        assert "[" not in cuerpo.replace("[Agenda", "").split("<script")[0] or ruta == "/llms.txt", ruta
        if ruta != "/llms.txt":
            assert 'href="/terminos"' in cuerpo, ruta
    for ruta in ("/productos/reporte-completo", "/envios-y-devoluciones", "/carrito", "/terminos", "/llms.txt"):
        assert "IVA incluido" in cliente.get(ruta).get_data(as_text=True), ruta
    assert "precio de lanzamiento hasta el 31 de enero de 2027" in cliente.get("/productos/reporte-completo").get_data(as_text=True)
    assert "IVA incluido" not in cliente.get("/").get_data(as_text=True)

    # Sin fecha de término no hay precio tachado en ningún lado
    monkeypatch.setattr(embudo.cfg, "precio_hasta", "")
    for ruta in ("/", "/productos/reporte-completo", "/carrito", "/llms.txt"):
        assert "$225" not in cliente.get(ruta).get_data(as_text=True), ruta

    # Con los datos del dueño: pie, carrito, términos, aviso, casilla y datos estructurados
    for k, v in dict(fundador="David Pruebas", domicilio="Calle 1 núm. 2, Col. Centro, 06000, Ciudad de México",
                     ciudad="Ciudad de México", correo="hola@alcien.test", instagram="https://instagram.com/alcien",
                     correo_privacidad="privacidad@alcien.test").items():
        monkeypatch.setattr(embudo.cfg, k, v)
    inicio = cliente.get("/").get_data(as_text=True)
    assert "Un proyecto de David Pruebas. Ciudad de México, México." in inicio
    assert "David Pruebas, que opera Al Cien" in cliente.get("/privacidad").get_data(as_text=True)
    acerca = cliente.get("/acerca").get_data(as_text=True)
    assert "David Pruebas" in acerca and "Quién está detrás" in acerca
    assert 'id="quien"' not in inicio
    org = json.loads(inicio.split('<script type="application/ld+json">')[1].split("</script>")[0])
    assert org["telephone"] == "+525500000000" and org["email"] == "hola@alcien.test"
    assert org["founder"]["name"] == "David Pruebas" and org["sameAs"] == ["https://instagram.com/alcien"]
    assert org["address"]["streetAddress"].startswith("Calle 1")
    carrito = cliente.get("/carrito").get_data(as_text=True)
    assert "Quién te vende" in carrito and "Domicilio: Calle 1 núm. 2" in carrito and "+52 55 0000 0000" in carrito
    terminos = cliente.get("/terminos").get_data(as_text=True)
    assert "proyecto de David Pruebas, con domicilio en Calle 1" in terminos and "hola@alcien.test" in terminos
    aviso = cliente.get("/privacidad").get_data(as_text=True)
    assert "David Pruebas, que opera Al Cien, con domicilio en Calle 1" in aviso and "[" not in aviso.split("<main>")[1]
    assert "20 días hábiles" in aviso and "Usos que puedes rechazar" in aviso


def test_perfiles_oficiales_en_same_as(cliente, monkeypatch):
    def same_as():
        inicio = cliente.get("/").get_data(as_text=True)
        return json.loads(inicio.split('<script type="application/ld+json">')[1].split("</script>")[0]).get("sameAs")

    assert same_as() is None    # sin Instagram ni perfiles no hay sameAs
    monkeypatch.setattr(embudo.cfg, "instagram", "https://instagram.com/alcien")
    monkeypatch.setattr(embudo.cfg, "perfiles", embudo.Config({"ESCANER_PERFILES": (
        " https://www.linkedin.com/company/alcien , http://g.page/alcien, https://crunchbase.com/al cien,"
        "https://instagram.com/alcien,https://www.crunchbase.com/organization/alcien,,")}).perfiles)
    assert same_as() == ["https://instagram.com/alcien", "https://www.linkedin.com/company/alcien",
                         "https://www.crunchbase.com/organization/alcien"]
    monkeypatch.setattr(embudo.cfg, "instagram", "")
    monkeypatch.setattr(embudo.cfg, "perfiles", ["http://g.page/alcien"])
    assert same_as() is None    # solo ligas descartadas: tampoco hay sameAs


def test_correos_sin_firma(monkeypatch):
    """David pidió quitar la firma (nombre y cargo) de los correos: solo quedan los canales de contacto."""
    monkeypatch.setattr(embudo.cfg, "fundador", "Ana Pruebas")
    carta = embudo._carta()
    assert "firma" not in carta and "cargo" not in carta
    assert "Ana Pruebas" not in str(carta)


def test_estudio_historico_no_presenta_resultados_como_readiness_actual(cliente, buzon):
    landing = cliente.get("/").get_data(as_text=True)
    estudio = cliente.get("/estudio").get_data(as_text=True)
    assert "En una evaluación histórica de 100 tiendas de México" not in landing
    assert 'href="/estudio"' in landing
    assert "no son comparables 1:1 con escaneos actuales" in estudio
    helper = landing + estudio
    assert "casi seguro no lo saben" not in helper
    assert "no tiene perfil de compra para agentes (UCP), un estándar con el que un agente arma un carrito" not in helper
    assert "user-agents de rastreadores de OpenAI" in helper
    assert "criterio preliminar utilizado en la corrida histórica" in helper


def test_landing_instagram_presenta_el_estudio_como_historico(cliente, buzon):
    html = cliente.get("/ig").get_data(as_text=True)
    assert "En una evaluación histórica de 100 tiendas de México" in html
    assert "no es una respuesta real de ChatGPT" in html
    assert "no una predicción de recomendaciones" in html
    assert "difícil de leer" not in html.lower()


def test_resultado_gratis_no_certifica_recomendaciones_ni_monitoreo(cliente, buzon, tiendas):
    from escaner_agentico.escaner import escanear
    from escaner_agentico.estudio import ESTUDIO
    from escaner_agentico.reporte import html_reporte_gratis
    resultado = escanear(tiendas[0])
    html = html_reporte_gratis([resultado], marca="Al Cien", estudio=ESTUDIO)
    assert "La evaluación encontró una base técnica sólida" in html or "Hay oportunidades técnicas por priorizar" in html
    assert "Tu tienda ya está lista para los agentes de IA" not in html
    assert "la podemos revisar cada mes" not in html
    assert "no certifica" in html or "no predice" in html
    assert "Aicien Audit" in html and "Aicien Connect" in html


def test_landing_distingue_lectura_de_sitio_y_experiencia_real_de_agente(cliente, buzon):
    html = cliente.get("/").get_data(as_text=True)
    assert "Acceso" in html and "Catálogo" in html and "Confianza" in html and "Compra" in html
    assert "El Scanner revisa señales técnicas de páginas públicas" in html
    assert "no realiza compras reales" in html
    assert "así te lee un agente de IA" not in html


def test_insights_hub_and_category_filter(buzon):
    cliente = web.app.test_client()
    respuesta = cliente.get("/insights")
    assert respuesta.status_code == 200
    assert b"AI Commerce Insights by Aicien" in respuesta.data
    assert b"que-es-el-comercio-agentico-y-que-cambia-para-ecommerce" in respuesta.data
    filtrada = cliente.get("/insights?categoria=readiness")
    assert filtrada.status_code == 200
    assert b"Como evaluar si tu tienda" not in filtrada.data  # el título conserva acentos en HTML
    assert b"preparada para agentes de IA" in filtrada.data
    assert b"UCP, MCP y checkout" not in filtrada.data


def test_insight_article_metadata_and_not_found(buzon):
    cliente = web.app.test_client()
    respuesta = cliente.get("/insights/ucp-mcp-y-checkout-por-que-no-son-lo-mismo")
    assert respuesta.status_code == 200
    assert b"application/ld+json" in respuesta.data
    assert b'"@type": "Article"' in respuesta.data
    assert b"no es por s" in respuesta.data
    assert b"protocolo universal de checkout" in respuesta.data
    articulo_base = cliente.get("/insights/que-es-el-comercio-agentico-y-que-cambia-para-ecommerce")
    base_html = articulo_base.get_data(as_text=True)
    assert articulo_base.status_code == 200
    for entidad in ("Google", "Shopify", "OpenAI", "Stripe", "Visa", "Mastercard", "Banamex", "PayPal", "UCP", "ACP"):
        assert entidad in base_html
    assert "Estados Unidos, Canadá y Australia" in base_html
    assert "No significa que cualquier tienda de México" in base_html
    assert "17 nov 2026" in base_html
    assert cliente.get("/insights/no-existe").status_code == 404


def test_insights_rss_and_sitemap(buzon):
    cliente = web.app.test_client()
    feed = cliente.get("/feed.xml")
    assert feed.status_code == 200
    assert feed.mimetype == "application/rss+xml"
    assert b"<rss version=" in feed.data
    assert b"que-es-el-comercio-agentico-y-que-cambia-para-ecommerce" in feed.data
    assert "El comercio agéntico ya se está construyendo".encode() in feed.data
    sitemap = cliente.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert b"/insights" in sitemap.data
    assert b"/insights/ucp-mcp-y-checkout-por-que-no-son-lo-mismo" in sitemap.data
