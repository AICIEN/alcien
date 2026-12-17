"""Redes y anuncios de Meta (Instagram, Facebook y la cuenta publicitaria) en la misma base del sitio.

Cada 10 minutos (el hilo de embudo.iniciar_tareas, con candado) se piden a la API de Meta:
- las publicaciones de Instagram y de la página de Facebook, con sus métricas orgánicas,
- cuántos comentarios dicen CIEN en cada una (solo se cuentan: no se guardan textos ni usuarios),
- los anuncios con la publicación que promueven y sus resultados por día,
- los seguidores y el alcance de cada cuenta por día.

/admin/redes cruza todo eso con lo que ya mide el sitio (visitas con utm, escaneos y pagos): una sola fuente para
ver qué publicación y qué anuncio traen escaneos y ventas, y cuánto cuesta cada uno. Cada mañana sale un reporte
por correo al dueño (ESCANER_HORA_REPORTE, 8 por defecto, hora del centro de México).

Cómo se liga una visita del sitio con una publicación o un anuncio: por utm_content.
- Anuncios: etiquetas de URL `utm_content={{ad.id}}` (Meta pone el número del anuncio).
- Mensaje de «Comenta CIEN» de cada publicación: `utm_content=<código de la publicación>` (el de su liga).
- Mensaje automático de «Comenta CIEN» (uno solo para todas las publicaciones, en Meta Business Suite):
  `utm_campaign=comenta_cien` sin código (`liga_cien`). Se cuenta como mensaje de CIEN, sin publicación.
Un escaneo se le cuenta a la última publicación, anuncio o mensaje de CIEN por el que llegó esa persona antes de
escanear.

Variables:
  META_TOKEN        llave de un usuario del sistema (Configuración del negocio), sin caducidad. Sin ella no corre.
  META_IG_ID, META_PAGE_ID, META_AD_ACCOUNT   opcionales: si faltan se descubren con la llave.
  META_VERSION      versión de la API (v27.0).   META_INTERVALO   segundos entre lecturas (600; mínimo 300).
La llave nunca se escribe en los registros: los errores solo guardan el mensaje de Meta.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import time
from collections import defaultdict
from datetime import date, datetime, time as hora, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import datos

log = logging.getLogger("alcien.redes")

MEXICO = timezone(timedelta(hours=-6), "CDMX")  # el centro de México ya no cambia de horario
API = "https://graph.facebook.com"
TOKEN = os.environ.get("META_TOKEN", "").strip()
VERSION = os.environ.get("META_VERSION", "").strip() or "v27.0"
IG_ID = os.environ.get("META_IG_ID", "").strip()
PAGINA_ID = os.environ.get("META_PAGE_ID", "").strip()
CUENTA_ADS = os.environ.get("META_AD_ACCOUNT", "").strip()
INTERVALO = max(300, int(os.environ.get("META_INTERVALO", "") or 600))
HORA_REPORTE = int(os.environ.get("ESCANER_HORA_REPORTE", "") or 9)

CIEN = re.compile(r"\bcien\b", re.I)
# Códigos con los que Meta pide esperar (límite de llamadas): se deja de pedir hasta la siguiente vuelta.
LIMITE = {4, 17, 32, 613, 80000, 80001, 80002, 80003, 80004, 80005, 80006, 80008, 80014}
# Meta dice en cada respuesta qué parte de su límite por hora ya se usó (en %). Arriba de FRENO_API la lectura se corta,
# y arriba de 50% las lecturas se espacian (ver pausa()).
FRENO_API = 90
_CABECERAS_USO = ("x-app-usage", "x-ad-account-usage", "x-business-use-case-usage", "x-fb-ads-insights-throttle")
_uso = {"pct": 0.0, "espera": 0}
CAMPOS_IG = ("id,caption,media_type,media_product_type,permalink,timestamp,thumbnail_url,media_url,"
             "like_count,comments_count,shortcode")
METRICAS_IG = ["reach", "views", "likes", "comments", "shares", "saved", "total_interactions"]
EXTRAS_IG = ["profile_visits", "follows"]  # solo en el feed; cada 3 horas en las de los últimos 60 días
METRICAS_CUENTA_IG = ["reach", "views", "profile_views", "website_clicks", "profile_links_taps", "total_interactions"]
# post_impressions* ya no existen (nov 2025 y jun 2026): el alcance es post_total_media_view_unique.
METRICAS_FB = ["post_total_media_view_unique", "post_media_view", "post_clicks"]
CAMPOS_ANUNCIO = ("id,name,effective_status,created_time,campaign{id,name,objective},adset{id,name},"
                  "creative{source_instagram_media_id,effective_instagram_media_id,effective_object_story_id,instagram_permalink_url}")
CAMPOS_RESULTADOS = "ad_id,date_start,spend,impressions,reach,frequency,clicks,inline_link_clicks,actions"
# Columna de meta_anuncios_dia → tipos de acción de Meta (se toma el primero que venga).
ACCIONES = {
    "comentarios": ("comment",),
    "interacciones": ("post_engagement",),
    "reacciones": ("post_reaction",),
    "clics_liga": ("link_click",),
    "vistas_destino": ("landing_page_view", "omni_landing_page_view"),
    "conversaciones": ("onsite_conversion.messaging_conversation_started_7d",),
    "reproducciones": ("video_view",),
    "seguidores": ("instagram_profile_follow", "onsite_conversion.ig_follow", "like"),
}
REDES = {"Instagram", "Facebook"}
OBJETIVOS = {"OUTCOME_TRAFFIC": "Tráfico", "OUTCOME_ENGAGEMENT": "Interacción", "OUTCOME_AWARENESS": "Reconocimiento",
             "OUTCOME_LEADS": "Clientes potenciales", "OUTCOME_SALES": "Ventas", "OUTCOME_APP_PROMOTION": "App"}
ESTADOS = {"ACTIVE": "Activo", "PAUSED": "En pausa", "CAMPAIGN_PAUSED": "Campaña en pausa",
           "ADSET_PAUSED": "Conjunto en pausa", "PENDING_REVIEW": "En revisión", "IN_PROCESS": "En revisión",
           "PREAPPROVED": "En revisión", "DISAPPROVED": "Rechazado", "WITH_ISSUES": "Con problemas",
           "PENDING_BILLING_INFO": "Falta el pago", "ARCHIVED": "Archivado", "DELETED": "Borrado"}
TIPOS = {"REELS": "Reel", "CAROUSEL_ALBUM": "Carrusel", "IMAGE": "Foto", "VIDEO": "Video"}


class ErrorMeta(RuntimeError):
    def __init__(self, mensaje: str, codigo: int | None = None):
        super().__init__(mensaje)
        self.codigo = codigo


def configurado() -> bool:
    return bool(TOKEN)


# ---------- la API de Meta ----------

def _anotar_uso(cabeceras) -> None:
    """Guarda el porcentaje más alto que reportan las cabeceras de uso de Meta y los minutos que pide esperar."""
    if not cabeceras:
        return
    for nombre in _CABECERAS_USO:
        try:
            dato = json.loads(cabeceras.get(nombre) or "null")
        except (TypeError, ValueError):
            continue
        if isinstance(dato, dict) and nombre == "x-business-use-case-usage":  # {cuenta: [{tipo, call_count, ...}]}
            filas = [f for lista in dato.values() if isinstance(lista, list) for f in lista]
        else:
            filas = [dato]
        for f in filas:
            if not isinstance(f, dict):
                continue
            for clave in ("call_count", "total_cputime", "total_time", "acc_id_util_pct", "app_id_util_pct"):
                if isinstance(f.get(clave), (int, float)):
                    _uso["pct"] = max(_uso["pct"], float(f[clave]))
            if isinstance(f.get("estimated_time_to_regain_access"), (int, float)):
                _uso["espera"] = max(_uso["espera"], int(f["estimated_time_to_regain_access"]))


def _pedir(ruta: str, token: str | None = None, **params) -> dict:
    """GET a la API Graph. `ruta` puede ser la liga `next` de una página de resultados (ya trae la llave)."""
    if ruta.startswith("https://"):
        url = ruta
    else:
        params = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items() if v is not None}
        params["access_token"] = token or TOKEN
        url = f"{API}/{VERSION}/{ruta.lstrip('/')}?{urlencode(params)}"
    if _uso["pct"] >= FRENO_API:  # cerca del límite: mejor esperar a la siguiente lectura que agotarlo
        raise ErrorMeta(f"Meta va al {_uso['pct']:.0f}% de su límite de llamadas por hora: la lectura se detiene", 4)
    try:
        with urlopen(Request(url, headers={"User-Agent": "alcien-panel/1"}), timeout=40) as r:
            _anotar_uso(r.headers)
            return json.loads(r.read() or b"{}")
    except HTTPError as e:
        _anotar_uso(e.headers)
        try:
            error = json.loads(e.read() or b"{}").get("error") or {}
        except ValueError:
            error = {}
        raise ErrorMeta(error.get("message") or f"HTTP {e.code}", error.get("code")) from None
    except (URLError, TimeoutError, OSError) as e:
        raise ErrorMeta(f"sin conexión con Meta ({e.__class__.__name__})") from None


def _todos(ruta: str, maximo: int = 500, token: str | None = None, **params) -> list[dict]:
    """Todas las filas de una lista paginada, hasta `maximo`."""
    respuesta = _pedir(ruta, token=token, **params)
    filas = list(respuesta.get("data") or [])
    while len(filas) < maximo and (siguiente := (respuesta.get("paging") or {}).get("next")):
        respuesta = _pedir(siguiente)
        filas += respuesta.get("data") or []
    return filas[:maximo]


def _valor(metrica: dict):
    if "total_value" in metrica:
        return (metrica.get("total_value") or {}).get("value")
    valor = ((metrica.get("values") or [{}])[-1] or {}).get("value")
    if isinstance(valor, dict):  # por tipo de reacción, por ejemplo: se suman
        return sum(v for v in valor.values() if isinstance(v, (int, float)))
    return valor


_aceptadas: dict[str, list[str]] = {}  # métricas que Meta sí aceptó, por tipo de objeto


def _permitidas(mensaje: str) -> set[str] | None:
    """Meta dice qué métricas acepta cuando le pides una que no existe: las lee del mensaje."""
    m = re.search(r"one of the following values?:\s*([\w ,]+)", mensaje)
    return {x.strip() for x in m.group(1).split(",") if x.strip()} if m else None


def _rechazadas(mensaje: str) -> set[str]:
    """«does not support the impressions, follows metric for this media product type»: las que sobran."""
    m = re.search(r"does not support the ([\w ,]+?) metrics?\b", mensaje)
    return {x.strip() for x in m.group(1).split(",") if x.strip()} if m else set()


def metricas(objeto: str, pedidas: list[str], clave: str, token: str | None = None, **params) -> dict:
    """Insights de un objeto. Si Meta rechaza alguna métrica (cambian seguido), sigue con las que sí acepta."""
    lista = _aceptadas.get(clave, list(pedidas))
    for _ in range(3):
        if not lista:
            return {}
        try:
            r = _pedir(f"{objeto}/insights", token=token, metric=",".join(lista), **params)
        except ErrorMeta as e:
            if e.codigo in LIMITE:
                raise
            permitidas, sobran = _permitidas(str(e)), _rechazadas(str(e)) & set(lista)
            if permitidas and set(lista) - permitidas:
                lista = [x for x in lista if x in permitidas]
                continue
            if sobran:
                lista = [x for x in lista if x not in sobran]
                continue
            break
        _aceptadas[clave] = lista
        return {m["name"]: _valor(m) for m in r.get("data") or []}
    valores, buenas, invalidas = {}, [], []
    for metrica in lista:  # una por una: se queda con las que responden
        try:
            r = _pedir(f"{objeto}/insights", token=token, metric=metrica, **params)
        except ErrorMeta as e:
            if e.codigo in LIMITE:
                raise
            if "metric" in str(e).lower():  # la métrica ya no existe: no se vuelve a pedir
                invalidas.append(metrica)
            continue
        buenas.append(metrica)
        valores.update({m["name"]: _valor(m) for m in r.get("data") or []})
    if buenas or invalidas:
        _aceptadas[clave] = [m for m in lista if m not in invalidas]
    return valores


# ---------- lectura y guardado ----------

def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _iso(valor) -> str | None:
    if isinstance(valor, datetime):
        return valor.astimezone(timezone.utc).isoformat(timespec="seconds")
    if not valor:
        return None
    try:  # Meta manda 2026-12-15T18:30:00+0000
        return datetime.strptime(valor, "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc).isoformat(timespec="seconds")
    except ValueError:
        return valor


def _dia(momento: datetime) -> str:
    return momento.astimezone(MEXICO).date().isoformat()


def _inicio(dia: date) -> datetime:
    return datetime.combine(dia, hora.min, MEXICO)


def _entero(valor) -> int | None:
    try:
        return int(float(valor)) if valor is not None else None
    except (TypeError, ValueError):
        return None


_cache_activos: dict = {}


def activos() -> dict:
    """Página (con su llave), Instagram y cuenta publicitaria: de las variables o descubiertos con la llave."""
    if _cache_activos.get("hasta", 0) > time.time():
        return _cache_activos["valor"]
    paginas = _todos("me/accounts", maximo=50, fields="id,name,access_token,instagram_business_account{id,username}",
                     limit=50)
    pagina = next((p for p in paginas if p.get("id") == PAGINA_ID), None) if PAGINA_ID else None
    pagina = pagina or next((p for p in paginas if p.get("instagram_business_account")), None) or \
        (paginas[0] if paginas else {})
    ig = IG_ID or (pagina.get("instagram_business_account") or {}).get("id")
    cuenta = CUENTA_ADS
    if not cuenta:
        try:
            cuentas = _todos("me/adaccounts", maximo=25, fields="id,name,account_status", limit=25)
        except ErrorMeta as e:
            if e.codigo in LIMITE:
                raise
            cuentas = []
        cuenta = next((c["id"] for c in cuentas if c.get("account_status") == 1), None) or \
            (cuentas[0]["id"] if cuentas else None)
    if cuenta and not str(cuenta).startswith("act_"):
        cuenta = f"act_{cuenta}"
    valor = dict(pagina=PAGINA_ID or pagina.get("id"), token_pagina=pagina.get("access_token"),
                 nombre_pagina=pagina.get("name"), ig=ig, cuenta=cuenta)
    _cache_activos.update(valor=valor, hasta=time.time() + 6 * 3600)
    return valor


def _contar_cien(objeto: str, campo: str, token: str | None = None) -> int:
    comentarios = _todos(f"{objeto}/comments", maximo=2000, token=token, fields=campo, limit=100)
    return sum(1 for c in comentarios if CIEN.search(c.get(campo) or ""))


def _guardar_publicacion(bd: datos.Base, fila: dict, ahora: datetime) -> None:
    fila["actualizado"] = _iso(ahora)
    bd.guardar("meta_publicaciones", fila, ("id",))
    foto = {k: fila[k] for k in ("alcance", "vistas", "interacciones", "comentarios", "comentarios_cien") if k in fila}
    bd.guardar("meta_publicaciones_dia", dict(publicacion=fila["id"], dia=_dia(ahora), actualizado=fila["actualizado"],
                                              **foto), ("publicacion", "dia"))


def sincronizar_instagram(bd: datos.Base, ig: str, ahora: datetime) -> int:
    try:  # una sola llamada con las métricas de todas las publicaciones
        medios = _todos(f"{ig}/media", maximo=300, fields=f"{CAMPOS_IG},insights.metric({','.join(METRICAS_IG)})",
                        limit=50)
        juntas = True
    except ErrorMeta as e:
        if e.codigo in LIMITE:
            raise
        medios, juntas = _todos(f"{ig}/media", maximo=300, fields=CAMPOS_IG, limit=50), False
    previas = {p["id"]: p for p in bd.consultar("SELECT * FROM meta_publicaciones WHERE red = 'instagram'")}
    n = 0
    for m in medios:
        producto = m.get("media_product_type") or "FEED"
        if producto == "STORY":
            continue
        if juntas:
            met = {x.get("name"): _valor(x) for x in ((m.get("insights") or {}).get("data") or [])}
        else:
            met = metricas(m["id"], METRICAS_IG, f"ig:{producto}")
        previa = previas.get(m["id"], {})
        fila = dict(id=m["id"], red="instagram", tipo=TIPOS.get(producto) or TIPOS.get(m.get("media_type"), "Publicación"),
                    fecha=_iso(m.get("timestamp")), texto=(m.get("caption") or "")[:400], liga=m.get("permalink"),
                    miniatura=m.get("thumbnail_url") or m.get("media_url"),
                    codigo=m.get("shortcode") or (m.get("permalink") or "").rstrip("/").rsplit("/", 1)[-1] or None,
                    alcance=_entero(met.get("reach")), vistas=_entero(met.get("views")),
                    me_gusta=_entero(met.get("likes", m.get("like_count"))),
                    comentarios=_entero(met.get("comments", m.get("comments_count"))),
                    compartidos=_entero(met.get("shares")), guardados=_entero(met.get("saved")),
                    interacciones=_entero(met.get("total_interactions")))
        reciente = fila["fecha"] and ahora - datos.a_fecha(fila["fecha"]) < timedelta(days=60)
        viejas = previa.get("extras_en") and ahora - datos.a_fecha(previa["extras_en"]) < timedelta(hours=3)
        if producto == "FEED" and reciente and not viejas:
            extra = metricas(m["id"], EXTRAS_IG, "ig:FEED:extras")
            fila.update(visitas_perfil=_entero(extra.get("profile_visits")), seguidores=_entero(extra.get("follows")),
                        extras_en=_iso(ahora))
        total = fila["comentarios"] or 0
        if not total:
            fila["comentarios_cien"] = 0
        elif total != previa.get("comentarios") or previa.get("comentarios_cien") is None:
            fila.update(comentarios_cien=_contar_cien(m["id"], "text"), comentarios_en=_iso(ahora))
        else:
            fila["comentarios_cien"] = previa["comentarios_cien"]
        _guardar_publicacion(bd, fila, ahora)
        n += 1
    return n


def sincronizar_cuenta_ig(bd: datos.Base, ig: str, ahora: datetime) -> int:
    perfil = _pedir(ig, fields="followers_count,media_count,username")
    hoy = ahora.astimezone(MEXICO).date()
    previa = {r["dia"]: r for r in bd.consultar("SELECT dia, actualizado FROM meta_cuenta_dia WHERE red = 'instagram' "
                                                 "AND dia >= ?", ((hoy - timedelta(days=1)).isoformat(),))}
    dias = [hoy]
    ayer = previa.get((hoy - timedelta(days=1)).isoformat())
    if not ayer or datos.a_fecha(ayer["actualizado"]) < _inicio(hoy):  # cierra el día de ayer una vez
        dias.insert(0, hoy - timedelta(days=1))
    for dia in dias:
        hasta = min(_inicio(dia + timedelta(days=1)), ahora)
        met = metricas(ig, METRICAS_CUENTA_IG, "ig:cuenta", metric_type="total_value", period="day",
                       since=int(_inicio(dia).timestamp()), until=int(hasta.timestamp()))
        fila = dict(red="instagram", dia=dia.isoformat(), alcance=_entero(met.get("reach")),
                    vistas=_entero(met.get("views")), visitas_perfil=_entero(met.get("profile_views")),
                    clics_sitio=_entero(met.get("website_clicks", met.get("profile_links_taps"))),
                    interacciones=_entero(met.get("total_interactions")),
                    actualizado=_iso(ahora))
        if dia == hoy:
            fila["seguidores"] = _entero(perfil.get("followers_count"))
        bd.guardar("meta_cuenta_dia", fila, ("red", "dia"))
    return len(dias)


def sincronizar_facebook(bd: datos.Base, pagina: str, token: str | None, ahora: datetime) -> int:
    perfil = _pedir(pagina, token=token, fields="followers_count,fan_count,name")
    bd.guardar("meta_cuenta_dia", dict(red="facebook", dia=_dia(ahora), actualizado=_iso(ahora),
                                       seguidores=_entero(perfil.get("followers_count") or perfil.get("fan_count"))),
               ("red", "dia"))
    publicaciones = _todos(f"{pagina}/posts", maximo=200, token=token, limit=50,
                           fields="id,message,created_time,permalink_url,full_picture,shares,"
                                  "comments.summary(true).limit(0),reactions.summary(true).limit(0)")
    previas = {p["id"]: p for p in bd.consultar("SELECT * FROM meta_publicaciones WHERE red = 'facebook'")}
    for p in publicaciones:
        previa = previas.get(p["id"], {})
        fecha = _iso(p.get("created_time"))
        met = {}
        if fecha and ahora - datos.a_fecha(fecha) < timedelta(days=90):
            met = metricas(p["id"], METRICAS_FB, "fb:post", token=token)
        total = _entero(((p.get("comments") or {}).get("summary") or {}).get("total_count")) or 0
        reacciones = _entero(((p.get("reactions") or {}).get("summary") or {}).get("total_count")) or 0
        compartidos = _entero((p.get("shares") or {}).get("count")) or 0
        fila = dict(id=p["id"], red="facebook", tipo="Publicación", fecha=fecha, texto=(p.get("message") or "")[:400],
                    liga=p.get("permalink_url"), miniatura=p.get("full_picture"), codigo=p["id"].split("_")[-1],
                    alcance=_entero(met.get("post_total_media_view_unique")), vistas=_entero(met.get("post_media_view")),
                    me_gusta=reacciones, comentarios=total,
                    compartidos=compartidos, interacciones=reacciones + total + compartidos + (_entero(met.get("post_clicks")) or 0))
        if not total:
            fila["comentarios_cien"] = 0
        elif total != previa.get("comentarios") or previa.get("comentarios_cien") is None:
            fila.update(comentarios_cien=_contar_cien(p["id"], "message", token), comentarios_en=_iso(ahora))
        else:
            fila["comentarios_cien"] = previa["comentarios_cien"]
        _guardar_publicacion(bd, fila, ahora)
    return len(publicaciones)


def sincronizar_anuncios(bd: datos.Base, cuenta: str, ahora: datetime) -> int:
    for a in _todos(f"{cuenta}/ads", maximo=1000, fields=CAMPOS_ANUNCIO, limit=200):
        creativo, campana, conjunto = a.get("creative") or {}, a.get("campaign") or {}, a.get("adset") or {}
        bd.guardar("meta_anuncios", dict(
            id=a["id"], nombre=a.get("name"), campana_id=campana.get("id"), campana=campana.get("name"),
            objetivo=campana.get("objective"), conjunto_id=conjunto.get("id"), conjunto=conjunto.get("name"),
            estado=a.get("effective_status"), creado=_iso(a.get("created_time")), actualizado=_iso(ahora),
            publicacion=creativo.get("source_instagram_media_id") or creativo.get("effective_instagram_media_id") or
            creativo.get("effective_object_story_id"),
            liga=creativo.get("instagram_permalink_url")), ("id",))
    hoy = ahora.astimezone(MEXICO).date()
    ya = bd.consultar("SELECT COUNT(*) AS n FROM meta_anuncios_dia")[0]["n"]
    # Meta corrige los últimos días (atribución): cada vez se vuelven a pedir 3; una vez al día, 28; la primera, 30.
    largo = not ya or bd.ejecutar("INSERT OR IGNORE INTO meta_tareas (clave, fecha) VALUES (?, ?)",
                                  (f"anuncios-28:{hoy.isoformat()}", _iso(ahora)))
    desde = hoy - timedelta(days=(28 if ya else 30) if largo else 3)
    filas = _todos(f"{cuenta}/insights", maximo=10000, level="ad", time_increment=1, limit=500,
                   time_range={"since": desde.isoformat(), "until": hoy.isoformat()}, fields=CAMPOS_RESULTADOS)
    for f in filas:
        acciones = {a.get("action_type"): a.get("value") for a in f.get("actions") or []}
        fila = dict(anuncio=f["ad_id"], dia=f["date_start"], gasto=float(f.get("spend") or 0),
                    impresiones=_entero(f.get("impressions")), alcance=_entero(f.get("reach")),
                    frecuencia=float(f.get("frequency") or 0), clics=_entero(f.get("clicks")),
                    actualizado=_iso(ahora))
        for columna, tipos in ACCIONES.items():
            fila[columna] = next((_entero(acciones[t]) for t in tipos if t in acciones), 0)
        fila["clics_liga"] = fila["clics_liga"] or _entero(f.get("inline_link_clicks")) or 0
        fila["acciones"] = json.dumps({k: v for k, v in acciones.items() if k}, sort_keys=True)[:4000]
        bd.guardar("meta_anuncios_dia", fila, ("anuncio", "dia"))
    # La frecuencia de 7 días no se puede sumar de los días sueltos: se pide aparte.
    for f in _todos(f"{cuenta}/insights", maximo=1000, level="ad", date_preset="last_7d", limit=500,
                    fields="ad_id,reach,frequency"):
        bd.ejecutar("UPDATE meta_anuncios SET frecuencia_7d = ?, alcance_7d = ? WHERE id = ?",
                    (float(f.get("frequency") or 0), _entero(f.get("reach")), f["ad_id"]))
    return len(filas)


def _bloqueo(bd: datos.Base):
    archivo = open(bd.ruta.parent / ".meta.lock", "w")
    try:
        fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        archivo.close()
        return None
    return archivo


def sincronizar(bd: datos.Base, ahora: datetime | None = None) -> dict:
    """Lee todo de Meta y lo guarda. Un candado de archivo evita que dos procesos lo hagan a la vez."""
    candado = _bloqueo(bd)
    if candado is None:
        return dict(ok=False, detalle="ya había una lectura en curso")
    with candado:
        ahora, inicio = ahora or _ahora(), time.monotonic()
        partes, errores = [], []
        _uso.update(pct=0.0, espera=0)
        try:
            a = activos()
        except ErrorMeta as e:
            a, errores = {}, [f"llave: {e}"]
            if e.codigo in LIMITE:
                _uso["pct"] = max(_uso["pct"], 100.0)
        pasos = [("Instagram", a.get("ig") and (lambda: sincronizar_instagram(bd, a["ig"], ahora))),
                 ("cuenta de Instagram", a.get("ig") and (lambda: sincronizar_cuenta_ig(bd, a["ig"], ahora))),
                 ("Facebook", a.get("pagina") and (lambda: sincronizar_facebook(bd, a["pagina"], a.get("token_pagina"),
                                                                                ahora))),
                 ("anuncios", a.get("cuenta") and (lambda: sincronizar_anuncios(bd, a["cuenta"], ahora)))]
        for nombre, paso in ([] if errores else pasos):
            if not paso:
                partes.append(f"{nombre}: no encontrada")
                continue
            try:
                partes.append(f"{nombre}: {paso()}")
            except ErrorMeta as e:
                errores.append(f"{nombre}: {e}")
                if e.codigo in LIMITE:
                    _uso["pct"] = max(_uso["pct"], 100.0)
                    break
            except Exception as e:  # un dato raro no debe tumbar las demás partes
                log.exception("redes: falló %s", nombre)
                errores.append(f"{nombre}: {e.__class__.__name__}")
        detalle = "; ".join(errores + partes)[:900]
        bd.ejecutar("INSERT INTO meta_sincronizaciones (fecha, ok, segundos, detalle, uso_api, espera_api) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (_iso(ahora), 0 if errores else 1, round(time.monotonic() - inicio, 1),
                                                  detalle, round(_uso["pct"], 1), _uso["espera"]))
        bd.ejecutar("DELETE FROM meta_sincronizaciones WHERE id <= (SELECT MAX(id) - 3000 FROM meta_sincronizaciones)")
        if errores:
            log.warning("redes: lectura con errores: %s", "; ".join(errores)[:500])
        return dict(ok=not errores, detalle=detalle, uso_api=round(_uso["pct"], 1))


def ultima_lectura(bd: datos.Base) -> dict | None:
    filas = bd.consultar("SELECT * FROM meta_sincronizaciones ORDER BY id DESC LIMIT 1")
    return filas[0] if filas else None


def tal_vez_sincronizar(bd: datos.Base, ahora: datetime | None = None, cada: int | None = None) -> bool:
    if not configurado():
        return False
    ahora = ahora or _ahora()
    ultima = ultima_lectura(bd)
    if ultima and (ahora - datos.a_fecha(ultima["fecha"])).total_seconds() < pausa(ultima, cada or INTERVALO):
        return False
    sincronizar(bd, ahora)
    return True


def pausa(ultima: dict | None, base: int = INTERVALO) -> int:
    """Segundos entre lecturas: más si Meta se acerca a su límite por hora o pidió esperar."""
    if not ultima:
        return base
    uso = ultima.get("uso_api") or 0
    if uso >= FRENO_API:
        base = max(base, 3600)
    elif uso >= 75:
        base = max(base, 3 * INTERVALO)
    elif uso >= 50:
        base = max(base, 2 * INTERVALO)
    return max(base, 60 * (ultima.get("espera_api") or 0))


def segundos_para_reporte(ahora: datetime | None = None) -> float:
    """Cuánto falta para la siguiente hora del reporte diario (en punto, hora del centro de México)."""
    local = (ahora or _ahora()).astimezone(MEXICO)
    cita = local.replace(hour=HORA_REPORTE, minute=0, second=0, microsecond=0)
    if cita <= local:
        cita += timedelta(days=1)
    return (cita - local).total_seconds()


# ---------- el cruce: publicaciones, anuncios, visitas, escaneos y pagos ----------

def _pesos(n: float | None) -> str:
    if n is None:
        return "—"
    return f"${n:,.0f}" if n >= 100 or n == int(n) else f"${n:,.2f}"


def _div(a, b):
    return a / b if a is not None and b else None


def _pct(a, b) -> str:
    return f"{100 * a / b:.1f}%" if b else "—"


CAMPANA_CIEN = "comenta_cien"


def liga_cien(base: str) -> str:
    """La liga del mensaje automático de «Comenta CIEN»: la misma para todas las publicaciones."""
    return f"{base or 'https://aicien.com.mx'}/?utm_source=instagram&utm_medium=dm&utm_campaign={CAMPANA_CIEN}"


def liga_dm(codigo: str, base: str) -> str:
    """La liga para mandar a mano a quien comentó CIEN en una publicación: dice de cuál."""
    return f"{liga_cien(base)}&utm_content={codigo}"


def _de_cien(v: dict | None) -> bool:
    """La visita llegó por la liga de un mensaje de CIEN (el automático o el de una publicación)."""
    return bool(v) and (v.get("utm_campaign") or "").strip().lower() == CAMPANA_CIEN


ETIQUETAS_ANUNCIO = ("utm_source={{site_source_name}}&utm_medium=anuncio&utm_campaign={{campaign.name}}"
                     "&utm_content={{ad.id}}&utm_term={{placement}}")


def resumen(bd: datos.Base, dias: int = 30, ahora: datetime | None = None, precio: int = 199) -> dict:
    """Todo lo que muestra /admin/redes y el reporte diario, para los últimos `dias` días (hoy incluido)."""
    ahora = ahora or _ahora()
    hoy = ahora.astimezone(MEXICO).date()
    desde_dia = hoy - timedelta(days=dias - 1)
    desde, hasta = _iso(_inicio(desde_dia)), _iso(ahora)
    pubs = [p for p in bd.consultar("SELECT * FROM meta_publicaciones ORDER BY fecha DESC")
            if (p.get("fecha") or "") <= hasta]
    anuncios = {a["id"]: a for a in bd.consultar("SELECT * FROM meta_anuncios")}
    resultados = bd.consultar("SELECT * FROM meta_anuncios_dia WHERE dia >= ? AND dia <= ?",
                              (desde_dia.isoformat(), hoy.isoformat()))
    por_clave = {}
    for p in pubs:
        por_clave[p["id"]] = p["id"]
        if p.get("codigo"):
            por_clave[p["codigo"]] = p["id"]

    def destino(v: dict) -> tuple[str | None, str | None]:
        c = (v.get("utm_content") or "").strip()
        if c in anuncios:
            return c, anuncios[c].get("publicacion")
        return None, por_clave.get(c)

    visitas = bd.consultar("SELECT fecha, visitante, sesion, fuente, utm_campaign, utm_content FROM visitas "
                           "WHERE tipo = 'persona' AND fecha >= ? AND fecha <= ? ORDER BY fecha", (desde, hasta))
    leads = bd.consultar("SELECT folio, fecha, visitante, origen, pagado_en, tienda FROM leads WHERE fecha >= ? AND "
                         "fecha <= ?", (desde, hasta))
    # El escaneo se le cuenta a la última publicación o anuncio por el que llegó esa persona antes de escanear.
    quienes = sorted({l["visitante"] for l in leads if l["visitante"]})
    toques: dict = defaultdict(list)
    for i in range(0, len(quienes), 400):
        grupo = quienes[i:i + 400]
        for v in bd.consultar(f"SELECT fecha, visitante, fuente, utm_campaign, utm_content FROM visitas "
                              f"WHERE tipo = 'persona' AND "
                              f"visitante IN ({','.join('?' * len(grupo))}) ORDER BY fecha", grupo):
            toques[v["visitante"]].append(v)
    marcados = {m["folio"]: m for m in bd.consultar("SELECT * FROM meta_atribuciones")}
    atribuidos = []
    for l in leads:
        if l["folio"] in marcados:  # lo escaneó el dueño por alguien que le escribió: manda lo que marcó
            m = marcados[l["folio"]]
            atribuidos.append(dict(l, anuncio=None, publicacion=m.get("publicacion"), red=m["red"], marcado=True,
                                   por_cien=False))
            continue
        antes = [v for v in toques.get(l["visitante"], []) if v["fecha"] <= l["fecha"]]
        marcadas = [v for v in antes if destino(v) != (None, None) or _de_cien(v)]
        ultimo = (marcadas or [None])[-1]
        anuncio, publicacion = destino(ultimo) if ultimo else (None, None)
        red = (l.get("origen") or "").split(" · ")[0]
        if red not in REDES and ultimo:
            red = ultimo.get("fuente")
        atribuidos.append(dict(l, anuncio=anuncio, publicacion=publicacion, red=red if red in REDES else None,
                               marcado=False, por_cien=_de_cien(ultimo)))

    # Por anuncio
    por_anuncio: dict = defaultdict(lambda: defaultdict(float))
    for r in resultados:
        g = por_anuncio[r["anuncio"]]
        for k in ("gasto", "impresiones", "alcance", "clics", "clics_liga", "vistas_destino", "interacciones",
                  "comentarios", "reacciones", "conversaciones", "reproducciones", "seguidores"):
            g[k] += r.get(k) or 0
        g["frec_max"] = max(g["frec_max"], r.get("frecuencia") or 0)
        g["dias"] += 1
    sitio_anuncio: dict = defaultdict(set)
    sitio_pub: dict = defaultdict(set)
    for v in visitas:
        anuncio, publicacion = destino(v)
        if anuncio:
            sitio_anuncio[anuncio].add(v["visitante"])
        if publicacion:
            sitio_pub[publicacion].add(v["visitante"])
    esc_anuncio, esc_pub = defaultdict(list), defaultdict(list)
    for l in atribuidos:
        if l["anuncio"]:
            esc_anuncio[l["anuncio"]].append(l)
        if l["publicacion"]:
            esc_pub[l["publicacion"]].append(l)
    filas_anuncios = []
    for id_ in set(por_anuncio) | {a for a in anuncios if anuncios[a].get("estado") == "ACTIVE"}:
        a, g = anuncios.get(id_, {"id": id_}), por_anuncio.get(id_, defaultdict(float))
        esc = esc_anuncio.get(id_, [])
        pagos_ = sum(1 for l in esc if l["pagado_en"])
        filas_anuncios.append(dict(
            id=id_, nombre=a.get("nombre") or id_, campana=a.get("campana"), conjunto=a.get("conjunto"),
            objetivo_meta=a.get("objetivo"), objetivo=OBJETIVOS.get(a.get("objetivo"), a.get("objetivo") or ""),
            estado=a.get("estado"), estado_txt=ESTADOS.get(a.get("estado"), (a.get("estado") or "").lower()),
            publicacion=a.get("publicacion"), gasto=g["gasto"], impresiones=int(g["impresiones"]),
            clics_liga=int(g["clics_liga"]), vistas_destino=int(g["vistas_destino"]), comentarios=int(g["comentarios"]),
            conversaciones=int(g["conversaciones"]), interacciones=int(g["interacciones"]), frecuencia=g["frec_max"],
            frecuencia_7d=a.get("frecuencia_7d") or 0.0,
            costo_vista_destino=_div(g["gasto"], g["vistas_destino"]),
            ctr=_pct(g["clics_liga"], g["impresiones"]), cpm=_div(g["gasto"] * 1000, g["impresiones"]),
            visitas=len(sitio_anuncio.get(id_, ())), escaneos=len(esc), pagos=pagos_,
            costo_visita=_div(g["gasto"], len(sitio_anuncio.get(id_, ()))), costo_escaneo=_div(g["gasto"], len(esc)),
            costo_venta=_div(g["gasto"], pagos_)))
    filas_anuncios.sort(key=lambda f: (-f["gasto"], f["nombre"]))

    # Por publicación (lo orgánico es desde que se publicó; lo pagado y el sitio, del periodo)
    fotos = defaultdict(list)
    for f in bd.consultar("SELECT publicacion, dia, comentarios_cien FROM meta_publicaciones_dia ORDER BY dia"):
        fotos[f["publicacion"]].append(f)
    filas_pubs = []
    for p in pubs:
        ads = [f for f in filas_anuncios if f["publicacion"] == p["id"]]
        gasto = sum(f["gasto"] for f in ads)
        esc = esc_pub.get(p["id"], [])
        pagos_ = sum(1 for l in esc if l["pagado_en"])
        serie = fotos.get(p["id"], [])
        base = next((f["comentarios_cien"] for f in reversed(serie) if f["dia"] < desde_dia.isoformat()), None)
        # Si hay fotos de días posteriores, el periodo ya cerró: cuenta lo que había al final de su último día.
        if any(f["dia"] > hoy.isoformat() for f in serie):
            total = next((f["comentarios_cien"] for f in reversed(serie) if f["dia"] <= hoy.isoformat()
                          and f["comentarios_cien"] is not None), 0)
        else:
            total = p.get("comentarios_cien") or 0
        nueva = (p.get("fecha") or "") >= (desde or "")
        cien_periodo = (total or 0) - (0 if nueva or base is None else base or 0)
        filas_pubs.append(dict(
            p, dia=(datos.a_fecha(p["fecha"]).astimezone(MEXICO).strftime("%d/%m") if p.get("fecha") else ""),
            texto_corto=re.sub(r"\s+", " ", (p.get("texto") or "")).strip()[:90], gasto=gasto,
            impresiones_pagadas=sum(f["impresiones"] for f in ads), conversaciones=sum(f["conversaciones"] for f in ads),
            cien_periodo=max(cien_periodo, 0), visitas=len(sitio_pub.get(p["id"], ())), escaneos=len(esc),
            pagos=pagos_, costo_escaneo=_div(gasto, len(esc)), anuncios=len(ads)))

    # Totales del periodo
    gasto = sum(f["gasto"] for f in filas_anuncios)
    visitantes_redes = {v["visitante"] for v in visitas if v.get("fuente") in REDES}
    esc_redes = [l for l in atribuidos if l["red"] or l["anuncio"] or l["publicacion"]]
    pagos_redes = sum(1 for l in esc_redes if l["pagado_en"])
    cien = sum(p["cien_periodo"] for p in filas_pubs)
    esc_cien = [l for l in atribuidos if l["por_cien"]]
    mensaje_cien = dict(visitas=len({v["visitante"] for v in visitas if _de_cien(v)}), escaneos=len(esc_cien),
                        pagos=sum(1 for l in esc_cien if l["pagado_en"]))
    impresiones = sum(f["impresiones"] for f in filas_anuncios)
    interacciones = sum(f["interacciones"] for f in filas_anuncios)
    conversaciones = sum(f["conversaciones"] for f in filas_anuncios)
    ingresos = pagos_redes * precio
    kpis = [
        ("Gasto en anuncios", _pesos(gasto)), ("Impresiones pagadas", f"{impresiones:,}"),
        ("Comentarios CIEN", f"{cien:,}"), ("Conversaciones (anuncios)", f"{conversaciones:,}"),
        ("Visitas desde redes", f"{len(visitantes_redes):,}"), ("Escaneos desde redes", f"{len(esc_redes):,}"),
        ("Reportes pagados", f"{pagos_redes:,}"), ("Costo por escaneo", _pesos(_div(gasto, len(esc_redes)))),
        ("Costo por venta", _pesos(_div(gasto, pagos_redes))),
        ("Ingresos / gasto", f"{ingresos / gasto:.1f}x" if gasto else "—"),
    ]
    clics = sum(f["clics_liga"] for f in filas_anuncios)
    pasos = [("Impresiones pagadas", impresiones), ("Clics a la liga (anuncios)", clics),
             ("Visitas desde redes", len(visitantes_redes)), ("Escaneos desde redes", len(esc_redes)),
             ("Reportes pagados", pagos_redes)]
    tope = max([n for _, n in pasos] + [1])
    embudo_ = [dict(etiqueta=e, n=n, ancho=max(0.5, 100 * n / tope) if n else 0,
                    pct=_pct(n, pasos[i - 1][1]) if i and 0 < n <= pasos[i - 1][1] else "")
               for i, (e, n) in enumerate(pasos)]

    # Día por día
    gasto_dia, visitas_dia, esc_dia = defaultdict(float), defaultdict(set), defaultdict(int)
    for r in resultados:
        gasto_dia[r["dia"]] += r.get("gasto") or 0
    for v in visitas:
        if v.get("fuente") in REDES:
            visitas_dia[_dia(datos.a_fecha(v["fecha"]))].add(v["visitante"])
    for l in esc_redes:
        esc_dia[_dia(datos.a_fecha(l["fecha"]))] += 1
    serie = []
    for i in range(dias - 1, -1, -1):
        d = (hoy - timedelta(days=i)).isoformat()
        serie.append(dict(dia=d, etiqueta=f"{d[8:10]}/{d[5:7]}", gasto=gasto_dia.get(d, 0.0),
                          visitas=len(visitas_dia.get(d, ())), escaneos=esc_dia.get(d, 0)))

    cuentas = {}
    for red in ("instagram", "facebook"):
        filas = bd.consultar("SELECT * FROM meta_cuenta_dia WHERE red = ? AND dia >= ? AND dia <= ? ORDER BY dia",
                             (red, (desde_dia - timedelta(days=1)).isoformat(), hoy.isoformat()))
        con = [f for f in filas if f.get("seguidores") is not None]
        cuentas[red] = dict(seguidores=con[-1]["seguidores"] if con else None,
                            cambio=(con[-1]["seguidores"] - con[0]["seguidores"]) if len(con) > 1 else None,
                            alcance=sum(f.get("alcance") or 0 for f in filas if f["dia"] >= desde_dia.isoformat()),
                            vistas=sum(f.get("vistas") or 0 for f in filas if f["dia"] >= desde_dia.isoformat()),
                            clics_sitio=sum(f.get("clics_sitio") or 0 for f in filas if f["dia"] >= desde_dia.isoformat()))

    # Los últimos escaneos, para marcar los que llegaron por mensaje (el sistema los ve como visita directa).
    nombres = {p["id"]: f"{'IG' if p['red'] == 'instagram' else 'FB'} {p['tipo']} {p['dia']}" for p in filas_pubs}
    recientes = []
    for l in sorted(atribuidos, key=lambda x: x["fecha"], reverse=True)[:12]:
        if l["marcado"]:
            texto = f"{l['red']} por mensaje" + (f", {nombres.get(l['publicacion'], 'publicación')}" if l["publicacion"]
                                                 else "")
        elif l["anuncio"]:
            texto = f"Anuncio «{(anuncios.get(l['anuncio']) or {}).get('nombre') or l['anuncio']}»"
        elif l["publicacion"]:
            texto = nombres.get(l["publicacion"], "Publicación")
        elif l["por_cien"]:
            texto = f"{l['red'] or 'Instagram'}, mensaje de CIEN"
        else:
            texto = l["red"] or (l.get("origen") or "Sin dato")
        recientes.append(dict(folio=l["folio"], tienda=l.get("tienda") or "", pagado=bool(l["pagado_en"]),
                              dia=datos.a_fecha(l["fecha"]).astimezone(MEXICO).strftime("%d/%m %H:%M"),
                              origen=texto, marcado=l["marcado"], automatico=bool(l["anuncio"] or l["publicacion"] or
                                                                                 l["red"]) and not l["marcado"]))
    opciones = [("", "Instagram por mensaje, sin saber de qué publicación")] + \
        [(p["id"], f"{nombres[p['id']]}: {p['texto_corto'][:50]}") for p in filas_pubs]

    ultima = ultima_lectura(bd)
    alertas = _alertas(filas_anuncios, filas_pubs, ultima, ahora)
    return dict(dias=dias, desde=desde_dia.isoformat(), configurado=configurado(), ultima=ultima,
                hace=_hace(ultima, ahora), kpis=kpis, embudo=embudo_, serie=serie, publicaciones=filas_pubs,
                anuncios=filas_anuncios, cuentas=cuentas, alertas=alertas, gasto=gasto, escaneos=len(esc_redes),
                pagos=pagos_redes, visitas=len(visitantes_redes), cien=cien, impresiones=impresiones,
                conversaciones=conversaciones, clics=clics, interacciones=interacciones, recientes=recientes,
                opciones=opciones, pesos=_pesos, etiquetas_anuncio=ETIQUETAS_ANUNCIO, mensaje_cien=mensaje_cien)


def marcar(bd: datos.Base, folio: str, publicacion: str | None, quitar: bool = False) -> bool:
    """El dueño escaneó por alguien que le escribió por mensaje: cuenta para la red (y la publicación, si la sabe)."""
    folio = (folio or "").strip().upper()
    if not bd.obtener(folio):
        return False
    if quitar:
        bd.ejecutar("DELETE FROM meta_atribuciones WHERE folio = ?", (folio,))
        return True
    red = "Instagram"
    if publicacion:
        fila = bd.consultar("SELECT red FROM meta_publicaciones WHERE id = ?", (publicacion,))
        if not fila:
            return False
        red = "Facebook" if fila[0]["red"] == "facebook" else "Instagram"
    bd.guardar("meta_atribuciones", dict(folio=folio, red=red, publicacion=publicacion or None, fecha=_iso(_ahora())),
               ("folio",))
    return True


def _redondo(n: float) -> float:
    """El siguiente número redondo (1, 2, 2.5, 3, 4, 5, 6 u 8 por una potencia de 10) igual o mayor que n."""
    potencia = 10 ** len(str(int(max(n, 1)))) / 10
    return next(p * potencia for p in (1, 2, 2.5, 3, 4, 5, 6, 8, 10) if p * potencia >= n)


def grafica(serie: list[dict], ancho: int = 960, alto: int = 190) -> dict:
    """Barras del gasto por día; un punto encima cuando ese día hubo escaneos desde redes."""
    izq, arriba, abajo = 44, 22, 26
    util = alto - arriba - abajo
    base = arriba + util
    paso = _redondo(max([d["gasto"] for d in serie] + [40.0]) / 4)
    maximo = paso * 4
    ranura = (ancho - izq) / max(len(serie), 1)
    grueso = max(2.0, min(26.0, ranura * 0.64))
    cada = max(1, -(-len(serie) // 10))
    barras = []
    for i, d in enumerate(serie):
        x = izq + ranura * i + (ranura - grueso) / 2
        h = util * d["gasto"] / maximo
        barras.append(dict(x=x, y=base - h, h=h, ancho=grueso, centro=x + grueso / 2, ranura_x=izq + ranura * i,
                           ranura=ranura, escaneos=d["escaneos"],
                           titulo=f"{d['etiqueta']}: {_pesos(d['gasto'])} de gasto, {d['visitas']} visitas desde redes, "
                                  f"{d['escaneos']} escaneos",
                           etiqueta_x=d["etiqueta"] if (len(serie) - 1 - i) % cada == 0 else ""))
    rayas = [dict(y=base - util * k / 4, valor=_pesos(maximo * k / 4)) for k in range(5)]
    return dict(ancho=ancho, alto=alto, izq=izq, base=base, barras=barras, rayas=rayas)


def _hace(ultima: dict | None, ahora: datetime) -> str | None:
    if not ultima:
        return None
    minutos = int((ahora - datos.a_fecha(ultima["fecha"])).total_seconds() // 60)
    if minutos < 1:
        return "hace menos de un minuto"
    if minutos < 120:
        return f"hace {minutos} min"
    return f"hace {minutos // 60} h"


def _alertas(anuncios: list[dict], pubs: list[dict], ultima: dict | None, ahora: datetime) -> list[str]:
    alertas = []
    if not configurado():
        return ["Falta conectar Meta: pon META_TOKEN en Railway (servicio web) para leer Instagram, Facebook y los "
                "anuncios."]
    if not ultima:
        alertas.append("Todavía no hay una lectura de Meta: la primera sale en los próximos minutos.")
    elif not ultima["ok"]:
        alertas.append(f"La última lectura de Meta tuvo errores: {ultima['detalle'][:300]}")
    elif (ahora - datos.a_fecha(ultima["fecha"])).total_seconds() > 3 * INTERVALO:
        alertas.append("Los datos de Meta llevan más de una hora sin actualizarse.")
    cien_de = {p["id"]: p["cien_periodo"] for p in pubs}
    for a in anuncios:
        if a["estado"] != "ACTIVE":
            continue
        if a["frecuencia_7d"] > 3.5:
            alertas.append(f"«{a['nombre']}»: en 7 días cada persona ya lo vio {a['frecuencia_7d']:.1f} veces. "
                           "Cambia el anuncio o amplía el público.")
        if a["objetivo_meta"] == "OUTCOME_TRAFFIC" and a["impresiones"] >= 1500 and a["clics_liga"] / a["impresiones"] < 0.005:
            alertas.append(f"«{a['nombre']}»: CTR de {a['ctr']} con {a['impresiones']:,} impresiones. Está abajo de "
                           "0.5%: prueba otro video o texto.")
        # Sin el píxel, Meta no reporta visitas a la página: entonces cuentan las que midió el sitio.
        costo_visita = a["costo_vista_destino"] or a["costo_visita"]
        if a["gasto"] >= 50 and costo_visita and costo_visita > 18:
            alertas.append(f"«{a['nombre']}»: cada visita a la página le cuesta {_pesos(costo_visita)}. "
                           "La meta es menos de $12.")
        cien = cien_de.get(a["publicacion"], 0)
        if a["objetivo_meta"] == "OUTCOME_ENGAGEMENT" and a["gasto"] >= 100 and cien * 100 / a["gasto"] < 3:
            alertas.append(f"«{a['nombre']}»: {cien} comentarios CIEN con {_pesos(a['gasto'])}. La meta es al menos 3 "
                           "por cada $100: cambia la publicación o el público.")
        if a["gasto"] >= 150 and not a["visitas"] and a["objetivo_meta"] == "OUTCOME_TRAFFIC":
            alertas.append(f"«{a['nombre']}»: lleva {_pesos(a['gasto'])} y no ha traído visitas al sitio. Revisa la "
                           "liga y sus etiquetas.")
        if a["gasto"] >= 350 and not a["escaneos"]:
            alertas.append(f"«{a['nombre']}»: lleva {_pesos(a['gasto'])} sin un solo escaneo. Candidato a pausar.")
    for p in pubs:
        if p["red"] == "instagram" and p["cien_periodo"] >= 5 and not p["visitas"]:
            alertas.append(f"La publicación del {p['dia']} juntó {p['cien_periodo']} comentarios CIEN y ninguna visita "
                           "marcada con su código: revisa que su mensaje automático lleve su liga.")
    return alertas


# ---------- reporte diario por correo ----------

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _fecha_larga(d: date, semana: bool = False) -> str:
    texto = f"{d.day} de {MESES[d.month - 1]}"
    return f"{DIAS_SEMANA[d.weekday()]} {texto}" if semana else texto


def _plural(n: int, uno: str, varios: str) -> str:
    return f"{n:,} {uno if n == 1 else varios}"


def _costo(gasto: float, n) -> float | None:
    """Lo que costó cada uno. Sin gasto reportado todavía, no hay costo que mostrar."""
    return _div(gasto, n) if gasto else None


def _con_extra(valor: str, extra: str) -> str:
    return f"{valor} ({extra})" if extra else valor


def tal_vez_reporte(bd: datos.Base, ahora: datetime | None = None) -> bool:
    """Una vez al día, a HORA_REPORTE en punto (hora del centro de México): el reporte de una página al dueño."""
    import correos
    if not correos.configurado() or not correos.destinatarios_reporte():
        return False
    ahora = ahora or _ahora()
    local = ahora.astimezone(MEXICO)
    if local.hour < HORA_REPORTE:
        return False
    dia = local.date().isoformat()
    if not bd.ejecutar("INSERT OR IGNORE INTO reportes_diarios (dia, mandado_en) VALUES (?, ?)", (dia, _iso(ahora))):
        return False
    try:
        if configurado():
            tal_vez_sincronizar(bd, ahora, cada=300)  # datos de hace menos de 5 minutos; una lectura tarda segundos
        mandar_reporte(bd, ahora)
    except Exception:
        bd.ejecutar("DELETE FROM reportes_diarios WHERE dia = ?", (dia,))
        raise
    return True


def _resultado(a: dict, cien_de: dict) -> tuple[int, tuple[str, str], str]:
    """Lo que busca cada anuncio según su campaña: cuántos, cómo se dice (uno, varios) y si es «cada uno» o «cada una»."""
    if a["objetivo_meta"] == "OUTCOME_ENGAGEMENT":
        if cien_de.get(a["publicacion"]):
            return cien_de[a["publicacion"]], ("comentario CIEN", "comentarios CIEN"), "cada uno"
        return a["interacciones"], ("interacción", "interacciones"), "cada una"
    if a["visitas"]:
        return a["visitas"], ("visita al sitio", "visitas al sitio"), "cada una"
    return a["clics_liga"], ("clic a la liga", "clics a la liga"), "cada uno"


def datos_reporte(bd: datos.Base, ahora: datetime | None = None, precio: int = 199) -> dict:
    """El reporte de una página: lo acumulado desde que arrancaron los anuncios, ayer, el ranking y el uso de la API."""
    import campanas
    ahora = ahora or _ahora()
    hoy = ahora.astimezone(MEXICO).date()
    ayer = hoy - timedelta(days=1)
    primero = bd.consultar("SELECT MIN(dia) AS dia FROM meta_anuncios_dia WHERE gasto > 0")[0]["dia"]
    inicio = min(date.fromisoformat(primero), hoy) if primero else hoy
    r_ayer = resumen(bd, 1, _inicio(hoy) - timedelta(seconds=1), precio=precio)
    r_acum = resumen(bd, (hoy - inicio).days + 1, ahora, precio=precio)

    def sitio(desde: datetime, hasta: datetime) -> dict:  # todo el sitio, venga de donde venga la gente
        rango = (_iso(desde), _iso(hasta))

        def cuenta(sql: str) -> int:
            return bd.consultar(sql, rango)[0]["n"]
        pagos_ = cuenta("SELECT COUNT(*) AS n FROM leads WHERE pagado_en >= ? AND pagado_en <= ?")
        return dict(escaneos=cuenta("SELECT COUNT(*) AS n FROM leads WHERE fecha >= ? AND fecha <= ?"), pagos=pagos_,
                    ingresos=pagos_ * precio,
                    visitantes=cuenta("SELECT COUNT(DISTINCT visitante) AS n FROM visitas WHERE tipo = 'persona' "
                                      "AND fecha >= ? AND fecha <= ?"))
    s_ayer, s_acum = sitio(_inicio(ayer), _inicio(hoy) - timedelta(seconds=1)), sitio(_inicio(inicio), ahora)

    def ig(r: dict) -> dict:
        return r["cuentas"].get("instagram") or {}

    def con_redes(total: int, de_redes: int) -> tuple[str, str]:
        return f"{total:,}", f"{de_redes:,} de redes" if de_redes else ""

    def seguidores(r: dict) -> str:
        cambio = ig(r).get("cambio")
        return "—" if cambio is None else f"{'+' if cambio >= 0 else ''}{cambio:,}"

    filas = (
        ("Gasto en anuncios", lambda r, s: _pesos(r["gasto"])),
        ("Impresiones de anuncios", lambda r, s: f"{r['impresiones']:,}"),
        ("Vistas en Instagram", lambda r, s: f"{ig(r).get('vistas') or 0:,}"),
        ("Clics a la liga", lambda r, s: (f"{r['clics']:,}", f"{_pct(r['clics'], r['impresiones'])} de impresiones"
                                          if r["impresiones"] else "")),
        ("Costo por clic", lambda r, s: _pesos(_costo(r["gasto"], r["clics"]))),
        ("Comentarios CIEN", lambda r, s: f"{r['cien']:,}"),
        ("Conversaciones desde anuncios", lambda r, s: f"{r['conversaciones']:,}"),
        ("Visitas al sitio", lambda r, s: con_redes(s["visitantes"], r["visitas"])),
        ("Escaneos completados", lambda r, s: con_redes(s["escaneos"], r["escaneos"])),
        ("Órdenes pagadas", lambda r, s: con_redes(s["pagos"], r["pagos"])),
        ("Ingresos", lambda r, s: _pesos(s["ingresos"])),
        ("Costo por escaneo de redes", lambda r, s: _pesos(_costo(r["gasto"], r["escaneos"]))),
        ("Seguidores nuevos en Instagram", lambda r, s: seguidores(r)),
    )
    kpis = []
    for etiqueta, f in filas:  # cada celda: el número y, si hay, una nota corta debajo
        (ayer, ayer_extra), (acum, acum_extra) = ((v, "") if isinstance(v, str) else v
                                                  for v in (f(r_ayer, s_ayer), f(r_acum, s_acum)))
        kpis.append(dict(etiqueta=etiqueta, ayer=ayer, ayer_extra=ayer_extra, acum=acum, acum_extra=acum_extra))

    # Cómo va la campaña contra el plan (campanas.py) y el límite de gasto de la cuenta
    plan_ini, plan_fin = (campanas._fecha(x).astimezone(MEXICO).date() for x in (campanas.INICIO, campanas.FIN))
    total_dias, dia_n = (plan_fin - plan_ini).days + 1, (hoy - plan_ini).days + 1
    tope, gasto = campanas.TOPE_PESOS, r_acum["gasto"]
    activos_ = sum(1 for a in r_acum["anuncios"] if a["estado"] == "ACTIVE")
    if dia_n < 1:
        estado = f"Los anuncios arrancan el {_fecha_larga(plan_ini)}."
    elif dia_n > total_dias:
        estado = f"Los anuncios terminaron el {_fecha_larga(plan_fin)}: gastaron {_pesos(gasto)} de {_pesos(tope)}."
    else:
        estado = (f"Día {dia_n} de {total_dias} de anuncios: van {_pesos(gasto)} de {_pesos(tope)} ({_pct(gasto, tope)}) "
                  f"y {_plural(activos_, 'anuncio activo', 'anuncios activos')}.")
    ritmo = None
    horas = (ahora - campanas._fecha(campanas.INICIO)).total_seconds() / 3600
    if gasto and horas >= 24 and 1 <= dia_n <= total_dias:
        por_dia = gasto * 24 / horas
        llega = hoy + timedelta(days=int(max(tope - gasto, 0) / por_dia))
        ritmo = (f"Promedio de {_pesos(por_dia)} al día: a este ritmo el límite de {_pesos(tope)} se alcanza alrededor del "
                 f"{_fecha_larga(llega)}." if llega < plan_fin else
                 f"Promedio de {_pesos(por_dia)} al día: a este ritmo el dinero alcanza hasta el cierre, el "
                 f"{_fecha_larga(plan_fin)}.")

    # Ranking: dentro de cada campaña, primero lo que trae escaneos y pagos; luego lo que menos cuesta su resultado
    cien_de = {p["id"]: p["cien_periodo"] for p in r_acum["publicaciones"]}
    grupos: dict = defaultdict(list)
    for a in r_acum["anuncios"]:
        n, nombres, cada = _resultado(a, cien_de)
        costo = _costo(a["gasto"], n)
        detalle = [f"{_pesos(a['gasto'])} de gasto", f"{a['impresiones']:,} impresiones"]
        if a["impresiones"]:
            detalle.append(f"{a['ctr']} de clics")
        if a["escaneos"]:
            detalle.append(_plural(a["escaneos"], "escaneo", "escaneos"))
        if a["pagos"]:
            detalle.append(_plural(a["pagos"], "pago", "pagos"))
        grupos[a["campana"] or "Sin campaña"].append(dict(
            a, corto=re.sub(r"^AC\d+\s+", "", a["nombre"]), costo_resultado=costo,
            resultado_txt=_plural(n, *nombres), costo_txt=f"{_pesos(costo)} {cada}" if costo is not None else "sin gasto aún",
            detalle=", ".join(detalle)))
    ranking = [dict(campana=c, anuncios=sorted(g, key=lambda f: (-f["escaneos"], -f["pagos"],
                                                                 f["costo_resultado"] or 1e9, -f["gasto"])))
               for c, g in sorted(grupos.items())]
    con_escaneos = [f for g in ranking for f in g["anuncios"] if f["escaneos"]]
    if con_escaneos:
        mejor = min(con_escaneos, key=lambda f: (_costo(f["gasto"], f["escaneos"]) or 1e9, -f["escaneos"]))
        costo = _costo(mejor["gasto"], mejor["escaneos"])
        veredicto = (f"El mejor anuncio hasta hoy es «{mejor['nombre']}»: "
                     f"{_plural(mejor['escaneos'], 'escaneo', 'escaneos')}"
                     + (f" a {_pesos(costo)} cada uno." if costo else ", y Meta todavía no reporta su gasto."))
    elif ranking:
        veredicto = ("Todavía ningún anuncio trae escaneos. Mientras tanto, cada campaña va ordenada por lo que le cuesta "
                     "lo que busca: visitas al sitio o comentarios CIEN.")
    else:
        veredicto = "No hubo anuncios activos ni con gasto en este periodo."

    # Publicaciones que más jalaron (lo orgánico y lo pagado juntos)
    top = sorted((p for p in r_acum["publicaciones"] if p["escaneos"] or p["cien_periodo"] or p["visitas"]),
                 key=lambda p: (-p["escaneos"], -p["cien_periodo"], -p["visitas"], -(p.get("vistas") or 0)))[:3]
    publicaciones = []
    for p in top:
        partes = [f"{p['cien_periodo']:,} CIEN" if p["cien_periodo"] else "",
                  _plural(p["visitas"], "visita", "visitas") if p["visitas"] else "",
                  _plural(p["escaneos"], "escaneo", "escaneos") if p["escaneos"] else "",
                  f"{p['vistas']:,} vistas en total" if p.get("vistas") else ""]
        nombre = (f"{p.get('tipo') or 'Publicación'} del {p['dia']}" if p["red"] == "instagram"
                  else f"Publicación de Facebook del {p['dia']}")
        publicaciones.append(dict(nombre=nombre, liga=p.get("liga"), detalle=", ".join(x for x in partes if x)))

    uso = bd.consultar("SELECT MAX(uso_api) AS pct, COUNT(uso_api) AS n FROM meta_sincronizaciones WHERE fecha >= ?",
                       (_iso(ahora - timedelta(days=1)),))[0]
    pie = []
    if r_acum["ultima"]:
        leido = datos.a_fecha(r_acum["ultima"]["fecha"]).astimezone(MEXICO)
        pie.append(f"Datos de Meta leídos a las {leido:%H:%M} (hora del centro de México). Meta puede ajustar un poco las "
                   "cifras de los últimos días.")
    if uso["n"]:
        pie.append(f"Uso de la API de Meta en las últimas 24 horas: máximo {uso['pct'] or 0:.0f}% de su límite por hora, en "
                   f"{uso['n']} lecturas. Arriba de 50% el panel espacía sus lecturas y arriba de 90% las detiene.")
    pie.append(f"Reporte automático de todos los días a las {HORA_REPORTE}:00.")
    return dict(titulo=f"Reporte del {_fecha_larga(hoy, semana=True)}", fecha_corta=_fecha_larga(hoy),
                inicio=_fecha_larga(inicio), estado=estado, ritmo=ritmo, kpis=kpis,
                embudo=[dict(e, n_txt=f"{e['n']:,}") for e in r_acum["embudo"]], ranking=ranking, veredicto=veredicto,
                publicaciones=publicaciones, alertas=r_acum["alertas"][:5], pie=pie, gasto=gasto,
                escaneos=s_acum["escaneos"], ordenes=s_acum["pagos"], uso_api=uso["pct"] or 0, tablero=None)


def texto_reporte(d: dict) -> str:
    """La versión en texto del reporte (para los lectores de correo que no muestran HTML)."""
    lineas = [d["titulo"], "", d["estado"] + (f" {d['ritmo']}" if d["ritmo"] else ""), ""]
    lineas += [f"{k['etiqueta']}: {_con_extra(k['acum'], k['acum_extra'])} desde el {d['inicio']}, "
               f"{_con_extra(k['ayer'], k['ayer_extra'])} ayer." for k in d["kpis"]]
    lineas += ["", f"Del anuncio a la venta, desde el {d['inicio']}"]
    lineas += [f"{e['etiqueta']}: {e['n_txt']}" + (f" ({e['pct']} del paso anterior)" if e["pct"] else "")
               for e in d["embudo"]]
    lineas += ["", "Ranking de anuncios", d["veredicto"]]
    for g in d["ranking"]:
        lineas += ["", g["campana"]]
        lineas += [f"{i}. {a['corto']}: {a['resultado_txt']}, {a['costo_txt']}. {a['detalle']}."
                   for i, a in enumerate(g["anuncios"], 1)]
    if d["publicaciones"]:
        lineas += ["", "Publicaciones que más jalaron"] + [f"{p['nombre']}: {p['detalle']}." for p in d["publicaciones"]]
    if d["alertas"]:
        lineas += ["", "Para revisar"] + [f"- {a}" for a in d["alertas"]]
    lineas += [""] + d["pie"]
    if d.get("tablero"):
        lineas += ["", f"Tablero: {d['tablero']}"]
    return "\n".join(lineas)


def mandar_reporte(bd: datos.Base, ahora: datetime | None = None, asunto_previo: str = "") -> list[str]:
    """Arma el reporte y lo manda a correos.destinatarios_reporte(). Regresa a quién le llegó."""
    import correos
    import embudo
    d = datos_reporte(bd, ahora, precio=embudo.cfg.precio)
    base = embudo.url_base()
    d["tablero"] = f"{base}/admin/redes" if base.startswith("https://") else None
    asunto = (f"{asunto_previo}{embudo.cfg.marca}, {d['fecha_corta']}: {_pesos(d['gasto'])} en anuncios, "
              f"{_plural(d['escaneos'], 'escaneo', 'escaneos')} y {_plural(d['ordenes'], 'orden', 'órdenes')} "
              f"desde el {d['inicio']}")
    html = correos.html_reporte(marca=embudo.cfg.marca, d=d, **embudo._identidad())
    hechos = correos.repartir(correos.destinatarios_reporte(), asunto, texto_reporte(d), html, marca=embudo.cfg.marca)
    log.info("reporte diario mandado a %d direcciones", len(hechos))
    return hechos


def csv_publicaciones(r: dict) -> str:
    import csv
    import io
    salida = io.StringIO()
    columnas = ["red", "tipo", "fecha", "liga", "codigo", "texto_corto", "alcance", "vistas", "me_gusta", "comentarios",
                "comentarios_cien", "cien_periodo", "compartidos", "guardados", "interacciones", "visitas_perfil",
                "seguidores", "gasto", "impresiones_pagadas", "conversaciones", "visitas", "escaneos", "pagos"]
    w = csv.DictWriter(salida, fieldnames=columnas, extrasaction="ignore")
    w.writeheader()
    for p in r["publicaciones"]:
        w.writerow(p)
    return salida.getvalue()
