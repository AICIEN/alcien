"""Cuando escriben la dirección sin https:// y por https no abre, el escáner prueba por http como un navegador."""
import pytest
import requests

from escaner_agentico.escaner import ESPERA_HTTPS, EscaneoFallido, escanear
from escaner_agentico.red import CORTADA, Cliente, Respuesta, _espera_por_ip

from pruebas.test_mejoras import ClienteFalso, html, tienda

SEGURA = "https://tienda.mx/"
PLANA = "http://tienda.mx"
NO_CONTESTA = "tiempo de espera agotado"


class Cli(ClienteFalso):
    """Sirve la tienda por http; https://tienda.mx/ no contesta (o lo que se le diga)."""

    def __init__(self, rutas: dict, segura=None):
        super().__init__(rutas, base=PLANA)
        self.esperas: dict[str, float | None] = {}
        self.rutas.setdefault(SEGURA, segura or Respuesta(SEGURA, SEGURA, None, {}, b"", "", 5, error=NO_CONTESTA))

    def _obtener(self, url, ua, abrir_en=None):
        self.esperas.setdefault(url, abrir_en)
        return super()._obtener(url, ua)


def portada_por_http() -> dict:
    sana = tienda()
    ligas = '<a href="/collections/all">Todo</a><a href="/pages/envios">Envíos</a><a href="/pages/contacto">Contacto</a>'
    return {**sana, "/": sana["/"].replace("<h1>", ligas + "<h1>", 1)}


def test_sin_https_entra_por_http_y_lo_avisa():
    cli = Cli(portada_por_http())
    r = escanear("tienda.mx", cliente=cli)
    assert cli.esperas[SEGURA] == ESPERA_HTTPS  # https tiene poco tiempo para contestar
    assert r.url_final == PLANA + "/"
    assert any("no abre con https" in e and NO_CONTESTA in e for e in r.errores)
    a5 = next(x for x in r.revisiones if x.id == "A5")
    assert a5.estado != "ok" and "no abre con HTTPS" in a5.recomendacion


def test_con_https_escrito_no_prueba_http():
    cli = Cli(portada_por_http())
    with pytest.raises(EscaneoFallido):
        escanear(SEGURA, cliente=cli)
    assert not any(u.startswith("http://") for u in cli.pedidas)
    assert cli.esperas[SEGURA] is None  # la espera de siempre


def test_un_aviso_del_hosting_por_http_no_es_tienda():
    aviso = html("<h1>Index of /</h1><a href='?C=N;O=D'>Name</a><a href='?C=M;O=A'>Last modified</a>"
                 "<a href='?C=S;O=A'>Size</a><a href='/cgi-bin/'>cgi-bin/</a>")
    cli = Cli({"/": aviso})
    with pytest.raises(EscaneoFallido) as e:
        escanear("tienda.mx", cliente=cli)
    assert NO_CONTESTA in str(e.value)  # se explica el error de https, no el de http


def test_si_http_manda_a_https_que_corta_se_explica_el_corte():
    final = "https://www.tienda.mx/"
    cortada = Respuesta(PLANA + "/", final, None, {}, b"", "", 1, error=CORTADA)
    cli = Cli({"/": cortada})
    with pytest.raises(EscaneoFallido) as e:
        escanear("tienda.mx", cliente=cli)
    assert "www.tienda.mx cortó la conexión" in str(e.value)


def test_sigue_el_salto_del_registrador_a_otra_direccion():
    sana = tienda()
    puente = '<html><head><meta http-equiv="refresh" content="0; url=https://tienda.com.mx/"></head><body></body></html>'
    cli = Cli({"/": puente, "https://tienda.com.mx/": (200, sana["/"], {"final": "https://tienda.com.mx/"})})
    r = escanear("tienda.mx", cliente=cli)
    assert r.url_final == "https://tienda.com.mx/"


def test_una_tienda_sana_por_https_no_toca_http():
    sana = tienda()
    cli = Cli({}, segura=(200, sana["/"]))
    cli.rutas.update({"https://tienda.mx" + k: v for k, v in sana.items()})
    r = escanear("tienda.mx", cliente=cli)
    assert r.url_final == SEGURA and not any(u.startswith("http://") for u in cli.pedidas)
    assert not any("no abre con https" in e for e in r.errores)


def test_el_lander_de_godaddy_es_direccion_sin_tienda():
    texto = '<html><head><script>window.location.href="/lander"</script></head><body></body></html>'
    r = Respuesta(SEGURA, SEGURA, 200, {"content-type": "text/html"}, texto.encode(), texto, 0.1)
    assert r.estacionada


def test_la_espera_para_abrir_se_reparte_entre_ips():
    assert _espera_por_ip(15, 1) == 15
    assert _espera_por_ip(15, 3) == 5
    assert _espera_por_ip(5, 4) == 2  # nunca menos de 2 segundos por IP
    assert _espera_por_ip(1, 4) == 1
    assert _espera_por_ip(None, 4) is None


def test_abrir_en_solo_acorta_la_conexion(monkeypatch):
    cli = Cliente(timeout=15, pausa=0)
    vistos = []

    def get(url, **kw):
        vistos.append(kw["timeout"])
        raise requests.ConnectTimeout("no contesta")

    monkeypatch.setattr(cli.sesion, "get", get)
    cli.obtener("https://tienda.mx/", abrir_en=5)
    cli.obtener("https://otra.mx/")
    assert vistos == [(5, 15), (15, 15)]
