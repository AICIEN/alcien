"""Salidas del escáner: reporte HTML para el cliente, JSON para guardar y CSV para estudios."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import __version__, marca
from .escaner import ESTADOS, ETIQUETAS_VIVO, PILARES, Resultado

CTA_PREDETERMINADO = (
    "Aicien Audit profundiza en estos hallazgos con una revisión consultiva del catálogo, las políticas "
    "y las barreras técnicas. Cuando el alcance lo incluye, documentamos observaciones puntuales de "
    "consultas en asistentes seleccionados, con fecha y contexto; no son una predicción ni garantía de "
    "recomendaciones. Aicien Connect acompaña la implementación por proyecto, con prioridades, entregables, "
    "tiempos y costos acordados."
)

_entorno = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "plantillas"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def _color(puntaje: int | None) -> str:
    if puntaje is None:
        return "#8a93a0"
    return "#1a7f4b" if puntaje >= 70 else "#a86a12" if puntaje >= 50 else "#c0392b"


def _fondo(puntaje: int | None) -> str:
    if puntaje is None:
        return "#eceff3"
    return "#e3f4ea" if puntaje >= 70 else "#fdf1dc" if puntaje >= 50 else "#fbe5e2"


# _color y _fondo son los del correo (embudo.py), que tiene sus propios estilos. Las páginas usan la marca:
# un solo acento a la vez, el del nivel (ver DESIGN.md).
NIVELES_PROPIOS = [(85, "Base técnica sólida"), (70, "Señales favorables"), (50, "Con fricción técnica"),
                   (30, "Barreras importantes"), (0, "Barreras críticas")]  # misma escala que escaner.py


def _acento(puntaje: int | None) -> str:
    """Grana de 0 a 49, Cempasúchil de 50 a 84 y Agave de 85 a 100. Sin puntaje: tinta (Carbón)."""
    if puntaje is None:
        return "tinta"
    return "agave" if puntaje >= 85 else "cempa" if puntaje >= 50 else "grana"


def _nivel_propio(puntaje: int | None) -> str:
    return "" if puntaje is None else next(n for minimo, n in NIVELES_PROPIOS if puntaje >= minimo)


_entorno.filters.update(color=_color, fondo=_fondo, acento=_acento, nivel_propio=_nivel_propio)
marca.registrar(_entorno)
_entorno.globals.update(PILARES=PILARES, ESTADOS=ESTADOS, ETIQUETAS_VIVO=ETIQUETAS_VIVO)


def html_reporte(resultados: list[Resultado], marca: str | None = None, contacto: str | None = None,
                 cta: str | None = None, titulo: str | None = None) -> str:
    if titulo is None:
        titulo = (f"Reporte completo de {resultados[0].nombre_tienda} para los agentes de IA" if len(resultados) == 1
                  else "Comparativo de preparación para agentes de IA")
    enlace = None
    if contacto and contacto.startswith(("http://", "https://", "mailto:")):
        enlace = contacto
    return _entorno.get_template("reporte.html").render(
        resultados=resultados, marca=marca, contacto=contacto, enlace=enlace,
        cta=cta or CTA_PREDETERMINADO, titulo=titulo,
        generado=datetime.now().strftime("%d/%m/%Y %H:%M"), version=__version__)


CTA_LLAMADA = (
    "Aicien Audit profundiza en los hallazgos con una revisión consultiva y una hoja de ruta priorizada. "
    "Si necesitas que ejecutemos los cambios, Aicien Connect se define por proyecto. En una llamada revisamos "
    "tu caso y acordamos el alcance, los tiempos y los costos."
)
# Texto corto para el CTA del resultado gratuito y los correos del embudo.
CTA_LLAMADA_CORTO = (
    "Agenda una llamada para revisar si necesitas una Aicien Audit o una implementación Aicien Connect. "
    "Definimos el alcance, los tiempos y los costos antes de empezar."
)


def html_reporte_gratis(resultados: list[Resultado], marca: str | None = None, folio: str | None = None,
                        liga_reporte: str | None = None, liga_llamada: str | None = None,
                        precio: str | None = None, precio_antes: str | None = None, cta: str | None = None,
                        correo: str | None = None, liga_resultado: str | None = None,
                        liga_whatsapp: str | None = None, estudio: dict | None = None,
                        precio_hasta: str | None = None, vendedor: str | None = None) -> str:
    """Reporte de la página pública: solo el puntaje general (y el del competidor, si lo dieron), más dos
    llamados: comprar el reporte completo (paso chico) y agendar la llamada de implementación (gancho grande)."""
    def segura(liga):
        return liga if liga and liga.startswith(("http://", "https://", "mailto:")) else None
    return _entorno.get_template("reporte_gratis.html").render(
        resultados=resultados, marca=marca, folio=folio, precio=precio, precio_antes=precio_antes,
        precio_hasta=precio_hasta, vendedor=vendedor,
        cta=cta or CTA_LLAMADA_CORTO, correo=correo,
        liga_reporte=segura(liga_reporte), liga_llamada=segura(liga_llamada),
        liga_resultado=segura(liga_resultado), liga_whatsapp=segura(liga_whatsapp), estudio=estudio,
        titulo=f"{resultados[0].nombre_tienda}: resultado de la evaluación técnica ({resultados[0].puntaje}/100)",
        generado=datetime.now().strftime("%d/%m/%Y %H:%M"))


def a_json(resultado: Resultado) -> str:
    return json.dumps(asdict(resultado), ensure_ascii=False, indent=2)


CAMPOS_CSV = [
    "tienda", "url", "plataforma", "puntaje", "nivel", "acceso", "catalogo", "confianza", "compra",
    "cobertura", "bots_bloqueados_robots", "agentes_bloqueados_firewall", "schema_producto",
    "oferta_completa", "visible_sin_js", "sitemap_fresco", "politicas", "carrito_legible",
    "perfil_ucp", "captcha", "fichas_revisadas", "errores",
]


def fila_csv(r: Resultado) -> dict:
    por_id = {x.id: x for x in r.revisiones}

    def fraccion(id_: str) -> str:
        x = por_id.get(id_)
        return "" if x is None or x.estado in ("no_evaluado", "info") else f"{x.fraccion:.2f}"

    def pilar(clave: str):
        valor = r.pilares.get(clave)
        return "" if valor is None else valor

    return {
        "tienda": r.nombre_tienda, "url": r.url_final, "plataforma": r.plataforma or "",
        "puntaje": r.puntaje, "nivel": r.nivel, "acceso": pilar("acceso"), "catalogo": pilar("catalogo"),
        "confianza": pilar("confianza"), "compra": pilar("compra"), "cobertura": r.cobertura,
        "bots_bloqueados_robots": " ".join(b.token for b in r.bots
                                           if not b.entrenamiento and (b.robots_inicio is False or b.robots_producto is False)),
        "agentes_bloqueados_firewall": " ".join(b.token for b in r.bots if b.en_vivo in ("bloqueado", "reto")),
        "schema_producto": fraccion("B3"), "oferta_completa": fraccion("B4"), "visible_sin_js": fraccion("B6"),
        "sitemap_fresco": fraccion("B2"), "politicas": fraccion("C1"), "carrito_legible": fraccion("D2"),
        "perfil_ucp": fraccion("D1"), "captcha": fraccion("D4"), "fichas_revisadas": len(r.paginas_producto),
        "errores": " | ".join(r.errores),
    }


def fila_error(url: str, mensaje: str) -> dict:
    fila = {campo: "" for campo in CAMPOS_CSV}
    fila.update(url=url, errores=mensaje)
    return fila


def escribir_csv(filas: list[dict], ruta: Path) -> None:
    with open(ruta, "w", newline="", encoding="utf-8-sig") as archivo:  # utf-8-sig: Excel abre bien los acentos
        escritor = csv.DictWriter(archivo, fieldnames=CAMPOS_CSV)
        escritor.writeheader()
        escritor.writerows(filas)
