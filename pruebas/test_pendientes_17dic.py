"""Topes por tienda y por correo, identidad de marca en datos estructurados y las páginas /acerca y /metodologia."""

from __future__ import annotations

import json
import re

import embudo
import web
from pruebas.test_web import buzon, cliente, nuevo_lead, tiendas  # noqa: F401  (fixtures)


def _jsonld(html: str) -> list[dict]:
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


def test_identidad_de_marca_en_la_landing(cliente):
    bloques = {b["@type"]: b for b in _jsonld(cliente.get("/").get_data(as_text=True))}
    org, sitio = bloques["Organization"], bloques["WebSite"]
    assert org["name"] == sitio["name"] == "AICIEN"
    assert "AI CIEN" in org["alternateName"] and any("aicien" in alias.lower() for alias in sitio["alternateName"])
    assert sitio["publisher"]["@id"] == org["@id"] == "https://alcien.test/#organizacion"


def test_acerca_y_metodologia(cliente):
    acerca = cliente.get("/acerca")
    assert acerca.status_code == 200
    texto = acerca.get_data(as_text=True)
    assert "El sitio y el logotipo actuales muestran Al Cien" in texto and "Aicien es el nombre del proyecto" in texto
    assert "con ele" in texto and "/metodologia" in texto and "{{" not in texto
    metodo = cliente.get("/metodologia").get_data(as_text=True)
    puntos = [int(n) for n in re.findall(r'<td class="n">(\d+)</td>', metodo)]
    assert puntos[:4] == [26, 40, 14, 20] and sum(puntos[:4]) == 100
    assert sum(puntos[4:]) == 100 and len(puntos[4:]) == 18  # las 18 revisiones suman los mismos 100
    for pagina in ("/", "/estudio", "/terminos"):
        assert 'href="/metodologia"' in cliente.get(pagina).get_data(as_text=True), pagina


def test_metodologia_dice_los_pesos_del_escaner():
    from escaner_agentico import escaner
    por_parada = {letra: sum(v[-1] for i, v in escaner.REVISIONES.items() if i[0] == letra) for letra in "ABCD"}
    assert por_parada == {"A": 26, "B": 40, "C": 14, "D": 20}


def test_tope_de_escaneos_por_tienda(cliente, buzon, monkeypatch):
    monkeypatch.setattr(embudo.cfg, "limite_tienda_dia", 2)
    for _ in range(2):
        nuevo_lead(horas=1, url="https://www.tienda.mx/")
    nuevo_lead(horas=30, url="https://tienda.mx/")  # de ayer: ya no cuenta
    r = cliente.post("/escanear", data={"url": "tienda.mx", "nombre": "Ana", "correo": "otra@x.mx", "acepto": "1"},
                     headers={"X-Escaneo-Vivo": "1"})
    assert r.status_code == 429 and "2 veces" in r.get_json()["error"]
    monkeypatch.setattr(embudo.cfg, "sin_limite", {"otra@x.mx"})
    assert web._tope_de_tienda_o_correo({"url": "tienda.mx", "correo": "Otra@x.mx"}) is None


def test_tope_de_tiendas_por_correo(buzon, monkeypatch):
    monkeypatch.setattr(embudo.cfg, "tiendas_por_correo", 3)
    for dominio in ("uno.mx", "dos.mx", "tres.mx"):
        nuevo_lead(horas=48, url=f"https://{dominio}/", correo="ana@x.mx")
    with web.app.test_request_context():
        tope = web._tope_de_tienda_o_correo({"url": "https://cuatro.mx", "correo": "ANA@x.mx"})
        assert tope and tope[2] == 429 and "3 tiendas distintas" in tope[1]
        # volver a escanear una de sus tiendas sí se puede; otro correo también
        assert web._tope_de_tienda_o_correo({"url": "www.dos.mx", "correo": "ana@x.mx"}) is None
        assert web._tope_de_tienda_o_correo({"url": "cuatro.mx", "correo": "beto@x.mx"}) is None


def test_sin_topes_configurados_no_consulta(buzon):
    assert web._tope_de_tienda_o_correo({"url": "tienda.mx", "correo": "ana@x.mx"}) is None


def test_dominio_normalizado():
    assert web._dominio("WWW.Tienda.MX/productos") == "tienda.mx"
    assert web._dominio("https://shop.tienda.mx:443/x") == "shop.tienda.mx"
    assert web._dominio("") == ""


def test_icono_y_estudio_con_diagonal(cliente):
    r = cliente.get("/favicon.ico")
    assert r.status_code == 200 and r.mimetype == "image/png" and r.data.startswith(b"\x89PNG\r\n\x1a\n")
    landing = cliente.get("/").get_data(as_text=True)
    assert '<link rel="icon" href="/static/icono.svg" type="image/svg+xml">' in landing
    assert 'href="data:image/svg+xml' not in landing  # el data URI con comillas sin escapar rompía el ícono
    r = cliente.get("/estudio/")
    assert r.status_code == 301 and r.headers["Location"].endswith("/estudio")


def test_frases_precisas(cliente):
    paginas = " ".join(cliente.get(p).get_data(as_text=True) for p in ("/", "/estudio", "/llms.txt", "/metodologia"))
    for mal in ("solo recomienda", "bloquea a ChatGPT", "el estándar", "pasará", "Tus datos, solo para tu reporte",
                "claude:search"):
        assert mal not in paginas, mal
    assert "necesitas saber qué puede leer tu tienda antes de decidir qué cambiar" in paginas


def test_icono_y_logo_cuadrados_para_buscadores(cliente):
    """Google pide un favicon cuadrado (múltiplo de 48 px) y un logo de al menos 112×112: los dos con el [100]."""
    landing = cliente.get("/").get_data(as_text=True)
    assert '<link rel="icon" href="/static/icono-192.png" sizes="192x192" type="image/png">' in landing
    assert '/static/logo-cuadrado.png' in landing
    for ruta in ("/static/icono-192.png", "/static/logo-cuadrado.png", "/static/icono.svg", "/favicon.ico"):
        assert cliente.get(ruta).status_code == 200
    assert 'data:image/svg+xml' not in cliente.get("/privacidad").get_data(as_text=True).split("</head>")[0]
