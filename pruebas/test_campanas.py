"""Pruebas de campanas.py con una cuenta publicitaria falsa: todo nace en pausa, nada se crea dos veces y nada gasta
sin permiso ni límite de gasto."""

from __future__ import annotations

import json
from datetime import date

import pytest

import campanas
import redes


class CuentaFalsa:
    """Guarda lo que se crea y responde a las búsquedas por nombre como la API Graph."""

    def __init__(self, tope: str = "0"):
        self.objetos: dict[str, dict] = {}
        self.envios: list[tuple[str, dict]] = []
        self.tope = tope
        self.n = 0

    def _hijos(self, tipo: str, padre: str | None = None) -> list[dict]:
        return [o for o in self.objetos.values() if o["tipo"] == tipo and (padre is None or o["padre"] == padre)]

    def pedir(self, ruta, token=None, **params):
        if ruta == "act_99":
            return {"name": "Al Cien anuncios", "spend_cap": self.tope, "amount_spent": "0", "account_status": 1}
        if ruta == "act_99/campaigns":
            return {"data": self._hijos("campana")}
        if ruta == "act_99/adcreatives":
            return {"data": self._hijos("creativo")}
        if ruta.endswith("/adsets"):
            return {"data": self._hijos("conjunto", ruta.split("/")[0])}
        if ruta.endswith("/ads"):
            return {"data": self._hijos("anuncio", ruta.split("/")[0])}
        raise AssertionError(f"ruta inesperada: {ruta}")

    def enviar(self, ruta, **params):
        self.envios.append((ruta, params))
        tipos = {"act_99/campaigns": ("campana", None), "act_99/adcreatives": ("creativo", None),
                 "act_99/adsets": ("conjunto", params.get("campaign_id")),
                 "act_99/ads": ("anuncio", params.get("adset_id"))}
        if ruta in tipos:
            self.n += 1
            tipo, padre = tipos[ruta]
            ident = f"{tipo}{self.n}"
            self.objetos[ident] = {"id": ident, "name": params["name"], "tipo": tipo, "padre": padre,
                                   "status": params.get("status")}
            return {"id": ident}
        self.objetos[ruta].update(params)  # cambio de estado o de presupuesto
        return {"success": True}


@pytest.fixture
def cuenta(monkeypatch):
    falsa = CuentaFalsa()
    monkeypatch.setattr(redes, "TOKEN", "llave-de-prueba")
    monkeypatch.setattr(redes, "activos", lambda: {"cuenta": "act_99", "pagina": "PAG1", "ig": "IG1"})
    monkeypatch.setattr(redes, "_pedir", falsa.pedir)
    monkeypatch.setattr(campanas, "_enviar", falsa.enviar)
    return falsa


def _enviados(cuenta: CuentaFalsa, ruta: str) -> list[dict]:
    return [p for r, p in cuenta.envios if r == ruta]


def test_el_plan_no_toca_nada(cuenta):
    hechos = campanas.aplicar(escribir=False)
    assert cuenta.envios == []
    assert sum(h.startswith("campaña nueva") for h in hechos) == 2
    assert sum(h.startswith("anuncio nuevo") for h in hechos) == 5


def test_crear_deja_todo_en_pausa_y_con_las_reglas_de_meta(cuenta, monkeypatch):
    monkeypatch.setattr(campanas, "INICIO", "2030-01-01T00:00:00-0600")  # un inicio por venir sí se manda
    campanas.aplicar(escribir=True)
    camps = _enviados(cuenta, "act_99/campaigns")
    assert [c["objective"] for c in camps] == ["OUTCOME_TRAFFIC", "OUTCOME_ENGAGEMENT"]
    assert all(c["status"] == "PAUSED" and c["special_ad_categories"] == [] and
               c["is_adset_budget_sharing_enabled"] is False for c in camps)

    trafico, comentarios = _enviados(cuenta, "act_99/adsets")
    assert (trafico["daily_budget"], comentarios["daily_budget"]) == (6000, 4000)  # centavos
    assert trafico["status"] == comentarios["status"] == "PAUSED"
    assert trafico["end_time"] == comentarios["end_time"] == campanas.FIN
    assert trafico["start_time"] == comentarios["start_time"] == campanas.INICIO
    assert (trafico["optimization_goal"], trafico["destination_type"]) == ("LINK_CLICKS", "WEBSITE")
    assert (comentarios["optimization_goal"], comentarios["destination_type"]) == ("POST_ENGAGEMENT", "ON_POST")
    assert trafico["targeting"]["targeting_automation"] == {"advantage_audience": 1}
    assert trafico["targeting"]["publisher_platforms"] == ["facebook", "instagram"]  # sin Audience Network
    assert comentarios["targeting"]["targeting_automation"] == {"advantage_audience": 0}
    assert comentarios["targeting"]["publisher_platforms"] == ["instagram"]
    assert len(comentarios["targeting"]["flexible_spec"]) == 2  # tienda y negocio, las dos

    creativos = _enviados(cuenta, "act_99/adcreatives")
    assert len(creativos) == 5
    con_liga = [c for c in creativos if c["name"].startswith("AC1")]
    assert all(c["call_to_action"]["value"]["link"] == campanas.SITIO and c["url_tags"] == redes.ETIQUETAS_ANUNCIO
               and "utm_content={{ad.id}}" in c["url_tags"] for c in con_liga)
    assert all("call_to_action" not in c for c in creativos if c["name"].startswith("AC2"))
    assert all(c["object_id"] == "PAG1" and c["instagram_user_id"] == "IG1" for c in creativos)

    anuncios = _enviados(cuenta, "act_99/ads")
    assert len(anuncios) == 5 and all(a["status"] == "PAUSED" for a in anuncios)


def test_correr_dos_veces_no_duplica(cuenta):
    campanas.aplicar(escribir=True)
    antes = len(cuenta.envios)
    assert campanas.aplicar(escribir=True) == []
    assert len(cuenta.envios) == antes


def test_activar_pide_permiso_y_limite_de_gasto(cuenta):
    campanas.aplicar(escribir=True)
    with pytest.raises(SystemExit, match="permiso"):
        campanas.activar(pagar=False)
    with pytest.raises(SystemExit, match="límite de gasto"):
        campanas.activar(pagar=True)  # la cuenta no tiene límite
    cuenta.tope = "500000"  # $5,000: más de lo aprobado
    with pytest.raises(SystemExit, match="límite de gasto"):
        campanas.activar(pagar=True)
    cuenta.tope = "215000"
    campanas.activar(pagar=True, desde_ya=True)
    assert all(o["status"] == "ACTIVE" for o in cuenta.objetos.values() if o["tipo"] != "creativo")
    inicios = [o["start_time"] for o in cuenta.objetos.values() if o["tipo"] == "conjunto"]
    assert len(inicios) == 2 and all(campanas._fecha(i) > campanas._fecha("2026-12-15T00:00:00-0600") for i in inicios)
    campanas.pausar()
    assert all(o["status"] == "PAUSED" for o in cuenta.objetos.values() if o["tipo"] == "campana")


def test_presupuesto_cambia_un_conjunto(cuenta):
    campanas.aplicar(escribir=True)
    campanas.presupuesto("ac1", 72)
    conjunto = next(o for o in cuenta.objetos.values() if o["tipo"] == "conjunto" and o["name"].startswith("AC1"))
    assert conjunto["daily_budget"] == 7200
    with pytest.raises(SystemExit):
        campanas.presupuesto("AC1", 5)


def test_formulario_y_gasto_maximo():
    f = campanas.formulario({"a": True, "b": False, "c": [], "d": {"x": "ñ"}, "e": 5, "f": None})
    assert f == {"a": "true", "b": "false", "c": "[]", "d": json.dumps({"x": "ñ"}, ensure_ascii=False), "e": "5"}
    assert campanas.gasto_maximo(date(2026, 12, 16)) == 100 * 22  # del 16 de diciembre al 6 de enero
    assert campanas.gasto_maximo(date(2026, 12, 15)) == 100 * 22  # antes del inicio cuenta desde el inicio
    assert campanas.gasto_maximo(date(2026, 12, 17)) == 100 * 21
    assert campanas._por_venir("2020-01-01T00:00:00-0600") is None
