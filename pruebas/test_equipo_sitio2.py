"""Pulido del sitio (equipo 2): perfiles en el pie, datos estructurados del estudio y de todas las páginas públicas,
errores junto al campo, foco al formulario y medición del embudo por paso."""

from __future__ import annotations

import json
import re

import embudo
from pruebas.test_web import buzon, cliente  # noqa: F401  (fixtures)

PIES = ("/", "/ig", "/estudio", "/acerca", "/metodologia", "/terminos", "/productos/reporte-completo",
        "/envios-y-devoluciones", "/carrito")


def _pie(html: str) -> str:
    return html[html.rindex("<footer"):html.rindex("</footer>")]


def test_pie_sin_perfiles_no_pone_ligas(cliente):
    for ruta in PIES:
        pie = _pie(cliente.get(ruta).get_data(as_text=True))
        assert ">Instagram<" not in pie and ">LinkedIn<" not in pie, ruta


def test_pie_con_instagram_y_linkedin_del_fundador(cliente, monkeypatch):
    monkeypatch.setattr(embudo.cfg, "instagram", "https://www.instagram.com/alcien.mx")
    monkeypatch.setattr(embudo.cfg, "fundador_liga", "https://www.linkedin.com/in/fundador-prueba")
    for ruta in PIES:
        pie = _pie(cliente.get(ruta).get_data(as_text=True))
        assert ('<a href="https://www.instagram.com/alcien.mx" target="_blank" rel="me noopener">Instagram</a>'
                in pie), ruta
        assert ('<a href="https://www.linkedin.com/in/fundador-prueba" target="_blank" rel="me noopener">LinkedIn</a>'
                in pie), ruta


def test_pie_ignora_ligas_que_no_son_https_ni_linkedin(cliente, monkeypatch):
    monkeypatch.setattr(embudo.cfg, "instagram", "http://instagram.com/alcien.mx")
    monkeypatch.setattr(embudo.cfg, "fundador_liga", "https://ejemplo.mx/fundador")
    pie = _pie(cliente.get("/").get_data(as_text=True))
    assert ">Instagram<" not in pie and ">LinkedIn<" not in pie


def _jsonld(html: str) -> list[dict]:
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]


def test_estudio_como_articulo(cliente):
    html = cliente.get("/estudio").get_data(as_text=True)
    articulos = [b for b in _jsonld(html) if b.get("@type") == "Article"]
    assert len(articulos) == 1
    a = articulos[0]
    org = "https://alcien.test/#organizacion"
    assert a["@context"] == "https://schema.org" and a["datePublished"] == "2026-12-10"
    assert a["author"]["@id"] == a["publisher"]["@id"] == org
    assert a["inLanguage"] == "es-MX"
    assert a["mainEntityOfPage"]["@id"] == "https://alcien.test/estudio"
    # Los textos son los de la propia página: el título es el h1 y la descripción es la meta descripción.
    h1 = re.search(r"<h1>(.*?)</h1>", html, re.S).group(1)
    assert a["headline"] == h1
    descripcion = re.search(r'<meta name="description" content="([^"]+)"', html).group(1)
    assert a["description"] == descripcion
