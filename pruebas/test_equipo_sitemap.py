"""Sitemap con la fecha del último cambio real de cada página (G-02) e IndexNow (G-03), sin tocar la red."""

from __future__ import annotations

import json
from xml.etree import ElementTree

import pytest

import embudo
import indexnow
import web

NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
LLAVE = "a1b2c3d4e5f6a7b8c9d0"


@pytest.fixture
def sitio(tmp_path, monkeypatch):
    monkeypatch.setattr(embudo.cfg, "leads", tmp_path / "datos" / "leads.csv")
    monkeypatch.setattr(embudo.cfg, "url_publica", "https://alcien.test")
    monkeypatch.setattr(embudo, "_bases", {})
    monkeypatch.delenv(indexnow.VARIABLE, raising=False)
    return web.app.test_client()


def _lastmods(cliente) -> dict[str, str]:
    raiz = ElementTree.fromstring(cliente.get("/sitemap.xml").get_data())
    return {u.findtext("s:loc", "", NS): u.findtext("s:lastmod", "", NS) for u in raiz.findall("s:url", NS)}


def _que_sea(monkeypatch, dia: str):
    class Reloj:
        @staticmethod
        def now(tz=None):
            from datetime import datetime
            return datetime.fromisoformat(f"{dia}T12:00:00").replace(tzinfo=tz)
    monkeypatch.setattr(web, "datetime", Reloj)


def test_lastmod_cambia_solo_en_la_pagina_que_cambio(sitio, monkeypatch):
    _que_sea(monkeypatch, "2026-12-01")
    primero = _lastmods(sitio)
    assert set(primero.values()) == {"2026-12-01"} and len(primero) == len(web.PAGINAS)

    # Otro despliegue días después sin cambios: nadie cambia de fecha.
    _que_sea(monkeypatch, "2026-12-10")
    assert _lastmods(sitio) == primero

    # Cambia la plantilla de /terminos (y solo esa): solo su lastmod pasa al día del cambio.
    original = web.terminos
    monkeypatch.setitem(web.PAGINAS, "/terminos", lambda: original() + "<!-- cláusula nueva -->")
    despues = _lastmods(sitio)
    assert despues.pop("https://alcien.test/terminos") == "2026-12-10"
    assert set(despues.values()) == {"2026-12-01"}

    # Un cambio en lo que muestra varias páginas (el precio) les cambia la fecha a las que lo muestran.
    _que_sea(monkeypatch, "2026-12-15")
    monkeypatch.setattr(embudo.cfg, "precio", 249)
    tercero = _lastmods(sitio)
    assert tercero["https://alcien.test/productos/reporte-completo"] == "2026-12-15"


def test_las_huellas_no_cambian_entre_peticiones(sitio):
    assert web._huellas() == web._huellas()


def test_la_fecha_se_guarda_en_la_base_y_sobrevive_al_reinicio(sitio, monkeypatch):
    _que_sea(monkeypatch, "2026-11-20")
    web.fechas_de_paginas()  # lo que hace gunicorn.conf.py al arrancar
    monkeypatch.setattr(embudo, "_bases", {})  # proceso nuevo, misma base en /data
    _que_sea(monkeypatch, "2026-12-18")
    assert set(_lastmods(sitio).values()) == {"2026-11-20"}


def test_archivo_de_la_llave_solo_con_la_variable(sitio, monkeypatch):
    assert sitio.get(f"/{LLAVE}.txt").status_code == 404
    monkeypatch.setenv(indexnow.VARIABLE, LLAVE)
    r = sitio.get(f"/{LLAVE}.txt")
    assert r.status_code == 200 and r.get_data(as_text=True) == LLAVE and r.mimetype == "text/plain"
    assert sitio.get("/otra-cosa-cualquiera.txt").status_code == 404
    assert sitio.get("/robots.txt").get_data(as_text=True) != LLAVE  # las demás .txt siguen igual
    monkeypatch.setenv(indexnow.VARIABLE, "corta")  # llave fuera del formato del protocolo: no se sirve
    assert sitio.get("/corta.txt").status_code == 404


def test_script_arma_el_json_de_indexnow(sitio, monkeypatch, capsys):
    monkeypatch.setenv(indexnow.VARIABLE, LLAVE)
    monkeypatch.setenv("ESCANER_URL_PUBLICA", "https://alcien.test")
    _que_sea(monkeypatch, "2026-12-01")
    sitio.get("/sitemap.xml")
    _que_sea(monkeypatch, "2026-12-18")
    original = web.acerca
    monkeypatch.setitem(web.PAGINAS, "/acerca", lambda: original() + "<p>nuevo</p>")

    pedidas, enviados = [], []

    def obtener(url):  # en vez de la red, la app en esta misma prueba
        pedidas.append(url)
        r = sitio.get(url.replace("https://alcien.test", ""))
        assert r.status_code == 200
        return r.get_data()

    monkeypatch.setattr(indexnow, "_obtener", obtener)
    monkeypatch.setattr(indexnow, "_enviar", lambda cuerpo: enviados.append(json.loads(json.dumps(cuerpo))) or 200)

    assert indexnow.main([]) == 0
    cuerpo = enviados[0]
    assert cuerpo == {"host": "alcien.test", "key": LLAVE, "keyLocation": f"https://alcien.test/{LLAVE}.txt",
                      "urlList": [f"https://alcien.test{r}" for r in web.PAGINAS]}
    assert pedidas == [f"https://alcien.test/{LLAVE}.txt", "https://alcien.test/sitemap.xml"]
    assert "Mandé 14 URL" in capsys.readouterr().out

    # --desde: solo las que cambiaron desde esa fecha
    assert indexnow.main(["--desde", "2026-12-18"]) == 0
    assert enviados[1]["urlList"] == ["https://alcien.test/acerca"]


def test_script_sin_variable_no_hace_nada(monkeypatch, capsys):
    monkeypatch.delenv(indexnow.VARIABLE, raising=False)
    monkeypatch.setattr(indexnow, "_obtener", lambda url: pytest.fail("no debe pedir nada"))
    monkeypatch.setattr(indexnow, "_enviar", lambda cuerpo: pytest.fail("no debe mandar nada"))
    assert indexnow.main([]) == 0
    assert "Falta ESCANER_INDEXNOW_LLAVE" in capsys.readouterr().out


def test_script_no_manda_si_la_llave_no_esta_publicada(monkeypatch, capsys):
    monkeypatch.setenv(indexnow.VARIABLE, LLAVE)
    monkeypatch.setattr(indexnow, "_obtener", lambda url: b"<html>404</html>")
    monkeypatch.setattr(indexnow, "_enviar", lambda cuerpo: pytest.fail("no debe mandar nada"))
    assert indexnow.main(["--base", "https://alcien.test"]) == 1
    assert "No mandé nada" in capsys.readouterr().out


def test_armar_deja_fuera_urls_de_otro_dominio():
    cuerpo = indexnow.armar("https://alcien.test", LLAVE, ["https://alcien.test/", "https://otro.test/x"])
    assert cuerpo["urlList"] == ["https://alcien.test/"]
