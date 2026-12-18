"""Preguntas frecuentes de la landing: factura, privacidad, volver a escanear y quién arregla (B-19, L-07)."""

from __future__ import annotations

import embudo
from pruebas.test_web import buzon, cliente  # noqa: F401  (fixtures)


def test_preguntas_nuevas_en_la_landing(cliente, monkeypatch):
    monkeypatch.setattr(embudo.cfg, "limite_tienda_dia", 3)
    monkeypatch.setattr(embudo.cfg, "tiendas_por_correo", 3)
    monkeypatch.setattr(embudo.cfg, "correo_facturas", "facturas@alcien.test")
    html = cliente.get("/").get_data(as_text=True)
    for pregunta in ("¿Mi resultado es privado?", "¿Cuántas veces puedo volver a escanear?",
                     "¿Quién arregla lo que sale mal?", "¿Me dan factura?"):
        assert f"<summary>{pregunta}</summary>" in html, pregunta
    assert "hasta 3 veces en 24 horas" in html and "hasta 3 tiendas distintas en 30 días" in html
    assert 'href="mailto:facturas@alcien.test"' in html and "RFC" in html
    assert "{{" not in html and "[" not in html.split('id="preguntas"')[1].split("</section>")[0]


def test_sin_topes_ni_correo_no_pinta_datos_vacios(cliente):
    # el buzón de prueba deja los topes en 0 y sin correo de facturas: sale WhatsApp y no la pregunta de topes
    html = cliente.get("/").get_data(as_text=True)
    assert "¿Cuántas veces puedo volver a escanear?" not in html
    assert "¿Me dan factura?" in html and "mailto:" not in html.split("¿Me dan factura?")[1].split("</details>")[0]
