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
    # (bot, siguiente bot): una línea Crawl-delay entre los dos hace que no todos los lectores junten sus reglas igual
    ambiguos: list[tuple[str, str]] = field(default_factory=list)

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
        regla = self.regla(token, ruta)
        return regla is None or regla[0] == "allow"

    def regla(self, token: str, ruta: str) -> tuple[str, str] | None:
        """(allow|disallow, patrón) que decide esa ruta; None si ninguna regla la toca."""
        mejor: tuple[str, str] | None = None
        for tipo, patron in self.reglas_para(token):
            if not patron or not coincide(patron, ruta):  # "Disallow:" vacío no bloquea nada
                continue
            if mejor is None or len(patron) > len(mejor[1]) or len(patron) == len(mejor[1]) and tipo == "allow":
                mejor = (tipo, patron)
        return mejor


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
    tras_crawl_delay = False
    for linea in texto.lstrip("\ufeff").splitlines():  # la marca de inicio (BOM) escondía el primer User-agent
        linea = linea.split("#", 1)[0].strip()
        if ":" not in linea:
            continue
        campo, valor = linea.split(":", 1)
        campo, valor = campo.strip().lower(), valor.strip()
        if campo == "user-agent":
            if actual is None or not ultimo_fue_agente:
                actual = Grupo()
                robots.grupos.append(actual)
            agente = valor.split("/")[0].strip()
            if tras_crawl_delay and ultimo_fue_agente and ultimo_agente.lower() != agente.lower():
                robots.ambiguos.append((ultimo_agente, agente))
            actual.agentes.append(agente.lower())
            ultimo_fue_agente, ultimo_agente, tras_crawl_delay = True, agente, False
        elif campo in ("allow", "disallow"):
            if actual is not None:
                actual.reglas.append((campo, valor))
            ultimo_fue_agente = False
        elif campo == "crawl-delay":
            # La norma no lo reconoce: se lo salta y junta los dos User-agent en un grupo. Aquí se lee igual.
            tras_crawl_delay = True
        elif campo == "sitemap" and valor:
            robots.sitemaps.append(valor)
    return robots
