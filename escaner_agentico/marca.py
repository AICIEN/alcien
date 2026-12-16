"""Identidad de Al Cien para reportes, páginas y correos: paleta, logo y datos de mercado.

La fuente del logo es el <symbol id="al-logo"> de la página de inicio (landing.html): si cambia ahí, cambia en
todos lados. Para correos se usa static/logo-correo.png (Gmail y Outlook no muestran SVG).
"""

from __future__ import annotations

import re
from pathlib import Path

from markupsafe import Markup

from . import mercado

PALETA = {
    "fondo": "#F7F4EC", "papel": "#FBFAF6", "arena": "#ECE7DB", "linea": "#D8D2C4",
    "tinta": "#111111", "suave": "#4A463F", "grana": "#9E1B1B", "grana2": "#7F1515",
    "cempa": "#F4C430", "agave": "#1E6B4B",
}
FUENTES_WEB = "https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap"
LOGO_CORREO = "/static/logo-correo.png"
LEMA = "Tu tienda, lista para los agentes de IA"

_LANDING = Path(__file__).parent / "plantillas" / "_logo.html"  # el símbolo del logo que usa la landing
_coincidencia = re.search(r'<symbol id="al-logo" viewBox="0 0 661 106">(.*?)</symbol>',
                          _LANDING.read_text(encoding="utf-8"), re.S)
_SIMBOLO = _coincidencia.group(1) if _coincidencia else ""


def logo(alto: int = 28, tinta: str = PALETA["tinta"], acento: str = PALETA["grana"]) -> Markup:
    """Logo en SVG en línea (para páginas y reportes; no para correos)."""
    if not _SIMBOLO:
        return Markup(f'<b style="font-weight:800;color:{tinta}">AL CIEN</b>')
    ancho = round(alto * 661 / 106)
    return Markup(f'<svg class="logo" width="{ancho}" height="{alto}" viewBox="0 0 661 106" role="img" '
                  f'aria-label="Al Cien" style="--lp:{tinta};--lm:{acento}">{_SIMBOLO}</svg>')


def registrar(entorno) -> None:
    entorno.globals.update(logo=logo, mercado=mercado.contexto(), P=PALETA, FUENTES_WEB=FUENTES_WEB, LEMA=LEMA)
