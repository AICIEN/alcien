"""Dos tiendas falsas para probar el escáner sin salir a internet.

- Casa Nopal: bien preparada (datos estructurados, políticas, carrito legible, perfil UCP).
- MegaShop Demo: mal preparada (página que depende de JavaScript, bloquea agentes, sitemap viejo).

Uso manual:  python -m pruebas.tiendas_demo      → Casa Nopal en :8701 y MegaShop en :8702
"""

from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PRODUCTOS_NOPAL = [
    {"slug": "taza-barro-negro", "nombre": "Taza de barro negro de Oaxaca", "precio": 349.0,
     "gtin": "7501234567011", "sku": "CN-TZ-001"},
    {"slug": "rebozo-algodon", "nombre": "Rebozo de algodón teñido a mano", "precio": 1299.0,
     "gtin": "7501234567028", "sku": "CN-RB-002"},
    {"slug": "molcajete-piedra", "nombre": "Molcajete de piedra volcánica", "precio": 899.0,
     "gtin": "7501234567035", "sku": "CN-MO-003"},
    # Le faltan GTIN y descripción meta a propósito, para que el demo no salga perfecto.
    {"slug": "jarra-vidrio-soplado", "nombre": "Jarra de vidrio soplado", "precio": 549.0,
     "gtin": None, "sku": "CN-JA-004"},
]

RELLENO = (
    "Hecho a mano por artesanos de distintas regiones de México con técnicas que se transmiten de "
    "generación en generación. Cada pieza es única, por lo que puede haber pequeñas variaciones de color "
    "y forma respecto a la fotografía. Recomendamos lavarla a mano con agua tibia y jabón neutro, secarla "
    "por completo antes de guardarla y evitar cambios bruscos de temperatura. El empaque está pensado "
    "para regalo y protege la pieza durante el envío. Si tienes dudas sobre medidas, materiales o usos, "
    "escríbenos por WhatsApp y te respondemos el mismo día hábil. Con tu compra apoyas directamente a "
    "talleres familiares con los que trabajamos desde hace más de diez años."
)


def _precio(valor: float) -> str:
    return f"${valor:,.2f} MXN"


def _html(titulo: str, cuerpo: str, cabeza: str = "") -> bytes:
    return (f"<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'><title>{titulo}</title>{cabeza}"
            f"</head><body>{cuerpo}</body></html>").encode("utf-8")


class _Base(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silencio en las pruebas
        pass

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def responder(self, cuerpo: bytes, estado: int = 200, tipo: str = "text/html; charset=utf-8"):
        self.send_response(estado)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def no_existe(self):
        self.responder(_html("No encontrado", "<h1>404</h1>"), 404)


class CasaNopal(_Base):
    def do_GET(self):
        ruta = self.path.split("?")[0]
        b = self.base
        if ruta == "/robots.txt":
            texto = (f"User-agent: *\nAllow: /\nDisallow: /carrito/agregar\n\n"
                     f"User-agent: GPTBot\nDisallow: /\n\nSitemap: {b}/sitemap.xml\n")
            return self.responder(texto.encode(), tipo="text/plain")
        if ruta == "/sitemap.xml":
            hoy = (date.today() - timedelta(days=3)).isoformat()
            xml = ("<?xml version='1.0' encoding='UTF-8'?><sitemapindex xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"
                   f"<sitemap><loc>{b}/sitemap-productos.xml</loc><lastmod>{hoy}</lastmod></sitemap>"
                   f"<sitemap><loc>{b}/sitemap-paginas.xml</loc><lastmod>{hoy}</lastmod></sitemap></sitemapindex>")
            return self.responder(xml.encode(), tipo="application/xml")
        if ruta == "/sitemap-productos.xml":
            hoy = (date.today() - timedelta(days=3)).isoformat()
            urls = "".join(f"<url><loc>{b}/productos/{p['slug']}</loc><lastmod>{hoy}T10:00:00-06:00</lastmod></url>"
                           for p in PRODUCTOS_NOPAL)
            xml = f"<?xml version='1.0' encoding='UTF-8'?><urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>{urls}</urlset>"
            return self.responder(xml.encode(), tipo="application/xml")
        if ruta == "/sitemap-paginas.xml":
            urls = "".join(f"<url><loc>{b}{r}</loc></url>" for r in ("/", "/politicas/envios", "/politicas/devoluciones"))
            xml = f"<?xml version='1.0' encoding='UTF-8'?><urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>{urls}</urlset>"
            return self.responder(xml.encode(), tipo="application/xml")
        if ruta == "/":
            return self.responder(self._inicio())
        if ruta.startswith("/productos/"):
            producto = next((p for p in PRODUCTOS_NOPAL if ruta.rstrip("/").endswith(p["slug"])), None)
            return self.responder(self._ficha(producto)) if producto else self.no_existe()
        if ruta == "/politicas/envios":
            cuerpo = ("<h1>Envíos</h1><p>Enviamos a todo México con paquetería asegurada. El costo es de $99 MXN y "
                      "es gratis en compras desde $1,500 MXN. Los pedidos salen en 1 a 2 días hábiles y llegan en 3 a "
                      f"6 días hábiles según tu código postal.</p><p>{RELLENO}</p>")
            return self.responder(_html("Envíos | Casa Nopal", cuerpo))
        if ruta == "/politicas/devoluciones":
            # Política corta a propósito: el escáner debe marcarla como incompleta.
            cuerpo = ("<h1>Cambios y devoluciones</h1><p>Tienes 30 días para devolver tu pieza sin uso y en su "
                      "empaque original. Escríbenos por WhatsApp para generar tu guía.</p>")
            return self.responder(_html("Devoluciones | Casa Nopal", cuerpo))
        if ruta == "/carrito":
            cuerpo = ("<h1>Tu carrito</h1><p>Tu carrito está vacío. Explora nuestras piezas artesanales y agrega "
                      "las que te gusten.</p><p>Subtotal: $0.00 MXN</p>")
            return self.responder(_html("Carrito | Casa Nopal", cuerpo))
        if ruta == "/.well-known/ucp":
            perfil = {"ucp": {
                "version": "2026-08-25",
                "services": {
                    "dev.ucp.shopping": [{
                        "version": "2026-08-25",
                        "spec": "https://ucp.dev/2026-08-25/specification/overview",
                        "transport": "rest",
                        "schema": "https://ucp.dev/2026-08-25/services/shopping/rest.openapi.json",
                        "endpoint": self.base + "/ucp/v1",
                    }]
                },
                "capabilities": {
                    "dev.ucp.shopping.checkout": [{
                        "version": "2026-08-25",
                        "spec": "https://ucp.dev/2026-08-25/specification/checkout",
                        "schema": "https://ucp.dev/2026-08-25/schemas/shopping/checkout.json",
                    }]
                },
                "payment_handlers": {},
            }}
            return self.responder(json.dumps(perfil).encode(), tipo="application/json")
        return self.no_existe()

    def _inicio(self) -> bytes:
        b = self.base
        empresa = {"@context": "https://schema.org", "@type": "OnlineStore", "name": "Casa Nopal", "url": b + "/",
                   "logo": b + "/logo.png", "telephone": "+52 55 1234 5678", "email": "hola@casanopal.mx",
                   "address": {"@type": "PostalAddress", "addressLocality": "Ciudad de México", "addressCountry": "MX"},
                   "hasMerchantReturnPolicy": {"@type": "MerchantReturnPolicy", "applicableCountry": "MX",
                                               "merchantReturnDays": 30}}
        productos = "".join(f"<li><a href='/productos/{p['slug']}'>{p['nombre']}</a> · {_precio(p['precio'])}</li>"
                            for p in PRODUCTOS_NOPAL)
        cuerpo = (f"<header><a href='/'>Casa Nopal</a> <a href='/carrito'>Carrito</a></header>"
                  f"<h1>Artesanía mexicana hecha a mano</h1><ul>{productos}</ul><p>{RELLENO}</p>"
                  "<footer><a href='/politicas/envios'>Envíos</a> · <a href='/politicas/devoluciones'>Cambios y devoluciones</a>"
                  " · <a href='https://wa.me/5215512345678'>WhatsApp</a></footer>")
        cabeza = (f"<meta name='description' content='Artesanía mexicana hecha a mano.'>"
                  f"<meta property='og:site_name' content='Casa Nopal'>"
                  f"<script type='application/ld+json'>{json.dumps(empresa, ensure_ascii=False)}</script>")
        return _html("Casa Nopal | Artesanía mexicana", cuerpo, cabeza)

    def _ficha(self, p: dict) -> bytes:
        b = self.base
        url = f"{b}/productos/{p['slug']}"
        oferta = {"@type": "Offer", "url": url, "price": f"{p['precio']:.2f}", "priceCurrency": "MXN",
                  "availability": "https://schema.org/InStock",
                  "shippingDetails": {"@type": "OfferShippingDetails",
                                      "shippingRate": {"@type": "MonetaryAmount", "value": "99.00", "currency": "MXN"},
                                      "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "MX"}}}
        producto = {"@context": "https://schema.org", "@type": "Product", "name": p["nombre"],
                    "description": RELLENO[:160], "image": [f"{b}/img/{p['slug']}.jpg"], "sku": p["sku"],
                    "brand": {"@type": "Brand", "name": "Casa Nopal"}, "offers": oferta}
        if p["gtin"]:
            producto["gtin13"] = p["gtin"]
        descripcion = "" if not p["gtin"] else f"<meta name='description' content='{p['nombre']} hecho a mano.'>"
        cabeza = (descripcion + f"<link rel='canonical' href='{url}'><meta property='og:type' content='product'>"
                  f"<meta property='og:title' content='{p['nombre']}'><meta property='og:image' content='{b}/img/{p['slug']}.jpg'>"
                  f"<script type='application/ld+json'>{json.dumps(producto, ensure_ascii=False)}</script>")
        cuerpo = (f"<header><a href='/'>Casa Nopal</a> <a href='/carrito'>Carrito</a></header>"
                  f"<h1>{p['nombre']}</h1><p class='precio'>{_precio(p['precio'])}</p><p>Disponible · Envío a todo México</p>"
                  f"<form action='/carrito/agregar' method='post'><input type='hidden' name='sku' value='{p['sku']}'>"
                  f"<button type='submit'>Agregar al carrito</button></form><p>{RELLENO}</p>"
                  "<footer><a href='/politicas/envios'>Envíos</a> · <a href='/politicas/devoluciones'>Cambios y devoluciones</a></footer>")
        return _html(f"{p['nombre']} | Casa Nopal", cuerpo, cabeza)


SPA = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>{titulo}</title>"
       "<meta property='og:site_name' content='MegaShop Demo'>"
       "<script src='https://www.google.com/recaptcha/api.js' async defer></script></head>"
       "<body><div id='root'>Cargando…</div><script>window.__ESTADO__={estado}</script>"
       "<script src='/static/app.js'></script></body></html>")
PRODUCTOS_MEGA = {"pantalla-55": ("Pantalla 4K de 55 pulgadas", 8999), "licuadora-pro": ("Licuadora Pro 1200 W", 1599),
                  "audifonos-bt": ("Audífonos inalámbricos", 799)}


class MegaShop(_Base):
    def do_GET(self):
        agente = self.headers.get("User-Agent", "")
        if any(t in agente for t in ("ChatGPT-User", "Claude-User", "PerplexityBot")):
            return self.responder(_html("Access Denied", "<h1>Access Denied</h1><p>Reference #18.2f</p>"), 403)
        ruta = self.path.split("?")[0]
        b = self.base
        if ruta == "/robots.txt":
            texto = ("User-agent: *\nDisallow: /checkout\nDisallow: /cuenta\n\nUser-agent: OAI-SearchBot\nDisallow: /\n\n"
                     "User-agent: PerplexityBot\nDisallow: /\n\nUser-agent: ChatGPT-User\nDisallow: /productos/\n\n"
                     f"User-agent: GPTBot\nDisallow: /\n\nSitemap: {b}/sitemap.xml\n")
            return self.responder(texto.encode(), tipo="text/plain")
        if ruta == "/sitemap.xml":
            rutas = [f"{b}/", f"{b}/productos/pantalla-55", f"{b}/productos/licuadora-pro",
                     f"{b}/productos/descontinuado", f"{b}/productos/audifonos-bt",
                     "https://megashop-viejo.example/productos/x", "https://megashop-viejo.example/productos/y"]
            urls = "".join(f"<url><loc>{u}</loc><lastmod>2023-11-02</lastmod></url>" for u in rutas)
            xml = f"<?xml version='1.0' encoding='UTF-8'?><urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>{urls}</urlset>"
            return self.responder(xml.encode(), tipo="application/xml")
        if ruta == "/":
            return self.responder(SPA.format(titulo="MegaShop", estado="{}").encode())
        if ruta.startswith("/productos/"):
            slug = ruta.rstrip("/").rsplit("/", 1)[-1]
            if slug not in PRODUCTOS_MEGA:
                return self.no_existe()
            nombre, precio = PRODUCTOS_MEGA[slug]
            estado = json.dumps({"producto": {"nombre": nombre, "precio": precio}}, ensure_ascii=False)
            return self.responder(SPA.format(titulo=f"{nombre} | MegaShop", estado=estado).encode())
        if ruta == "/carrito":
            return self.responder(SPA.format(titulo="Carrito | MegaShop", estado="{}").encode())
        return self.no_existe()


def levantar(puerto_nopal: int = 0, puerto_mega: int = 0):
    """Levanta ambas tiendas en hilos. Regresa (url_nopal, url_mega, detener)."""
    servidores = [ThreadingHTTPServer(("127.0.0.1", puerto_nopal), CasaNopal),
                  ThreadingHTTPServer(("127.0.0.1", puerto_mega), MegaShop)]
    for s in servidores:
        threading.Thread(target=s.serve_forever, daemon=True).start()

    def detener():
        for s in servidores:
            s.shutdown()
            s.server_close()

    urls = [f"http://127.0.0.1:{s.server_address[1]}/" for s in servidores]
    return urls[0], urls[1], detener


if __name__ == "__main__":
    nopal, mega, detener = levantar(8701, 8702)
    print(f"Casa Nopal:    {nopal}\nMegaShop Demo: {mega}\nCtrl+C para salir.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        detener()
