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


PUBLICAS = ("/", "/acerca", "/metodologia", "/estudio", "/productos/reporte-completo", "/envios-y-devoluciones",
            "/terminos", "/privacidad", "/carrito")
BLOQUE = re.compile(r"<script[^>]*\btype=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)


def _revisa(nodo, camino: str, fallas: list[str]) -> None:
    """Que no haya campos vacíos ni None, y que cada @id sea una URL absoluta del dominio."""
    if nodo is None or nodo == "" or nodo == [] or nodo == {}:
        fallas.append(f"{camino}: vacío")
    elif isinstance(nodo, str) and not nodo.strip():
        fallas.append(f"{camino}: solo espacios")
    elif isinstance(nodo, dict):
        if "@id" in nodo and not (isinstance(nodo["@id"], str) and nodo["@id"].startswith("https://alcien.test/")):
            fallas.append(f"{camino}.@id: {nodo['@id']!r} no es URL absoluta del dominio")
        for clave, valor in nodo.items():
            _revisa(valor, f"{camino}.{clave}", fallas)
    elif isinstance(nodo, list):
        for i, valor in enumerate(nodo):
            _revisa(valor, f"{camino}[{i}]", fallas)


def _valida_paginas(cliente) -> int:
    bloques = 0
    for ruta in PUBLICAS:
        r = cliente.get(ruta)
        assert r.status_code == 200, ruta
        for i, crudo in enumerate(BLOQUE.findall(r.get_data(as_text=True))):
            bloques += 1
            try:
                datos = json.loads(crudo)
            except ValueError as exc:
                raise AssertionError(f"{ruta} bloque {i}: JSON inválido ({exc})") from exc
            principales = datos if isinstance(datos, list) else [datos]
            for d in principales:
                assert d.get("@context") == "https://schema.org", f"{ruta} bloque {i}: @context"
                assert d.get("@type"), f"{ruta} bloque {i}: sin @type"
            fallas: list[str] = []
            _revisa(datos, f"{ruta}[{i}]", fallas)
            assert not fallas, fallas
    return bloques


def test_datos_estructurados_validos_sin_configurar(cliente):
    assert _valida_paginas(cliente) >= 4  # Organization, WebSite, Article y Product


def test_datos_estructurados_validos_con_todo_configurado(cliente, monkeypatch):
    for k, v in dict(fundador="Persona de Prueba", fundador_bio="Bio de prueba.", fundador_foto="https://alcien.test/f.jpg",
                     fundador_liga="https://www.linkedin.com/in/prueba", domicilio="Calle de Prueba 1",
                     ciudad="Ciudad de México", correo="hola@alcien.test", instagram="https://www.instagram.com/prueba",
                     perfiles=["https://www.linkedin.com/company/prueba", "no-es-liga", ""]).items():
        monkeypatch.setattr(embudo.cfg, k, v)
    assert _valida_paginas(cliente) >= 4


def test_error_del_formulario_junto_al_campo_sin_javascript(cliente, monkeypatch):
    r = cliente.post("/escanear", data={"url": "tienda.mx", "nombre": "", "correo": "ana@x.mx", "acepto": "1"})
    html = r.get_data(as_text=True)
    assert r.status_code == 400
    nombre = re.search(r'<input id="nombre"[^>]*>', html).group(0)
    assert 'aria-invalid="true"' in nombre and 'aria-describedby="nombre-error"' in nombre and "autofocus" in nombre
    assert '<p class="error-campo" id="nombre-error">Escribe tu nombre.</p>' in html
    assert 'class="aviso-form error"' not in html  # no se repite arriba
    correo = re.search(r'<input id="correo"[^>]*>', html).group(0)
    assert "aria-invalid" not in correo and "autofocus" not in correo
    # Un error que no es de un campo (un tope) sigue saliendo arriba, como aviso. Con el tope en 0 no se escanea nada.
    monkeypatch.setattr(embudo.cfg, "limite_hora", 0)
    r = cliente.post("/escanear", data={"url": "tienda.mx", "nombre": "Ana", "correo": "ana@x.mx", "acepto": "1"},
                     headers={"X-Escaneo-Vivo": "1"})
    assert r.status_code == 429 and "campo" not in r.get_json()
    r = cliente.post("/escanear", data={"url": "tienda.mx", "nombre": "Ana", "correo": "ana@x.mx", "acepto": "1"})
    assert r.status_code == 429 and 'class="aviso-form error" role="alert"' in r.get_data(as_text=True)
    assert 'aria-invalid="true"' not in r.get_data(as_text=True)


def test_embudo_del_formulario_por_paso(cliente):
    from pruebas.test_web import ADMIN, IPHONE
    iphone = {"User-Agent": IPHONE}
    for objetivo in ("vio", "tienda", "paso2", "acepto", "envio", "tienda"):
        r = cliente.post("/m", json={"tipo": "formulario", "ruta": "/", "objetivo": objetivo,
                                     "destino": "https://otro.mx/?correo=ana@x.mx", "correo": "ana@x.mx"}, headers=iphone)
        assert r.status_code == 204
    # Nada que no sea el nombre de un paso: ni lo que se escribe ni pasos inventados
    for objetivo in ("ana@x.mx", "tienda.mx", "", None):
        cliente.post("/m", json={"tipo": "formulario", "ruta": "/", "objetivo": objetivo}, headers=iphone)
    cliente.post("/m", json={"tipo": "formulario", "ruta": "/ig", "objetivo": "vio"}, headers={"User-Agent": "GPTBot/1.0"})
    eventos = embudo.bd().consultar("SELECT * FROM eventos WHERE tipo = 'formulario' ORDER BY id")
    assert [e["objetivo"] for e in eventos] == ["vio", "tienda", "paso2", "acepto", "envio", "tienda"]
    assert all(e["destino"] is None and e["folio"] is None and e["ruta"] == "/" for e in eventos)
    assert len({e["visitante"] for e in eventos}) == 1
    crudo = json.dumps(eventos)
    assert "ana@x.mx" not in crudo and "otro.mx" not in crudo

    panel = cliente.get("/admin/analitica?dias=7", headers=ADMIN).get_data(as_text=True)
    assert "El formulario, paso por paso" in panel and "Pasaron al paso 2 (correo y nombre)" in panel


def test_el_formulario_avisa_cada_paso_sin_datos():
    from pathlib import Path
    raiz = Path(embudo.__file__).parent
    medir = (raiz / "static" / "medir.js").read_text(encoding="utf-8")
    assert "enviar({ tipo: 'formulario', objetivo: nombre })" in medir and "paso('vio')" in medir
    forma = (raiz / "escaner_agentico" / "plantillas" / "_escaneo.html").read_text(encoding="utf-8")
    pasos = re.findall(r"paso\('(\w+)'\)", forma)
    assert sorted(set(pasos)) == ["acepto", "envio", "paso2", "tienda"]
    assert "formulario:paso" in forma and "hasta qué paso del formulario" in (
        raiz / "escaner_agentico" / "plantillas" / "privacidad.html").read_text(encoding="utf-8")
