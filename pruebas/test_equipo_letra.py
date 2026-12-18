"""Accesibilidad de la letra y el foco (B-10): ningún texto por debajo de 14 px y foco visible en todas las páginas."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLAS = RAIZ / "escaner_agentico" / "plantillas"
MINIMO = 14  # px

ARCHIVOS = sorted([*PLANTILLAS.glob("*.html"), *RAIZ.glob("static/**/*.css"), *RAIZ.glob("static/**/*.js")])
JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)
# font-size: 13px · font-size:.8rem · font-size: clamp(12px, 2vw, 18px) · font: 700 11px/1 ... · font-size="12" (SVG)
TAMANO = re.compile(r"font-size\s*:\s*([^;\"'{}]+)", re.I)
ATAJO = re.compile(r"(?<![\w-])font\s*:\s*([^;\"'{}]+)", re.I)
ATRIBUTO = re.compile(r"font-size\s*=\s*[\"']?\s*([\d.]+)", re.I)
MEDIDA = re.compile(r"(\d*\.?\d+)\s*(px|rem|em|pt)\b", re.I)
PALABRAS = re.compile(r"^\s*(xx-small|x-small|small|smaller)\b", re.I)
A_PX = {"px": 1, "rem": 16, "em": 16, "pt": 4 / 3}


def _chicos(texto: str) -> list[str]:
    """Las declaraciones de tamaño de letra legibles por debajo de 14 px (0 se permite: celdas de relleno en correos)."""
    texto = JINJA.sub(" ", texto)
    malos = []
    for regla in (TAMANO, ATAJO):
        for m in regla.finditer(texto):
            valor = m.group(1)
            if regla is ATAJO:  # en el atajo, el tamaño es la primera medida (lo que va después de «/» es el interlineado)
                medidas = MEDIDA.findall(valor.split("/")[0])[-1:]
            else:
                medidas = MEDIDA.findall(valor)
                if PALABRAS.match(valor):
                    malos.append(m.group(0).strip())
            for numero, unidad in medidas:
                px = float(numero) * A_PX[unidad.lower()]
                if 0 < px < MINIMO:
                    malos.append(m.group(0).strip())
    for m in ATRIBUTO.finditer(texto):
        if 0 < float(m.group(1)) < MINIMO:
            malos.append(m.group(0).strip())
    return malos


def test_el_detector_encuentra_letra_chica():
    assert _chicos("p{font-size:13px}")
    assert _chicos(".a{font-size: .8rem}")
    assert _chicos('<td style="font:700 11px/1 Menlo,monospace">')
    assert _chicos('<td style="font:{{ 700 if x else 500 }} 13px Menlo">')
    assert _chicos('<text font-size="12">')
    assert _chicos("h1{font-size:clamp(12px,2vw,18px)}")
    assert _chicos("small{font-size:smaller}")
    assert not _chicos("p{font-size:14px} b{font:700 16px/1.1 'Plus Jakarta Sans'} td{font-size:0;line-height:0}")
    assert not _chicos("h1{font-size:clamp(36px,4.4vw,64px)} a{font-size:14.5px} .x{font-size:1rem}")


@pytest.mark.parametrize("archivo", ARCHIVOS, ids=lambda p: p.name)
def test_ninguna_letra_por_debajo_de_14px(archivo):
    malos = _chicos(archivo.read_text(encoding="utf-8"))
    assert not malos, f"{archivo.name}: letra menor a {MINIMO}px: {malos}"


@pytest.mark.parametrize("archivo", [p for p in PLANTILLAS.glob("*.html") if "<html" in p.read_text(encoding="utf-8")
                                     and p.name not in {"correo.html", "reporte_diario.html"}], ids=lambda p: p.name)
def test_cada_pagina_tiene_foco_visible(archivo):
    """Las páginas completas traen su :focus-visible o heredan el de _cimientos.html (directo o por _simple.html)."""
    texto = archivo.read_text(encoding="utf-8")
    assert ":focus-visible" in texto or "_cimientos.html" in texto, archivo.name


def test_foco_de_la_marca_y_claro_sobre_fondos_oscuros():
    cimientos = (PLANTILLAS / "_cimientos.html").read_text(encoding="utf-8")
    assert ":focus-visible{outline:3px solid var(--ink)" in cimientos
    claro = re.search(r"([^}\n]*)\{outline-color:var\(--bg\)\}", cimientos)
    assert claro and all(c in claro.group(1) for c in (".oscura", ".banda-carbon", ".pie", ".pie-cta", ".oscuro"))
