"""Pruebas del escáner. Correr con:  python -m pytest -q"""

from __future__ import annotations

import csv
import gzip
import socket
import time

import pytest

from escaner_agentico import paginas as pg
from escaner_agentico import red
from escaner_agentico.escaner import EscaneoFallido, escanear, normalizar_url
from escaner_agentico.red import Cliente
from escaner_agentico.reporte import a_json, fila_csv, html_reporte
from escaner_agentico.robots import analizar
from pruebas.tiendas_demo import levantar


@pytest.fixture(scope="module")
def tiendas():
    nopal, mega, detener = levantar()
    yield nopal, mega
    detener()


@pytest.fixture(scope="module")
def nopal(tiendas):
    return escanear(tiendas[0], cliente=Cliente(pausa=0))


@pytest.fixture(scope="module")
def mega(tiendas):
    return escanear(tiendas[1], cliente=Cliente(pausa=0))


def por_id(resultado):
    return {r.id: r for r in resultado.revisiones}


# ------------------------------------------------------------------ robots.txt

def test_robots_grupo_especifico_gana_al_comodin():
    r = analizar("User-agent: *\nDisallow: /\n\nUser-agent: OAI-SearchBot\nAllow: /\n")
    assert r.permite("OAI-SearchBot", "/productos/x")
    assert not r.permite("GPTBot", "/productos/x")


def test_robots_regla_mas_larga_y_empate_para_allow():
    r = analizar("User-agent: *\nDisallow: /privado\nAllow: /privado/publico\nAllow: /p\nDisallow: /p\n")
    assert r.permite("x", "/privado/publico/1")
    assert not r.permite("x", "/privado/otra")
    assert r.permite("x", "/p")


def test_robots_comodines_y_ancla():
    r = analizar("User-agent: *\nDisallow: /*.pdf$\nDisallow: /*?orden=\n")
    assert not r.permite("x", "/manual.pdf")
    assert r.permite("x", "/manual.pdf?v=2")
    assert not r.permite("x", "/categoria?orden=precio")


def test_robots_varios_agentes_en_un_grupo_y_mayusculas():
    r = analizar("User-agent: GPTBot\nUser-agent: claudebot\nDisallow: /\n\nUser-agent: *\nDisallow:\n")
    assert not r.permite("GPTBot", "/")
    assert not r.permite("ClaudeBot", "/")
    assert r.permite("PerplexityBot", "/")


def test_robots_sitemaps():
    r = analizar("Sitemap: https://x.com/sitemap.xml\nUser-agent: *\nDisallow:\n")
    assert r.sitemaps == ["https://x.com/sitemap.xml"]


# ------------------------------------------------------------------ lectura de HTML

def test_jsonld_graph_variantes_y_coma_sobrante():
    html = """<script type="application/ld+json">{"@context":"https://schema.org","@graph":[
      {"@type":"ProductGroup","name":"Playera","hasVariant":[
        {"@type":"Product","sku":"P-1","offers":{"@type":"Offer","price":"199","priceCurrency":"MXN",}}]}]}</script>"""
    nodos = pg.jsonld(pg.sopa(html))
    productos = pg.productos_jsonld(nodos)
    assert productos
    ofertas = pg.ofertas(productos[0])
    assert pg.precio_de(ofertas[0]) == 199
    assert pg.moneda_de(ofertas[0]) == "MXN"


def test_precio_en_texto_con_separadores():
    assert pg.precio_en_texto("1299.00", "Precio: $1,299.00 MXN")
    assert pg.precio_en_texto(1299, "Precio 1.299 pesos")
    assert pg.precio_en_texto("8999", "$8 999")
    assert not pg.precio_en_texto("1299", "Modelo 21299")


def test_normalizar_url():
    assert normalizar_url("tienda.com.mx") == "https://tienda.com.mx/"
    with pytest.raises(EscaneoFallido):
        normalizar_url("no es url")


def test_modo_seguro_no_visita_ips_locales(tiendas):
    r = Cliente(pausa=0, modo_seguro=True).obtener(tiendas[0])
    assert r.error == "destino no permitido"


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost/", "http://[::1]/", "http://0.0.0.0/", "http://127.1/",
    "http://2130706433/", "http://0x7f000001/", "http://017700000001/", "http://169.254.169.254/",
    "http://10.0.0.1/", "http://172.16.0.1/", "http://192.168.1.1/", "http://100.64.0.1/", "http://[fd12::1]/",
    "http://[::ffff:127.0.0.1]/", "http://[64:ff9b::7f00:1]/", "http://[2002:7f00:1::1]/",
    "http://postgres.railway.internal:5432/", "http://web.railway.internal/", "https://tienda.com:22/",
    "file:///etc/passwd", "ftp://tienda.com/", "gopher://tienda.com/",
])
def test_modo_seguro_rechaza_direcciones_internas(url):
    assert not red.destino_permitido(url)


def test_nombre_publico_que_resuelve_a_ip_interna(monkeypatch):
    original = socket.getaddrinfo

    def falso(host, *args, **kwargs):
        if host == "tienda-falsa.mx":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        return original(host, *args, **kwargs)
    monkeypatch.setattr(socket, "getaddrinfo", falso)
    assert not red.destino_permitido("https://tienda-falsa.mx/")


def test_la_ip_se_revisa_otra_vez_al_conectar(tiendas, monkeypatch):
    """DNS rebinding: aunque la primera revisión pase, la conexión no se abre hacia una IP interna."""
    puerto = int(tiendas[0].rsplit(":", 1)[1].strip("/"))
    monkeypatch.setattr(red, "destino_permitido", lambda url: True)
    monkeypatch.setattr(red, "PUERTOS_PERMITIDOS", {80, 443, puerto})
    r = Cliente(pausa=0, modo_seguro=True).obtener(tiendas[0])
    assert r.error == "destino no permitido" and r.estado is None


def _servidor(manejar):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            manejar(self)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor, f"http://127.0.0.1:{servidor.server_address[1]}/"


def test_sitemap_comprimido_no_se_infla_sin_tope():
    bomba = gzip.compress(b"0" * 20_000_000)  # unos 20 KB que se vuelven 20 MB

    def manejar(h):
        h.send_response(200)
        h.send_header("Content-Type", "application/gzip")
        h.send_header("Content-Length", str(len(bomba)))
        h.end_headers()
        h.wfile.write(bomba)
    servidor, base = _servidor(manejar)
    try:
        r = Cliente(pausa=0, max_bytes=1_000_000).obtener(base + "sitemap.xml.gz")
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert r.ok and len(r.contenido) <= 1_000_000


def test_servidor_gota_a_gota_se_corta(monkeypatch):
    def manejar(h):
        h.send_response(200)
        h.send_header("Content-Type", "text/html")
        h.send_header("Content-Length", "100000")
        h.end_headers()
        try:
            for _ in range(200):
                h.wfile.write(b"<")
                h.wfile.flush()
                time.sleep(0.05)
        except OSError:
            pass
    servidor, base = _servidor(manejar)
    puerto = servidor.server_address[1]
    monkeypatch.setattr(red, "PUERTOS_PERMITIDOS", {80, 443, puerto})
    monkeypatch.setattr(red, "ip_publica", lambda ip: True)  # el servidor de prueba vive en 127.0.0.1
    inicio = time.perf_counter()
    try:
        r = Cliente(pausa=0, modo_seguro=True, limite_respuesta=1).obtener(base)
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert r.error == "la respuesta tardó demasiado"
    assert time.perf_counter() - inicio < 5


def test_tiempo_total_del_escaneo(tiendas):
    c = Cliente(pausa=0, limite_total=0)
    c.obtener(tiendas[0])  # la primera petición arranca el reloj
    assert c.obtener(tiendas[0] + "otra").error == "se acabó el tiempo del escaneo"


# ------------------------------------------------------------------ tiendas completas

def test_tienda_bien_preparada(nopal):
    assert nopal.nombre_tienda == "Casa Nopal"
    assert nopal.puntaje >= 90, [(r.id, r.estado) for r in nopal.revisiones]
    assert nopal.cobertura == 100
    assert len(nopal.paginas_producto) == 4
    rev = por_id(nopal)
    for id_ in ("A1", "A2", "A3", "B3", "B4", "B6", "B7", "D1", "D2", "D3", "D4"):
        assert rev[id_].estado == "ok", (id_, rev[id_].hallazgo)
    # GPTBot bloqueado = decisión de negocio: se informa pero no resta.
    assert "GPTBot" in rev["A4"].hallazgo
    # Imperfecciones a propósito del demo.
    assert rev["B5"].estado == "parcial"
    assert rev["C1"].estado == "parcial"
    assert rev["C3"].estado == "parcial"


def test_tienda_mal_preparada(mega):
    assert mega.puntaje <= 30, [(r.id, r.estado, r.puntos) for r in mega.revisiones]
    assert mega.nivel == "Barreras críticas"
    rev = por_id(mega)
    assert rev["A2"].estado == "falla" and "OAI-SearchBot" in rev["A2"].hallazgo
    assert rev["A3"].estado == "falla" and "403" in rev["A3"].hallazgo
    assert "ya no existen" in rev["B1"].hallazgo and "otro dominio" in rev["B1"].hallazgo
    assert rev["B2"].estado == "falla"
    for id_ in ("B3", "B4", "B6", "C1", "C2", "D1", "D2", "D3"):
        assert rev[id_].estado == "falla", (id_, rev[id_].hallazgo)
    assert rev["D4"].estado == "parcial" and "reCAPTCHA" in rev["D4"].hallazgo
    assert rev["D4"].nombre == "Señales de CAPTCHA en páginas revisadas"
    assert "no demuestra que bloquee una compra" in rev["D4"].recomendacion
    vivos = {b.token: b.en_vivo for b in mega.bots}
    assert vivos["ChatGPT-User"] == "bloqueado" and vivos["OAI-SearchBot"] == "ok"
    assert len(mega.prioridades) == 3


def test_sitio_que_bloquea_toda_visita_automatizada():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Bloqueo(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/robots.txt":
                cuerpo, estado, tipo = b"User-agent: *\nDisallow:\n", 200, "text/plain"
            else:
                cuerpo, estado, tipo = b"<html><title>Just a moment...</title>cf-chl</html>", 403, "text/html"
            self.send_response(estado)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Bloqueo)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        r = escanear(f"http://127.0.0.1:{servidor.server_address[1]}/", cliente=Cliente(pausa=0))
    finally:
        servidor.shutdown()
        servidor.server_close()
    rev = por_id(r)
    assert r.nivel == "Diagnóstico incompleto" and r.cobertura < 50
    assert rev["A3"].estado == "falla"
    assert rev["D1"].estado == "no_evaluado"
    assert "Solo pude revisar" in html_reporte([r])


def test_reportes(nopal, mega, tmp_path):
    html = html_reporte([nopal, mega], marca="Mi Agencia", contacto="https://wa.me/5215500000000")
    assert "Comparativo" in html and "Casa Nopal" in html and "Lo primero que arreglaría" in html
    assert "https://wa.me/5215500000000" in html
    assert '"puntaje"' in a_json(mega)
    fila = fila_csv(mega)
    assert "OAI-SearchBot" in fila["bots_bloqueados_robots"]
    assert "ChatGPT-User" in fila["agentes_bloqueados_firewall"]


def test_linea_de_comandos(tiendas, tmp_path):
    from escaner_agentico.__main__ import main
    lote = tmp_path / "tiendas.txt"
    lote.write_text(f"# estudio\n{tiendas[0]}\n{tiendas[1]}\nhttp://127.0.0.1:1/\n", encoding="utf-8")
    assert main(["--lote", str(lote), "--salida", str(tmp_path / "salida"), "--marca", "Prueba"]) == 0
    with open(tmp_path / "salida" / "resultados.csv", encoding="utf-8-sig") as archivo:
        filas = list(csv.DictReader(archivo))
    assert len(filas) == 3 and filas[2]["errores"]
    assert (tmp_path / "salida" / "comparativo.html").exists()


def test_ip_detras_del_proxy():
    import web
    with web.app.test_request_context("/", headers={"X-Forwarded-For": "1.2.3.4, 9.9.9.9"}):
        assert web._ip() == "9.9.9.9"  # la última la pone el proxy; la primera la puede inventar el visitante
    with web.app.test_request_context("/", environ_base={"REMOTE_ADDR": "5.6.7.8"}):
        assert web._ip() == "5.6.7.8"


def test_calibracion_rutas_de_producto():
    """Ajustes tras escanear 100 tiendas mexicanas (dic 2026)."""
    from escaner_agentico.escaner import PATRON_NO_PRODUCTO, PATRON_PRODUCTO, _con_pinta_de_ficha
    for ruta in ("/api/auth/signin", "/admin", "/password", "/contacto", "/politica-de-privacidad", "/tiendas"):
        assert PATRON_NO_PRODUCTO.search(ruta), ruta
    for ruta in ("/vans-authentic-negro", "/authentic-black", "/lentes-de-contacto", "/tienda/pdp/zapato/1098"):
        assert not PATRON_NO_PRODUCTO.search(ruta), ruta
    assert PATRON_PRODUCTO.search("/tienda/pdp/zapato-123/1098")  # Liverpool, Suburbia
    assert _con_pinta_de_ficha(["https://x.mx/mujer/calzado", "https://x.mx/mujer",
                                "https://x.mx/tenis-go-walk-joy-124094-negro", "https://x.mx/sandalia-arch-fit.html"]) == [
        "https://x.mx/tenis-go-walk-joy-124094-negro", "https://x.mx/sandalia-arch-fit.html"]


def test_calibracion_marcas_globales_y_archivos():
    from escaner_agentico.escaner import NO_HTML, prefijo_local
    assert prefijo_local("https://www.ikea.com/mx/es/") == "/mx/es"
    assert prefijo_local("https://www.zara.com/mx/") == "/mx"
    assert prefijo_local("https://www2.hm.com/es_mx/") == "/es_mx"
    assert prefijo_local("https://www.liverpool.com.mx/tienda/home") == ""
    assert prefijo_local("https://tienda.mx/") == ""
    assert NO_HTML.search("/agents.md") and NO_HTML.search("/sitemap.xml") and not NO_HTML.search("/products/camisa")


def test_calibracion_fichas_tipo_ikea():
    from escaner_agentico.escaner import PATRON_NO_PRODUCTO, PATRON_PRODUCTO
    assert PATRON_PRODUCTO.search("/mx/es/p/abyan-funda-de-cojin-50589460/")
    assert PATRON_PRODUCTO.search("/mx/es/p/aengsjoen-backsjoen-s39629518/")
    assert not PATRON_PRODUCTO.search("/blog/p/como-decorar")
    assert PATRON_NO_PRODUCTO.search("/mx/es/cat/canastas-16201/f/canastas-cuadrada-f-shape--44839/")


def test_estimacion_de_mercado():
    from escaner_agentico import mercado
    serie = mercado.serie()
    assert [f["anio"] for f in serie] == list(range(2024, 2031))
    assert serie[0]["total"] == 789.7 and serie[1]["total"] == 941.0 and not serie[1]["estimado"]
    assert all(b["agentes"] > a["agentes"] for a, b in zip(serie, serie[1:]))   # crece cada año
    assert serie[-1]["proporcion"] == 1 and serie[-1]["porcentaje"] == "15%"
    assert 250 < serie[-1]["agentes"] < 300
    assert "Es una estimación" in mercado.contexto()["metodo"]


def test_avance_real_por_paradas(tiendas):
    """El escáner avisa cada paso que de verdad da, en orden: entrar, entender, confiar y comprar."""
    from escaner_agentico.escaner import ETAPAS
    avisos = []
    escanear(tiendas[0], cliente=Cliente(pausa=0), avance=lambda etapa, paso, f: avisos.append((etapa, paso, f)))
    etapas = [a[0] for a in avisos]
    assert [e for e in ETAPAS if e in etapas] == list(ETAPAS)
    indices = [ETAPAS.index(e) for e in etapas]
    assert indices == sorted(indices), etapas                       # nunca regresa a una parada anterior
    fracciones = [a[2] for a in avisos]
    assert fracciones == sorted(fracciones) and 0 < fracciones[-1] < 1
    pasos = " | ".join(a[1] for a in avisos)
    assert "Leyendo fichas de producto (1 de 4)" in pasos and "Tocando la puerta como ChatGPT-User" in pasos
    assert "Probando si un agente puede llegar al carrito" in pasos and avisos[-1][1] == "Calculando tu puntaje"


def test_avance_que_falla_no_rompe_el_escaneo(tiendas):
    def roto(*_):
        raise RuntimeError("la pantalla se cayó")
    assert escanear(tiendas[0], cliente=Cliente(pausa=0), avance=roto).puntaje >= 90


def test_plataforma_solo_por_firmas_tecnicas():
    """Mencionar una plataforma en un texto (como hace nuestra propia landing) no la vuelve la plataforma del sitio."""
    from escaner_agentico.plataformas import detectar_plataforma
    texto = "<p>Funciona con Shopify, VTEX, WooCommerce, Tiendanube, PrestaShop y Jumpseller.</p>"
    assert detectar_plataforma(texto, {}) is None
    assert detectar_plataforma('<script src="https://dcdn-us.mitiendanube.com/stores/1/x.js"></script>', {}) == "Tiendanube"
    assert detectar_plataforma('<body class="home woocommerce-page">', {}) == "WooCommerce"
    assert detectar_plataforma('<link href="/wp-content/plugins/woocommerce/a.css">', {}) == "WooCommerce"
    assert detectar_plataforma("<script>var prestashop = {};</script>", {}) == "PrestaShop"
    assert detectar_plataforma('<img src="https://cdn.shopify.com/s/files/1/a.jpg">', {}) == "Shopify"


def test_descripciones_de_nivel_no_prometen_recomendaciones_ni_compras():
    from escaner_agentico.escaner import NIVELES

    for _, etiqueta, descripcion in NIVELES:
        assert etiqueta
        assert "recomendar" not in descripcion.lower()
        assert "comprarte" not in descripcion.lower()
    assert NIVELES[0][1] == "Base técnica sólida"
    assert NIVELES[-1][1] == "Barreras críticas"


def test_muestra_csv_usa_los_niveles_tecnicos_actuales():
    from pathlib import Path
    from escaner_agentico.escaner import NIVELES

    ruta = Path(__file__).resolve().parents[1] / "muestra" / "resultados.csv"
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        filas = list(csv.DictReader(archivo))
    etiquetas = {etiqueta for _, etiqueta, _ in NIVELES}
    assert filas
    assert all(fila["nivel"] in etiquetas for fila in filas)
