"""Lectura de robots.txt según el estándar RFC 9309.

- Los grupos se eligen por coincidencia exacta del token (sin importar mayúsculas).
- Si ningún grupo nombra al bot, aplica el grupo "*".
- Gana la regla más larga que coincida; en empate gana Allow.
- Soporta comodines "*" y el ancla de fin "$".
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Grupo:
    agentes: list[str] = field(default_factory=list)
    reglas: list[tuple[str, str]] = field(default_factory=list)  # (allow|disallow, patrón)


@dataclass
class Robots:
    grupos: list[Grupo] = field(default_factory=list)
    sitemaps: list[str] = field(default_factory=list)
    existe: bool = True

    def reglas_para(self, token: str) -> list[tuple[str, str]]:
        token = token.lower()
        grupos = [g for g in self.grupos if token in g.agentes]
        if not grupos:
            grupos = [g for g in self.grupos if "*" in g.agentes]
        reglas: list[tuple[str, str]] = []
        for grupo in grupos:
            reglas.extend(grupo.reglas)
        return reglas

    def nombra_a(self, token: str) -> bool:
        return any(token.lower() in g.agentes for g in self.grupos)

    def permite(self, token: str, ruta: str = "/") -> bool:
        if not ruta.startswith("/"):
            ruta = "/" + ruta
        mejor: tuple[int, bool] | None = None
        for tipo, patron in self.reglas_para(token):
            if not patron:  # "Disallow:" vacío no bloquea nada
                continue
            if coincide(patron, ruta):
                largo, es_allow = len(patron), tipo == "allow"
                if mejor is None or largo > mejor[0] or (largo == mejor[0] and es_allow):
                    mejor = (largo, es_allow)
        return True if mejor is None else mejor[1]


def coincide(patron: str, ruta: str) -> bool:
    """Compara sin expresiones regulares: busca en orden los trozos entre asteriscos. Así, una regla llena de
    asteriscos (por error o a propósito) no deja colgado el escaneo."""
    ancla = patron.endswith("$")
    if ancla:
        patron = patron[:-1]
    inicio, *trozos = patron.split("*")
    if not ruta.startswith(inicio):
        return False
    pos = len(inicio)
    if not trozos:
        return not ancla or pos == len(ruta)
    for trozo in trozos[:-1]:
        pos = ruta.find(trozo, pos)
        if pos < 0:
            return False
        pos += len(trozo)
    ultimo = trozos[-1]
    if ancla:
        return len(ruta) - len(ultimo) >= pos and ruta.endswith(ultimo)
    return ruta.find(ultimo, pos) >= 0


def analizar(texto: str) -> Robots:
    robots = Robots()
    actual: Grupo | None = None
    ultimo_fue_agente = False
    for linea in texto.lstrip("﻿").splitlines():  # la marca de inicio (BOM) escondía el primer User-agent
        linea = linea.split("#", 1)[0].strip()
        if ":" not in linea:
            continue
        campo, valor = linea.split(":", 1)
        campo, valor = campo.strip().lower(), valor.strip()
        if campo == "user-agent":
            if actual is None or not ultimo_fue_agente:
                actual = Grupo()
                robots.grupos.append(actual)
            actual.agentes.append(valor.split("/")[0].strip().lower())
            ultimo_fue_agente = True
        elif campo in ("allow", "disallow"):
            if actual is not None:
                actual.reglas.append((campo, valor))
            ultimo_fue_agente = False
        elif campo == "sitemap" and valor:
            robots.sitemaps.append(valor)
    return robots
