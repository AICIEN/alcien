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
Un escaneo se le cuenta a la última publicación o anuncio por el que llegó esa persona antes de escanear.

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
HORA_REPORTE = int(os.environ.get("ESCANER_HORA_REPORTE", "") or 8)

CIEN = re.compile(r"\bcien\b", re.I)
# Códigos con los que Meta pide esperar (límite de llamadas): se deja de pedir hasta la siguiente vuelta.
LIMITE = {4, 17, 32, 613, 80000, 80001, 80002, 80003, 80004, 80005, 80006, 80008, 80014}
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

def _pedir(ruta: str, token: str | None = None, **params) -> dict:
    """GET a la API Graph. `ruta` puede ser la liga `next` de una página de resultados (ya trae la llave)."""
    if ruta.startswith("https://"):
        url = ruta
    else:
        params = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items() if v is not None}
        params["access_token"] = token or TOKEN
        url = f"{API}/{VERSION}/{ruta.lstrip('/')}?{urlencode(params)}"
    try:
        with urlopen(Request(url, headers={"User-Agent": "alcien-panel/1"}), timeout=40) as r:
            return json.loads(r.read() or b"{}")
    except HTTPError as e:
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
        try:
            a = activos()
        except ErrorMeta as e:
            a, errores = {}, [f"llave: {e}"]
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
                    break
            except Exception as e:  # un dato raro no debe tumbar las demás partes
                log.exception("redes: falló %s", nombre)
                errores.append(f"{nombre}: {e.__class__.__name__}")
        detalle = "; ".join(errores + partes)[:900]
        bd.ejecutar("INSERT INTO meta_sincronizaciones (fecha, ok, segundos, detalle) VALUES (?, ?, ?, ?)",
                    (_iso(ahora), 0 if errores else 1, round(time.monotonic() - inicio, 1), detalle))
        bd.ejecutar("DELETE FROM meta_sincronizaciones WHERE id <= (SELECT MAX(id) - 3000 FROM meta_sincronizaciones)")
        if errores:
            log.warning("redes: lectura con errores: %s", "; ".join(errores)[:500])
        return dict(ok=not errores, detalle=detalle)


def ultima_lectura(bd: datos.Base) -> dict | None:
    filas = bd.consultar("SELECT * FROM meta_sincronizaciones ORDER BY id DESC LIMIT 1")
    return filas[0] if filas else None


def tal_vez_sincronizar(bd: datos.Base, ahora: datetime | None = None, cada: int | None = None) -> bool:
    if not configurado():
        return False
    ahora = ahora or _ahora()
    ultima = ultima_lectura(bd)
    if ultima and (ahora - datos.a_fecha(ultima["fecha"])).total_seconds() < (cada or INTERVALO):
        return False
    sincronizar(bd, ahora)
    return True


# ---------- el cruce: publicaciones, anuncios, visitas, escaneos y pagos ----------

def _pesos(n: float | None) -> str:
    if n is None:
        return "—"
    return f"${n:,.0f}" if n >= 100 or n == int(n) else f"${n:,.2f}"


def _div(a, b):
    return a / b if a is not None and b else None


def _pct(a, b) -> str:
    return f"{100 * a / b:.1f}%" if b else "—"


def liga_dm(codigo: str, base: str) -> str:
    return (f"{base or 'https://aicien.com.mx'}/?utm_source=instagram&utm_medium=dm&utm_campaign=comenta_cien"
            f"&utm_content={codigo}")


ETIQUETAS_ANUNCIO = ("utm_source={{site_source_name}}&utm_medium=anuncio&utm_campaign={{campaign.name}}"
                     "&utm_content={{ad.id}}&utm_term={{placement}}")


def resumen(bd: datos.Base, dias: int = 30, ahora: datetime | None = None, precio: int = 199) -> dict:
    """Todo lo que muestra /admin/redes y el reporte diario, para los últimos `dias` días (hoy incluido)."""
    ahora = ahora or _ahora()
    hoy = ahora.astimezone(MEXICO).date()
    desde_dia = hoy - timedelta(days=dias - 1)
    desde = _iso(_inicio(desde_dia))
    pubs = bd.consultar("SELECT * FROM meta_publicaciones ORDER BY fecha DESC")
    anuncios = {a["id"]: a for a in bd.consultar("SELECT * FROM meta_anuncios")}
    resultados = bd.consultar("SELECT * FROM meta_anuncios_dia WHERE dia >= ?", (desde_dia.isoformat(),))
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
                           "WHERE tipo = 'persona' AND fecha >= ? ORDER BY fecha", (desde,))
    leads = bd.consultar("SELECT folio, fecha, visitante, origen, pagado_en, tienda FROM leads WHERE fecha >= ?",
                         (desde,))
    # El escaneo se le cuenta a la última publicación o anuncio por el que llegó esa persona antes de escanear.
    quienes = sorted({l["visitante"] for l in leads if l["visitante"]})
    toques: dict = defaultdict(list)
    for i in range(0, len(quienes), 400):
        grupo = quienes[i:i + 400]
        for v in bd.consultar(f"SELECT fecha, visitante, fuente, utm_content FROM visitas WHERE tipo = 'persona' AND "
                              f"visitante IN ({','.join('?' * len(grupo))}) ORDER BY fecha", grupo):
            toques[v["visitante"]].append(v)
    marcados = {m["folio"]: m for m in bd.consultar("SELECT * FROM meta_atribuciones")}
    atribuidos = []
    for l in leads:
        if l["folio"] in marcados:  # lo escaneó el dueño por alguien que le escribió: manda lo que marcó
            m = marcados[l["folio"]]
            atribuidos.append(dict(l, anuncio=None, publicacion=m.get("publicacion"), red=m["red"], marcado=True))
            continue
        antes = [v for v in toques.get(l["visitante"], []) if v["fecha"] <= l["fecha"]]
        marcadas = [v for v in antes if destino(v) != (None, None)]
        ultimo = (marcadas or [None])[-1]
        anuncio, publicacion = destino(ultimo) if ultimo else (None, None)
        red = (l.get("origen") or "").split(" · ")[0]
        if red not in REDES and ultimo:
            red = ultimo.get("fuente")
        atribuidos.append(dict(l, anuncio=anuncio, publicacion=publicacion, red=red if red in REDES else None,
                               marcado=False))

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
        nueva = (p.get("fecha") or "") >= (desde or "")
        cien_periodo = (p.get("comentarios_cien") or 0) - (0 if nueva or base is None else base or 0)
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
        filas = bd.consultar("SELECT * FROM meta_cuenta_dia WHERE red = ? AND dia >= ? ORDER BY dia",
                             (red, (desde_dia - timedelta(days=1)).isoformat()))
        con = [f for f in filas if f.get("seguidores") is not None]
        cuentas[red] = dict(seguidores=con[-1]["seguidores"] if con else None,
                            cambio=(con[-1]["seguidores"] - con[0]["seguidores"]) if len(con) > 1 else None,
                            alcance=sum(f.get("alcance") or 0 for f in filas if f["dia"] >= desde_dia.isoformat()),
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
                opciones=opciones, pesos=_pesos, etiquetas_anuncio=ETIQUETAS_ANUNCIO)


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

def tal_vez_reporte(bd: datos.Base, ahora: datetime | None = None) -> bool:
    """Una vez al día, después de HORA_REPORTE (hora del centro de México): el resumen de ayer al dueño."""
    import correos
    if not correos.configurado() or not correos.AVISOS:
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
            tal_vez_sincronizar(bd, ahora, cada=300)
        mandar_reporte(bd, ahora)
    except Exception:
        bd.ejecutar("DELETE FROM reportes_diarios WHERE dia = ?", (dia,))
        raise
    return True


def mandar_reporte(bd: datos.Base, ahora: datetime | None = None) -> None:
    import embudo
    ahora = ahora or _ahora()
    ayer_fin = _inicio(ahora.astimezone(MEXICO).date())  # medianoche de hoy: el reporte cubre hasta ayer
    r1 = resumen(bd, 1, ayer_fin - timedelta(seconds=1), precio=embudo.cfg.precio)
    r7 = resumen(bd, 7, ayer_fin - timedelta(seconds=1), precio=embudo.cfg.precio)
    fecha = (ayer_fin - timedelta(days=1)).strftime("%d/%m")

    def linea(r):
        return (f"gasto {_pesos(r['gasto'])}, {r['impresiones']:,} impresiones, {r['cien']} comentarios CIEN, "
                f"{r['visitas']} visitas desde redes, {r['escaneos']} escaneos, {r['pagos']} reportes pagados y "
                f"costo por escaneo de {_pesos(_div(r['gasto'], r['escaneos']))}")
    parrafos = [f"Ayer ({fecha}): {linea(r1)}.", f"Últimos 7 días: {linea(r7)}."]
    activos_ = [a for a in r7["anuncios"] if a["gasto"]]
    if activos_:
        mejor = min(activos_, key=lambda a: (a["costo_escaneo"] or 1e9, a["costo_visita"] or 1e9))
        parrafos.append(f"Mejor anuncio de la semana: «{mejor['nombre']}», {_pesos(mejor['gasto'])} de gasto, "
                        f"{mejor['visitas']} visitas y {mejor['escaneos']} escaneos.")
    if r7["publicaciones"]:
        top = max(r7["publicaciones"], key=lambda p: (p["escaneos"], p["cien_periodo"], p["visitas"]))
        if top["escaneos"] or top["cien_periodo"] or top["visitas"]:
            parrafos.append(f"Publicación que más jaló en 7 días: la del {top['dia']} ({top['tipo']}), "
                            f"{top['cien_periodo']} CIEN, {top['visitas']} visitas, {top['escaneos']} escaneos.")
    if r1["alertas"]:
        parrafos.append("Para revisar: " + " ".join(r1["alertas"][:5]))
    seg = r7["cuentas"].get("instagram") or {}
    if seg.get("seguidores") is not None:
        cambio = f" ({'+' if (seg.get('cambio') or 0) >= 0 else ''}{seg.get('cambio') or 0} en 7 días)"
        parrafos.append(f"Seguidores en Instagram: {seg['seguidores']:,}{cambio}.")
    base = embudo.url_base()
    botones = [{"etiqueta": "Ver el tablero", "liga": f"{base}/admin/redes", "principal": True}] \
        if base.startswith("https://") else []
    embudo._al_dueno(f"{embudo.cfg.marca}: {r1['escaneos']} escaneos y {_pesos(r1['gasto'])} de gasto ayer ({fecha})",
                     f"Redes y anuncios: reporte del {fecha}", parrafos, botones, None)
    log.info("reporte diario de redes mandado (%s)", fecha)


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
