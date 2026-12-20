"""Las campañas de Meta de Al Cien, escritas como datos: el plan vive aquí y en git, no en la memoria de nadie.

Este programa crea en la cuenta publicitaria lo que dice PLAN, siempre en pausa, y nunca crea algo dos veces: busca
cada campaña, conjunto, creativo y anuncio por su nombre. Nada gasta hasta que alguien corre `activar --pagar`, y eso
solo se hace con el permiso del dueño. El tablero /admin/redes lee los anuncios y sus resultados por su cuenta.

Uso, desde la carpeta del proyecto (railway run pone las variables sin imprimirlas):
  railway run -s web -- python campanas.py plan                 lo que hay y lo que se crearía; no toca nada
  railway run -s web -- python campanas.py crear                crea lo que falte, todo en pausa
  railway run -s web -- python campanas.py estado               estado, revisión de Meta y presupuesto de cada cosa
  railway run -s web -- python campanas.py activar --pagar      empieza a gastar (solo con permiso del dueño);
                                                                 con --desde-ya arranca en ese momento y no en INICIO
  railway run -s web -- python campanas.py ajustar              lleva a la cuenta el público, las plataformas y la meta
                                                                 de cada conjunto según PLAN, y pausa lo que PLAN marca
                                                                 como inactivo (nunca prende nada; con --ver solo dice)
  railway run -s web -- python campanas.py pausar               freno de mano: pausa todas las campañas del plan
  railway run -s web -- python campanas.py pausar AC2           pausa solo esa campaña
  railway run -s web -- python campanas.py presupuesto AC1 75   cambia el presupuesto diario (en pesos) de un conjunto

Reglas de Meta que el plan ya cumple: special_ad_categories vacío; el presupuesto va en cada conjunto y no se comparte
(is_adset_budget_sharing_enabled=false); los montos van en centavos; nada sale en Audience Network.
Para cambiar el plan (presupuesto, público, publicaciones), cambia PLAN, corre las pruebas y súbelo: así queda
constancia de cada decisión. Un cambio de presupuesto mayor a 20 o 30% reinicia el aprendizaje de Meta.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import redes

SITIO = "https://aicien.com.mx/"
INICIO = "2026-12-16T00:00:00-0600"  # el dueño pidió arrancar de inmediato, el 16 de diciembre (hora del centro de México)
FIN = "2027-01-06T23:59:00-0600"  # último minuto del plan
PAUSA_META = 31  # Meta acepta un cambio por conjunto cada 30 segundos (error 613 si llegan dos seguidos)
TOPE_PESOS = 2150  # lo que el dueño aprobó para anuncios, sin IVA; el límite de gasto de la cuenta debe estar puesto

# Públicos: identificadores de la API de Meta, buscados el 16 de diciembre de 2026 (search, type=adinterest y
# adTargetingCategory class=behaviors). Tamaño estimado en México, de 25 a 54 años, Facebook e Instagram:
# (plataforma de tienda o administra una tienda) y (señal de negocio): de 4.1 a 4.8 millones de personas.
PLATAFORMAS = {"6003230166788": "Shopify (software)", "6015859819015": "WooCommerce", "6003199702082": "Wix.com"}
TIENDAS = {"6377178995383": "Administradores de tiendas"}
NEGOCIO = {"6003136069408": "Pequeñas y medianas empresas (negocios y finanzas)",
           "6014483580000": "Negocios Y Emprendimientos"}
DUENOS = {"6002714898572": "Pequeños empresarios",
          "6020530250383": "Administradores de páginas de comercio minorista",
          "6297846662583": "Administradores de un perfil de empresa de Instagram"}
ESPANOL = 1002  # «Español (todos)»


def _lista(ids: dict) -> list[dict]:
    return [{"id": k, "name": v} for k, v in ids.items()]


POSICIONES = {"facebook": ["feed", "facebook_reels", "story"], "instagram": ["stream", "reels", "story"]}


def publico(abierto: bool, redes_: tuple[str, ...] = ("facebook", "instagram"), historias: bool = True) -> dict:
    """Dueños de tienda en línea en México, en las redes y posiciones que se pidan (nunca Audience Network).

    Abierto (Advantage+): el público es una sugerencia y Meta puede salirse de él; la edad mínima sí es un límite.
    El 16 de diciembre de 2026 eso fue casi todo México de 25 años en adelante (65 a 76 millones de personas): con
    la meta de clics, Meta buscó a quien pica más barato, no a dueños de tienda.
    Cerrado: solo quien cumple las dos condiciones (señal de tienda en línea y señal de negocio), de 25 a 54 años.
    Sin historias donde hace falta comentar (en las historias no se puede).
    """
    base = {"geo_locations": {"countries": ["MX"]}, "publisher_platforms": list(redes_)}
    for red in redes_:
        base[f"{red}_positions"] = [p for p in POSICIONES[red] if historias or p != "story"]
    if abierto:
        return base | {"age_min": 25, "age_max": 65, "age_range": [25, 54],
                       "flexible_spec": [{"interests": _lista(PLATAFORMAS | NEGOCIO),
                                          "behaviors": _lista(TIENDAS | DUENOS)}],
                       "targeting_automation": {"advantage_audience": 1}}
    return base | {"age_min": 25, "age_max": 54, "locales": [ESPANOL],
                   "flexible_spec": [{"interests": _lista(PLATAFORMAS), "behaviors": _lista(TIENDAS)},
                                     {"interests": _lista(NEGOCIO), "behaviors": _lista(DUENOS)}],
                   "targeting_automation": {"advantage_audience": 0}}


@dataclass(frozen=True)
class Anuncio:
    nombre: str
    publicacion: str  # id de la publicación de Instagram que se promueve (se conserva su texto y sus comentarios)
    liga: bool = True  # botón «Más información» que lleva al sitio con las etiquetas utm


@dataclass(frozen=True)
class Campana:
    clave: str
    nombre: str
    objetivo: str
    conjunto: str
    meta: str  # optimization_goal
    destino: str  # destination_type
    pesos_dia: int
    abierto: bool
    anuncios: tuple[Anuncio, ...]
    redes: tuple[str, ...] = ("facebook", "instagram")
    historias: bool = True
    activa: bool = True  # False: `ajustar` la pausa y `activar` no la prende


# 16 de diciembre de 2026, tras el primer día (análisis completo en /admin/redes y en el reporte diario):
# - AC1 salió 97% en el feed de Facebook, a casi todo México: 43 clics a $1, 2 a 3 segundos de video en promedio y
#   ningún escaneo. Pasa a público cerrado (las dos señales, de 25 a 54 años) y a optimizar por visitas que sí cargan
#   la página (LANDING_PAGE_VIEWS) en vez de clics, que en el feed incluyen muchos toques sin querer.
# - AC2 gastó $37 en 195 impresiones (siete veces lo que cuesta AC1 por impresión): 37 me gusta y ningún comentario.
#   Se pausó ese día y el dueño la volvió a prender esa misma noche. Ojo: el anuncio es una copia de la publicación,
#   con sus propios comentarios, y el tablero solo cuenta los CIEN de la publicación.
PLAN = (
    # El conjunto conserva su nombre («público abierto»): así se encuentra en la cuenta; su público ya es cerrado.
    Campana("AC1", "AC1 Visitas al sitio", "OUTCOME_TRAFFIC", "AC1 Dueños de tienda, público abierto",
            "LANDING_PAGE_VIEWS", "WEBSITE", 30, False, (  # 20 dic: $60 → $30 hasta que salga La Escena
                Anuncio("AC1 Reel con voz: comercio agéntico en un minuto", "17909978838607180"),
                Anuncio("AC1 Reel: si no estabas en Google, no existías", "18237646048325335"),
                Anuncio("AC1 Carrusel: así funciona el escaneo gratis", "18122078066279773"),
            ), redes=("instagram",)),  # 20 dic: 3 de cada 4 visitas de Facebook se iban en 1 s; el dueño la pasa a Instagram
    Campana("AC2", "AC2 Comentarios CIEN", "OUTCOME_ENGAGEMENT", "AC2 Dueños de tienda, público cerrado",
            "POST_ENGAGEMENT", "ON_POST", 40, False, (
                Anuncio("AC2 Carrusel: 5 cosas que le impiden a la IA leer tu tienda", "17932481409434275", liga=False),
                Anuncio("AC2 Reel: ¿ChatGPT puede leer tu tienda?", "18085863377718183", liga=False),
            ), redes=("instagram",), historias=False),
)


# ---------- lo que se manda a Meta ----------

def datos_campana(c: Campana) -> dict:
    return {"name": c.nombre, "objective": c.objetivo, "status": "PAUSED", "buying_type": "AUCTION",
            "special_ad_categories": [], "is_adset_budget_sharing_enabled": False}


def datos_conjunto(c: Campana, campana_id: str) -> dict:
    return {"name": c.conjunto, "campaign_id": campana_id, "status": "PAUSED", "daily_budget": c.pesos_dia * 100,
            "billing_event": "IMPRESSIONS", "optimization_goal": c.meta, "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "destination_type": c.destino, "targeting": publico(c.abierto, c.redes, c.historias),
            "start_time": _por_venir(INICIO),
            "end_time": FIN}


def _fecha(texto: str) -> datetime:
    return datetime.strptime(texto, "%Y-%m-%dT%H:%M:%S%z")


def _por_venir(momento: str) -> str | None:
    """El momento si todavía no llega; si ya pasó, nada (Meta empieza en cuanto se activa)."""
    return momento if _fecha(momento) > datetime.now(redes.MEXICO) else None


def datos_creativo(a: Anuncio, pagina: str, ig: str) -> dict:
    datos = {"name": a.nombre, "object_id": pagina, "instagram_user_id": ig, "source_instagram_media_id": a.publicacion}
    if a.liga:
        datos["call_to_action"] = {"type": "LEARN_MORE", "value": {"link": SITIO}}
        datos["url_tags"] = redes.ETIQUETAS_ANUNCIO
    return datos


def datos_anuncio(a: Anuncio, conjunto_id: str, creativo_id: str) -> dict:
    return {"name": a.nombre, "adset_id": conjunto_id, "creative": {"creative_id": creativo_id}, "status": "PAUSED"}


def formulario(params: dict) -> dict:
    """Valores como los pide la API: dict y list en JSON; True y False como true y false."""
    return {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else
                "true" if v is True else "false" if v is False else str(v))
            for k, v in params.items() if v is not None}


def _enviar(ruta: str, **params) -> dict:
    """POST a la API Graph. Los errores traen la explicación de Meta, nunca la llave."""
    datos = formulario(params) | {"access_token": redes.TOKEN}
    pedido = Request(f"{redes.API}/{redes.VERSION}/{ruta.lstrip('/')}", data=urlencode(datos).encode(),
                     headers={"User-Agent": "alcien-panel/1"}, method="POST")
    try:
        with urlopen(pedido, timeout=60) as r:
            return json.loads(r.read() or b"{}")
    except HTTPError as e:
        try:
            error = json.loads(e.read() or b"{}").get("error") or {}
        except ValueError:
            error = {}
        partes = (error.get("message") or f"HTTP {e.code}", error.get("error_user_title"), error.get("error_user_msg"))
        raise redes.ErrorMeta(" ".join(p for p in partes if p), error.get("code")) from None
    except (URLError, TimeoutError, OSError) as e:
        raise redes.ErrorMeta(f"sin conexión con Meta ({e.__class__.__name__})") from None


def _por_nombre(ruta: str, campos: str = "id,name") -> dict[str, dict]:
    return {f["name"]: f for f in redes._todos(ruta, maximo=500, fields=campos, limit=200) if f.get("name")}


def _activos() -> dict:
    a = redes.activos()
    if not (a.get("cuenta") and a.get("pagina") and a.get("ig")):
        raise SystemExit("La llave no ve la cuenta publicitaria, la página o el Instagram.")
    return a


# ---------- comandos ----------

def aplicar(escribir: bool) -> list[str]:
    """Crea (o, sin escribir, solo dice) lo que falta del plan. Todo nace en pausa."""
    a = _activos()
    cuenta, hechos = a["cuenta"], []
    campanas = _por_nombre(f"{cuenta}/campaigns")
    creativos = _por_nombre(f"{cuenta}/adcreatives")
    for c in PLAN:
        campana = campanas.get(c.nombre)
        if not campana:
            hechos.append(f"campaña nueva: {c.nombre} ({redes.OBJETIVOS.get(c.objetivo, c.objetivo)})")
            campana = _enviar(f"{cuenta}/campaigns", **datos_campana(c)) if escribir else {}
        conjuntos = _por_nombre(f"{campana['id']}/adsets") if campana.get("id") else {}
        conjunto = conjuntos.get(c.conjunto)
        if not conjunto:
            hechos.append(f"conjunto nuevo: {c.conjunto}, ${c.pesos_dia} al día")
            conjunto = _enviar(f"{cuenta}/adsets", **datos_conjunto(c, campana["id"])) if escribir else {}
        anuncios = _por_nombre(f"{conjunto['id']}/ads") if conjunto.get("id") else {}
        for anuncio in c.anuncios:
            if anuncio.nombre in anuncios:
                continue
            creativo = creativos.get(anuncio.nombre)
            if not creativo:
                hechos.append(f"creativo nuevo: {anuncio.nombre}")
                creativo = _enviar(f"{cuenta}/adcreatives", **datos_creativo(anuncio, a["pagina"], a["ig"])) \
                    if escribir else {}
                creativos[anuncio.nombre] = creativo
            hechos.append(f"anuncio nuevo, en pausa: {anuncio.nombre}")
            if escribir:
                _enviar(f"{cuenta}/ads", **datos_anuncio(anuncio, conjunto["id"], creativo["id"]))
    return hechos


def gasto_maximo(hoy: date | None = None) -> int:
    """Lo más que puede gastar el plan desde hoy hasta FIN si nadie lo toca (presupuesto diario por días)."""
    hoy = max(hoy or datetime.now(redes.MEXICO).date(), date.fromisoformat(INICIO[:10]))
    dias = max(0, (date.fromisoformat(FIN[:10]) - hoy).days + 1)
    return sum(c.pesos_dia for c in PLAN if c.activa) * dias


def _estado(x: dict) -> str:
    estado = x.get("effective_status") or x.get("status") or ""
    return redes.ESTADOS.get(estado, estado)


def estado() -> list[str]:
    cuenta = _activos()["cuenta"]
    info = redes._pedir(cuenta, fields="name,account_status,spend_cap,amount_spent,currency")
    tope, gastado = int(info.get("spend_cap") or 0) / 100, int(info.get("amount_spent") or 0) / 100
    lineas = [f"Cuenta {info.get('name')} ({cuenta}): gastado ${gastado:,.2f}; límite de gasto " +
              (f"${tope:,.2f}" if tope else "sin poner")]
    campanas = _por_nombre(f"{cuenta}/campaigns", "id,name,effective_status")
    for c in PLAN:
        campana = campanas.get(c.nombre)
        if not campana:
            lineas.append(f"{c.nombre}: todavía no existe")
            continue
        lineas.append(f"{c.nombre} ({campana['id']}): {_estado(campana)}")
        for conjunto in redes._todos(f"{campana['id']}/adsets", fields="id,name,effective_status,daily_budget"):
            lineas.append(f"  {conjunto['name']}: {_estado(conjunto)}, "
                          f"${int(conjunto.get('daily_budget') or 0) / 100:,.0f} al día")
            for anuncio in redes._todos(f"{conjunto['id']}/ads", fields="id,name,effective_status,ad_review_feedback"):
                motivos = "; ".join(f"{v}" for v in ((anuncio.get("ad_review_feedback") or {}).get("global") or {})
                                    .values())
                lineas.append(f"    {anuncio['name']} ({anuncio['id']}): {_estado(anuncio)}" +
                              (f". Meta dice: {motivos}" if motivos else ""))
    return lineas


def _del_plan(cuenta: str) -> list[tuple[Campana, dict]]:
    campanas = _por_nombre(f"{cuenta}/campaigns")
    return [(c, campanas[c.nombre]) for c in PLAN if c.nombre in campanas]


def activar(pagar: bool, desde_ya: bool = False, clave: str | None = None) -> list[str]:
    if not pagar:
        raise SystemExit("Activar gasta dinero: solo con el permiso del dueño, y con --pagar.")
    cuenta = _activos()["cuenta"]
    info = redes._pedir(cuenta, fields="spend_cap,amount_spent,account_status")
    tope = int(info.get("spend_cap") or 0) / 100
    if not tope or tope > TOPE_PESOS:
        raise SystemExit(f"Antes pon el límite de gasto de la cuenta en ${TOPE_PESOS:,} (Configuración de pagos). "
                         f"Hoy está en {'nada' if not tope else f'${tope:,.0f}'}.")
    if info.get("account_status") != 1:
        raise SystemExit("La cuenta publicitaria no está activa.")
    hechos = []
    # Con --desde-ya cada conjunto arranca en dos minutos, aunque su inicio guardado sea después.
    ya = (datetime.now(redes.MEXICO) + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S%z") if desde_ya else None
    for c, campana in _del_plan(cuenta):
        if clave and c.clave != clave.upper():
            continue
        if not c.activa:
            hechos.append(f"sigue en pausa: {c.nombre} (PLAN la marca inactiva)")
            continue
        for conjunto in redes._todos(f"{campana['id']}/adsets", fields="id,name"):
            for anuncio in redes._todos(f"{conjunto['id']}/ads", fields="id,name"):
                _enviar(anuncio["id"], status="ACTIVE")
            _enviar(conjunto["id"], status="ACTIVE", start_time=ya)
        _enviar(campana["id"], status="ACTIVE")
        hechos.append(f"activa: {c.nombre}, ${c.pesos_dia} al día")
    if clave and not hechos:
        raise SystemExit(f"No hay campaña {clave} en la cuenta.")
    return hechos


def pausar(clave: str | None = None) -> list[str]:
    hechos = []
    for c, campana in _del_plan(_activos()["cuenta"]):
        if clave and c.clave != clave.upper():
            continue
        _enviar(campana["id"], status="PAUSED")
        hechos.append(f"en pausa: {c.nombre}")
    if clave and not hechos:
        raise SystemExit(f"No hay campaña {clave} en la cuenta.")
    return hechos


def _cambios_conjunto(c: Campana, actual: dict) -> list[str]:
    """Lo que difiere entre el conjunto en la cuenta y PLAN, en las piezas que deciden a quién y dónde se le muestra."""
    quiero, hay = publico(c.abierto, c.redes, c.historias), actual.get("targeting") or {}
    cambios = []
    if actual.get("optimization_goal") != c.meta:
        cambios.append(f"meta {actual.get('optimization_goal')} → {c.meta}")
    for campo in ("publisher_platforms", "facebook_positions", "instagram_positions", "age_min", "age_max"):
        a, b = hay.get(campo), quiero.get(campo)
        if isinstance(a, list) or isinstance(b, list):
            a, b = sorted(map(str, a or [])), sorted(map(str, b or []))
        if a != b:
            cambios.append(f"{campo} {hay.get(campo)} → {quiero.get(campo)}")
    if (hay.get("targeting_automation") or {}).get("advantage_audience") != \
            quiero["targeting_automation"]["advantage_audience"]:
        cambios.append("público abierto → cerrado" if not c.abierto else "público cerrado → abierto")
    if len(hay.get("flexible_spec") or []) != len(quiero["flexible_spec"]):
        cambios.append(f"condiciones del público {len(hay.get('flexible_spec') or [])} → {len(quiero['flexible_spec'])}")
    return cambios


def ajustar(escribir: bool = True) -> list[str]:
    """Lleva a la cuenta el público, las plataformas y la meta de cada conjunto como dice PLAN, y pausa las campañas
    que PLAN marca como inactivas. Nunca prende nada ni sube presupuestos: eso es de `activar` y `presupuesto`."""
    hechos = []
    for c, campana in _del_plan(_activos()["cuenta"]):
        conjunto = _por_nombre(f"{campana['id']}/adsets", "id,name,optimization_goal,targeting").get(c.conjunto)
        if conjunto:
            cambios = _cambios_conjunto(c, conjunto)
            if cambios:
                hechos.append(f"{c.conjunto}: " + "; ".join(cambios))
                if escribir:
                    otra_meta = conjunto.get("optimization_goal") != c.meta
                    if len(cambios) > otra_meta:  # cambió algo del público: se manda completo
                        _enviar(conjunto["id"], targeting=publico(c.abierto, c.redes, c.historias))
                        if otra_meta:
                            time.sleep(PAUSA_META)
                    if otra_meta:
                        try:
                            _enviar(conjunto["id"], optimization_goal=c.meta)
                        except redes.ErrorMeta as e:
                            hechos.append(f"  Meta no aceptó la meta {c.meta}: {e}")
        if not c.activa:
            estado_ = redes._pedir(campana["id"], fields="effective_status").get("effective_status")
            if estado_ != "PAUSED":
                hechos.append(f"en pausa: {c.nombre}")
                if escribir:
                    _enviar(campana["id"], status="PAUSED")
    return hechos


def presupuesto(clave: str, pesos: int) -> list[str]:
    if pesos < 20:
        raise SystemExit("Meta pide al menos unos $20 al día por conjunto.")
    for c, campana in _del_plan(_activos()["cuenta"]):
        if c.clave == clave.upper():
            conjunto = _por_nombre(f"{campana['id']}/adsets").get(c.conjunto)
            if not conjunto:
                raise SystemExit(f"{c.conjunto} no existe.")
            _enviar(conjunto["id"], daily_budget=pesos * 100)
            return [f"{c.conjunto}: ${pesos} al día (el plan dice ${c.pesos_dia}; cámbialo también en PLAN)"]
    raise SystemExit(f"No hay campaña {clave} en la cuenta.")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Campañas de Meta de Al Cien (ver el inicio de campanas.py).")
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("plan")
    sub.add_parser("crear")
    sub.add_parser("estado")
    act = sub.add_parser("activar")
    act.add_argument("clave", nargs="?")
    act.add_argument("--pagar", action="store_true")
    act.add_argument("--desde-ya", action="store_true")
    aj = sub.add_parser("ajustar")
    aj.add_argument("--ver", action="store_true")
    pau = sub.add_parser("pausar")
    pau.add_argument("clave", nargs="?")
    ppto = sub.add_parser("presupuesto")
    ppto.add_argument("clave")
    ppto.add_argument("pesos", type=int)
    args = p.parse_args(argv)
    if not redes.configurado():
        raise SystemExit("Falta META_TOKEN.")
    if args.orden == "plan":
        lineas = aplicar(escribir=False) or ["Todo el plan ya está en la cuenta."]
        lineas.append(f"Si nadie lo toca, el plan gasta como máximo ${min(gasto_maximo(), TOPE_PESOS):,} hasta el "
                      f"{FIN[:10]}: el límite de gasto de la cuenta (${TOPE_PESOS:,} más IVA) corta lo que pase.")
    elif args.orden == "crear":
        lineas = aplicar(escribir=True) or ["No faltaba nada."]
    elif args.orden == "estado":
        lineas = estado()
    elif args.orden == "activar":
        lineas = activar(args.pagar, args.desde_ya, args.clave)
    elif args.orden == "ajustar":
        lineas = ajustar(escribir=not args.ver) or ["La cuenta ya está como dice PLAN."]
    elif args.orden == "pausar":
        lineas = pausar(args.clave)
    else:
        lineas = presupuesto(args.clave, args.pesos)
    print("\n".join(lineas))


if __name__ == "__main__":
    try:
        main()
    except redes.ErrorMeta as e:
        sys.exit(f"Meta respondió: {e}")
