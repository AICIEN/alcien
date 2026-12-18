"""Pruebas del tablero guiado: el escaneo guardado, el cobro aparte, el acceso con su llave, los pasos y el reescaneo."""

from __future__ import annotations

import json

import embudo
from pruebas.test_web import buzon, cliente, tiendas  # noqa: F401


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
