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


def test_la_oferta_y_sus_limites_quedan_claros(cliente, buzon):
    html = cliente.get("/").get_data(as_text=True)
    assert "diagnóstico automatizado y puntual" in html
    assert "Aicien Audit profundiza en los hallazgos" in html
    assert "no realiza compras reales" in html
    assert "Aicien Monitor" not in html


def test_paginas_explican_el_alcance_real_del_scanner(cliente, buzon):
    acerca = cliente.get("/acerca").get_data(as_text=True)
    metodo = cliente.get("/metodologia").get_data(as_text=True)
    ficha = cliente.get("/productos/reporte-completo").get_data(as_text=True)
    assert "no mide la probabilidad de que un asistente recomiende" in metodo.lower()
    assert "No valida las IP reales ni la experiencia dentro de sus asistentes" in metodo
    assert "El reporte no mide si un asistente recomienda tu tienda" in ficha
    assert "Aicien Audit" in acerca and "Aicien Connect" in acerca


def test_landing_describe_las_pruebas_sin_sobreprometer(cliente, buzon):
    html = cliente.get("/").get_data(as_text=True)
    metodo = cliente.get("/metodologia").get_data(as_text=True)
    assert "El Scanner revisa señales técnicas de páginas públicas" in html
    assert "no predice qué tienda recomendará un asistente" in html
    assert "Respuestas a user-agents identificados" in metodo
    assert "Señales de CAPTCHA en páginas revisadas" in metodo


def test_tablero_guiado_forma_parte_de_la_oferta_visible(cliente, buzon):
    landing = cliente.get("/").get_data(as_text=True)
    acerca = cliente.get("/acerca").get_data(as_text=True)
    assert 'href="/tablero">Tablero guiado</a>' not in landing
    assert "acompañamiento humano" in acerca
    assert "no un panel SaaS" in acerca


def test_reporte_y_estudio_no_prometen_resultados_de_asistentes(cliente, buzon):
    from escaner_agentico.reporte import CTA_PREDETERMINADO

    assert "no son una predicción ni garantía de recomendaciones" in CTA_PREDETERMINADO
    assert "medimos si ChatGPT" not in CTA_PREDETERMINADO
    estudio = cliente.get("/estudio").get_data(as_text=True)
    assert "detección preliminar de un documento UCP" in estudio
    assert "no son comparables 1:1 con escaneos actuales" in estudio
