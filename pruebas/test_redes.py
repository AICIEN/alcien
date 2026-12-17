"""Pruebas del tablero de redes: lectura de Meta (con una API falsa), cruce con el sitio y reporte diario."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import correos
import datos
import embudo
import redes
from pruebas.test_web import ADMIN, buzon, cliente  # noqa: F401  (fixtures)

AHORA = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)  # 12:00 en el centro de México


def _meta_falsa(llamadas: list):
    """Responde como la API Graph a lo que pide redes.py."""
    def pedir(ruta, token=None, **params):
        llamadas.append((ruta, params))
        if ruta == "me/accounts":
            return {"data": [{"id": "PAG1", "name": "Al Cien", "access_token": "token-pagina",
                              "instagram_business_account": {"id": "IG1", "username": "aicien.com.mx"}}]}
        if ruta == "me/adaccounts":
            return {"data": [{"id": "act_99", "name": "Al Cien", "account_status": 1}]}
        if ruta == "IG1/media":
            return {"data": [
                {"id": "M1", "caption": "¿ChatGPT puede leer tu tienda? Comenta CIEN", "media_type": "VIDEO",
                 "media_product_type": "REELS", "permalink": "https://www.instagram.com/reel/ABC/",
                 "timestamp": "2026-12-15T18:00:00+0000", "thumbnail_url": "https://cdn/1.jpg", "like_count": 30,
                 "comments_count": 3, "shortcode": "ABC",
                 "insights": {"data": [{"name": "reach", "values": [{"value": 1500}]},
                                       {"name": "views", "values": [{"value": 4200}]},
                                       {"name": "total_interactions", "values": [{"value": 61}]}]}},
                {"id": "M2", "caption": "Carrusel educativo", "media_type": "CAROUSEL_ALBUM",
                 "media_product_type": "FEED", "permalink": "https://www.instagram.com/p/DEF/",
                 "timestamp": "2026-12-16T18:00:00+0000", "media_url": "https://cdn/2.jpg", "like_count": 5,
                 "comments_count": 0, "shortcode": "DEF",
                 "insights": {"data": [{"name": "reach", "values": [{"value": 300}]}]}},
            ]}
        if ruta in ("M1/comments",):
            return {"data": [{"text": "CIEN"}, {"text": "cien!"}, {"text": "qué buena info"}]}
        if ruta.endswith("/insights") and ruta.startswith("M2"):
            # Meta rechaza "follows" y dice cuáles acepta
            if "follows" in params.get("metric", ""):  # así responde Meta a una métrica que no aplica
                raise redes.ErrorMeta("(#100) The Media Insights API does not support the follows metric for this "
                                      "media product type.", 100)
            return {"data": [{"name": "profile_visits", "values": [{"value": 7}]}]}
        if ruta == "IG1":
            return {"followers_count": 120, "media_count": 12, "username": "aicien.com.mx"}
        if ruta == "IG1/insights":
            return {"data": [{"name": "reach", "total_value": {"value": 900}},
                             {"name": "website_clicks", "total_value": {"value": 14}}]}
        if ruta == "PAG1":
            return {"followers_count": 40, "name": "Al Cien"}
        if ruta == "PAG1/posts":
            return {"data": [{"id": "PAG1_77", "message": "Comenta CIEN", "created_time": "2026-12-17T18:00:00+0000",
                              "permalink_url": "https://facebook.com/77", "comments": {"summary": {"total_count": 1}},
                              "reactions": {"summary": {"total_count": 4}}, "shares": {"count": 1}}]}
        if ruta == "PAG1_77/insights":
            return {"data": [{"name": "post_total_media_view_unique", "values": [{"value": 210}]}]}
        if ruta == "PAG1_77/comments":
            return {"data": [{"message": "Cien"}]}
        if ruta == "act_99/ads":
            return {"data": [{"id": "AD1", "name": "Reel CIEN tráfico", "effective_status": "ACTIVE",
                              "created_time": "2026-12-18T10:00:00+0000",
                              "campaign": {"id": "C1", "name": "Prueba diciembre", "objective": "OUTCOME_TRAFFIC"},
                              "adset": {"id": "S1", "name": "Dueños de tienda"},
                              "creative": {"effective_instagram_media_id": "M1"}}]}
        if ruta == "act_99/insights" and params.get("date_preset") == "last_7d":
            return {"data": [{"ad_id": "AD1", "reach": "9000", "frequency": "1.4"}]}
        if ruta == "act_99/insights":
            return {"data": [
                {"ad_id": "AD1", "date_start": "2026-12-19", "spend": "120.50", "impressions": "8000", "reach": "6000",
                 "frequency": "1.3", "clicks": "160", "inline_link_clicks": "95",
                 "actions": [{"action_type": "link_click", "value": "95"},
                             {"action_type": "landing_page_view", "value": "70"},
                             {"action_type": "comment", "value": "4"}]},
                {"ad_id": "AD1", "date_start": "2026-12-20", "spend": "80", "impressions": "5000", "reach": "4100",
                 "frequency": "1.2", "clicks": "90", "inline_link_clicks": "50",
                 "actions": [{"action_type": "link_click", "value": "50"}]}]}
        raise AssertionError(f"llamada inesperada: {ruta}")
    return pedir


@pytest.fixture
def meta(buzon, monkeypatch):  # noqa: F811
    llamadas = []
    monkeypatch.setattr(redes, "TOKEN", "llave-de-prueba")
    monkeypatch.setattr(redes, "IG_ID", "")
    monkeypatch.setattr(redes, "PAGINA_ID", "")
    monkeypatch.setattr(redes, "CUENTA_ADS", "")
    monkeypatch.setattr(redes, "_cache_activos", {})
    monkeypatch.setattr(redes, "_aceptadas", {})
    monkeypatch.setattr(redes, "_pedir", _meta_falsa(llamadas))
    return llamadas


def _visita(bd, fecha, visitante, fuente, utm_content=None, campana=None):
    bd.anotar("visitas", dict(fecha=fecha, visitante=visitante, sesion=visitante + "s", tipo="persona", ruta="/",
                              fuente=fuente, medio="social", utm_source=fuente.lower(), utm_campaign=campana,
                              utm_content=utm_content))


def test_lee_meta_y_cruza_con_el_sitio(meta, buzon):  # noqa: F811
    bd = embudo.bd()
    r = redes.sincronizar(bd, AHORA)
    assert r["ok"], r
    pubs = {p["id"]: p for p in bd.consultar("SELECT * FROM meta_publicaciones")}
    assert pubs["M1"]["tipo"] == "Reel" and pubs["M1"]["alcance"] == 1500 and pubs["M1"]["comentarios_cien"] == 2
    assert pubs["M2"]["tipo"] == "Carrusel" and pubs["M2"]["comentarios_cien"] == 0
    assert pubs["M2"]["visitas_perfil"] == 7  # siguió con la métrica que Meta sí acepta
    assert pubs["PAG1_77"]["red"] == "facebook" and pubs["PAG1_77"]["comentarios_cien"] == 1
    assert pubs["PAG1_77"]["alcance"] == 210
    assert bd.consultar("SELECT frecuencia_7d FROM meta_anuncios WHERE id = 'AD1'")[0]["frecuencia_7d"] == 1.4
    dia = {(f["anuncio"], f["dia"]): f for f in bd.consultar("SELECT * FROM meta_anuncios_dia")}
    assert dia[("AD1", "2026-12-19")]["gasto"] == 120.5 and dia[("AD1", "2026-12-19")]["vistas_destino"] == 70
    assert bd.consultar("SELECT seguidores FROM meta_cuenta_dia WHERE red='instagram' AND dia='2026-12-20'")[0][
        "seguidores"] == 120

    # Del anuncio llegan dos personas; una escanea y paga. Del mensaje de CIEN (código ABC) llega otra y escanea.
    _visita(bd, "2026-12-19T20:00:00+00:00", "v1", "Instagram", "AD1")
    _visita(bd, "2026-12-19T21:00:00+00:00", "v2", "Facebook", "AD1")
    _visita(bd, "2026-12-20T15:00:00+00:00", "v3", "Instagram", "ABC", "comenta_cien")
    l1 = bd.crear(dict(nombre="Ana", correo="ana@example.com", tienda="ana.mx", url="https://ana.mx", puntaje=40,
                       visitante="v1", origen="Instagram · social"))
    bd.ejecutar("UPDATE leads SET fecha = ?, pagado_en = ? WHERE folio = ?",
                ("2026-12-19T20:05:00+00:00", "2026-12-19T20:20:00+00:00", l1["folio"]))
    l2 = bd.crear(dict(nombre="Beto", correo="beto@example.com", tienda="beto.mx", url="https://beto.mx", puntaje=55,
                       visitante="v3", origen="Instagram · social"))
    bd.ejecutar("UPDATE leads SET fecha = ? WHERE folio = ?", ("2026-12-20T15:03:00+00:00", l2["folio"]))

    res = redes.resumen(bd, 7, AHORA, precio=199)
    anuncio = res["anuncios"][0]
    assert anuncio["gasto"] == 200.5 and anuncio["visitas"] == 2 and anuncio["escaneos"] == 1 and anuncio["pagos"] == 1
    assert anuncio["costo_escaneo"] == 200.5
    m1 = next(p for p in res["publicaciones"] if p["id"] == "M1")
    assert m1["gasto"] == 200.5 and m1["visitas"] == 3 and m1["escaneos"] == 2 and m1["pagos"] == 1
    assert res["escaneos"] == 2 and res["pagos"] == 1 and res["visitas"] == 3
    assert dict(res["kpis"])["Costo por escaneo"] == "$100"


def test_mensaje_automatico_de_cien_cuenta_aunque_no_diga_de_que_publicacion(meta):
    bd = embudo.bd()
    assert redes.sincronizar(bd, AHORA)["ok"]
    assert redes.liga_cien("https://aicien.com.mx") == \
        "https://aicien.com.mx/?utm_source=instagram&utm_medium=dm&utm_campaign=comenta_cien"
    assert redes.liga_dm("ABC", "") == redes.liga_cien("") + "&utm_content=ABC"
    # v4 llega por el mensaje automático (sin código), escanea y paga; v5 llega por la liga vieja y no escanea;
    # v6 llegó primero por el anuncio y luego por el mensaje: su escaneo es del mensaje, el último toque;
    # v7 llega por la liga de una publicación (código ABC): cuenta para la publicación y para los mensajes.
    _visita(bd, "2026-12-20T14:00:00+00:00", "v4", "Instagram", None, "comenta_cien")
    _visita(bd, "2026-12-20T14:10:00+00:00", "v5", "Instagram", None, "comenta_cien")
    _visita(bd, "2026-12-19T20:00:00+00:00", "v6", "Facebook", "AD1", "AC1 Visitas al sitio")
    _visita(bd, "2026-12-20T15:00:00+00:00", "v6", "Instagram", None, "comenta_cien")
    _visita(bd, "2026-12-20T16:00:00+00:00", "v7", "Instagram", "ABC", "comenta_cien")
    for quien, fecha, pagado in (("v4", "2026-12-20T14:05:00+00:00", "2026-12-20T14:20:00+00:00"),
                                 ("v6", "2026-12-20T15:05:00+00:00", None)):
        lead = bd.crear(dict(nombre="Prueba", correo=f"{quien}@example.com", tienda=f"{quien}.mx",
                             url=f"https://{quien}.mx", puntaje=50, visitante=quien, origen="Directo"))
        bd.ejecutar("UPDATE leads SET fecha = ?, pagado_en = ? WHERE folio = ?", (fecha, pagado, lead["folio"]))

    res = redes.resumen(bd, 7, AHORA, precio=199)
    assert res["mensaje_cien"] == {"visitas": 4, "escaneos": 2, "pagos": 1}
    assert res["anuncios"][0]["escaneos"] == 0  # v6 escaneó después de llegar por el mensaje
    assert res["escaneos"] == 2 and res["pagos"] == 1  # son escaneos desde redes aunque su origen diga Directo
    m1 = next(p for p in res["publicaciones"] if p["id"] == "M1")
    assert m1["visitas"] == 2 and m1["escaneos"] == 0  # v6 por su anuncio y v7 por su liga; el automático no es suyo
    assert [r["origen"] for r in res["recientes"]].count("Instagram, mensaje de CIEN") == 2


def test_tablero_y_csv_con_clave(meta, cliente):  # noqa: F811
    redes.sincronizar(embudo.bd(), AHORA)
    assert cliente.get("/admin/redes").status_code == 401
    html = cliente.get("/admin/redes?dias=30", headers=ADMIN).get_data(as_text=True)
    assert "Cada publicación, de punta a punta" in html and "Reel CIEN tráfico" in html
    assert "utm_content=ABC" in html  # la liga de CIEN de esa publicación, lista para copiar
    assert "llegaron 0 visitas, 0 escaneos y 0 pagos" in html  # los mensajes de CIEN, aparte
    assert 'utm_medium=dm&amp;utm_campaign=comenta_cien"' in html  # la del mensaje automático, sin código
    csv_ = cliente.get("/admin/redes/publicaciones.csv?dias=30", headers=ADMIN).get_data(as_text=True)
    assert csv_.splitlines()[0].startswith("red,tipo,fecha") and "ABC" in csv_


def test_sin_llave_el_tablero_lo_dice(cliente, monkeypatch):  # noqa: F811
    monkeypatch.setattr(redes, "TOKEN", "")
    html = cliente.get("/admin/redes", headers=ADMIN).get_data(as_text=True)
    assert "Meta sin conectar" in html and "META_TOKEN" in html
    r = cliente.post("/admin/redes/actualizar", headers=ADMIN)
    assert r.status_code == 302 and "META_TOKEN" in r.headers["Location"].replace("%5F", "_")


def test_un_error_de_meta_queda_anotado_sin_la_llave(buzon, monkeypatch):  # noqa: F811
    monkeypatch.setattr(redes, "TOKEN", "llave-secreta-123")
    monkeypatch.setattr(redes, "_cache_activos", {})

    def falla(ruta, token=None, **params):
        raise redes.ErrorMeta("Error validating access token: Session has expired", 190)
    monkeypatch.setattr(redes, "_pedir", falla)
    r = redes.sincronizar(embudo.bd(), AHORA)
    assert not r["ok"] and "expired" in r["detalle"] and "llave-secreta-123" not in r["detalle"]
    ultima = redes.ultima_lectura(embudo.bd())
    assert ultima["ok"] == 0
    assert redes.tal_vez_sincronizar(embudo.bd(), AHORA + timedelta(minutes=5)) is False  # espera su turno


def test_reporte_diario_sale_una_vez_a_las_nueve_en_punto(meta, buzon):  # noqa: F811
    bd = embudo.bd()
    temprano = datetime(2026, 12, 21, 14, 59, tzinfo=timezone.utc)  # 8:59 en CDMX: todavía no
    assert redes.tal_vez_reporte(bd, temprano) is False
    assert redes.segundos_para_reporte(temprano) == 60  # el ciclo de tareas despierta justo a las 9:00
    nueve = datetime(2026, 12, 21, 15, 0, 2, tzinfo=timezone.utc)
    assert redes.tal_vez_reporte(bd, nueve) is True
    assert redes.segundos_para_reporte(nueve) == 24 * 3600 - 2
    assert redes.tal_vez_reporte(bd, nueve + timedelta(hours=2)) is False
    reporte = [c for c in buzon if c["asunto"].startswith("Al Cien, 21 de diciembre:")]
    assert len(reporte) == 1 and reporte[0]["para"] == correos.AVISOS
    texto, html = reporte[0]["texto"], reporte[0]["html"]
    assert "desde el 19 de diciembre" in reporte[0]["asunto"]  # el primer día con gasto en anuncios
    assert "Ranking de anuncios" in texto and "Reel CIEN tráfico" in texto and "/admin/redes" in texto
    assert "Escaneos completados" in texto and "Órdenes pagadas" in texto and "Uso de la API de Meta" in texto
    assert "Ranking de anuncios" in html and "·" not in html and "Ver el tablero" in html


def test_reporte_llega_a_las_dos_cuentas(meta, buzon, monkeypatch):  # noqa: F811
    monkeypatch.setattr(correos, "USUARIO", "david@aicien.test")
    monkeypatch.setattr(correos, "REMITENTE", "david@aicien.test")
    bd = embudo.bd()
    redes.sincronizar(bd, AHORA)
    assert redes.mandar_reporte(bd, AHORA + timedelta(hours=21)) == ["dueno@gmail.com", "david@aicien.test"]
    llegaron = {c["para"]: c for c in buzon if " en anuncios, " in c["asunto"]}
    assert llegaron["david@aicien.test"].get("bandeja")  # a la cuenta que manda, directo a su bandeja (IMAP)
    assert not llegaron["dueno@gmail.com"].get("bandeja")  # al Gmail personal, por SMTP
    monkeypatch.setenv("ESCANER_CORREO_REPORTE", "otra@example.com, otra@example.com")
    assert correos.destinatarios_reporte() == ["otra@example.com"]


def test_a_mi_bandeja_deja_el_correo_por_imap(monkeypatch):
    monkeypatch.setattr(correos, "USUARIO", "david@aicien.test")
    monkeypatch.setattr(correos, "REMITENTE", "david@aicien.test")
    monkeypatch.setattr(correos, "CLAVE", "clavedeaplicacion")
    pasos = []

    class ImapFalso:
        def __init__(self, host, puerto, ssl_context=None, timeout=None):
            pasos.append(("abre", host, puerto))

        def __enter__(self):
            return self

        def __exit__(self, *error):
            return False

        def login(self, usuario, clave):
            pasos.append(("entra", usuario))

        def append(self, buzon, banderas, fecha, mensaje):
            pasos.append(("deja", buzon, banderas, mensaje))
            return "OK", [b"[APPENDUID 1 2]"]
    monkeypatch.setattr(correos.imaplib, "IMAP4_SSL", ImapFalso)
    correos.a_mi_bandeja("Reporte del día", "texto", "<p>hola</p>")
    assert pasos[0] == ("abre", "imap.gmail.com", 993) and pasos[1] == ("entra", "david@aicien.test")
    assert pasos[2][1] == "INBOX" and pasos[2][2] is None  # sin marca de leído
    assert b"Subject: Reporte del" in pasos[2][3] and b"Date: " in pasos[2][3]
    assert correos.es_mi_buzon(" David@aicien.test") and not correos.es_mi_buzon("dueno@gmail.com")


def test_uso_de_la_api_espacia_y_detiene_las_lecturas(meta, monkeypatch):
    monkeypatch.setitem(redes._uso, "pct", 0.0)
    redes._anotar_uso({
        "x-app-usage": '{"call_count": 12, "total_cputime": 3, "total_time": 5}',
        "x-business-use-case-usage": '{"1527": [{"type": "ads_insights", "call_count": 61, "total_cputime": 4, '
                                     '"total_time": 9, "estimated_time_to_regain_access": 0}]}',
        "x-fb-ads-insights-throttle": '{"app_id_util_pct": 0.5, "acc_id_util_pct": 2}'})
    assert redes._uso["pct"] == 61
    bd = embudo.bd()
    redes.sincronizar(bd, AHORA)  # cada lectura empieza de cero
    assert redes.ultima_lectura(bd)["uso_api"] == 0
    assert redes.pausa({"uso_api": 30}) == redes.INTERVALO
    assert redes.pausa({"uso_api": 60}) == 2 * redes.INTERVALO
    assert redes.pausa({"uso_api": 80}) == 3 * redes.INTERVALO
    assert redes.pausa({"uso_api": 100}) == 3600
    assert redes.pausa({"uso_api": 10, "espera_api": 45}) == 45 * 60
    falsa = redes._pedir

    def con_limite(ruta, token=None, **params):
        if ruta == "act_99/ads":
            raise redes.ErrorMeta("(#80004) There have been too many calls to this ad-account", 80004)
        return falsa(ruta, token=token, **params)
    monkeypatch.setattr(redes, "_pedir", con_limite)
    redes.sincronizar(bd, AHORA + timedelta(hours=2))
    assert redes.ultima_lectura(bd)["uso_api"] == 100  # Meta dijo «límite»: la siguiente espera una hora
    assert redes.tal_vez_sincronizar(bd, AHORA + timedelta(hours=2, minutes=30)) is False
    assert redes.tal_vez_sincronizar(bd, AHORA + timedelta(hours=3, minutes=1)) is True


def test_freno_antes_de_llamar_a_meta(monkeypatch):
    monkeypatch.setitem(redes._uso, "pct", 95.0)
    with pytest.raises(redes.ErrorMeta) as error:
        redes._pedir("me", token="x")  # ni siquiera sale a la red
    assert error.value.codigo in redes.LIMITE


def test_un_dia_cerrado_no_cuenta_lo_que_paso_despues(meta):
    bd = embudo.bd()
    redes.sincronizar(bd, AHORA)
    lead = bd.crear(dict(nombre="Ana", correo="ana@example.com", tienda="ana.mx", url="https://ana.mx", puntaje=50,
                         visitante="v9", origen="Instagram"))
    bd.ejecutar("UPDATE leads SET fecha = ? WHERE folio = ?", ("2026-12-21T16:00:00+00:00", lead["folio"]))
    ayer = redes.resumen(bd, 1, datetime(2026, 12, 21, 5, 59, 59, tzinfo=timezone.utc))  # 20 dic, 23:59:59 en CDMX
    hoy = redes.resumen(bd, 1, datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc))
    assert ayer["escaneos"] == 0 and hoy["escaneos"] == 1


def test_marcar_escaneo_hecho_por_mensaje(meta, cliente):  # noqa: F811
    bd = embudo.bd()
    redes.sincronizar(bd, AHORA)
    lead = bd.crear(dict(nombre="Caro", correo="caro@example.com", tienda="caro.mx", url="https://caro.mx", puntaje=48,
                         visitante="dueno", origen="Directo"))
    bd.ejecutar("UPDATE leads SET fecha = ? WHERE folio = ?", ("2026-12-20T16:00:00+00:00", lead["folio"]))
    antes = redes.resumen(bd, 7, AHORA)
    assert antes["escaneos"] == 0
    assert cliente.post("/admin/redes/marcar", data={"folio": lead["folio"], "publicacion": "M1"}).status_code == 401
    r = cliente.post("/admin/redes/marcar", data={"folio": lead["folio"], "publicacion": "M1"}, headers=ADMIN)
    assert r.status_code == 302 and "msg=" in r.headers["Location"]
    despues = redes.resumen(bd, 7, AHORA)
    m1 = next(p for p in despues["publicaciones"] if p["id"] == "M1")
    assert despues["escaneos"] == 1 and m1["escaneos"] == 1
    assert despues["recientes"][0]["marcado"] and "por mensaje" in despues["recientes"][0]["origen"]
    cliente.post("/admin/redes/marcar", data={"folio": lead["folio"], "publicacion": "quitar"}, headers=ADMIN)
    assert redes.resumen(bd, 7, AHORA)["escaneos"] == 0
    assert not redes.marcar(bd, "NOEXISTE", None)



def test_alertas_sin_pixel_y_comentarios_cien(monkeypatch):
    monkeypatch.setattr(redes, "TOKEN", "llave-de-prueba")
    base = dict(estado="ACTIVE", frecuencia_7d=1.0, impresiones=1000, clics_liga=20, ctr="2.0%", visitas=3, escaneos=1,
                costo_vista_destino=None)
    trafico = dict(base, nombre="Tráfico", objetivo_meta="OUTCOME_TRAFFIC", gasto=90.0, costo_visita=30.0,
                   publicacion="M1")
    comentarios = dict(base, nombre="Comentarios", objetivo_meta="OUTCOME_ENGAGEMENT", gasto=200.0, costo_visita=None,
                       publicacion="M2")
    pubs = [dict(id="M2", red="instagram", cien_periodo=4, visitas=1, dia="17/12")]
    alertas = redes._alertas([trafico, comentarios], pubs, None, AHORA)
    assert any(a.startswith("«Tráfico»: cada visita a la página") for a in alertas)  # sin píxel cuenta el sitio
    assert any(a.startswith("«Comentarios»: 4 comentarios CIEN") for a in alertas)  # 2 por cada $100: abajo de 3
    pubs[0]["cien_periodo"] = 6
    assert not any("comentarios CIEN con" in a for a in redes._alertas([comentarios], pubs, None, AHORA))
