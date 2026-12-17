"""Pruebas de las mejoras al escáner (dic 2026). Cada una lleva el número de la mejora (M01, M02…) que protege.

`tienda_falsa` arma una tienda a partir de un diccionario de rutas: no sale a internet."""

from __future__ import annotations

import io
import json
import time

import pytest

from escaner_agentico import paginas as pg
from escaner_agentico.escaner import escanear
from escaner_agentico.red import Cliente, Respuesta

BASE = "https://tienda.mx"
RELLENO = "Hecho a mano en México con materiales de primera y pensado para durar muchos años en tu casa. " * 8


class ClienteFalso(Cliente):
    """Contesta desde un diccionario {ruta: cuerpo | (estado, cuerpo) | función(ua, vez)}. Lo demás da 404."""

    def __init__(self, rutas: dict, base: str = BASE, **kw):
        super().__init__(pausa=0, **kw)
        self.rutas, self.base_falsa, self.pedidas = rutas, base, []

    def _obtener(self, url: str, ua: str) -> Respuesta:
        self.pedidas.append(url)
        self.peticiones += 1
        ruta = url[len(self.base_falsa):] if url.startswith(self.base_falsa) else url
        dato = self.rutas.get(ruta or "/", (404, "<html><title>404</title></html>"))
        if callable(dato):
            dato = dato(ua, self.pedidas.count(url))
        if isinstance(dato, Respuesta):
            return dato
        estado, cuerpo, *resto = dato if isinstance(dato, tuple) else (200, dato)
        extra = resto[0] if resto else {}
        return Respuesta(url, extra.get("final", url), estado, extra.get("encabezados", {}), cuerpo.encode(), cuerpo,
                         extra.get("segundos", 0.1), error=extra.get("error"))


def ld(*datos) -> str:
    return "".join(f'<script type="application/ld+json">{d if isinstance(d, str) else json.dumps(d)}</script>'
                   for d in datos)


def html(cuerpo: str, cabeza: str = "", titulo: str = "Tienda") -> str:
    return f"<!DOCTYPE html><html><head><title>{titulo}</title>{cabeza}</head><body>{cuerpo}</body></html>"


def producto(nombre: str = "Playera Azul", precio="499.00", **extra) -> dict:
    return {"@context": "https://schema.org", "@type": "Product", "name": nombre, "sku": "PA-1",
            "brand": {"@type": "Brand", "name": "Nopal"},
            "offers": {"@type": "Offer", "price": precio, "priceCurrency": "MXN",
                       "availability": "https://schema.org/InStock"}, **extra}


BOTON = '<form action="/cart/add" method="post"><button type="submit">Agregar al carrito</button></form>'


def ficha(nombre: str = "Playera Azul", precio: str = "499.00", datos=None, boton: str = BOTON, visible: str | None = None,
          cabeza: str = "") -> str:
    datos = producto(nombre, precio) if datos is None else datos
    return html(f"<h1>{nombre}</h1><p>{visible if visible is not None else '$' + precio}</p>{boton}<p>{RELLENO}</p>",
                cabeza + (ld(datos) if datos else ""), nombre)


def tienda(fichas: dict | None = None, inicio: str = "", **rutas) -> dict:
    """Una tienda sana de una ficha; lo que se pase en `rutas` (o en `fichas`) la cambia."""
    fichas = {"/products/playera-azul": ficha()} if fichas is None else fichas
    urls = "".join(f"<url><loc>{BASE}{r}</loc><lastmod>2026-12-01</lastmod></url>" for r in fichas)
    ligas = "".join(f'<a href="{r}">Ver</a>' for r in fichas)
    base = {"/": html(f"<h1>Tienda</h1>{ligas}<p>{RELLENO}</p>{inicio}"),
            "/robots.txt": "User-agent: *\nDisallow: /checkout\n",
            "/sitemap.xml": f"<?xml version='1.0'?><urlset>{urls}</urlset>",
            "/cart": html("<main><h1>Tu carrito</h1><p>Tu carrito está vacío. Subtotal: $0.00</p></main>")}
    return {**base, **fichas, **rutas.pop("mas", {}), **rutas}


def correr(rutas: dict, url: str = BASE + "/", **kw):
    r = escanear(url, cliente=ClienteFalso(rutas), **kw)
    return r, {x.id: x for x in r.revisiones}


# ------------------------------------------------------------------ tanda 1: caídas

@pytest.mark.parametrize("precio", ["NaN", '"NaN"', '"Infinity"', '"-inf"', '"1e400"', "1e400"])
def test_m01_precio_imposible_no_tumba_el_escaneo(precio):
    datos = json.dumps(producto()).replace('"499.00"', precio)
    r, rev = correr(tienda({"/products/playera-azul": ficha(datos=datos, visible="")}))
    assert rev["B4"].estado == "falla" and "precio en 1" in rev["B4"].hallazgo
    assert "el precio en 0 de 1" in rev["B6"].hallazgo
    assert not pg.precio_en_texto("1e400", "1 2 3")


def test_m02_un_error_en_una_revision_no_tira_las_demas(monkeypatch):
    from escaner_agentico.escaner import ERROR_INTERNO, _Escaneo

    def truena(self):
        raise RuntimeError("dato raro")
    monkeypatch.setattr(_Escaneo, "_revisar_fichas", truena)
    monkeypatch.setattr(_Escaneo, "_revisar_politicas", truena)
    r, rev = correr(tienda())
    assert len(r.revisiones) == 20 and r.puntaje > 0
    for id_ in ("B3", "B4", "B5", "B6", "C1"):
        assert rev[id_].estado == "no_evaluado" and rev[id_].hallazgo == ERROR_INTERNO
    assert rev["D3"].estado == "ok" and r.errores


def test_m02_una_tienda_rara_no_tira_el_lote(monkeypatch, tmp_path):
    import csv

    from escaner_agentico import __main__ as linea

    def falso(url, **kw):
        if "rara" in url:
            raise ValueError("cannot convert float NaN to integer")
        return escanear(BASE + "/", cliente=ClienteFalso(tienda()))
    monkeypatch.setattr(linea, "escanear", falso)
    lote = tmp_path / "lote.txt"
    lote.write_text("https://a.mx\nhttps://rara.mx\nhttps://c.mx\n")
    assert linea.main(["--lote", str(lote), "--salida", str(tmp_path / "s")]) == 0
    with open(tmp_path / "s" / "resultados.csv", encoding="utf-8-sig") as f:
        filas = list(csv.DictReader(f))
    assert len(filas) == 3 and "error interno" in filas[1]["errores"]


class SesionFalsa:
    """Sesión de requests en memoria, para probar el cliente de verdad: cada llamada saca la siguiente respuesta."""

    def __init__(self, *respuestas):
        self.respuestas, self.pedidas = list(respuestas), []

    def get(self, url, **kw):
        import requests
        self.pedidas.append(url)
        estado, encabezados, cuerpo = self.respuestas.pop(0) if len(self.respuestas) > 1 else self.respuestas[0]
        r = requests.Response()
        r.status_code, r.raw, r.url = estado, io.BytesIO(cuerpo.encode()), url
        r.headers.update(encabezados)
        return r


def cliente_real(*respuestas, **kw) -> Cliente:
    c = Cliente(pausa=0, **kw)
    c.sesion = SesionFalsa(*respuestas)
    return c


def test_m03_enlaces_y_redirecciones_mal_escritos():
    malos = ('<a href="https://[object Object]">x</a><a href="https://tienda.mx:{{port}}/envios">envíos</a>'
             '<a href="https://tienda.mx:99999/cart">carrito</a>')
    r, rev = correr(tienda({"/products/playera-azul": ficha(boton=BOTON + malos)}, inicio=malos))
    assert len(r.revisiones) == 20 and not r.errores
    assert not pg.mismo_sitio("https://tienda.mx:{{port}}/x", BASE)
    malo = cliente_real((302, {"location": "http://[tienda/"}, "")).obtener(BASE + "/")
    assert malo.error == "redirección inválida"


def test_m03_direccion_mal_escrita_es_un_escaneo_fallido():
    from escaner_agentico.escaner import EscaneoFallido, normalizar_url
    for url in ("http://[tienda.com", "https://tienda.com:abc/"):
        with pytest.raises(EscaneoFallido):
            normalizar_url(url)


def test_m04_retry_after_invalido(monkeypatch):
    from escaner_agentico import red
    dormidas = []
    monkeypatch.setattr(red.time, "sleep", dormidas.append)
    r = cliente_real((429, {"retry-after": "NaN"}, ""), (200, {}, "<html>hola</html>")).obtener(BASE + "/")
    assert r.ok and dormidas == [2.0]
    assert [red._segundos_de_espera(x) for x in ("inf", "Wed, 21 Oct 2026 07:28:00 GMT", None, "0", "99", "3")] == \
        [2.0, 2.0, 2.0, 1.0, 6.0, 3.0]


def test_m05_json_con_miles_de_niveles():
    basura = "[" * 100_000 + "]" * 100_000
    r, rev = correr(tienda({"/products/playera-azul": ficha(cabeza=ld(basura))},
                           mas={"/.well-known/ucp": '{"a":' * 100_000 + "1" + "}" * 100_000}))
    assert rev["B3"].estado == "ok" and rev["D1"].estado == "falla" and not r.errores


def test_m06_robots_con_muchos_comodines_responde_al_instante():
    from escaner_agentico.robots import analizar
    r = analizar("User-agent: *\nDisallow: /" + "*a" * 12 + "*b\n")
    antes = time.perf_counter()
    assert r.permite("GPTBot", "/" + "a" * 40)
    assert time.perf_counter() - antes < 0.5


def test_m06_la_comparacion_nueva_da_lo_mismo_que_la_anterior():
    import random
    import re

    from escaner_agentico.robots import coincide

    def anterior(patron, ruta):
        ancla = patron.endswith("$")
        regex = "".join(".*" if c == "*" else re.escape(c) for c in (patron[:-1] if ancla else patron))
        return re.match(regex + ("$" if ancla else ""), ruta) is not None
    azar = random.Random(7)
    for _ in range(20_000):
        patron = "/" + "".join(azar.choice("ab/*") for _ in range(azar.randint(0, 6))) + azar.choice(["", "$"])
        ruta = "/" + "".join(azar.choice("ab/") for _ in range(azar.randint(0, 8)))
        assert coincide(patron, ruta) == anterior(patron, ruta), (patron, ruta)


# ------------------------------------------------------------------ tanda 1: veredictos falsos

@pytest.mark.parametrize("nombre, texto, h1, visible", [
    ("Tapete de yoga natural | Envío Gratis", "Tapete de yoga natural $499", "", True),
    ("Campana empotrable 76 cm - AH7510S", "Campana empotrable 76 cm Acero Inoxidable $9,000",
     "Campana empotrable 76 cm Acero Inoxidable", True),
    ("Levi&amp;apos;s 501 de mujer", "Jeans Levi’s 501 de mujer", "", True),
    ('Pantalla 55" Smart', "Pantalla 55″ Smart", "", True),
    ("Crema hidratante de noche", "Cargando… Tienda Nopal", "Tienda Nopal", False),
    ("Lux", "Lámpara Lux de mesa", "", True),
    ("", "lo que sea", "", False),
])
def test_m07_nombre_a_la_vista(nombre, texto, h1, visible):
    assert pg.nombre_en_texto(nombre, texto, h1) is visible


def test_m07_dice_cuando_el_nombre_no_es_el_mismo():
    _, rev = correr(tienda({"/products/x": html(f"<h1>Silla de comedor roja</h1><p>$499.00</p>{BOTON}{RELLENO}",
                                                ld(producto("MX-9931 Comfort Line")))}))
    assert rev["B6"].estado == "parcial"
    assert "«MX-9931 Comfort Line») no coincide con el título visible («Silla de comedor roja»)" in rev["B6"].hallazgo


def test_m08_el_carrito_de_wix_esta_en_cart_page():
    rutas = tienda(inicio='<img src="https://static.wixstatic.com/a.png">')
    rutas["/cart-page"] = rutas.pop("/cart")
    r, rev = correr(rutas)
    assert r.plataforma == "Wix" and rev["D2"].estado == "ok" and "/cart-page" in rev["D2"].hallazgo


@pytest.mark.parametrize("boton, cuenta", [
    ("<button>Agregar a mi bolsa</button>", True),
    ("<button disabled>AGREGA AL CARRITO</button>", True),
    ("<button>Cómpralo ahora</button>", True),
    ('<button><span class="vtex-add-to-cart-button-0-x-buttonText">Comprar</span></button>', True),
    ('<button data-hook="add-to-cart">¡Lo quiero!</button>', True),
    ('<button type="submit" name="add-to-cart-2" class="add-to-cart">In den Warenkorb</button>', True),
    ('<form action="https://x.mx/carrito"><input name="id_product" value="3"><button>COMPRAR</button></form>', True),
    ('<form action="/shop/cart/update"><input name="product_id"><a class="btn a-submit" href="#">+</a></form>', True),
    ('<a href="/tienda/?add-to-cart=5213">Agregar</a>', True),
    ('<a href="#" class="btn">Comprar ahora</a>', True),
    ('<a href="/compra#/residencial">Comprar ahora</a>', True),
    ('<div class="vtex-flex-layout-0-x-flexRow--buy-button"><div><button class="vtex-button">Agregar</button></div></div>', True),
    ('<div><button class="vtex-button">Agregar Notas</button></div>', False),
    # Lo que se parece y no es
    ('<a href="/accesorios">Comprar Ahora.</a>', False),
    ('<a href="#buy">Comprar</a>', False),
    ('<form action="/cart"><input name="updates[]"><button>Pagar pedido</button></form>', False),
    ('<form action="/shop/cart/update"><input name="csrf_token"><button>Ver</button></form>', False),
    ('<form action="/newsletter/new"><input name="email"><button type="submit">Agregar</button></form>', False),
    ('<a href="https://x.mx/producto/a" class="button" data-product_id="290">Leer más</a>', False),
    ('<a href="https://wa.me/52155?text=Hola" class="single_add_to_cart_button">Cotizar por WhatsApp</a>', False),
    ('<button class="add-to-cart" disabled>Agotado</button>', False),
    ('<template><button class="add-to-cart">x</button></template>', False),
])
def test_m09_m72_boton_de_compra(boton, cuenta):
    from escaner_agentico.escaner import _tiene_boton_compra
    assert _tiene_boton_compra(pg.sopa(f"<html><body>{boton}</body></html>")) is cuenta


def listado(n: int = 6) -> str:
    items = [{"@type": "ListItem", "position": i, "item": producto(f"Producto {i}")} for i in range(n)]
    return html("<h1>Playeras</h1>" + BOTON * n + RELLENO, ld({"@type": "ItemList", "itemListElement": items}))


def test_m10_los_listados_no_son_fichas():
    fichas = {"/tienda": ficha("Tienda"), "/playeras": listado(), "/camisas": html(f"<h1>Camisas</h1>{BOTON}{RELLENO}"),
              "/playera-azul-grande": ficha()}
    fichas["/camisas"] = fichas["/camisas"].replace("<body>", '<body class="archive tax-product_cat">')
    rutas = tienda(fichas)
    rutas["/sitemap_productos.xml"] = rutas.pop("/sitemap.xml")
    rutas["/sitemap.xml"] = (f"<sitemapindex><sitemap><loc>{BASE}/sitemap_productos.xml</loc></sitemap></sitemapindex>")
    r, rev = correr(rutas)
    assert r.paginas_producto == [BASE + "/playera-azul-grande"]
    assert rev["B3"].estado == rev["B4"].estado == rev["D3"].estado == "ok"
    assert any("parece una categoría o un listado" in e for e in r.errores)


def test_m10_ficha_con_relacionados_sigue_siendo_ficha():
    cajas = "".join(f'<div itemscope itemtype="https://schema.org/Product"><span itemprop="name">Otro {i}</span></div>'
                    for i in range(8))
    r, _ = correr(tienda({"/products/playera-azul": ficha(boton=BOTON + cajas)}))
    assert len(r.paginas_producto) == 1


def test_m10_productos_dados_de_baja_no_cuentan():
    viejas = {f"/products/viejo-{i}": html("<h1>Este producto ya no está disponible</h1>" + RELLENO) for i in range(4)}
    r, rev = correr(tienda(viejas))
    assert r.paginas_producto == [] and rev["B3"].estado == "no_evaluado"
    r, _ = correr(tienda({**viejas, "/products/playera-azul": ficha()}))
    assert r.paginas_producto == [BASE + "/products/playera-azul"]


def test_m10_el_dominio_no_vuelve_de_productos_a_un_sitemap():
    base = "https://www.prodental.mx"
    paginas = {f"{base}/pages/{p}": html(f"<h1>{p}</h1>{RELLENO}") for p in ("nosotros", "sucursal-centro")}
    rutas = {base + "/": html("<h1>Inicio</h1>" + RELLENO), base + "/robots.txt": "User-agent: *\nDisallow:\n",
             base + "/sitemap.xml": f"<sitemapindex><sitemap><loc>{base}/sitemap_pages_1.xml</loc></sitemap></sitemapindex>",
             base + "/sitemap_pages_1.xml": "<urlset>" + "".join(f"<url><loc>{u}</loc></url>" for u in paginas) + "</urlset>"}
    r = escanear(base + "/", cliente=ClienteFalso({**rutas, **paginas}, base="no"))
    assert r.paginas_producto == []


def test_m10_fichas_sin_ninguna_senal_se_califican_vacias():
    """Una tienda que pinta todo con JavaScript: sus fichas sí se revisan, y salen mal."""
    _, rev = correr(tienda({f"/products/p{i}": html('<div id="root">Cargando…</div>') for i in range(3)}))
    assert rev["B3"].estado == "falla" and "0 de 3" in rev["B3"].hallazgo


# ------------------------------------------------------------------ tanda 2: red, sitemap, políticas y carrito

UCP = json.dumps({"ucp": {"version": "2026-01-11", "capabilities": [{"name": "dev.ucp.shopping.checkout"}]}})
POLITICA = html("<h1>Política</h1><p>" + RELLENO * 2 + "</p>")


def test_m11_lo_que_no_se_alcanzo_a_pedir_no_se_cobra():
    rutas = tienda({f"/products/p{i}": ficha(f"Playera {i}") for i in range(6)}, inicio='<a href="/envios">Envíos</a>',
                   mas={"/.well-known/ucp": UCP, "/envios": POLITICA})
    r = escanear(BASE + "/", cliente=ClienteConTope(rutas, max_peticiones=12))
    rev = {x.id: x for x in r.revisiones}
    assert rev["D1"].estado == rev["D2"].estado == "no_evaluado"
    assert "No alcancé a revisar tu carrito" in rev["D2"].hallazgo
    r, rev = correr(rutas)
    assert rev["D1"].estado == rev["D2"].estado == "ok"


class ClienteConTope(ClienteFalso):
    def _obtener(self, url, ua):
        if self.peticiones >= self.max_peticiones:
            return Respuesta(url, url, None, {}, b"", "", 0, error="se alcanzó el límite de peticiones del escaneo")
        return super()._obtener(url, ua)


def test_m11_las_redirecciones_no_gastan_el_tope():
    ida = [(301, {"location": f"https://tienda.mx/{i}"}, "") for i in range(4)]
    cli = cliente_real(*ida, (200, {}, "<html>hola</html>"))
    assert cli.obtener("https://tienda.mx/").ok and cli.peticiones == 1


def test_m11_un_bloqueo_pasajero_se_comprueba_dos_veces():
    def envios(ua, vez):
        return (503, "ocupado") if vez == 1 else POLITICA
    r, rev = correr(tienda(inicio='<a href="/envios">Envíos</a><a href="/devoluciones">Devoluciones</a>',
                           mas={"/envios": envios, "/devoluciones": (403, "no")}))
    assert "tu política de envíos (/envios) se lee sin problema" in rev["C1"].hallazgo.lower()
    assert "respuesta 403 de tu firewall" in rev["C1"].hallazgo and rev["C1"].puntos == 3.5


def test_m12_una_frase_comun_no_es_un_reto():
    boletin = "<form><label>Verifica que eres humano</label></form>"
    r, rev = correr(tienda(inicio=boletin))
    assert rev["A3"].estado == "ok" and r.puntaje == correr(tienda())[0].puntaje
    imperva = '<script src="/_Incapsula_Resource?SWJIYLWA=1"></script>'
    _, rev = correr(tienda(mas={"/cart": html(imperva + "<h1>Tu carrito</h1><p>Está vacío</p>")}))
    assert rev["D2"].estado == "ok"

    def resp(estado, cuerpo):
        return Respuesta(BASE, BASE, estado, {}, cuerpo.encode(), cuerpo, 0.1)
    largo = html("<p>Are you a robot? " + RELLENO * 2 + "</p>")
    assert not resp(200, largo).es_reto and resp(403, largo).es_reto
    assert resp(200, html("<p>Verify you are human</p>")).es_reto
    assert resp(200, html("<p>Access to this page has been denied</p><div id='px-captcha'></div>" + RELLENO * 3)).es_reto


def test_m12_ucp_que_responde_con_una_pagina():
    _, rev = correr(tienda(mas={"/.well-known/ucp": html("<h1>Inicio</h1>" + RELLENO)}))
    assert rev["D1"].estado == "falla" and "devuelve una página web, no un perfil UCP" in rev["D1"].hallazgo


def test_m13_robots_con_error_pasajero():
    reglas = "User-agent: *\nDisallow: /checkout\n"
    _, rev = correr(tienda(mas={"/robots.txt": lambda ua, vez: (502, "x") if vez == 1 else reglas}))
    assert rev["A1"].estado == rev["A2"].estado == "ok"
    _, rev = correr(tienda(mas={"/robots.txt": (502, "x")}))
    assert rev["A1"].estado == rev["A2"].estado == "falla" and rev["A2"].puntos == 0
    assert "error 502 las dos veces" in rev["A2"].hallazgo and "GPTBot" not in rev["A2"].hallazgo


def test_m14_marca_de_inicio_bom():
    _, rev = correr(tienda(mas={"/robots.txt": "﻿User-agent: *\nDisallow: /\n", "/.well-known/ucp": "﻿" + UCP}))
    assert rev["A2"].estado == "falla" and rev["D1"].estado == "ok"
    from escaner_agentico.red import _decodificar
    for datos in ("hola ñ".encode("utf-8-sig"), "hola ñ".encode("utf-16")):
        assert _decodificar(datos, "text/plain; charset=iso-8859-1") == "hola ñ"


@pytest.mark.parametrize("estado,plataforma,dice", [
    (402, "Shopify", "pausada o con el plan sin pagar (código 402)"), (402, "", "puede estar pausada"),
    (404, "", "no hay una tienda publicada (código 404)"), (500, "", "respondió con error (código 500)"),
    (403, "", "Si tu firewall frena")])
def test_m15_por_que_no_abrio_el_inicio(estado, plataforma, dice):
    encabezados = {"x-shopid": "1", "powered-by": "Shopify"} if plataforma else {}
    cuerpo = html('<script src="https://cdn.shopify.com/x.js"></script>' if plataforma else "nada")
    r, rev = correr({"/": (estado, cuerpo, {"encabezados": encabezados})})
    assert dice in rev["A3"].hallazgo and rev["A3"].estado == "falla"
    assert ("firewall" in rev["A3"].hallazgo + rev["A3"].recomendacion) == (estado == 403)
    assert ("bloqueó" in r.errores[-1]) == (estado == 403)


def test_m16_las_esperas_del_escaner_no_son_lentitud():
    cli = cliente_real((429, {"retry-after": "1"}, ""), (301, {"location": "https://tienda.mx/es"}, ""), (200, {}, "hola"))
    cli.pausa = 0.3
    antes = time.perf_counter()
    r = cli.obtener("https://tienda.mx/")
    assert time.perf_counter() - antes > 1.2 and r.segundos < 0.2
    for segundos, estado, texto in ((2.54, "parcial", "2.54 s en llegar; la meta es 2.5 s o menos."), (2.5, "ok", "2.50 s")):
        _, rev = correr(tienda(mas={"/": (200, tienda()["/"], {"segundos": segundos})}))
        assert rev["A5"].estado == estado and texto in rev["A5"].hallazgo


def indice(*hijos: str) -> str:
    return "<sitemapindex>" + "".join(f"<sitemap><loc>{BASE}{h}</loc></sitemap>" for h in hijos) + "</sitemapindex>"


def test_m17_sitemap_vacio_o_con_hijos_rotos():
    bueno = tienda()["/sitemap.xml"]
    # el que declara robots.txt no sirve: se usa el siguiente
    _, rev = correr(tienda(mas={"/robots.txt": f"User-agent: *\nDisallow:\nSitemap: {BASE}/viejo.xml\n",
                                "/viejo.xml": indice("/roto-1.xml", "/roto-2.xml"), "/sitemap.xml": bueno}))
    assert rev["B1"].estado == "ok" and "(1 URLs leídas)" in rev["B1"].hallazgo
    # ninguno sirve
    _, rev = correr(tienda(mas={"/sitemap.xml": indice("/roto-1.xml", "/roto-2.xml")}))
    assert rev["B1"].estado == "parcial" and rev["B1"].fraccion == 0.4 and "(404)" in rev["B1"].hallazgo
    _, rev = correr(tienda(mas={"/sitemap.xml": "<urlset></urlset>"}))
    assert "está vacío" in rev["B1"].hallazgo and rev["B2"].estado == "no_evaluado"
    # índice dentro de un índice
    _, rev = correr(tienda(mas={"/sitemap.xml": indice("/nivel-2.xml"), "/nivel-2.xml": indice("/productos.xml"),
                                "/productos.xml": bueno}))
    assert rev["B1"].estado == "ok" and "(1 URLs leídas)" in rev["B1"].hallazgo


def test_m17_junta_los_sitemaps_y_usa_la_fecha_de_los_productos():
    productos = tienda()["/sitemap.xml"].replace("2026-12-01", "2026-01-05")
    blog = f"<urlset><url><loc>{BASE}/blog/nota</loc><lastmod>2026-12-15</lastmod></url></urlset>"
    _, rev = correr(tienda(mas={"/robots.txt": f"User-agent: *\nDisallow:\nSitemap: {BASE}/a.xml\nSitemap: {BASE}/b.xml\n",
                                "/a.xml": blog, "/b.xml": productos}))
    assert "(2 URLs leídas)" in rev["B1"].hallazgo and "05/01/2026" in rev["B2"].hallazgo


def test_m23_politica_de_shopify_sin_enlace():
    shopify = '<script src="https://cdn.shopify.com/s/files/x.js"></script>'
    rutas = tienda(inicio=shopify, mas={"/policies/shipping-policy": POLITICA})
    _, rev = correr(rutas)
    assert "existe (/policies/shipping-policy," in rev["C1"].hallazgo and rev["C1"].puntos == 0
    assert "no encontré enlace a tu política de devoluciones" in rev["C1"].hallazgo
    _, rev = correr(tienda(inicio=shopify))
    assert "existe" not in rev["C1"].hallazgo


@pytest.mark.parametrize("enlace", [
    '<a href="/categoria/entrega-inmediata">Entrega inmediata</a>', '<a href="/products/kit-envio-gratis">Kit</a>',
    '<a href="/blogs/notas/cambios-en-el-envio">Nota</a>', '<a href="/shop">Return to shop</a>',
    '<a href="/intercambios">Intercambios</a>', '<a href="/rastrear-envio">Rastrea tu envío</a>',
    '<a href="/">Envíos a todo México</a>', '<a href="/envios-caidos">Envíos</a>'])
def test_m24_paginas_que_no_son_politica(enlace):
    mas = {r: html(RELLENO * 2) for r in ("/categoria/entrega-inmediata", "/products/kit-envio-gratis", "/shop", "/intercambios",
                                          "/blogs/notas/cambios-en-el-envio", "/rastrear-envio")}
    mas["/envios-caidos"] = (200, html(RELLENO * 2), {"final": BASE + "/"})  # te regresa al inicio
    _, rev = correr(tienda(inicio=enlace, mas=mas))
    assert rev["C1"].estado == "falla" and "se lee" not in rev["C1"].hallazgo


@pytest.mark.parametrize("ruta", ["/politica-de-envios", "/blog/politica-de-envios", "/tienda/catalog/shipping.php", "/envios"])
def test_m24_las_politicas_de_verdad_si(ruta):
    _, rev = correr(tienda(inicio=f'<a href="/shop/envio-gratis">Envío gratis</a><a href="{ruta}">Ver</a>', mas={ruta: POLITICA}))
    assert f"({ruta}) se lee sin problema" in rev["C1"].hallazgo


@pytest.mark.parametrize("enlace", [
    '<a href="/?add-to-cart=12">Añadir al carrito</a>', '<a href="/producto/bolsa-de-hielo">bolsa de hielo</a>',
    '<a href="/empleo">Bolsa de trabajo</a>', '<a href="/">Carrito</a>'])
def test_m26_enlaces_que_no_son_el_carrito(enlace):
    rutas = tienda(inicio=enlace, mas={"/empleo": html(RELLENO), "/producto/bolsa-de-hielo": html(RELLENO)})
    del rutas["/cart"]
    cli = ClienteFalso(rutas)
    rev = {x.id: x for x in escanear(BASE + "/", cliente=cli).revisiones}
    assert rev["D2"].estado == "falla" and rev["D2"].hallazgo == "No encontré tu carrito; probé /cart y /carrito."
    assert not any("add-to-cart" in u for u in cli.pedidas)


def test_m26_sigue_buscando_si_la_primera_ruta_no_es():
    for malo in ((410, ""), (405, ""), (500, "x"), (200, html("<h1>Página no encontrada</h1>" + RELLENO))):
        rutas = tienda(inicio='<a href="/mi-bolsa">Mi carrito (2)</a>')
        rutas["/mi-bolsa"] = rutas["/cart"]
        rutas["/cart"] = malo
        rutas["/"] = rutas["/"].replace("<h1>", '<a href="/cart">Bolsa</a><h1>')
        _, rev = correr(rutas)
        assert rev["D2"].hallazgo == "Tu carrito (/mi-bolsa) se puede leer sin ejecutar JavaScript."


# ------------------------------------------------------------------ tanda 2: datos de producto y de la empresa

def micro(nombre, precio="499.00", clase="", **codigos) -> str:
    extra = "".join(f'<meta itemprop="{k}" content="{v}">' for k, v in codigos.items())
    return (f'<div class="{clase}" itemscope itemtype="https://schema.org/Product"><span itemprop="name">{nombre}</span>{extra}'
            f'<div itemprop="offers" itemscope itemtype="https://schema.org/Offer"><meta itemprop="price" content="{precio}">'
            '<meta itemprop="priceCurrency" content="MXN"><link itemprop="availability" href="https://schema.org/InStock"></div></div>')


def test_m18_microdata_en_body_que_el_lector_pierde():
    cuerpo = ('<h1 itemprop="name">Cama Jan</h1><span itemprop="sku">C-1</span><div itemprop="offers" itemscope '
              'itemtype="https://schema.org/Offer"><meta itemprop="price" content="499"><meta itemprop="priceCurrency" content="MXN">'
              f'<link itemprop="availability" href="https://schema.org/InStock"><span>$499.00</span></div>{BOTON}{RELLENO}')
    pagina = ('<html><head><noscript><img src="pixel"></noscript><div>WhatsApp</div></head>'
              f'<body class="catalog-product-view" itemtype="http://schema.org/Product" itemscope="itemscope">{cuerpo}</body></html>')
    _, rev = correr(tienda({"/cama-jan.html": pagina}))
    assert rev["B3"].estado == rev["B4"].estado == "ok" and "Código de producto en 1 de 1" in rev["B5"].hallazgo


def test_m18_prefiere_el_producto_de_la_ficha_y_no_la_miniatura():
    pagina = html(micro("Abrigo corto", "999", "product-miniature") + "<h1>Chaqueta de dama</h1>"
                  + micro("Chaqueta de dama", "1499", gtin14="07501000100101", brand="Liz") + BOTON + RELLENO)
    s = pg.sopa(pagina)
    datos = pg.microdata_producto(s, pagina, "Chaqueta de dama")
    assert datos["name"] == "Chaqueta de dama" and datos["price"] == "1499" and datos["gtin14"] and datos["brand"] == "Liz"


def test_m19_lee_el_producto_principal():
    relacionados = {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": producto("Calcetas", "49.00")}]}
    principal = producto("Playera Azul", "499.00")
    pagina = ficha(datos=None, cabeza=ld(relacionados))
    from escaner_agentico.escaner import _Pagina
    p = _Pagina.desde(Respuesta(BASE, BASE + "/products/x", 200, {}, b"", pagina, 0.1))
    assert p.nombre == "Playera Azul" and p.precio == 499 and not p.ajeno
    # JSON-LD sin oferta: se completa con la microdata
    sin_oferta = {k: v for k, v in principal.items() if k != "offers"}
    _, rev = correr(tienda({"/products/playera-azul": ficha(datos=sin_oferta, boton=BOTON + micro("Playera Azul"))}))
    assert rev["B4"].estado == "ok"


@pytest.mark.parametrize("cero", ["0", "0.00", 0, "$0.00"])
def test_m20_un_precio_de_0_no_es_precio(cero):
    pagina = ficha(datos=producto(precio=cero), visible="$0.00", cabeza='<meta property="product:price:amount" content="0.00">')
    _, rev = correr(tienda({"/products/playera-azul": pagina}))
    assert rev["B4"].estado == "falla" and "el precio publicado es 0 (MXN 0.00)" in rev["B4"].hallazgo
    assert "el precio en 0 de 1" in rev["B6"].hallazgo


def test_m21_codigos_en_las_variantes():
    grupo = {"@type": "ProductGroup", "name": "Playera Azul", "brand": "Nopal", "hasVariant": [
        {"@type": "Product", "name": "Playera Azul M", "gtin13": "7501000100101", "sku": "A-M",
         "offers": {"@type": "Offer", "price": "499.00", "priceCurrency": "MXN", "availability": "InStock"}}]}
    _, rev = correr(tienda({"/products/playera-azul": ficha(datos=grupo)}))
    assert rev["B5"].estado == "ok" and "(GTIN en 1)" in rev["B5"].hallazgo
    grupo["hasVariant"][0]["gtin13"] = "2000000000015"
    _, rev = correr(tienda({"/products/playera-azul": ficha(datos=grupo)}))
    assert "uso interno" in rev["B5"].hallazgo and rev["B5"].estado == "ok"


@pytest.mark.parametrize("escrito,vale", [
    ("$ 3,450.00", 3450), ("1.299,00", 1299), ("12,50", 12.5), ("1,299", 1299), ("1.299", 1299), ("499.000000", 499),
    ("$ 1,299 MXN", 1299), ("1 299,90", 1299.9), (3450, 3450), ("12500.5000", 12500.5), ("1,234,567.89", 1234567.89),
    ("0.750", 0.75), ("4.99e2", 499), ("Consultar", None), ("", None), ("NaN", None), (None, None), ("-5", None), (True, None)])
def test_m22_numero(escrito, vale):
    assert pg.numero(escrito) == vale


@pytest.mark.parametrize("precio,texto,esta", [
    ("1.299,00", "Hay 1 pieza", False), ("12,50", "Precio: $12.50", True), ("$ 1,299 MXN", "hoy $1,299.00", True),
    ("3450", "a solo 3 450 pesos", True), ("1299", "$1,299.50", False), ("1299.90", "$1,299.90", True), ("9", "9 colores", False),
    ("9", "por $9.00 pesos", True), ("299", "$1,299.00", False), ("1299", "$12,990", False), ("499", "SKU 49900", False)])
def test_m22_precio_a_la_vista(precio, texto, esta):
    assert pg.precio_en_texto(precio, texto) is esta


def test_m22_sin_precio_en_los_datos_no_vale_el_anuncio_de_envio():
    anuncio = '<p>Envío gratis en compras desde $999</p>'
    sin = {k: v for k, v in producto().items() if k != "offers"}
    _, rev = correr(tienda({"/products/playera-azul": ficha(datos=sin, visible=anuncio)}))
    assert "el precio en 0 de 1" in rev["B6"].hallazgo
    _, rev = correr(tienda({"/products/playera-azul": ficha(datos=sin, visible=anuncio + "<b>$499.00</b>")}))
    assert "el precio en 1 de 1" in rev["B6"].hallazgo
    _, rev = correr(tienda({"/products/playera-azul": ficha(precio="3450", visible="Pregunta el precio")}))
    assert "No encontré el precio 3,450 en el texto de la ficha." in rev["B6"].hallazgo


def empresa(*bloques, extra: str = ""):
    _, rev = correr(tienda(inicio=ld(*bloques) + extra))
    return rev["C2"]


def test_m25_el_bloque_de_empresa_mas_completo():
    logo = {"@type": "Organization", "url": BASE, "logo": "x.png"}
    buena = {"@type": "OnlineStore", "legalName": "Nopal SA", "telephone": "55 1234 5678"}
    vacia = {"@type": "Organization", "name": " ", "telephone": "", "address": {"@type": "PostalAddress", "streetAddress": ""}}
    sello = {"@type": "EducationalOccupationalCredential", "recognizedBy": {"@type": "Organization", "name": "Autodesk"}}
    c2 = empresa(logo, sello, vacia, buena)
    assert c2.estado == "ok" and "Nopal SA" in c2.hallazgo
    c2 = empresa(logo, extra='<a href="tel:5512345678">Llama</a>')
    assert c2.estado == "parcial" and "no trae el nombre" in c2.hallazgo
    assert empresa(sello).estado == "falla"
    assert empresa({"@type": "WebSite", "publisher": {"@type": "Organization", "name": "Nopal"}}).puntos == 2
    vende = {"@type": "Product", "name": "X", "offers": {"@type": "Offer", "price": 5, "seller": {"@type": "Organization"}}}
    vende["offers"]["seller"]["name"] = "Tienda"  # se llama como el dominio
    assert empresa(vende).puntos == 2
    vende["offers"]["seller"]["name"] = "Colchones Atlas"
    assert empresa(vende).estado == "falla"


@pytest.mark.parametrize("codigo,vale", [
    ("7501000100101", True), (7501000100101, True), ("750-1000-100101", True), ("07501000100101", True), ("012345678905", True),
    (12345678905, True), ("96385074", True), ("9780306406157", True), ("0306406152", True), ("7501000100102", False),
    ("00000003", False), ("00000017", False), ("00000000", False), ("142", False), ("00000000000142", False), ("ABC", False),
    ("", False), (None, False)])
def test_m70_codigo_de_barras(codigo, vale):
    assert bool(pg.codigo_de_barras(codigo)) is vale


def test_m70_el_numero_interno_no_es_gtin():
    _, rev = correr(tienda({"/products/playera-azul": ficha(datos=producto(gtin="00000003", sku="3"))}))
    assert rev["B5"].estado == "parcial" and rev["B5"].puntos == 3.2
    assert "(GTIN en 0)" in rev["B5"].hallazgo and "número interno" in rev["B5"].hallazgo


@pytest.mark.parametrize("href,cuenta", [
    ("https://wa.link/abc12", True), ("https://web.whatsapp.com/send?phone=5255", True), ("https://wa.me/message/ABC", True),
    ("https://wa.me/5215512345678?text=hola", True), (" TEL:5512345678", True), ("whatsapp://send?phone=52", True),
    ("https://api.whatsapp.com/send?text=mira&phone=+52155", True), ("mailto:hola@tienda.mx", True),
    ("https://wa.me/?text=mira", False), ("https://api.whatsapp.com/send?text=mira", False), ("whatsapp://send?text=x", False),
    ("mailto:?subject=mira", False), ("https://chat.whatsapp.com/Grupo", False), ("tel:", False)])
def test_m71_m43_contacto(href, cuenta):
    assert pg.es_contacto(href) is cuenta
    assert (empresa({"@type": "Organization", "name": "N"}, extra=f'<a href="{href}">Hola</a>').estado == "ok") is cuenta


def test_m43_contacto_que_solo_pinta_javascript():
    c2 = empresa({"@type": "Organization", "name": "N"}, extra='<script>boton("https://wa.me/5215512345678")</script>')
    assert c2.estado == "parcial" and "solo aparece después de ejecutar JavaScript" in c2.hallazgo
    assert empresa({"@type": "Organization", "name": "N"},
                   extra='<template><a href="https://wa.me/5215512345678">W</a></template>').estado == "parcial"
