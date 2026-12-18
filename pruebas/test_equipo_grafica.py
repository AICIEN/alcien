"""B-03: la gráfica del mercado rotula «Hoy» en el año actual y la página da una sola cifra por dato."""

from __future__ import annotations

import re
from datetime import date

from escaner_agentico import mercado
from pruebas.test_web import buzon, cliente  # noqa: F401  (fixtures)


def _rotulos_hoy(html: str) -> list[str]:
    """Año de cada barra del SVG que lleva el rótulo «Hoy» (cada barra es un <g> con su <title>)."""
    return [g.group(1) for g in re.finditer(r"<g>\s*<title>(\d{4}):(.*?)</g>", html, flags=re.S)
            if ">Hoy</text>" in g.group(2)]


def _rotulos_hoy_movil(html: str) -> int:
    return html.count(">Hoy</span>")


def test_hoy_va_con_el_anio_actual(cliente):
    anios = [f["anio"] for f in mercado.serie()]
    hoy = date.today().year
    assert mercado.anio_actual() == hoy
    html = cliente.get("/").get_data(as_text=True)
    if hoy in anios:
        assert _rotulos_hoy(html) == [str(hoy)]
        assert _rotulos_hoy_movil(html) == 1
    assert "2025" not in _rotulos_hoy(html) or hoy == 2025


def test_hoy_se_mueve_solo_con_el_anio(cliente, monkeypatch):
    """Las plantillas llaman anio_actual() al dibujar, así que basta con cambiar la fecha de hoy."""
    for otro in (2025, 2027, 2030):
        monkeypatch.setattr(mercado, "date", type("Fecha", (), {"today": staticmethod(lambda o=otro: date(o, 12, 18))}))
        html = cliente.get("/").get_data(as_text=True)
        assert _rotulos_hoy(html) == [str(otro)]
        assert _rotulos_hoy_movil(html) == 1


def test_landing_una_sola_cifra_por_dato(cliente):
    html = cliente.get("/").get_data(as_text=True)
    montos = {int(n.replace(",", "")) for n in re.findall(r"\$(\d[\d,]*)", html)}
    for f in mercado.serie():
        if f["agentes"] < 20:                   # cifras chicas: no se distinguen de otros montos de la página
            continue
        bueno = int(f["etiqueta"].lstrip("$").replace(",", ""))
        cercanos = {m for m in montos if abs(m - f["agentes"]) <= 0.05 * f["agentes"]}
        assert cercanos == {bueno}, (f["anio"], cercanos)
    assert mercado.serie()[-1]["etiqueta"] + " mil millones" in mercado.contexto()["conclusion"]


def test_llms_txt_usa_la_misma_cifra(cliente):
    texto = cliente.get("/llms.txt").get_data(as_text=True)
    ultimo = mercado.serie()[-1]["etiqueta"]
    assert f"{ultimo} mil millones" in texto
    assert "$270 " not in texto
