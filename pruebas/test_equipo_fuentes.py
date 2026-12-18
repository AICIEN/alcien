"""B-24: Plus Jakarta Sans se sirve desde el propio sitio (static/fuentes), sin Google Fonts ni en páginas ni en la CSP."""

from __future__ import annotations

from pathlib import Path

import web
from pruebas.test_web import buzon, cliente  # noqa: F401  (fixtures)

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLAS = RAIZ / "escaner_agentico" / "plantillas"
FUENTES = RAIZ / "static" / "fuentes"
LETRA = "/static/fuentes/plus-jakarta-sans-latin.woff2"


def test_ninguna_plantilla_carga_google_fonts():
    for ruta in sorted(PLANTILLAS.rglob("*.html")) + [RAIZ / "web.py", RAIZ / "escaner_agentico" / "marca.py"]:
        texto = ruta.read_text(encoding="utf-8")
        assert "fonts.googleapis.com" not in texto and "fonts.gstatic.com" not in texto, ruta.name


def test_los_woff2_existen_con_su_licencia():
    archivos = sorted(FUENTES.glob("*.woff2"))
    assert archivos, "no hay woff2 en static/fuentes"
    for archivo in archivos:
        assert archivo.read_bytes()[:4] == b"wOF2", archivo.name
    assert "SIL Open Font License" in (FUENTES / "OFL.txt").read_text(encoding="utf-8")
    # cada woff2 que se pide desde las plantillas existe
    pedidos = (PLANTILLAS / "_letra.html").read_text(encoding="utf-8")
    assert LETRA in pedidos and (RAIZ / LETRA.lstrip("/")).is_file()


def test_la_csp_ya_no_permite_google_fonts(cliente):
    politica = cliente.get("/").headers["Content-Security-Policy"]
    assert "fonts.googleapis.com" not in politica and "fonts.gstatic.com" not in politica
    directivas = dict(d.strip().split(" ", 1) for d in politica.split(";"))
    assert directivas["font-src"] == "'self'"
    assert web.SEGURIDAD["Content-Security-Policy"] == politica


def test_paginas_declaran_y_precargan_la_letra_propia(cliente):
    for ruta in ("/", "/privacidad", "/acerca", "/estudio"):
        respuesta = cliente.get(ruta)
        assert respuesta.status_code == 200, ruta
        html = respuesta.get_data(as_text=True)
        assert "fonts.googleapis.com" not in html, ruta
        assert "@font-face{font-family:'Plus Jakarta Sans'" in html and "font-display:swap" in html, ruta
        assert html.count('rel="preload"') == html.count(f'<link rel="preload" href="{LETRA}"') == 1, ruta
    archivo = cliente.get(LETRA)
    assert archivo.status_code == 200 and archivo.mimetype == "font/woff2"
    archivo.close()
