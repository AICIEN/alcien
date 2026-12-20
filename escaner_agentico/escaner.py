"""Escaneo de una tienda: corre las revisiones y calcula el puntaje de 0 a 100.

Cuatro pilares (100 puntos en total):
  - Acceso de agentes (26): robots.txt, respuesta a agentes identificados, HTTPS y velocidad.
  - Catálogo legible (40): sitemap, datos estructurados, precio y stock, contenido sin JavaScript.
  - Confianza y políticas (14): envíos, devoluciones, datos de la empresa y metadatos.
  - Capacidad de compra (20): perfil UCP, carrito legible, botón de compra en HTML, CAPTCHA.

Las revisiones que no se pueden evaluar no cuentan: el puntaje se calcula sobre lo evaluado
y la "cobertura" dice qué porcentaje del total se pudo revisar.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import __version__
from . import paginas as pg
from .plataformas import WIX_SIN_SITIO, consejo_para, detectar_plataforma, es_wordpress, plataforma_por_robots
from .red import (CERTIFICADO_AJENO, CERTIFICADO_INVALIDO, CERTIFICADO_VENCIDO, CORTADA, ESTADOS_BLOQUEO, SIN_HTTPS,
                  SIN_PETICIONES, SIN_TIEMPO, UA_AGENTES, Cliente, Respuesta)
from .robots import Robots
from .robots import analizar as analizar_robots

PILARES = {
    "acceso": "Acceso de agentes",
    "catalogo": "Catálogo legible",
    "confianza": "Confianza y políticas",
    "compra": "Capacidad de compra",
}

# Las 20 revisiones: id -> (pilar, nombre, peso). Las de peso 0 son informativas y no suman.
REVISIONES = {
    "A1": ("acceso", "robots.txt legible", 2),
    "A2": ("acceso", "Bots de búsqueda de IA permitidos", 10),
    "A3": ("acceso", "Tu sitio deja entrar a agentes que se identifican", 11),
    "A4": ("acceso", "Bots de entrenamiento", 0),
    "A5": ("acceso", "HTTPS y tiempo de respuesta", 3),
    "B1": ("catalogo", "Sitemap disponible y sano", 4),
    "B2": ("catalogo", "Sitemap actualizado", 4),
    "B3": ("catalogo", "Datos estructurados de producto", 8),
    "B4": ("catalogo", "Precio, moneda y disponibilidad legibles", 8),
    "B5": ("catalogo", "Códigos de producto y marca", 4),
    "B6": ("catalogo", "Ficha visible sin JavaScript", 8),
    "B7": ("catalogo", "Envíos y devoluciones en datos estructurados", 4),
    "C1": ("confianza", "Políticas de envíos y devoluciones", 7),
    "C2": ("confianza", "Datos de la empresa y contacto", 4),
    "C3": ("confianza", "Metadatos de las fichas", 3),
    "C4": ("confianza", "Archivo llms.txt", 0),
    "D1": ("compra", "Perfil UCP con estructura básica", 5),
    "D2": ("compra", "Carrito legible sin JavaScript", 6),
    "D3": ("compra", "Botón de compra en el HTML", 5),
    "D4": ("compra", "Señales de CAPTCHA en páginas revisadas", 4),
}
ESTADOS_PASAJEROS = {403, 429, 500, 502, 503, 504}  # pueden ser de un momento: se repiten una vez
SITEMAP_DE_OTRA_COSA = re.compile(r"blog|post|news|noticia|landing|image|video|pages?(?![a-z])|paginas?(?![a-z])", re.I)
TOPE_SITEMAPS = 8  # archivos de sitemap que se leen por tienda, contando los hijos de un índice
RESERVA = 16  # peticiones que se guardan para las revisiones que siguen después de leer las fichas
ERROR_INTERNO = "No se pudo evaluar por un error interno del escáner. No cuenta en tu puntaje."
bitacora = logging.getLogger(__name__)

# token, empresa, para qué lo usa, crítico para aparecer en respuestas
BOTS = [
    ("OAI-SearchBot", "OpenAI", "Búsqueda de ChatGPT", True),
    ("ChatGPT-User", "OpenAI", "Visitas que pide el usuario en ChatGPT", True),
    ("GPTBot", "OpenAI", "Entrenamiento de modelos", False),
    ("PerplexityBot", "Perplexity", "Búsqueda de Perplexity", True),
    ("Perplexity-User", "Perplexity", "Visitas que pide el usuario en Perplexity", False),
    ("Claude-SearchBot", "Anthropic", "Búsqueda de Claude", False),
    ("Claude-User", "Anthropic", "Visitas que pide el usuario en Claude", False),
    ("ClaudeBot", "Anthropic", "Entrenamiento de modelos", False),
    ("Googlebot", "Google", "Buscador, AI Overviews y AI Mode", True),
    ("Google-Extended", "Google", "Entrenamiento y respuestas de Gemini", False),
    ("Bingbot", "Microsoft", "Buscador Bing (alimenta Copilot)", True),
    ("Applebot", "Apple", "Siri y Spotlight", False),
    ("Applebot-Extended", "Apple", "Entrenamiento de modelos", False),
    ("meta-externalagent", "Meta", "IA de Meta", False),
    ("Amazonbot", "Amazon", "Alexa y búsquedas de Amazon", False),
]
ENTRENAMIENTO = {"GPTBot", "ClaudeBot", "Google-Extended", "Applebot-Extended",
                 "meta-externalagent", "Amazonbot"}

ESTADOS = {"ok": "Bien", "parcial": "A medias", "falla": "Falla", "info": "Informativo",
           "no_evaluado": "No evaluado"}
ETIQUETAS_VIVO = {"ok": "Entra", "bloqueado": "Bloqueado", "reto": "Reto o captcha",
                  "recortada": "Respuesta recortada", "error": "Sin respuesta"}

NIVELES = [
    (85, "Base técnica sólida",
     "Las comprobaciones disponibles muestran una base técnica sólida en acceso, catálogo e información comercial. El puntaje no confirma cómo responderán los asistentes ni una compra agéntica."),
    (70, "Señales favorables",
     "La mayoría de las señales evaluadas son favorables; quedan áreas concretas por corregir según la cobertura del análisis."),
    (50, "Con fricción técnica",
     "El sitio muestra señales útiles, pero varias revisiones detectan fricción o información incompleta."),
    (30, "Barreras importantes",
     "Varias comprobaciones detectan barreras que pueden dificultar el acceso o la interpretación del catálogo."),
    (0, "Barreras críticas",
     "Las comprobaciones disponibles detectan barreras técnicas importantes. Revisa también la cobertura para saber qué se pudo evaluar."),
]

PATRON_PRODUCTO = re.compile(
    r"(/products?/[^/]+|/productos?/[^/]+|/producto-|/item/|/articulo/|/dp/|/p$|/p/\d|/p/[^/]*\d{6,}|-p-\d+|/sku/|/pdp/|/prod/)", re.I)
# Otras formas de dirección de ficha (Salesforce, PrestaShop, el sufijo -p123 y las .html de Magento). También las usan las
# categorías: solo cuentan si la página trae señales de producto.
PATRON_QUIZA_PRODUCTO = re.compile(
    r"/p/[^/]+/[^/]+/\w+\.html$|/store/product/[^/]+|/\d+-[a-z0-9-]+\.html$|-p\d+(\.html)?/?$|/[^/]*-[^/]*-[^/]*\.html$", re.I)
PATRON_NO_PRODUCTO = re.compile(
    r"(/collections?/?$|/categor[ií]as?(/|$)|/category/|/blogs?([-_./]|$)|/(search|buscar|busqueda|cart|carrito|accounts?|"
    r"cuenta|login|checkout)([-_./]|$)|/tag/|/brands?/?$|/api/|"
    r"/(cat|auth|sign-?in|sign-?up|registro|admin|password|wishlist|favoritos|mi-cuenta|ayuda|help|contacto?|"
    r"terminos[^/]*|politicas?-[^/]*|privacidad|aviso-[^/]*|sucursales|tiendas|stores?|faq|preguntas[^/]*)(/|$))", re.I)
NO_HTML = re.compile(r"\.(md|txt|xml|json|pdf|jpe?g|png|gif|webp|svg|css|js|zip|ico)$", re.I)
PATRON_LISTADO = re.compile(r"/(tienda|shop|store|productos?|products?|catalogo|cat[aá]logo|colecciones|collections?|all)/?$", re.I)
AGOTADO = re.compile(r"^\W*(agotad[oa]|producto agotado|sin existencias?|no disponible|sold out|out of stock|"
                     r"av[ií]s[ae]me( cuando.{0,40})?|notify me.{0,30})\W*$", re.I)
# Solo se busca en el título y el encabezado: un «no disponible» en la ficha es un producto agotado, y ese sí cuenta.
DADO_DE_BAJA = re.compile(r"ya no (est[aá]|existe|se encuentra)|no (est[aá] disponible|encontrad[oa]|se encontr[oó]|existe)|"
                          r"not found|\b404\b|descontinuad", re.I)
TOPE_SIN_FICHAS = 69  # sin leer ni una ficha, a lo más "Visible con fricción"
NO_EXISTE = re.compile(r"p[aá]gina no (encontrada|existe)|no (encontramos|se encontr[oó]) (la|esta) p[aá]gina|not found|"
                       r"\berror 404\b|\b404 error\b|^\s*404\b", re.I)
RUTA_CARRITO = re.compile(r"/(cart|carrito|carrinho|bolsa|basket|checkout/cart|cart\.php|cart-page)/?$", re.I)
TEXTO_CARRITO = re.compile(r"^\W*((ver|mi|tu|ir al?)\s+)?(carrito|cart|bolsa)(\s+de\s+compras?)?[\W\d]*"
                           r"((art[ií]culo|producto|item)s?)?\W*$", re.I)
AGREGA_AL_CARRITO = re.compile(r"add[-_]to[-_]cart|addtocart|cart/add|[?&]add(=|$)", re.I)
RUTAS_CARRITO = {
    "Shopify": ["/cart"],
    "WooCommerce": ["/carrito/", "/cart/"],
    "Magento / Adobe Commerce": ["/checkout/cart/"],
    "VTEX": ["/checkout/"],
    "PrestaShop": ["/carrito", "/cart"],
    "Tiendanube": ["/comprar/"],
    "BigCommerce": ["/cart.php"],
    "Wix": ["/cart-page"],
    "Odoo": ["/shop/cart"],
    "OpenCart": ["/index.php?route=checkout/cart"],
}
# Lo que dice un carrito de verdad, vacío o lleno. El menú, el pie y el título no cuentan: salen en cualquier página.
ESTADO_DE_CARRITO = re.compile(
    r"vac[ií][oa]\b|no (hay|tienes?|contiene|se han? (agregado|a[ñn]adido)) (\w+ ){0,3}(art[ií]culos?|productos?)|"
    r"(cart|bag|basket) is (currently )?empty|no items in (your|the)|no (hay|tienes) nada|\bsub-?total\b|"
    r"total (del pedido|de la compra|estimado)|resumen (del pedido|de (la )?compra)|(order|cart) (summary|totals?)|"
    r"\btotal\b[^.\d]{0,20}\d|(seguir|continuar) comprando|continue shopping|proceed to checkout", re.I)
PIDE_JAVASCRIPT = re.compile(r"javascript (est[aá] )?(deshabilitado|desactivado|disabled)|(enable|habilit\w+|activ\w+) javascript", re.I)
PATRON_ENVIOS = re.compile(r"env[ií]os?|shipping|entregas?|despachos?", re.I)
PATRON_DEVOLUCIONES = re.compile(r"devoluci|(?<![a-z])cambios(?![a-z])|reembolso|returns?|refund", re.I)
RUTA_POLITICA = re.compile(r"/polic(y|ies)/|pol[ií]tica|polic(y|ies)|t[eé]rminos|terms", re.I)
# El último tramo no dice otra cosa: /tienda/catalog/shipping.php, /envios-y-devoluciones, /shipping-returns
POLITICA_CLARA = re.compile(r"/((envios?|shipping|entregas?|devoluciones|returns?|refunds?|cambios|reembolsos?|y|and|de|info"
                            r"|informacion)([-_.]|(?=/?$)))+(php|html?|aspx)?/?$", re.I)
RUTA_NO_POLITICA = re.compile(
    r"/(products?|productos?|p|collections?|colecciones|categor[^/]*|category|product-category|product-tag|tag|tienda|shop|"
    r"blogs?|post|posts|noticias|account|cuenta|mi-cuenta|my-account|mis-[^/]*|customer|sales/order|login|rastre[^/]*|"
    r"track[^/]*|forms?|cart|carrito|checkout)(/|$)|/p/?$", re.I)
PALABRAS_PROPIAS = 40  # las que debe tener una política fuera del menú y el pie
VOLVER_A_LA_TIENDA = re.compile(r"return to (the )?(shop|store)|volver a la tienda", re.I)
POLITICAS_SHOPIFY = {"envíos": "/policies/shipping-policy", "devoluciones": "/policies/refund-policy"}
PATRON_FORM_CARRITO = re.compile(
    r"(cart/add|add-to-cart|add_to_cart|addtocart|carrito/agregar|checkout/cart/add|/comprar)", re.I)
# Formularios que también usa el carrito lateral o un listado: solo cuentan si llevan un producto y cómo mandarlo.
PATRON_FORM_PRODUCTO = re.compile(r"/(carrito|cart|shop/cart/update)/?$", re.I)
CAMPOS_PRODUCTO = {"id", "id_product", "product", "product_id"}
IDS_FORM_PRODUCTO = {"add-to-cart-or-refresh", "product_addtocart_form"}
PATRON_BOTON_CARRITO = re.compile(
    r"((agregar?|añad(?:e|ir)|anadir)\s+(al|a la|a mi|a tu|a)\s+(carrito|carro|bolsa|cesta)\b|add to (cart|bag|basket)\b)", re.I)
PATRON_COMPRAR_AHORA = re.compile(r"c[oó]mpr(a|alo|ar)\s+ahora|buy (it )?now", re.I)
PATRON_COMPRA_SUELTO = re.compile(r"^\W*(comprar|comprar ya|agregar|añadir|anadir)\W*$", re.I)
MARCA_COMPRA = re.compile(r"add[-_]?to[-_]?cart|buy-?button", re.I)  # en la clase, el id, el name o el data-hook
RUTA_DE_COMPRA = re.compile(r"^(https?://[^/]+)?/(compra|checkout|cart|carrito|pago)([/?#]|$)", re.I)
ENLACE_AGREGA = re.compile(r"[?&]add-to-cart=\d+", re.I)  # WooCommerce: el enlace mismo mete el producto al carrito
ACCESO = re.compile(r"log-?in|sign-?in|auth|sso|account|cuenta|password|acceso", re.I)
CAPTCHAS = {
    # Solo lo que de verdad carga o pinta un captcha: la palabra suelta también sale en hojas de estilo y textos.
    "reCAPTCHA": re.compile(r"(google\.com|recaptcha\.net)/recaptcha/(\w+\.)?(api|enterprise)\.js|"
                            r"grecaptcha\.(enterprise\.)?(execute|render)|class=[\"'][^\"']*\bg-recaptcha\b", re.I),
    "hCaptcha": re.compile(r"hcaptcha\.com/1/(secure-)?api\.js|class=[\"'][^\"']*\bh-captcha\b", re.I),
    "Turnstile de Cloudflare": re.compile(r"challenges\.cloudflare\.com/turnstile", re.I),
    "DataDome": re.compile(r"captcha-delivery\.com", re.I),
    "HUMAN / PerimeterX": re.compile(r"px-captcha|perimeterx", re.I),
}

# reCAPTCHA v3, o el que se dispara solo al enviar el formulario
CAPTCHA_INVISIBLE = re.compile(r"recaptcha/(\w+\.)?(api|enterprise)\.js\?[^\"'\s>]*render=(?!explicit|onload)|"
                               r"grecaptcha\.(enterprise\.)?execute|data-size=[\"']invisible", re.I)

CLAVES_SKU = ("sku", "mpn", "productID")
ORDEN_IMPACTO = {"alto": 0, "medio": 1, "bajo": 2}
ESQUEMA = re.compile(r"^https?://", re.I)
ESPERA_HTTPS = 5  # segundos para conectar por https antes de probar por http; una tienda sana tarda menos de uno


# Qué le decimos a quien maneja la tienda cuando no abrió y sabemos por qué.
NO_ABRIO = {
    CORTADA:
        "{host} cortó la conexión. Si en tu navegador sí abre, lo más probable es que tu tienda rechace las visitas "
        "automáticas, y a los agentes de IA les puede pasar lo mismo. Pide a tu proveedor de hosting o de firewall que "
        "deje pasar a los agentes verificados, como los de ChatGPT y Google. Si tampoco abre, revisa la dirección.",
    SIN_HTTPS:
        "{host} no aceptó la conexión segura (https), y a los agentes de IA les puede pasar lo mismo. Abre tu tienda "
        "en el navegador y escanea la dirección que aparece arriba cuando ya cargó. Si es la misma, pide a tu "
        "proveedor de hosting que revise su certificado de seguridad.",
    CERTIFICADO_VENCIDO:
        "El certificado de seguridad de {host} ya venció: los navegadores avisan que la página no es segura y los "
        "agentes de IA pueden negarse a entrar. Pide a tu proveedor de hosting que lo renueve y vuelve a intentarlo.",
    CERTIFICADO_AJENO:
        "El certificado de seguridad de {host} es de otra dirección, y los agentes de IA pueden negarse a entrar. "
        "Abre tu tienda en el navegador y escanea la dirección que aparece arriba cuando ya cargó. Si es la misma, "
        "pide a tu proveedor de hosting un certificado que la incluya.",
    CERTIFICADO_INVALIDO:
        "El certificado de seguridad de {host} no es válido: puede estar incompleto o no tener el respaldo de una "
        "autoridad reconocida. Aunque en tu navegador abra bien, los agentes de IA pueden negarse a entrar. Pide a tu "
        "proveedor de hosting que lo revise y vuelve a intentarlo.",
}


class EscaneoFallido(Exception):
    """No hay tienda que revisar: no abrió, o en esa dirección no hay una. El mensaje lo lee el visitante; `motivo` es
    la versión corta para el panel."""

    def __init__(self, mensaje: str, motivo: str = "No pudimos leer la tienda"):
        super().__init__(mensaje)
        self.motivo = motivo


@dataclass
class Revision:
    id: str
    pilar: str
    nombre: str
    peso: float
    estado: str
    fraccion: float
    puntos: float
    hallazgo: str
    recomendacion: str = ""
    impacto: str = "medio"
    esfuerzo: str = "medio"


@dataclass
class Bot:
    token: str
    empresa: str
    uso: str
    critico: bool
    entrenamiento: bool
    robots_inicio: bool | None
    robots_producto: bool | None
    en_vivo: str | None = None


@dataclass
class Resultado:
    url: str
    url_final: str
    nombre_tienda: str
    fecha: str
    plataforma: str | None
    consejo_plataforma: str
    puntaje: int
    nivel: str
    nivel_descripcion: str
    pilares: dict[str, int | None]
    cobertura: int
    prioridades: list[Revision]
    revisiones: list[Revision]
    bots: list[Bot]
    paginas_producto: list[str]
    errores: list[str]
    peticiones: int
    version: str = __version__


# Paradas que ve el visitante mientras escanea, en orden. El progreso sale de lo que el escáner va haciendo de verdad.
ETAPAS = ("entrar", "entender", "confiar", "comprar")
Aviso = Callable[[str, str, float], None]   # (etapa, qué está haciendo, avance de 0 a 1)


def escanear(url: str, productos: list[str] | None = None, max_productos: int = 4,
             probar_agentes: bool = True, modo_seguro: bool = False,
             cliente: Cliente | None = None, avance: Aviso | None = None) -> Resultado:
    """Escanea una tienda y regresa el resultado completo. `avance` recibe cada paso real del escaneo."""
    cli = cliente or Cliente(modo_seguro=modo_seguro)
    return _Escaneo(normalizar_url(url), cli, productos, max_productos, probar_agentes, avance,
                    sin_esquema=not ESQUEMA.match((url or "").strip())).ejecutar()


def normalizar_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise EscaneoFallido("Escribe la dirección de la tienda.")
    if not ESQUEMA.match(url):
        url = "https://" + url
    try:
        partes = urlsplit(url)
        partes.port
    except ValueError:
        raise EscaneoFallido(f"La dirección «{url}» no parece válida.") from None
    if not partes.hostname or "." not in partes.hostname and partes.hostname != "localhost":
        raise EscaneoFallido(f"La dirección «{url}» no parece válida.")
    return urlunsplit((partes.scheme.lower(), partes.netloc.lower(), partes.path or "/", partes.query, ""))


def raiz(url: str) -> str:
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc}"


@dataclass
class _Pagina:
    url: str
    resp: Respuesta
    sopa: Any
    nodos: list[dict]
    producto: dict | None
    micro: dict | None
    meta: dict[str, str]
    texto: str
    ajeno: bool = False  # el único producto marcado cuelga de una lista o de los relacionados

    @classmethod
    def desde(cls, r: Respuesta) -> "_Pagina":
        s = pg.sopa(r.texto)
        nodos = pg.jsonld(s)
        meta = pg.metadatos(s)
        producto, ajeno = pg.producto_principal(nodos, meta["h1"], (meta["canonical"], r.url_final))
        micro = pg.microdata_producto(s, r.texto, meta["h1"])
        if producto and micro and micro["name"] and not (
                pg.mismo_nombre(micro["name"], pg.nombre_de(producto.get("name")))
                or pg.mismo_nombre(micro["name"], meta["h1"])):
            micro = None  # es de otro producto: no sirve para completar los datos de este
        if ajeno and micro and pg.mismo_nombre(micro["name"] or "", meta["h1"]):
            producto, ajeno = None, False  # el de la lista no es el de la ficha, y la microdata sí
        return cls(url=r.url_final, resp=r, sopa=s, nodos=nodos, producto=producto, micro=micro, meta=meta,
                   texto=pg.texto_visible(r.texto), ajeno=ajeno)

    @property
    def agotada(self) -> bool:
        """Lo dicen sus datos; si no dicen nada, el botón que está donde iría el de compra."""
        if self.disponibilidad:
            return bool(re.search(r"(out_?of_?stock|sold_?out|discontinued)$", str(self.disponibilidad).replace(" ", ""), re.I))
        return any(AGOTADO.search(b.get("value") or "" if b.name == "input" else b.get_text(" ", strip=True))
                   for b in self.sopa.find_all(["button", "input"]))

    @property
    def vacia(self) -> bool:
        """Respondió bien, pero sin una sola palabra ni datos: puede ser un tropiezo del servidor."""
        return not self.texto.strip() and not self.tiene_schema

    @property
    def tiene_schema(self) -> bool:
        return self.producto is not None or self.micro is not None

    @property
    def schema_vacio(self) -> bool:
        """Hay un bloque de producto, pero sin nada adentro."""
        return not self.tiene_schema and (bool(pg.productos_jsonld(self.nodos))
                                          or self.sopa.find(attrs={"itemtype": pg.TIPO_PRODUCTO_MICRO}) is not None)

    @property
    def dada_de_baja(self) -> bool:
        return bool(DADO_DE_BAJA.search(f"{self.meta.get('titulo')} | {self.meta.get('h1')}"))

    @property
    def es_listado(self) -> bool:
        return (PATRON_LISTADO.search(urlsplit(self.url).path) is not None
                or pg.parece_listado(self.sopa, self.nodos, self.resp.texto, self.meta.get("h1", "")))

    @property
    def tiene_senales(self) -> bool:
        return (self.tiene_schema or "product" in self.meta.get("og_tipo", "").lower()
                or _tiene_boton_compra(self.sopa))

    def ofertas(self) -> list[dict]:
        return pg.ofertas(self.producto) if self.producto else []

    def _de_ofertas(self, funcion, clave_micro: str):
        for oferta in self.ofertas():
            valor = funcion(oferta)
            if valor not in (None, ""):
                return valor
        if self.micro and self.micro.get(clave_micro):
            return self.micro[clave_micro]
        return None

    @property
    def precio(self) -> float | None:
        return next((n for n in self._montos() if n > 0), None)

    @property
    def precio_cero(self) -> bool:
        """El único precio que publica es 0."""
        return self.precio is None and 0 in self._montos()

    def _montos(self) -> list[float]:
        sueltos = [(self.micro or {}).get("price"), (self.micro or {}).get("lowPrice"), self.meta.get("precio_og")]
        return [n for o in self.ofertas() for n in pg.montos(o)] + [n for n in map(pg.numero, sueltos) if n is not None]

    @property
    def moneda(self):
        return self._de_ofertas(pg.moneda_de, "priceCurrency") or self.meta.get("moneda_og") or None

    @property
    def disponibilidad(self):
        return (self._de_ofertas(lambda o: o.get("availability"), "availability")
                or self.meta.get("disponibilidad_og") or None)

    @property
    def clave_mal_escrita(self) -> tuple[str, str] | None:
        """(«lowprice», «lowPrice»): con otra mayúscula, un lector estricto no encuentra el dato."""
        bien = {"price": "price", "lowprice": "lowPrice", "highprice": "highPrice", "pricecurrency": "priceCurrency",
                "availability": "availability"}
        return next(((k, bien[k.lower()]) for o in self.ofertas() for k in o
                     if k.lower() in bien and k != bien[k.lower()] and bien[k.lower()] not in o), None)

    @property
    def nombre(self) -> str:
        if self.producto and pg.nombre_de(self.producto.get("name")):
            return pg.nombre_de(self.producto["name"])
        if self.micro and self.micro.get("name"):
            return str(self.micro["name"])
        # Sin datos estructurados: el encabezado que ve la gente, salvo que hable de otra cosa (el nombre de la tienda).
        h1 = self.meta.get("h1") or ""
        titulo = re.split(r"\s[|\-–—:·•]\s", self.meta.get("og_titulo") or "")[0]
        return h1 if h1 and (not titulo or pg.palabras(h1) & pg.palabras(titulo)
                             or pg.mismo_nombre(h1, self.meta.get("titulo") or "")) else titulo

    def _codigos(self, claves) -> list:
        """Lo que trae la ficha en esas claves: en el producto, en cada variante, en sus ofertas y en la microdata."""
        variantes = [v for v in pg.lista((self.producto or {}).get("hasVariant")) if isinstance(v, dict)]
        fuentes = [self.producto or {}, *variantes, *self.ofertas(), self.micro or {}]
        return [v for f in fuentes for c in claves for v in pg.lista(f.get(c)) if v not in (None, "")]

    @property
    def gtin(self) -> str | None:
        """El primer código de barras de verdad. Si es el SKU relleno con ceros, es un número interno."""
        internos = {re.sub(r"\W", "", str(v)).lstrip("0").lower() for v in self._codigos(CLAVES_SKU)}
        validos = [g for g in map(pg.codigo_de_barras, self._codigos(pg.CLAVES_GTIN)) if g]
        # Un SKU puede ser el código de barras completo; uno corto que pasa el dígito verificador es casualidad.
        return next((g for g in validos if len(g.lstrip("0")) >= 10 or g.lstrip("0").lower() not in internos), None)

    @property
    def gtin_falso(self) -> str | None:
        return None if self.gtin else next((str(v) for v in self._codigos(pg.CLAVES_GTIN)), None)

    @property
    def tiene_gtin(self) -> bool:
        return self.gtin is not None

    @property
    def tiene_sku(self) -> bool:
        return bool(self._codigos(CLAVES_SKU) or self.gtin_falso)

    @property
    def tiene_marca(self) -> bool:
        if self.producto and pg.nombre_de(self.producto.get("brand")):
            return True
        return bool(self.micro and self.micro.get("brand"))


class _Escaneo:
    def __init__(self, url: str, cli: Cliente, productos: list[str] | None,
                 max_productos: int, probar_agentes: bool, avance: Aviso | None = None, sin_esquema: bool = False):
        self.url = url
        self.sin_esquema = sin_esquema      # escribieron «tienda.mx», sin https://
        self.sin_https: str | None = None   # por qué no abrió por https, si entramos por http
        self._avance = avance
        self.cli = cli
        self.productos_dados = [normalizar_url(p) for p in (productos or [])]
        self.max_productos = max(1, max_productos)
        self.probar_agentes = probar_agentes
        self.revisiones: list[Revision] = []
        self.bots: list[Bot] = []
        self.errores: list[str] = []
        self.paginas: list[_Pagina] = []
        self.robots: Robots | None = None
        self.robots_estado = "no_leido"
        self.resp_robots: Respuesta | None = None
        self.sitemap_url: str | None = None
        self.urls_sitemap: list[tuple[str, str | None]] = []
        self.urls_producto_sitemap: list[str] = []
        self.sitemaps_vistos: set[str] = set()
        self.hijos_rotos: list[int | None] = []
        self.anunciados_rotos: list[tuple[str, str]] = []  # (dirección en robots.txt, qué le pasa)
        self._fechas: list[dict] = []  # una por sitemap declarado: {"productos": [...], "otras": [...]}
        self._en_sitemap: set[str] = set()
        self.carrito: Respuesta | None = None
        self.reintentos = 5

    # ------------------------------------------------------------ flujo

    def _aviso(self, etapa: str, paso: str, fraccion: float) -> None:
        """Le cuenta al que escucha (la pantalla de espera) qué está haciendo el escáner. Nunca rompe el escaneo."""
        if self._avance:
            try:
                self._avance(etapa, paso, max(0.0, min(1.0, fraccion)))
            except Exception:
                pass

    def _abrir(self) -> Respuesta:
        """Abre la portada como un navegador: si escribieron la dirección sin https:// y así no abre, prueba por http.
        Muchas direcciones secundarias (el .com.mx de una tienda .mx, por ejemplo) solo por http mandan a la tienda."""
        if not self.sin_esquema or not self.url.startswith("https://"):
            return self._pedir(self.url)
        segura = self.cli.obtener(self.url, abrir_en=ESPERA_HTTPS)
        if segura.estado is not None:
            return self._pedir(self.url) if segura.estado in ESTADOS_PASAJEROS else segura
        self._aviso("entrar", "Probando otra entrada a tu tienda", 0.04)
        otra = self.cli.obtener("http://" + self.url.removeprefix("https://"))
        salto = _salto_inmediato(otra)
        if salto:  # así manda a la tienda más de un registrador de dominios
            otra = self.cli.obtener(salto)
        con_https = otra.url_final.startswith("https://")
        if otra.estado is None:
            # Si http nos llevó a otra dirección y sabemos por qué no abrió, eso dice más que el primer error.
            return otra if con_https and otra.error in NO_ABRIO else segura
        if not (con_https or otra.estacionada or _parece_sitio(otra)):
            return segura  # por http tampoco hay una tienda que revisar
        self.sin_https = segura.error
        self.errores.append(f"{urlsplit(self.url).hostname} no abre con https ({segura.error}), y un agente de IA que "
                            f"la pida así puede quedarse afuera. Por http sí llega a {otra.url_final}, y esa es la que "
                            "revisamos. Pide a tu proveedor de hosting que también conteste por https.")
        return otra

    def ejecutar(self) -> Resultado:
        self._aviso("entrar", "Abriendo tu tienda", 0.02)
        self.inicio = self._abrir()
        salto = _salto_inmediato(self.inicio)
        if salto and pg.mismo_sitio(salto, self.inicio.url_final):
            siguiente = self._pedir(salto)
            if siguiente.leible:  # el inicio era solo un puente («redirigiendo…»): se califica la tienda
                self.inicio = siguiente
        host = urlsplit(self.inicio.url_final).hostname
        if self.inicio.estado is None:
            if self.inicio.error in NO_ABRIO:
                raise EscaneoFallido(NO_ABRIO[self.inicio.error].format(host=host),
                                     "La tienda cortó la conexión" if self.inicio.error == CORTADA
                                     else "Certificado o https con problemas")
            raise EscaneoFallido(f"No pudimos abrir {self.url} ({self.inicio.error}). Revisa que la dirección esté bien escrita o prueba con www.")
        if self.inicio.estacionada:
            raise EscaneoFallido(f"En {host} no hay una tienda: la dirección está registrada, pero solo muestra un "
                                 "aviso de venta o anuncios. Revisa cómo termina la de tu tienda: puede ser .com, .mx o "
                                 ".com.mx.", "Dirección sin tienda")
        if urlsplit(self.inicio.url_final).path.rstrip("/").endswith("/password"):
            raise EscaneoFallido("Tu tienda está protegida con contraseña: hoy ni tus clientes ni los agentes de IA "
                                 "pueden verla. Quítala (o escanea otra dirección) y vuelve a intentarlo.")
        self.base = raiz(self.inicio.url_final)
        self.prefijo = prefijo_local(self.inicio.url_final)
        self.sopa_inicio = pg.sopa(self.inicio.texto if self.inicio.leible else "")
        self.nodos_inicio = pg.jsonld(self.sopa_inicio)
        self.meta_inicio = pg.metadatos(self.sopa_inicio)
        self.plataforma = detectar_plataforma(self.inicio.texto, self.inicio.encabezados,
                                              urlsplit(self.inicio.url_final).hostname or "")
        self.plataforma_probable = False
        self.inicio_legible = self.inicio.leible

        self._aviso("entrar", "Leyendo tu robots.txt", 0.08)
        self._proteger(self._leer_robots)
        if not self.plataforma and not self.inicio_legible and self.resp_robots is not None:
            self.plataforma = plataforma_por_robots(self.resp_robots.texto)
            self.plataforma_probable = self.plataforma is not None
        if self.inicio_legible:
            self._aviso("entrar", "Buscando tu catálogo en el mapa del sitio", 0.13)
            self._proteger(self._leer_sitemaps, "B1", "B2")
            self._proteger(self._descubrir_productos)
        self._proteger(self._revisar_robots, "A1")
        self._proteger(self._revisar_bots_robots, "A2", "A4")
        self._proteger(self._revisar_agentes_en_vivo, "A3")
        self._proteger(self._revisar_https_velocidad, "A5")
        if self.inicio_legible:
            self._aviso("entender", "Revisando tu mapa del sitio y tus fichas de producto", 0.6)
            if not any(r.id == "B1" for r in self.revisiones):  # ya está si tronó la lectura de los sitemaps
                self._proteger(self._revisar_sitemap, "B1", "B2")
            self._proteger(self._revisar_fichas, "B3", "B4", "B5", "B6")
            self._proteger(self._revisar_envios_schema, "B7")
            self._aviso("confiar", "Buscando tus políticas de envío y devoluciones", 0.74)
            self._proteger(self._revisar_politicas, "C1")
            self._proteger(self._revisar_empresa, "C2")
            self._proteger(self._revisar_metadatos, "C3")
            self._proteger(self._revisar_llms, "C4")
            self._aviso("comprar", "Buscando tu perfil de compra para agentes", 0.86)
            self._proteger(self._revisar_ucp, "D1")
            self._proteger(self._revisar_carrito, "D2")
            self._proteger(self._revisar_boton, "D3")
            self._proteger(self._revisar_captcha, "D4")
        else:
            self._proteger(self._revisar_ucp, "D1")
            self._agregar("C4", "confianza", "Archivo llms.txt", 0, "info", 0,
                          "No revisé tu llms.txt porque la página de inicio no se pudo leer. No afecta tu puntaje.")
            self._marcar_no_evaluables()
        self._aviso("comprar", "Calculando tu puntaje", 0.98)
        return self._armar()

    def _proteger(self, paso: Callable[[], None], *ids: str) -> None:
        """Corre un paso del escaneo. Si truena, queda en la bitácora y sus revisiones salen como no evaluadas:
        una página rara no deja a la tienda sin resultado."""
        try:
            paso()
        except Exception as exc:
            bitacora.exception("Error interno en %s al escanear %s", paso.__name__, self.url)
            self.errores.append(f"Una parte del escaneo no se pudo completar ({type(exc).__name__}).")
            hechas = {r.id for r in self.revisiones}
            for id_ in ids:
                if id_ not in hechas:
                    self._no_evaluada(id_, ERROR_INTERNO)

    def _no_evaluada(self, id_: str, motivo: str) -> None:
        pilar, nombre, peso = REVISIONES[id_]
        self._agregar(id_, pilar, nombre, peso, "no_evaluado" if peso else "info", 0, motivo)

    def _agregar(self, id_: str, pilar: str, nombre: str, peso: float, estado: str, fraccion: float,
                 hallazgo: str, recomendacion: str = "", impacto: str = "medio", esfuerzo: str = "medio"):
        fraccion = max(0.0, min(1.0, fraccion))
        puntos = 0.0 if estado in ("info", "no_evaluado") else round(peso * fraccion, 2)
        self.revisiones.append(Revision(id_, pilar, nombre, peso, estado, round(fraccion, 3), puntos,
                                        hallazgo, recomendacion if estado != "ok" else "",
                                        impacto, esfuerzo))

    # ------------------------------------------------------------ lectura

    def _pedir(self, url: str) -> Respuesta:
        """Como `obtener`, pero un bloqueo o un error del servidor se comprueba con una segunda visita."""
        r = self.cli.obtener(url)
        if r.estado in ESTADOS_PASAJEROS and not r.es_reto and self.reintentos > 0 and self._quedan() > 0:
            self.reintentos -= 1
            if self.cli.pausa:
                time.sleep(2)
            otra = self.cli.obtener(url, usar_cache=False)
            if otra.estado is not None:
                return otra
        return r

    def _quedan(self) -> int:
        return self.cli.max_peticiones - self.cli.peticiones

    def _leer_robots(self) -> None:
        r = self._pedir(self.base + "/robots.txt")
        self.resp_robots = r
        parece_html = "<html" in r.texto[:1500].lower() or "<!doctype" in r.texto[:300].lower()
        if r.leible and not parece_html:
            self.robots, self.robots_estado = analizar_robots(r.texto), "ok"
        elif r.leible or (r.estado is not None and 400 <= r.estado < 500 and not r.es_reto):
            self.robots, self.robots_estado = Robots(existe=False), "no_existe"
        elif r.estado is not None and r.estado >= 500 and not r.es_reto:
            self.robots, self.robots_estado = None, "error_servidor"
        else:
            self.robots, self.robots_estado = None, "no_leido"

    def _leer_sitemaps(self) -> None:
        """Junta los sitemaps que declara robots.txt; si entre todos no traen ni una dirección, prueba las rutas de siempre."""
        declarados = sorted(dict.fromkeys(self.robots.sitemaps if self.robots else []),                             key=lambda u: bool(SITEMAP_DE_OTRA_COSA.search(_ruta(u))))[:4]
        for url in declarados:
            self._leer_sitemap(url)
        for ruta in ("/sitemap.xml", "/sitemap_index.xml"):
            if self.urls_sitemap:
                return
            self._leer_sitemap(self.base + ruta)

    @staticmethod
    def _de_productos(loc: str) -> bool:
        # Ojo: "sitemap" contiene "item"; sin quitarlo, cualquier sitemap parecía de productos. Y solo la ruta:
        # en prodental.mx todos los sitemaps dicen "prod".
        ruta = re.sub(r"sitemap", "", _ruta(loc), flags=re.I)
        return bool(re.search(r"prod|item|sku|catalog|pdp", ruta, re.I)
                    and not re.search(r"discontinu|image|video", ruta, re.I))

    @property
    def lastmods(self) -> tuple[str, list[datetime]]:
        """(de qué son, las fechas): las de los productos; si no traen, las del primer sitemap declarado que tenga alguna. No se
        mezclan: el sitemap de un blog puede ser de hoy con el catálogo de hace meses."""
        for clave in ("productos", "otras"):
            for grupo in self._fechas:
                if grupo[clave]:
                    return clave, grupo[clave]
        return "otras", []

    def _orden_sitemap(self, loc: str) -> tuple:
        """Primero los del país que se escaneó y los de productos; al final los de imágenes y videos."""
        claves = [s for s in re.split(r"[/_-]", self.prefijo) if s]
        del_pais = bool(claves) and all(re.search(rf"(?<![a-z]){c}(?![a-z])", loc, re.I) for c in claves)
        return not del_pais, not self._de_productos(loc), bool(re.search(r"image|video|news", _ruta(loc), re.I))

    def _leer_sitemap(self, url: str, nivel: int = 0) -> bool:
        """Lee un sitemap y, si es un índice, algunos de sus hijos (hasta dos niveles). True si trajo direcciones."""
        if url in self.sitemaps_vistos or len(self.sitemaps_vistos) >= TOPE_SITEMAPS:
            return False
        self.sitemaps_vistos.add(url)
        if not nivel:
            self._fechas.append({"productos": [], "otras": []})
        r = self._pedir(url)
        cabeza = r.texto[:3000].lower()
        if not r.leible or "<urlset" not in cabeza and "<sitemapindex" not in cabeza:
            if nivel:
                self.hijos_rotos.append(r.estado)
            elif self.robots and url in self.robots.sitemaps and r.estado is not None:
                self.anunciados_rotos.append((url, "no es un sitemap" if r.leible else "pide resolver un reto" if r.es_reto
                                              else f"da {r.estado}"))
            return False
        antes = len(self.urls_sitemap)
        if "<sitemapindex" in cabeza:
            hijos = _entradas(r.texto, "sitemap")
            self._fechas[-1]["otras"] += [d for d in (_fecha(lm) for _, lm in hijos) if d]
            if nivel < 2:
                buenos = 0
                for loc, _ in sorted(hijos, key=lambda h: self._orden_sitemap(h[0]))[:4]:
                    buenos += self._leer_sitemap(loc, nivel + 1)
                    if buenos == 2:
                        break
                # De los sitemaps de productos que no se abrieron, vale la fecha que trae el índice
                self._fechas[-1]["productos"] += [d for d in (_fecha(lm) for loc, lm in hijos if loc not in self.sitemaps_vistos
                                                              and self._de_productos(loc)) if d]
        else:
            entradas = [e for e in _entradas(r.texto, "url") if e[0] not in self._en_sitemap]
            if antes and not any(pg.mismo_sitio(u, self.base) for u, _ in entradas):
                return False  # el de otro dominio (la versión de otro país): ya tenemos el de esta tienda
            self._en_sitemap.update(u for u, _ in entradas)
            self.urls_sitemap += entradas
            de_productos = self._de_productos(url)
            if de_productos:
                self.urls_producto_sitemap += [u for u, _ in entradas]
            for u, lm in entradas:
                fecha = _fecha(lm)
                if fecha:
                    self._fechas[-1]["productos" if de_productos or self._parece_producto(u) else "otras"].append(fecha)
        trajo = len(self.urls_sitemap) > antes
        if not nivel and (not self.sitemap_url or trajo and not antes):
            self.sitemap_url = r.url_final  # el primero que trae direcciones; si ninguno trae, el primero que existe
        return trajo

    def _parece_producto(self, url: str, estricto: bool = True) -> bool:
        if not pg.mismo_sitio(url, self.base):
            return False
        partes = urlsplit(url)
        if partes.path in ("", "/") or PATRON_NO_PRODUCTO.search(partes.path) or NO_HTML.search(partes.path):
            return False
        if self.prefijo and not partes.path.lower().startswith(self.prefijo + "/"):
            return False  # marcas globales: solo fichas del país que se escaneó
        if not estricto:
            return True
        return not partes.query and bool(PATRON_PRODUCTO.search(partes.path))

    def _es_inicio(self, url: str) -> bool:
        """La dirección terminó en el inicio: así responden muchas tiendas cuando el producto ya no existe."""
        ruta = urlsplit(url).path.rstrip("/").lower()
        return ruta in ("", self.prefijo, urlsplit(self.inicio.url_final).path.rstrip("/").lower())

    def _descubrir_productos(self) -> None:
        candidatos: list[tuple[str, bool]] = []
        if self.productos_dados:
            candidatos = [(u, True) for u in self.productos_dados]
        else:
            candidatos += [(u, True) for u in self.urls_producto_sitemap if self._parece_producto(u, False)]
            candidatos += [(u, True) for u, _ in self.urls_sitemap if self._parece_producto(u)]
            enlaces = pg.enlaces(self.sopa_inicio, self.inicio.url_final)
            candidatos += [(u, True) for u, _ in enlaces if self._parece_producto(u)]
            if not candidatos:  # último recurso: solo se aceptan si la página trae señales de producto
                del_sitemap = [u for u, _ in self.urls_sitemap if self._parece_producto(u, False)]
                del_inicio = [u for u, _ in enlaces if self._parece_producto(u, False)]
                quiza = [u for u in del_sitemap + del_inicio if PATRON_QUIZA_PRODUCTO.search(urlsplit(u).path)]
                n = self.max_productos
                candidatos = [(u, False) for u in _repartir(quiza, n) + _repartir(_con_pinta_de_ficha(del_sitemap), n)
                              + _repartir(del_inicio, 2 * n)]
        unicos: list[tuple[str, bool]] = []
        vistos: set[str] = set()
        for u, confiable in candidatos:
            if u not in vistos:
                vistos.add(u)
                unicos.append((u, confiable))
        muestra = unicos if self.productos_dados else _repartir(unicos, self.max_productos * 3)
        reserva: list[_Pagina] = []
        listados: list[str] = []
        releidas = 0
        for k, (u, confiable) in enumerate(muestra):
            if len(self.paginas) >= self.max_productos:
                break
            if self.paginas and self._quedan() <= min(RESERVA, self.cli.max_peticiones // 3):
                break  # las fichas que faltan no valen dejar sin revisar políticas, carrito y perfil de compra
            self._aviso("entrar", f"Leyendo fichas de producto ({len(self.paginas) + 1} de {self.max_productos})",
                        0.2 + 0.2 * min(1.0, k / max(1, len(muestra))))
            r = self.cli.obtener(u)
            if not r.leible:
                if r.bloqueada:
                    self.errores.append(f"La ficha {u} no se pudo leer (respuesta {r.estado}).")
                continue
            pagina = _Pagina.desde(r)
            if pagina.vacia and releidas < 2 and self._quedan() > RESERVA:
                releidas += 1  # VTEX a veces manda la ficha sin nada: se pide otra vez antes de calificarla así
                otra = self.cli.obtener(u, usar_cache=False)
                if otra.leible:
                    r, pagina = otra, _Pagina.desde(otra)
            if r.recortada and not pagina.tiene_schema:
                self.errores.append(f"La ficha {u} pesa más de {self.cli.max_bytes // 1_000_000} MB y solo leí el principio: si sus "
                                    "datos estructurados vienen al final, no los vi.")
            if self.productos_dados:  # las escogió una persona
                self.paginas.append(pagina)
            elif self._es_inicio(pagina.url) or pagina.dada_de_baja:
                continue
            elif pagina.es_listado:
                listados.append(pagina.url)
            elif pagina.tiene_senales:
                self.paginas.append(pagina)
            elif confiable:
                reserva.append(pagina)
        vacias = sum(p.vacia for p in reserva)
        if self.paginas and vacias:
            self.errores.append("Una de tus fichas llegó vacía en este escaneo; no la conté." if vacias == 1 else
                                f"{vacias} de tus fichas llegaron vacías en este escaneo; no las conté.")
        if not self.paginas:
            # Ninguna trae señales de producto, pero el sitio dice que son fichas: se califican así, vacías como están.
            self.paginas = reserva[:self.max_productos]
        if listados and len(self.paginas) < self.max_productos:
            self.errores.append(f"Una página que iba a revisar como ficha parece una categoría o un listado: {listados[0]}. "
                                "No la conté.")
        if not self.paginas:
            self.errores.append("No identifiqué páginas de producto. Puedes indicarlas a mano con --producto.")

    # ------------------------------------------------------------ pilar 1: acceso

    def _revisar_robots(self) -> None:
        r = self.resp_robots
        nombre = "robots.txt legible"
        if self.robots_estado == "ok":
            self._agregar("A1", "acceso", nombre, 2, "ok", 1, "Tu robots.txt existe y se puede leer.")
        elif self.robots_estado == "no_existe":
            if r.leible:
                hallazgo = "En /robots.txt tu sitio devuelve una página web, no un archivo de reglas. Los bots entienden que " \
                           "pueden entrar a todo."
            elif r.estado in (401, 403, 429):
                hallazgo = (f"Tu servidor respondió {r.estado} al pedir /robots.txt. Los rastreadores lo toman como si no hubiera "
                            "reglas y entran a todo.")
            else:
                hallazgo = f"No encontré robots.txt (respuesta {r.estado}). Los bots entienden que pueden entrar a todo."
            self._agregar("A1", "acceso", nombre, 2, "ok", 1, hallazgo,
                          "Publica un robots.txt sencillo que permita a los bots de búsqueda e indique tu sitemap.",
                          "bajo", "bajo")
        elif self.robots_estado == "error_servidor":
            self._agregar("A1", "acceso", nombre, 2, "falla", 0,
                          f"Tu robots.txt responde con error del servidor ({r.estado}). Los rastreadores lo "
                          "interpretan como «no entrar a ninguna página».",
                          "Corrige el error para que /robots.txt responda 200 (o 404 si no quieres tenerlo).",
                          "alto", "bajo")
        else:
            self._agregar("A1", "acceso", nombre, 2, "no_evaluado", 0,
                          "Tu firewall respondió con un reto en lugar del archivo robots.txt; los bots de IA ven lo mismo. Deja "
                          "pasar /robots.txt sin reto." if r.es_reto else f"No pude leer tu robots.txt ({r.error or r.estado}).")

        ruta_producto = self._ruta_de_ficha()
        ruta_inicio = self._ruta_de_inicio()
        for token, empresa, uso, critico in BOTS:
            if self.robots_estado == "error_servidor":
                en_inicio, en_producto = False, (False if ruta_producto else None)
            elif self.robots is None:
                en_inicio = en_producto = None
            else:
                en_inicio = self.robots.permite(token, "/") and self.robots.permite(token, ruta_inicio)
                en_producto = self.robots.permite(token, ruta_producto) if ruta_producto else None
            self.bots.append(Bot(token, empresa, uso, critico, token in ENTRENAMIENTO, en_inicio, en_producto))

    def _ruta_de_inicio(self) -> str:
        """La ruta donde de verdad vive el inicio (/us/es/). Una página de acceso no cuenta: se bloquea a propósito."""
        ruta = urlsplit(self.inicio.url_final).path or "/"
        # /on/demandware.store/… es la dirección interna de Salesforce: ahí caen los saltos de sesión, no los visitantes.
        return "/" if ACCESO.search(ruta) or ruta.startswith("/on/demandware") else ruta

    def _ruta_de_ficha(self) -> str | None:
        """La dirección canónica de la primera ficha. Las variantes con filtros (?size=) suelen bloquearse a propósito."""
        if not self.paginas:
            return None
        pagina = self.paginas[0]
        try:
            canonica = urljoin(pagina.url, pagina.meta.get("canonical") or pagina.url)
        except ValueError:
            canonica = pagina.url
        buena = pg.mismo_sitio(canonica, self.base) and not self._es_inicio(canonica)
        return urlsplit(canonica if buena else pagina.url).path

    def _aviso_ambiguo(self) -> str:
        """Un Crawl-delay entre dos User-agent: no todos los lectores juntan sus reglas igual."""
        vigilados = {t.lower(): t for t, *_ in BOTS}
        for uno, otro in (self.robots.ambiguos if self.robots else []):
            reglas = self.robots.reglas_para(uno)
            if uno.lower() in vigilados and any(tipo == "disallow" and patron for tipo, patron in reglas):
                return (" Ojo: tu robots.txt es ambiguo: una línea Crawl-delay entre dos User-agent hace que algunos lectores le "
                        f"apliquen a {vigilados[uno.lower()]} las reglas de {_corto(otro, 30)}. Pon las reglas de cada uno justo "
                        "debajo de su nombre.")
        return ""

    def _revisar_bots_robots(self) -> None:
        nombre = "Bots de búsqueda de IA permitidos"
        evaluables = [b for b in self.bots if not b.entrenamiento and b.robots_inicio is not None]
        if not evaluables:
            self._agregar("A2", "acceso", nombre, 10, "no_evaluado", 0, "No pude leer las reglas de robots.txt.")
        else:
            def peso(b: Bot) -> int:
                return 2 if b.critico else 1

            def libre(b: Bot) -> bool:
                return bool(b.robots_inicio) and b.robots_producto is not False

            bloqueados = [b for b in evaluables if not libre(b)]
            fraccion = sum(peso(b) for b in evaluables if libre(b)) / sum(peso(b) for b in evaluables)
            if self.robots_estado == "error_servidor":
                self._agregar("A2", "acceso", nombre, 10, "falla", fraccion,
                              f"Tu robots.txt respondió con error {self.resp_robots.estado} las dos veces que lo pedí. "
                              "Mientras pase, los rastreadores no entran a ninguna página de tu tienda.",
                              "Corrige el error de /robots.txt; las reglas para cada bot se revisan cuando ya se pueda leer.",
                              "alto", "bajo")
            elif not bloqueados:
                self._agregar("A2", "acceso", nombre, 10, "ok", 1,
                              "Tu robots.txt deja entrar a los bots de búsqueda y a los que visitan por encargo del usuario."
                              + self._aviso_ambiguo())
            else:
                detalle = ", ".join(
                    f"{b.token}{' (solo en fichas de producto)' if b.robots_inicio else ''}" for b in bloqueados)
                estado = "falla" if any(b.critico for b in bloqueados) else "parcial"
                ruta = self._ruta_de_inicio()
                solo_inicio = [b.token for b in bloqueados if not b.robots_inicio and self.robots.permite(b.token, "/")]
                porque = ""
                if solo_inicio:
                    regla = self.robots.regla(solo_inicio[0], ruta)
                    porque = (f" Tu página de inicio {ruta} está prohibida para {_enumerar(solo_inicio)} por la regla "
                              f"Disallow: {_corto(regla[1])}.")
                self._agregar(
                    "A2", "acceso", nombre, 10, estado, fraccion,
                    f"Tu robots.txt bloquea a: {detalle}.{porque}{self._aviso_ambiguo()}",
                    "Permite en robots.txt a los bots de búsqueda (OAI-SearchBot, PerplexityBot, Claude-SearchBot, "
                    "Googlebot, Bingbot) y a los que entran por encargo del usuario (ChatGPT-User, Perplexity-User, "
                    "Claude-User). Bloquear solo a los de entrenamiento (GPTBot, ClaudeBot) es una decisión válida "
                    "y no te saca de esas búsquedas.", "alto", "bajo")

        if self.robots is not None:
            de_entrenamiento = [b.token for b in self.bots if b.entrenamiento and b.robots_inicio is False]
            if de_entrenamiento:
                texto = (f"Bloqueas a bots de entrenamiento de modelos: {', '.join(de_entrenamiento)}. Es una "
                         "decisión de negocio válida y no afecta tu puntaje.")
            else:
                texto = "No bloqueas a bots de entrenamiento de modelos. Es decisión de negocio; no afecta tu puntaje."
        else:
            texto = ("No pude leer tu robots.txt, así que no sé si bloqueas a los bots de entrenamiento. No afecta tu puntaje.")
        self._agregar("A4", "acceso", "Bots de entrenamiento", 0, "info", 0, texto)

    def _revisar_agentes_en_vivo(self) -> None:
        nombre = "Tu sitio deja entrar a agentes que se identifican"
        if not self.inicio_legible:
            hallazgo, recomendacion = self._por_que_no_abrio()
            self._agregar("A3", "acceso", nombre, 11, "falla", 0, hallazgo, recomendacion, "alto", "medio")
            return
        if not self.probar_agentes:
            self._agregar("A3", "acceso", nombre, 11, "no_evaluado", 0, "La prueba en vivo se desactivó.")
            return

        objetivos = [("inicio", self.inicio.url_final, self.inicio, list(UA_AGENTES))]
        if self.paginas:
            objetivos.append(("ficha de producto", self.paginas[0].url, self.paginas[0].resp,
                              ["ChatGPT-User", "PerplexityBot"]))
        pruebas: list[tuple[str, str, str, int | None]] = []
        total = sum(len(t) for _, _, _, t in objetivos)
        for donde, url, base, tokens in objetivos:
            for token in tokens:
                self._aviso("entrar", f"Tocando la puerta como {token}", 0.42 + 0.16 * len(pruebas) / max(1, total))
                r = self.cli.obtener(url, ua=UA_AGENTES[token])
                pruebas.append((donde, token, _clasificar(r, base), r.estado))

        gravedad = {"bloqueado": 4, "reto": 3, "recortada": 2, "error": 1, "ok": 0}
        for bot in self.bots:
            clases = [c for _, t, c, _ in pruebas if t == bot.token]
            if clases:
                bot.en_vivo = max(clases, key=lambda c: gravedad[c])

        validas = [p for p in pruebas if p[2] != "error"]
        if not validas:
            self._agregar("A3", "acceso", nombre, 11, "no_evaluado", 0, "Las pruebas con agentes no obtuvieron respuesta.")
            return
        buenas = [p for p in validas if p[2] == "ok"]
        fraccion = len(buenas) / len(validas)
        tokens = ", ".join(UA_AGENTES)
        if fraccion == 1:
            self._agregar("A3", "acceso", nombre, 11, "ok", 1,
                          f"Tu sitio responde igual a una visita normal que a agentes que se identifican ({tokens}).")
            return
        # Agrupa por resultado: «bloquea a X y Y (403); deja pasar a Z».
        peor: dict[str, tuple[str, int | None]] = {}
        for _, token, clase, estado in validas:
            if token not in peor or gravedad[clase] > gravedad[peor[token][0]]:
                peor[token] = (clase, estado)
        verbos = {"bloqueado": "bloquea a", "reto": "le pone un reto o captcha a",
                  "recortada": "le da una versión recortada a", "ok": "deja pasar a"}
        partes = []
        for clase in ("bloqueado", "reto", "recortada", "ok"):
            tokens_clase = [t for t, (c, _) in peor.items() if c == clase]
            if not tokens_clase:
                continue
            codigos = sorted({str(e) for t, (c, e) in peor.items() if c == clase and e and clase == "bloqueado"})
            lista = _enumerar(tokens_clase) + (f" ({', '.join(codigos)})" if codigos else "")
            partes.append(f"{verbos[clase]} {lista}")
        self._agregar(
            "A3", "acceso", nombre, 11, "falla" if fraccion <= 0.5 else "parcial", fraccion,
            f"Cuando la visita se identifica como agente de IA, tu sitio responde distinto: {'; '.join(partes)}. "
            "Una visita normal sí entra.",
            "Revisa las reglas de tu firewall o CDN (Cloudflare, Akamai, Imperva, etc.): varias traen el bloqueo "
            "de bots de IA activado de fábrica. Deja pasar a los agentes verificados en lugar de bloquear por "
            "nombre. Ojo: esta prueba manda el nombre del agente desde nuestro servidor; si tu firewall valida la "
            "IP real de cada agente, confirma en sus registros qué pasa con el tráfico verdadero.",
            "alto", "bajo")

    @property
    def inicio_bloqueado(self) -> bool:
        """El inicio existe, pero no deja pasar a visitas automáticas (a diferencia de una tienda pausada o caída)."""
        estado = self.inicio.estado or 0
        return self.inicio.es_reto or estado not in (402, 404, 410) and estado < 500

    def _por_que_no_abrio(self) -> tuple[str, str]:
        """(hallazgo, recomendación) según lo que respondió el inicio."""
        estado = self.inicio.estado or 0
        if WIX_SIN_SITIO.search(self.inicio.texto[:5000]):
            return (f"Tu dominio apunta a Wix pero no muestra ningún sitio publicado (error {estado}).",
                    "Publica tu sitio en Wix y conéctale este dominio, o escanea la dirección donde sí está tu tienda.")
        if estado == 503 and not self.inicio.es_reto and re.search(r"mantenimiento|maintenance", self.inicio.texto, re.I):
            return ("Tu tienda está en modo mantenimiento (503); los agentes ven el sitio cerrado.",
                    "Quita el modo mantenimiento cuando termines y vuelve a escanear.")
        if self.inicio_bloqueado:
            motivo = "un reto o captcha" if self.inicio.es_reto else self.inicio.error or f"respuesta {estado}"
            return (f"No pude leer tu página de inicio ni como visita normal ({motivo}). Si tu firewall frena las "
                    "visitas automatizadas, muchos agentes de IA se topan con lo mismo.",
                    "Revisa con tu proveedor de CDN o firewall las reglas para bots y agentes; deja pasar a los "
                    "agentes verificados en lugar de bloquear todo lo automatizado.")
        if estado == 402 and self.plataforma == "Shopify":
            return ("Tu tienda respondió que está pausada o con el plan sin pagar (código 402). Hoy ni tus clientes ni "
                    "los agentes pueden verla.", "Reactiva tu plan en Shopify y vuelve a escanear.")
        if estado == 402:
            return ("Tu tienda respondió con un código de pago pendiente (402): puede estar pausada o con el plan sin "
                    "pagar. Así, ni tus clientes ni los agentes pueden verla.",
                    "Revisa el estado de tu plan con tu plataforma o proveedor de hosting y vuelve a escanear.")
        if estado in (404, 410):
            return (f"En esta dirección no hay una tienda publicada (código {estado}). Revisa que esté bien escrita.",
                    "Escanea la dirección que aparece en tu navegador cuando abres tu tienda.")
        return (f"Tu servidor respondió con error (código {estado}) al abrir el inicio. Vuelve a escanear en unos "
                "minutos; si sigue igual, avísale a tu proveedor.",
                "Pide a tu proveedor de hosting que revise por qué falla la página de inicio.")

    def _revisar_https_velocidad(self) -> None:
        if not self.inicio_legible:
            self._agregar("A5", "acceso", "HTTPS y tiempo de respuesta", 3, "no_evaluado", 0,
                          "No se pudo medir porque la página de inicio no se dejó leer.")
            return
        partes = urlsplit(self.inicio.url_final)
        local = partes.hostname in ("127.0.0.1", "localhost")
        https = partes.scheme == "https" or local
        segundos = round(self.inicio.segundos, 2)  # se califica el mismo número que se muestra
        velocidad = 1.0 if segundos <= 2.5 else 0.5 if segundos <= 5 else 0.0
        fraccion = (0.5 if https else 0.0) + 0.5 * velocidad
        estado = "ok" if fraccion == 1 else "falla" if fraccion == 0 else "parcial"
        consejos = []
        if not https:
            consejos.append(f"Tu tienda no abre con HTTPS ({self.sin_https}). Pide a tu proveedor de hosting que lo "
                            "arregle y que mande de http a https." if self.sin_https else
                            "Activa HTTPS en todo el sitio y redirige http → https.")
        if velocidad < 1:
            consejos.append("Apunta a menos de 2.5 s para el HTML (caché, CDN, menos redirecciones): las "
                            "respuestas lentas hacen más probable que un agente o rastreador se rinda.")
        if local:
            hallazgo = f"Sitio local de prueba: el HTML de inicio tardó {segundos:.1f} s en llegar."
        else:
            hallazgo = (f"Tu página de inicio {'usa' if https else 'no usa'} HTTPS y su HTML tardó "
                        f"{segundos:.2f} s en llegar" + ("." if velocidad == 1 else "; la meta es 2.5 s o menos."))
        self._agregar("A5", "acceso", "HTTPS y tiempo de respuesta", 3, estado, fraccion, hallazgo,
                      " ".join(consejos), "medio", "medio")

    # ------------------------------------------------------------ pilar 2: catálogo



    def _revisar_sitemap(self) -> None:
        if not self.sitemap_url:
            self._agregar("B1", "catalogo", "Sitemap disponible y sano", 4, "falla", 0,
                          (f"Tu robots.txt anuncia un sitemap en {_corto(self.anunciados_rotos[0][0], 120)}, pero esa dirección "
                           f"{self.anunciados_rotos[0][1]}. Tampoco lo encontré en /sitemap.xml." if self.anunciados_rotos else
                           "No encontré sitemap (ni declarado en robots.txt ni en /sitemap.xml)."),
                          "Publica un sitemap con todas tus fichas de producto y decláralo en robots.txt. Es la "
                          "forma más barata de que rastreadores y agentes encuentren todo tu catálogo.",
                          "medio", "bajo")
            self._agregar("B2", "catalogo", "Sitemap actualizado", 4, "no_evaluado", 0, "No hay sitemap que revisar.")
            return
        urls = [u for u, _ in self.urls_sitemap]
        if not urls and self.hijos_rotos and not any(self.hijos_rotos):
            for id_ in ("B1", "B2"):
                self._no_evaluada(id_, f"Encontré tu sitemap en {self.sitemap_url}, pero no alcancé a leer los archivos a "
                                       "los que apunta (no cuenta en tu puntaje).")
            return
        if not urls:
            codigos = sorted({str(c) for c in self.hijos_rotos if c and c >= 400})
            motivo = (f"los sitemaps a los que apunta responden con error ({', '.join(codigos)})" if codigos else
                      "los sitemaps a los que apunta no traen direcciones" if self.hijos_rotos else "está vacío")
            self._agregar("B1", "catalogo", "Sitemap disponible y sano", 4, "parcial", 0.4,
                          f"Encontré tu sitemap en {self.sitemap_url}, pero no pude leer ninguna página de él: {motivo}.",
                          "Revisa que tu sitemap traiga las direcciones de tus fichas de producto y que se genere solo. "
                          "Uno vacío no le dice nada a un rastreador.", "medio", "bajo")
            self._no_evaluada("B2", "Tu sitemap no trae páginas que revisar.")
            return
        ajenas = [u for u in urls if not pg.mismo_sitio(u, self.base)]
        probadas, rotas = 0, []
        for u in _repartir([u for u in urls if pg.mismo_sitio(u, self.base)], 3):
            r = self.cli.obtener(u)
            probadas += r.estado is not None
            if r.estado in (404, 410):
                rotas.append(str(r.estado))
        fraccion = 0.6 + (0.4 if not rotas else 0.0)
        if urls and len(ajenas) / len(urls) > 0.2:
            fraccion -= 0.2
        donde = urlsplit(self.sitemap_url)
        anfitriones = sorted({urlsplit(u).hostname or "" for u in ajenas})
        if not pg.mismo_sitio(self.sitemap_url, self.base) and len(ajenas) == len(urls):
            hallazgo = (f"Tu robots.txt anuncia el sitemap de {donde.hostname}, que es otro dominio. Un agente que lo siga verá el "
                        "catálogo de esa tienda, no el tuyo. Publica el sitemap de esta tienda.")
        elif len(ajenas) == len(urls):
            de_pruebas = re.search(r"\.(test|local|localhost)$|(^|[.-])(test|dev|staging|pruebas|qa|localhost)([.-]|$)", anfitriones[0])
            hallazgo = (f"Encontré tu sitemap en {donde.path}, pero " + ("su única dirección apunta" if len(urls) == 1 else
                        f"sus {len(urls):,} direcciones apuntan") + f" a {_enumerar(anfitriones[:3])}"
                        + (", que parece un entorno de pruebas" if de_pruebas else ", que es otro dominio")
                        + ": así no le sirve a ningún agente.")
        else:
            hallazgo = (f"Encontré tu sitemap en {donde.path} "
                        f"({'1 dirección leída' if len(urls) == 1 else f'{len(urls):,} direcciones leídas'}).")
        if rotas:
            hallazgo += f" {len(rotas)} de {probadas} direcciones que probé ya no existen ({' y '.join(sorted(set(rotas)))})."
        elif probadas:
            hallazgo += " Las direcciones que probé responden bien."
        if ajenas and len(ajenas) < len(urls):
            hallazgo += (" 1 dirección apunta a otro dominio." if len(ajenas) == 1 else
                         f" {len(ajenas):,} direcciones apuntan a otro dominio.")
        if self.anunciados_rotos:
            rota, motivo = self.anunciados_rotos[0]
            hallazgo += (f" Tu robots.txt anuncia {_corto(rota if not pg.mismo_sitio(rota, self.base) else _ruta(rota), 120)}, que "
                         f"{motivo}: cámbialo.")
        if (not self.paginas and len(ajenas) < len(urls) and not self.urls_producto_sitemap
                and not any(self._parece_producto(u) for u in urls)):
            hallazgo += (" Ninguna parece de producto, y un agente no puede encontrar tu catálogo por ahí: agrega tus fichas al "
                         "sitemap.")
        self._agregar("B1", "catalogo", "Sitemap disponible y sano", 4, "ok" if fraccion >= 0.99 else "parcial",
                      fraccion, hallazgo,
                      "Haz que el sitemap se genere solo y quita URLs rotas o de otros dominios: un agente que se "
                      "topa con errores pierde confianza en tu catálogo.", "medio", "bajo")

        de_que, fechas = self.lastmods
        ahora = datetime.now(timezone.utc)
        creibles = [f for f in fechas if (f - ahora).days < 2]  # una fecha de 2099 no dice cuándo cambió nada
        if not creibles:
            self._agregar("B2", "catalogo", "Sitemap actualizado", 4, "parcial", 0.5,
                          "Las fechas de tu sitemap (lastmod) están en el futuro; un rastreador no las toma en cuenta." if fechas else
                          "Tu sitemap no trae fechas de actualización (lastmod).",
                          "Incluye la fecha real de última modificación en cada dirección.", "bajo", "bajo")
            return
        reciente = max(creibles)
        dias = max(0, (ahora - reciente).days)
        cuando = "hoy" if not dias else f"hace {dias} {'día' if dias == 1 else 'días'}"
        fraccion = 1.0 if dias <= 30 else 0.6 if dias <= 90 else 0.3 if dias <= 365 else 0.0
        self._agregar("B2", "catalogo", "Sitemap actualizado", 4,
                      "ok" if fraccion == 1 else "falla" if fraccion == 0 else "parcial", fraccion,
                      (f"La ficha de producto más reciente de tu sitemap es del {reciente:%d/%m/%Y} ({cuando})."
                       if de_que == "productos" else
                       f"La fecha más reciente de tu sitemap es del {reciente:%d/%m/%Y} ({cuando})."),
                      (f"Tus productos no aparecen actualizados en el sitemap desde el {reciente:%d/%m/%Y}: si cambias precios o "
                       "existencias, haz que el sitemap de productos se regenere." if de_que == "productos" else
                       "Haz que el sitemap se regenere cuando cambian productos, precios o existencias."), "medio", "bajo")

    def _revisar_fichas(self) -> None:
        paginas = self.paginas
        n = len(paginas)
        if n == 0:
            for id_ in ("B3", "B4", "B5", "B6"):
                self._no_evaluada(id_, "No encontré páginas de producto para revisar.")
            return
        nombres = {id_: REVISIONES[id_][1:] for id_ in ("B3", "B4", "B5", "B6")}
        con_schema = sum(p.tiene_schema for p in paginas)
        fraccion = con_schema / n
        vacios = sum(p.schema_vacio for p in paginas)
        avisos = []
        if vacios:
            avisos.append(("Tus fichas declaran" if vacios == n else f"{vacios} de {n} declaran")
                          + " un producto en datos estructurados, pero vacío: no incluye nombre, precio ni código.")
        if any(pg.tipo_en_minusculas(p.producto) for p in paginas):
            avisos.append("El tipo de tus datos está escrito «product»; debe ser «Product», con mayúscula, para que todos "
                          "los lectores lo acepten.")
        self._agregar("B3", "catalogo", *nombres["B3"], _estado(fraccion), fraccion,
                      " ".join([f"{con_schema} de {n} fichas tienen datos estructurados de producto (schema.org) en el HTML.",
                                *avisos]),
                      "Agrega JSON-LD de tipo Product en cada ficha, generado en el servidor (no con JavaScript). "
                      "Es lo primero que leen los agentes para entender qué vendes.", "alto", "medio")

        valores, faltan = [], {"precio": 0, "moneda": 0, "disponibilidad": 0}
        for p in paginas:
            campos = {"precio": p.precio, "moneda": p.moneda, "disponibilidad": p.disponibilidad}
            for clave, valor in campos.items():
                faltan[clave] += not valor
            valores.append(1.0 if all(campos.values()) else 0.5 if campos["precio"] else 0.0)
        fraccion = sum(valores) / n
        completas = sum(v == 1.0 for v in valores)
        detalle = ", ".join(f"{k} en {v}" for k, v in faltan.items() if v)
        self._agregar("B4", "catalogo", *nombres["B4"], _estado(fraccion), fraccion,
                      " ".join([f"{completas} de {n} fichas declaran precio, moneda y disponibilidad.",
                                *([f"Falta {detalle} de {n}."] if detalle else []), *self._avisos_de_precio()]),
                      "Incluye en el schema de cada producto la oferta completa: price, priceCurrency (MXN) y "
                      "availability (InStock/OutOfStock), sincronizados con tu inventario.", "alto", "medio")

        valores = [(0.5 if p.tiene_gtin else 0.3 if p.tiene_sku else 0.0) + (0.5 if p.tiene_marca else 0.0)
                   for p in paginas]
        fraccion = sum(valores) / n
        codigos = sum(p.tiene_gtin or p.tiene_sku for p in paginas)
        gtins = sum(p.tiene_gtin for p in paginas)
        marcas = sum(p.tiene_marca for p in paginas)
        falso = next((p.gtin_falso for p in paginas if p.gtin_falso), None)
        aviso = ""
        if falso and re.fullmatch(r"0*\d{1,7}", falso.strip()):
            aviso = (f" Tu plataforma está publicando el número interno del producto como código de barras («{falso}»). Un "
                     "agente no puede usarlo para comparar tu producto con el de otra tienda.")
        elif falso:
            aviso = (f" El código de barras «{_corto(falso, 30)}» no es válido (no pasa el dígito verificador): lo conté como "
                     "código interno.")
        elif any(p.gtin and pg.es_de_uso_interno(p.gtin) for p in paginas):
            aviso = " Tu código parece de uso interno (empieza con 2); usa el EAN o UPC del fabricante."
        self._agregar("B5", "catalogo", *nombres["B5"], _estado(fraccion), fraccion,
                      f"Código de producto en {codigos} de {n} fichas (GTIN en {gtins}); marca en {marcas} de {n}." + aviso,
                      "Agrega GTIN (código de barras) y marca a cada producto: así un agente confirma que dos "
                      "tiendas venden lo mismo y compara precios.", "medio", "medio")

        con_nombre = con_precio = con_texto = 0
        valores, distintos, no_vistos = [], [], []
        for p in paginas:
            nombre_ok = pg.nombre_en_texto(p.nombre, p.texto, p.meta["h1"])
            if not nombre_ok and p.nombre and p.tiene_schema and pg.nombre_en_texto(p.meta["h1"], p.texto):
                distintos.append((p.nombre, p.meta["h1"]))
            precio_ok = (pg.precio_en_texto(p.precio, p.texto) if p.precio
                         else pg.precio_junto_al_nombre([p.nombre, p.meta["h1"]], p.texto))
            if p.precio and not precio_ok:
                no_vistos.append(p.precio)
            texto_ok = len(p.texto.split()) >= 80
            con_nombre += nombre_ok
            con_precio += precio_ok
            con_texto += texto_ok
            valores.append(0.4 * nombre_ok + 0.4 * precio_ok + 0.2 * texto_ok)
        fraccion = sum(valores) / n
        self._agregar("B6", "catalogo", *nombres["B6"], _estado(fraccion), fraccion,
                      f"Sin ejecutar JavaScript, el nombre aparece en {con_nombre} de {n} fichas, el precio en "
                      f"{con_precio} de {n} y {con_texto} de {n} tienen al menos 80 palabras de texto en el HTML."
                      + (f" No encontré el precio {_monto(no_vistos[0])} en el texto de "
                         f"{'la ficha' if n == 1 else 'una de las fichas'}." if no_vistos else "")
                      + (f" En {len(distintos)} de {n} el nombre de tus datos estructurados («{_corto(distintos[0][0])}») no "
                         f"coincide con el título visible («{_corto(distintos[0][1])}»): usa el mismo en los dos lados."
                         if distintos else ""),
                      "Haz que nombre, precio y descripción vengan en el HTML inicial. Muchos agentes y rastreadores no "
                      "ejecutan JavaScript.",
                      "alto", "alto")

    def _avisos_de_precio(self) -> list[str]:
        """Por qué falta el precio, o por qué el que hay no sirve."""
        avisos, n = [], len(self.paginas)
        ceros = [p for p in self.paginas if p.precio_cero]
        if ceros:
            moneda = f"{_corto(ceros[0].moneda, 5)} " if ceros[0].moneda else "$"
            avisos.append(f"En {len(ceros)} de {n} el precio publicado es 0 ({moneda}0.00); un agente lo leerá como gratis o "
                          "como precio inválido. Publica el precio real o marca el producto como no disponible.")
        for p in self.paginas:
            if p.ajeno and p.precio and not pg.mismo_nombre(p.nombre, p.meta["h1"]):
                avisos.append(f"Leí el precio de «{_corto(p.nombre)}» en la ficha de «{_corto(p.meta['h1'])}»: es el único "
                              "producto marcado en la página y está en una lista.")
                break
        mal = next((p.clave_mal_escrita for p in self.paginas if p.clave_mal_escrita), None)
        if mal:
            avisos.append(f"El dato está escrito como {mal[0]}; debe ser {mal[1]}, con esas mayúsculas.")
        otra = next((str(p.moneda) for p in self.paginas if p.precio and p.moneda and str(p.moneda).strip().upper() != "MXN"), "")
        if otra and (urlsplit(self.base).hostname or "").endswith(".mx"):
            avisos.append(f"La moneda que declaras es {_corto(otra, 10)}: si cobras en pesos, debe ser MXN.")
        return avisos

    def _revisar_envios_schema(self) -> None:
        nodos = self.nodos_inicio + [n for p in self.paginas for n in p.nodos]
        envio = any("shippingDetails" in n or "hasShippingService" in n
                    or "offershippingdetails" in pg.tipos(n) for n in nodos)
        devoluciones = any("hasMerchantReturnPolicy" in n or "merchantreturnpolicy" in pg.tipos(n) for n in nodos)
        fraccion = 0.5 * envio + 0.5 * devoluciones
        self._agregar("B7", "catalogo", "Envíos y devoluciones en datos estructurados", 4, _estado(fraccion), fraccion,
                      f"Envíos en el schema: {'sí' if envio else 'no'}. Política de devoluciones en el schema: "
                      f"{'sí' if devoluciones else 'no'}.",
                      "Declara costos y tiempos de envío (shippingDetails) y tu política de devoluciones "
                      "(hasMerchantReturnPolicy), por producto o a nivel empresa. Así un agente calcula el costo "
                      "total y le explica las condiciones al cliente.", "medio", "medio")

    # ------------------------------------------------------------ pilar 3: confianza

    def _enlaces_de_politica(self, patron: re.Pattern) -> list[str]:
        """Los enlaces que parecen llevar a una política, del más claro al más dudoso."""
        fuentes = [(self.sopa_inicio, self.inicio.url_final)] + [(p.sopa, p.url) for p in self.paginas[:1]]
        hallados: dict[str, int] = {}
        for s, base in fuentes:
            for href, texto in pg.enlaces(s, base):
                if not pg.mismo_sitio(href, self.base):
                    continue
                ruta = urlsplit(href).path
                lo_dice_la_ruta = patron.search(ruta)
                lo_dice_el_texto = len(texto) <= 40 and patron.search(texto)
                # Primero las rutas de política (/policies/…, /politica-de-envios); luego las que nombran el tema; al
                # final, las que solo lo dicen en el texto. Un banner de «envío gratis» suele llevar a una colección.
                if (lo_dice_la_ruta and POLITICA_CLARA.search(ruta)
                        or RUTA_POLITICA.search(ruta) and (lo_dice_la_ruta or lo_dice_el_texto)):
                    prioridad = 0 if lo_dice_la_ruta else 1
                elif re.search(r"\.pdf$", ruta, re.I) and (lo_dice_la_ruta or lo_dice_el_texto):
                    prioridad = 3
                elif (self._es_inicio(href) or RUTA_NO_POLITICA.search(ruta) or NO_HTML.search(ruta)
                      or VOLVER_A_LA_TIENDA.search(texto)):
                    continue
                elif lo_dice_la_ruta:
                    prioridad = 1
                elif lo_dice_el_texto:
                    prioridad = 2
                else:
                    continue
                hallados[href] = min(prioridad, hallados.get(href, prioridad))
        return sorted(hallados, key=hallados.get)

    def _revisar_politica(self, etiqueta: str, patron: re.Pattern) -> tuple[float | None, str]:
        """(fracción de 0 a 1, qué encontré). La fracción es None si el escáner no alcanzó a revisarla."""
        pendiente: tuple[float | None, str] | None = None
        for url in self._enlaces_de_politica(patron)[:2]:
            r = self._pedir(url)
            donde = urlsplit(url).path
            if r.leible and (donde.lower().endswith(".pdf") or "application/pdf" in r.encabezados.get("content-type", "").lower()):
                pendiente = pendiente or (0.5, f"tu política de {etiqueta} está en PDF ({donde}); publícala también como página "
                                               "para que cualquier agente la lea")
            elif r.leible:
                if self._es_inicio(r.url_final):  # el enlace existe, pero te regresa al inicio: no hay política ahí
                    continue
                palabras = len(pg.texto_visible(r.texto).split())
                propias = len(pg.texto_propio(r.texto).split())
                if palabras >= 100 and propias >= PALABRAS_PROPIAS:
                    return 1.0, f"tu política de {etiqueta} ({donde}) se lee sin problema"
                pendiente = pendiente or (0.5, f"tu página de {etiqueta} ({donde}) casi no tiene texto sin JavaScript "
                                               f"({_palabras(palabras)})" if palabras < 100 else
                                               f"tu página de {etiqueta} ({donde}) casi no tiene texto fuera del menú y el pie "
                                               f"({_palabras(propias)})")
            elif r.estado is None:
                pendiente = pendiente or (None, f"no alcancé a leer tu página de {etiqueta} en este escaneo")
            elif r.bloqueada:
                motivo = "pide resolver un reto o captcha" if r.es_reto else f"respuesta {r.estado} de tu firewall"
                pendiente = pendiente or (0.0, f"no pude leer tu página de {etiqueta} ({donde}, {motivo}); revisa que no "
                                               "bloquee a visitantes automáticos")
            else:
                pendiente = pendiente or (0.0, f"tu página de {etiqueta} ({donde}) respondió con error {r.estado}")
        if pendiente:
            return pendiente
        ruta = POLITICAS_SHOPIFY[etiqueta]
        if self.plataforma == "Shopify":
            r = self._pedir(self.base + ruta)
            palabras = len(pg.texto_visible(r.texto).split()) if r.leible and not r.redirecciones else 0
            if palabras >= 100:
                return 0.0, (f"tu política de {etiqueta} existe ({ruta}, {palabras:,} palabras), pero ni tu inicio ni tus "
                             "fichas la enlazan en el HTML: un agente que no adivine la dirección no la encontrará")
        return 0.0, f"no encontré enlace a tu política de {etiqueta}"

    def _revisar_politicas(self) -> None:
        resultados = [self._revisar_politica("envíos", PATRON_ENVIOS),
                      self._revisar_politica("devoluciones", PATRON_DEVOLUCIONES)]
        revisadas = [f for f, _ in resultados if f is not None]
        hallazgo = "; ".join(parte for _, parte in resultados)
        if not revisadas:
            self._no_evaluada("C1", "No alcancé a leer tus políticas en este escaneo (no cuenta en tu puntaje).")
            return
        fraccion = sum(revisadas) / len(revisadas)
        self._agregar("C1", "confianza", "Políticas de envíos y devoluciones", 7, _estado(fraccion), fraccion,
                      hallazgo[:1].upper() + hallazgo[1:] + ".",
                      "Ten páginas de envíos y de cambios o devoluciones enlazadas desde el pie de página, en texto "
                      "normal, con plazos, costos y condiciones claras. Es lo que un agente consulta antes de "
                      "recomendarte o comprarte.", "alto", "bajo")

    def _revisar_empresa(self) -> None:
        empresa = pg.empresa_jsonld(self.nodos_inicio, self.base)
        con_nombre = bool(pg.nombre_empresa(empresa))
        contacto_schema = pg.contacto_empresa(empresa)
        contacto_visible = any(pg.es_contacto(a["href"]) and a.find_parent("template") is None
                               for a in self.sopa_inicio.find_all("a", href=True))
        fraccion = 0.5 * con_nombre + 0.5 * (contacto_schema or contacto_visible)
        if empresa and not con_nombre:
            hallazgo = ("Tu inicio declara a la empresa en datos estructurados, pero ese bloque no trae el nombre. Agrégale el "
                        "nombre de tu tienda, o quita el bloque si solo es el logo.")
        elif empresa:
            hallazgo = (f"Tu inicio declara a la empresa («{_corto(pg.nombre_empresa(empresa), 50)}») en datos estructurados" + (
                " con datos de contacto." if contacto_schema else " pero sin datos de contacto."))
        else:
            hallazgo = "Tu inicio no declara a la empresa en datos estructurados (Organization)."
        if contacto_visible:
            hallazgo += " Hay teléfono, correo o WhatsApp visibles."
        elif not contacto_schema and pg.CONTACTO_EN_SCRIPT.search(self.inicio.texto):
            hallazgo += (" Tu WhatsApp o teléfono solo aparece después de ejecutar JavaScript; pon un enlace normal de teléfono "
                         "o de WhatsApp en el pie de página.")
        self._agregar("C2", "confianza", "Datos de la empresa y contacto", 4, _estado(fraccion), fraccion, hallazgo,
                      "Publica un JSON-LD Organization (u OnlineStore) en tu inicio con nombre, logo, teléfono o "
                      "WhatsApp, correo y dirección. Le da al agente evidencia de que eres un negocio real.",
                      "medio", "bajo")

    def _revisar_metadatos(self) -> None:
        if not self.paginas:
            self._no_evaluada("C3", "Sin fichas que revisar.")
        else:
            claves = ("titulo", "descripcion", "canonical", "og_imagen")
            valores = [sum(0.25 for c in claves if p.meta.get(c)) for p in self.paginas]
            fraccion = sum(valores) / len(valores)
            faltantes = {c: sum(1 for p in self.paginas if not p.meta.get(c)) for c in claves}
            nombres = {"titulo": "título", "descripcion": "descripción", "canonical": "URL canónica",
                       "og_imagen": "imagen para compartir"}
            detalle = ", ".join(f"{nombres[c]} en {v}" for c, v in faltantes.items() if v)
            solo_redes = any(p.meta["og_descripcion"] and not p.meta["descripcion"] for p in self.paginas)
            self._agregar("C3", "confianza", "Metadatos de las fichas", 3, _estado(fraccion), fraccion,
                          "Las fichas traen título, descripción, URL canónica e imagen para compartir." if not detalle
                          else f"Faltan metadatos: {detalle} de {len(self.paginas)} fichas." + (
                              " Tus fichas tienen la descripción para redes sociales, pero les falta la descripción para "
                              "buscadores. Se activa en tu complemento de SEO; no hace falta escribir textos nuevos."
                              if solo_redes else ""),
                          "Cada ficha necesita título y descripción únicos, URL canónica e imagen (og:image).",
                          "bajo", "bajo")

    def _revisar_llms(self) -> None:
        r = self.cli.obtener(self.base + "/llms.txt")
        tiene = r.leible and "<html" not in r.texto[:500].lower() and len(r.texto.strip()) > 20
        self._agregar("C4", "confianza", "Archivo llms.txt", 0, "info", 0,
                      "Tienes un llms.txt publicado." if tiene else
                      "No tienes llms.txt. Es opcional y todavía no está claro qué buscadores de IA lo usan, así "
                      "que no afecta tu puntaje.")

    # ------------------------------------------------------------ pilar 4: compra

    def _revisar_boton(self) -> None:
        if not self.paginas:
            self._no_evaluada("D3", "Sin fichas que revisar.")
        else:
            total = len(self.paginas)
            sin_boton = [p for p in self.paginas if not _tiene_boton_compra(p.sopa)]
            agotadas = sum(p.agotada for p in sin_boton)  # sin existencias es normal que no haya botón
            con_boton, n = total - len(sin_boton), total - agotadas
            if not n:
                self._no_evaluada("D3", "Las fichas que revisé están agotadas, así que no pude ver tu botón de compra (no cuenta en tu "
                                        "puntaje).")
                return
            fraccion = con_boton / n
            hallazgo = f"{con_boton} de {total} fichas traen el botón o formulario de compra en el HTML inicial"
            if agotadas:
                hallazgo += ("; 1 está agotada y no cuenta en contra" if agotadas == 1 else
                             f"; {agotadas} están agotadas y no cuentan en contra")
            self._agregar("D3", "compra", "Botón de compra en el HTML", 5, _estado(fraccion), fraccion, hallazgo + ".",
                          "El botón de «Agregar al carrito» debe existir en el HTML (un formulario con su acción), "
                          "no aparecer solo después de cargar JavaScript.", "medio", "medio")

    def _revisar_ucp(self) -> None:
        r = self._pedir(self.base + "/.well-known/ucp")
        datos = None
        if r.leible:
            try:
                datos = json.loads(r.texto.lstrip("\ufeff"))
            except (ValueError, RecursionError):
                datos = None
        nombre = "Perfil UCP con estructura básica"
        if r.estado is None or r.estado >= 500 and not r.bloqueada:
            motivo = (f"tu servidor respondió con error {r.estado}" if r.estado
                      else "no alcancé a pedirlo" if r.error in (SIN_PETICIONES, SIN_TIEMPO) else r.error)
            self._no_evaluada("D1", f"No pude revisar /.well-known/ucp en este escaneo ({motivo}). No cuenta en tu puntaje.")
            return
        if r.bloqueada:
            self._agregar("D1", "compra", nombre, 5, "no_evaluado", 0,
                          "No pude revisar /.well-known/ucp: el sitio bloqueó la lectura.")
            return

        perfil = datos.get("ucp") if isinstance(datos, dict) else None
        es_pagina = r.leible and ("<html" in r.texto[:3000].lower() or "<!doctype" in r.texto[:300].lower())
        if not isinstance(perfil, dict):
            if es_pagina:
                hallazgo = "En /.well-known/ucp tu sitio devuelve una página web, no un perfil UCP."
            elif datos is not None:
                hallazgo = "El JSON de /.well-known/ucp no incluye el objeto raíz «ucp» de un perfil UCP."
            else:
                hallazgo = "No se encontró un perfil UCP legible en /.well-known/ucp."
            self._agregar("D1", "compra", nombre, 5, "falla", 0, hallazgo,
                          "Publica un perfil UCP en /.well-known/ucp y confirma que sea accesible sin autenticación. "
                          "La presencia del archivo es solo descubrimiento: también hay que implementar los servicios "
                          "y endpoints que anuncie.", "medio", "alto")
            return

        version = perfil.get("version")
        version_valida = False
        if isinstance(version, str):
            try:
                datetime.strptime(version, "%Y-%m-%d")
                version_valida = True
            except ValueError:
                pass

        servicios = perfil.get("services")
        manejadores = perfil.get("payment_handlers")
        capacidades = perfil.get("capabilities", {})
        faltan = []
        if not version_valida:
            faltan.append("ucp.version con formato YYYY-MM-DD")
        if not isinstance(servicios, dict):
            faltan.append("ucp.services como objeto")
        if not isinstance(manejadores, dict):
            faltan.append("ucp.payment_handlers como objeto")
        if "capabilities" in perfil and not isinstance(capacidades, dict):
            faltan.append("ucp.capabilities como objeto (si se incluye)")
        if faltan:
            self._agregar(
                "D1", "compra", nombre, 5, "falla", 0,
                "El documento incluye un objeto «ucp», pero no cumple la estructura básica: falta o tiene tipo "
                "incorrecto " + "; ".join(faltan) + ".",
                "Completa el perfil con una versión fechada, el registro de servicios y el registro de manejadores "
                "de pago. Si declaras capacidades, publícalas como un objeto. Esto revisa la estructura básica, "
                "no la conformidad completa del protocolo.", "medio", "alto")
            return

        def registro_activo(registro: dict) -> bool:
            for valor in registro.values():
                if isinstance(valor, dict) and valor:
                    return True
                if isinstance(valor, list) and any(isinstance(item, dict) and item for item in valor):
                    return True
            return False

        servicios_activos = registro_activo(servicios)
        capacidades_activas = registro_activo(capacidades)
        resumen = f"versión {version}; {len(servicios)} registro(s) de servicio"
        if capacidades:
            resumen += f" y {len(capacidades)} registro(s) de capacidades"
        if manejadores:
            resumen += f"; {len(manejadores)} manejador(es) de pago"
        if not servicios_activos or not capacidades_activas:
            vacios = []
            if not servicios_activos:
                vacios.append("no anuncia servicios de comercio con entradas")
            if not capacidades_activas:
                vacios.append("no declara capacidades con entradas")
            self._agregar(
                "D1", "compra", nombre, 5, "parcial", 0.4,
                f"El perfil tiene estructura UCP básica ({resumen}), pero { ' y '.join(vacios) }.",
                "Declara al menos un servicio y una capacidad con sus versiones, especificaciones y esquemas. "
                "Después verifica que los endpoints anunciados funcionen; publicar el perfil no implementa "
                "por sí solo el checkout.", "medio", "alto")
            return

        self._agregar("D1", "compra", nombre, 5, "ok", 1,
                      f"Publicas un perfil con estructura UCP básica ({resumen}).",
                      "La presencia y estructura del perfil no sustituyen la validación de endpoints, negociación "
                      "de capacidades, pagos ni una prueba real del flujo de compra.", "bajo", "alto")

    def _rutas_de_carrito(self) -> list[str]:
        """Dónde buscar el carrito: primero donde lo pone su plataforma, luego los enlaces del inicio que sin duda llevan
        a él (por la ruta o por un texto que no dice otra cosa) y al final las rutas más comunes."""
        rutas = [self.base + ruta for ruta in RUTAS_CARRITO.get(self.plataforma or "", [])]
        for href, texto in pg.enlaces(self.sopa_inicio, self.inicio.url_final):
            ruta = urlsplit(href).path
            if (not pg.mismo_sitio(href, self.base) or self._es_inicio(href)
                    or AGREGA_AL_CARRITO.search(href)):  # abrirlo metería un producto al carrito
                continue
            if RUTA_CARRITO.search(ruta) or TEXTO_CARRITO.search(texto) and not self._parece_producto(href):
                rutas.append(href)
        return list(dict.fromkeys(rutas + [self.base + "/cart", self.base + "/carrito"]))

    def _revisar_carrito(self) -> None:
        nombre = "Carrito legible sin JavaScript"
        recomendacion = ("Haz que el carrito y sus totales se generen en el servidor, o habilita una ruta de "
                         "checkout para agentes en tu plataforma. Sin eso, un agente no puede revisar lo que "
                         "va a comprar.")
        encontrado: tuple[str, Respuesta] | None = None
        al_inicio: tuple[str, Respuesta] | None = None
        no_se_dejo: tuple[str, Respuesta] | None = None
        sin_respuesta = False
        probadas: list[str] = []
        self._aviso("comprar", "Probando si un agente puede llegar al carrito", 0.91)
        for url in self._rutas_de_carrito()[:5]:
            r = self._pedir(url)
            probadas.append(urlsplit(url).path)
            if r.estado is None:
                sin_respuesta = True
            elif r.leible and self._es_inicio(r.url_final):
                al_inicio = al_inicio or (url, r)
            elif r.leible and not _dice_que_no_existe(r) and not re.search(r"/(search|busca\w*)(/|$)", _ruta(r.url_final), re.I):
                encontrado = (url, r)
                break
            elif r.bloqueada or r.estado >= 500:
                no_se_dejo = no_se_dejo or (url, r)
        encontrado = encontrado or al_inicio or no_se_dejo
        if encontrado is None:
            if sin_respuesta:
                self._no_evaluada("D2", "No alcancé a revisar tu carrito en este escaneo (no cuenta en tu puntaje).")
                return
            self._agregar("D2", "compra", nombre, 6, "falla", 0,
                          f"No encontré tu carrito; probé {_enumerar(probadas)}.", recomendacion, "alto", "medio")
            return
        url, r = encontrado
        ruta = urlsplit(url).path or "/"
        if not r.leible:
            motivo = "reto o captcha" if r.es_reto else f"respuesta {r.estado}"
            self._agregar("D2", "compra", nombre, 6, "falla", 0, f"Tu carrito ({ruta}) no se pudo leer: {motivo}.",
                          recomendacion, "alto", "medio")
            return
        self.carrito = r
        texto = pg.texto_propio(r.texto)
        if self._es_inicio(r.url_final):
            self._agregar("D2", "compra", nombre, 6, "parcial", 0.5,
                          f"Tu carrito ({ruta}) redirige al inicio cuando está vacío.", recomendacion, "medio", "medio")
        elif ESTADO_DE_CARRITO.search(texto):
            self._agregar("D2", "compra", nombre, 6, "ok", 1, f"Tu carrito ({ruta}) se puede leer sin ejecutar JavaScript.")
        else:
            motivo = "pide activar JavaScript" if PIDE_JAVASCRIPT.search(r.texto) else "no dice si está vacío ni muestra un total"
            self._agregar("D2", "compra", nombre, 6, "falla", 0,
                          f"Tu carrito ({ruta}) abre, pero sin JavaScript {motivo}: un agente que no ejecuta JavaScript no puede "
                          "revisar lo que va a comprar.", recomendacion, "alto", "alto")

    def _revisar_captcha(self) -> None:
        lugares = [("tu inicio", self.inicio)] + [(f"la ficha {_corto(_ruta(p.url), 60)}", p.resp) for p in self.paginas]
        if self.carrito is not None:
            lugares.append((f"tu carrito ({_ruta(self.carrito.url)})", self.carrito))
        encontrados: dict[str, list[str]] = {}
        for donde, r in lugares:
            for tipo, patron in CAPTCHAS.items():
                if patron.search(r.texto):
                    invisible = tipo == "reCAPTCHA" and CAPTCHA_INVISIBLE.search(r.texto)
                    encontrados.setdefault(tipo + " invisible" * bool(invisible), []).append(donde)
        nombre = "Señales de CAPTCHA en páginas revisadas"
        if not encontrados:
            self._agregar("D4", "compra", nombre, 4, "ok", 1, "No detecté patrones conocidos de CAPTCHA en el HTML público revisado de inicio, fichas ni carrito. Esto no descarta retos que se carguen después con JavaScript o dependan de sesión.")
            return
        fichas = len(self.paginas)
        for dondes in encontrados.values():
            if fichas > 1 and sum(d.startswith("la ficha") for d in dondes) == fichas:
                dondes[:] = [d for d in dondes if not d.startswith("la ficha")] + [f"las {fichas} fichas que revisé"]
        detalle = "; ".join(f"{tipo} en {_enumerar(dondes)}" for tipo, dondes in encontrados.items())
        if all(tipo.endswith("invisible") for tipo in encontrados):
            detalle += ". Puede no afectar; pruébalo con un agente real"
        self._agregar("D4", "compra", nombre, 4, "parcial", 0.4, f"Encontré {detalle}.",
                      "Encontrar un patrón de CAPTCHA en el HTML público es una señal para revisar, no demuestra que bloquee una compra. "
                      "Confirma su comportamiento con una prueba controlada en navegador o agente; evita retos "
                      "innecesarios en carrito y checkout.", "medio", "bajo")

    def _marcar_no_evaluables(self) -> None:
        hechas = {r.id for r in self.revisiones}
        for id_, (_, _, peso) in REVISIONES.items():
            if peso and id_ not in hechas:
                self._no_evaluada(id_, "No se pudo evaluar porque el sitio no dejó leer la página de inicio."
                                  if self.inicio_bloqueado else "No se pudo evaluar porque la página de inicio no abrió.")
        self.errores.append("El sitio bloqueó la lectura automática de la página de inicio; el puntaje es parcial."
                            if self.inicio_bloqueado else
                            f"La página de inicio respondió con código {self.inicio.estado}; el puntaje es parcial.")

    # ------------------------------------------------------------ resultado

    def _armar(self) -> Resultado:
        orden = {"A": 0, "B": 1, "C": 2, "D": 3}
        self.revisiones.sort(key=lambda r: (orden[r.id[0]], r.id))
        evaluadas = [r for r in self.revisiones if r.estado not in ("info", "no_evaluado")]
        posibles = sum(r.peso for r in evaluadas)
        puntaje = round(100 * sum(r.puntos for r in evaluadas) / posibles) if posibles else 0
        total = sum(r.peso for r in self.revisiones if r.estado != "info")
        pilares: dict[str, int | None] = {}
        for clave in PILARES:
            del_pilar = [r for r in evaluadas if r.pilar == clave]
            peso = sum(r.peso for r in del_pilar)
            pilares[clave] = round(100 * sum(r.puntos for r in del_pilar) / peso) if peso else None
        cobertura = round(100 * posibles / total) if total else 0
        if self.inicio_legible and not self.paginas and puntaje > TOPE_SIN_FICHAS:
            # Sin leer ni una ficha, las revisiones del catálogo quedan fuera y el puntaje se inflaría.
            puntaje = TOPE_SIN_FICHAS
            self.errores.append("No pude leer ninguna ficha de producto: sin verlas, el puntaje no pasa de "
                                f"{TOPE_SIN_FICHAS}.")
        if cobertura < 50:
            nivel = "Diagnóstico incompleto"
            descripcion = ("Tu sitio no dejó revisar la mayor parte de los puntos de forma automática. Muchos "
                           "agentes de IA se topan con la misma barrera; hace falta una revisión manual para darte "
                           "un puntaje confiable.") if self.inicio_legible or self.inicio_bloqueado else (
                           "Tu página de inicio no abrió, así que no pudimos revisar casi nada. Vuelve a escanear cuando "
                           "tu tienda abra en el navegador.")
        else:
            nivel, descripcion = next((n, d) for minimo, n, d in NIVELES if puntaje >= minimo)
        prioridades = sorted((r for r in evaluadas if r.estado in ("falla", "parcial")),
                             key=lambda r: (-(r.peso - r.puntos), ORDEN_IMPACTO.get(r.impacto, 1)))[:3]
        return Resultado(
            url=self.url, url_final=self.inicio.url_final, nombre_tienda=self._nombre_tienda(),
            fecha=datetime.now().strftime("%d/%m/%Y %H:%M"), plataforma=self.plataforma,
            consejo_plataforma=self._consejo_plataforma(), puntaje=puntaje, nivel=nivel,
            nivel_descripcion=descripcion, pilares=pilares, cobertura=cobertura, prioridades=prioridades,
            revisiones=self.revisiones, bots=self.bots, paginas_producto=[p.url for p in self.paginas],
            errores=self.errores, peticiones=self.cli.peticiones)

    def _consejo_plataforma(self) -> str:
        if self.plataforma:
            return ("Es lo más probable, según tu robots.txt; no pude confirmarlo en tu inicio. " if self.plataforma_probable
                    else "") + consejo_para(self.plataforma)
        if not self.inicio_legible:
            motivo = "no dejó leerla" if self.inicio_bloqueado else "no respondió bien"
            return f"No pude identificar tu plataforma porque tu página de inicio {motivo} (código {self.inicio.estado})."
        if es_wordpress(self.inicio.texto, urlsplit(self.inicio.url_final).hostname or ""):
            return ("Tu sitio es WordPress sin módulo de tienda; si vendes por WhatsApp o catálogo, un agente no puede comprarte "
                    "directamente.")
        return consejo_para(None)

    def _nombre_tienda(self) -> str:
        nombre = pg.nombre_empresa(pg.empresa_jsonld(self.nodos_inicio, self.base))
        if nombre:
            return html_lib.unescape(nombre)[:80]
        if self.meta_inicio.get("og_sitio"):
            return self.meta_inicio["og_sitio"][:80]
        return (urlsplit(self.base).hostname or self.base).removeprefix("www.")


# ---------------------------------------------------------------- utilidades

_BLOQUES = {
    "url": re.compile(r"<(?:\w+:)?url\b[^>]*>(.*?)</(?:\w+:)?url>", re.S | re.I),
    "sitemap": re.compile(r"<(?:\w+:)?sitemap\b[^>]*>(.*?)</(?:\w+:)?sitemap>", re.S | re.I),
}
_LOC = re.compile(r"<(?:\w+:)?loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</(?:\w+:)?loc>", re.S | re.I)
_LASTMOD = re.compile(r"<(?:\w+:)?lastmod>\s*(.*?)\s*</(?:\w+:)?lastmod>", re.S | re.I)


def _entradas(texto: str, etiqueta: str) -> list[tuple[str, str | None]]:
    res = []
    for bloque in _BLOQUES[etiqueta].finditer(texto):
        contenido = bloque.group(1)
        loc = _LOC.search(contenido)
        if not loc:
            continue
        lastmod = _LASTMOD.search(contenido)
        res.append((html_lib.unescape(loc.group(1)).strip(), lastmod.group(1) if lastmod else None))
    return res


def _fecha(texto: str | None) -> datetime | None:
    if not texto:
        return None
    texto = texto.strip()
    if re.fullmatch(r"\d{4}(-\d{2})?", texto):  # la norma permite solo el año, o año y mes
        texto = (texto + "-01-01")[:10]
    for intento in (texto.replace("Z", "+00:00"), texto[:10]):
        try:
            fecha = datetime.fromisoformat(intento)
            return fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def prefijo_local(url: str) -> str:
    """'/mx/es' en ikea.com/mx/es/, '/mx' en zara.com/mx/, '/es_mx' en hm.com/es_mx/; '' si no hay prefijo de país."""
    partes = []
    for segmento in urlsplit(url).path.lower().split("/"):
        if not segmento:
            continue
        if re.fullmatch(r"[a-z]{2}([-_][a-z]{2})?", segmento) and len(partes) < 2:
            partes.append(segmento)
        else:
            break
    return "/" + "/".join(partes) if partes else ""


def _con_pinta_de_ficha(urls: list[str], n: int = 12) -> list[str]:
    """De un sitemap sin patrones conocidos, las URLs que más parecen ficha: slug largo con guiones o .html,
    a 2+ niveles o con números (modelo/SKU). Las categorías suelen ser cortas ("/mujer/calzado")."""
    def puntos(u: str) -> int:
        ruta = urlsplit(u).path.rstrip("/")
        ultimo = ruta.rsplit("/", 1)[-1]
        return (ultimo.count("-") * 2 + (3 if ultimo.endswith(".html") else 0)
                + (2 if re.search(r"\d{3,}", ultimo) else 0) + min(len(ultimo), 60) // 15)
    mejores = sorted(urls, key=puntos, reverse=True)
    return [u for u in mejores[: n * 4] if puntos(u) >= 6][:n]


def _repartir(elementos: list, n: int) -> list:
    if len(elementos) <= n:
        return list(elementos)
    paso = len(elementos) / n
    return [elementos[int(i * paso)] for i in range(n)]


def _enumerar(elementos: list[str]) -> str:
    if len(elementos) <= 1:
        return "".join(elementos)
    return ", ".join(elementos[:-1]) + " y " + elementos[-1]


def _monto(n: float) -> str:
    return f"{n:,.2f}".removesuffix(".00")


def _ruta(url: str) -> str:
    try:
        return urlsplit(url).path
    except ValueError:
        return url


def _palabras(n: int) -> str:
    return "1 palabra" if n == 1 else f"{n:,} palabras"


def _dice_que_no_existe(r: Respuesta) -> bool:
    """Respondió 200, pero con la página de «no encontrado»."""
    meta = pg.metadatos(pg.sopa(r.texto))
    return bool(NO_EXISTE.search(f"{meta['titulo']} | {meta['h1']}"))


def _corto(texto: str, n: int = 70) -> str:
    texto = re.sub(r"\s+", " ", html_lib.unescape(str(texto))).strip()
    return texto if len(texto) <= n else texto[:n - 1].rstrip() + "…"


def _estado(fraccion: float) -> str:
    return "ok" if fraccion >= 0.99 else "falla" if fraccion <= 0.01 else "parcial"


def _clasificar(r: Respuesta, base: Respuesta) -> str:
    if r.estado is None:
        return "error"
    if r.es_reto:
        return "reto"
    if r.estado >= 400 and r.estado == base.estado:
        return "error"  # la página falla igual para todos: no es un bloqueo al agente
    if r.estado in ESTADOS_BLOQUEO or r.estado >= 400:
        return "bloqueado"
    if base.ok and len(base.texto) > 2000 and len(r.texto) < 0.3 * len(base.texto):
        # Menos código no es menos contenido: se comparan las palabras que se ven.
        normal, agente = (len(pg.texto_visible(x.texto).split()) for x in (base, r))
        return "recortada" if normal < 50 or agente < 0.3 * normal else "ok"
    return "ok"


def _parece_sitio(r: Respuesta) -> bool:
    """La portada de una tienda lleva a otras páginas suyas. Un aviso del hosting, una dirección sin tienda o una
    página vacía, no. («?C=» son las ligas para ordenar un listado de archivos)."""
    if not r.leible:
        return False
    propias = {u for u, _ in pg.enlaces(pg.sopa(r.texto), r.url_final)
               if pg.mismo_sitio(u, r.url_final) and "?C=" not in u}
    return len(propias - {r.url_final}) >= 3


def _salto_inmediato(r: Respuesta) -> str | None:
    """A dónde manda una página puente (<meta http-equiv="refresh" content="0; url=/store">)."""
    if not r.leible or "http-equiv" not in r.texto[:20_000].lower():
        return None
    for meta in pg.sopa(r.texto[:20_000]).find_all("meta", attrs={"http-equiv": re.compile(r"^refresh$", re.I)}):
        m = re.match(r"\s*0*(?:\.0+)?\s*[;,]\s*url\s*=\s*['\"]?([^'\"]+)", meta.get("content") or "", re.I)
        if not m or meta.find_parent("noscript"):  # dentro de noscript es para otro caso
            continue
        try:
            destino = urljoin(r.url_final, m.group(1).strip())
        except ValueError:
            continue
        if destino.split("#")[0] != r.url_final and not ACCESO.search(_ruta(destino)):
            return destino
    return None


def _marcado(e) -> bool:
    for atributo in ("class", "id", "name", "data-hook"):
        valor = e.get(atributo)
        if valor and MARCA_COMPRA.search(" ".join(valor) if isinstance(valor, list) else str(valor)):
            return True
    return False


def _marca_de_compra(elemento) -> bool:
    """La marca técnica de un botón de compra (no depende del idioma), en el botón o en lo que trae adentro."""
    return any(_marcado(e) for e in [elemento, *elemento.find_all(True, limit=12)])


def _manda_un_producto(formulario) -> bool:
    """El formulario lleva un producto y cómo mandarlo (el del carrito lateral no lleva ninguno)."""
    if not (formulario.get("id") in IDS_FORM_PRODUCTO
            or any((i.get("name") or "").lower() in CAMPOS_PRODUCTO for i in formulario.find_all(["input", "select"]))):
        return False
    return any(b.name == "button" and (b.get("type") or "submit").lower() == "submit"
               or b.name == "input" and (b.get("type") or "").lower() in ("submit", "image")
               or {"a-submit", "add-to-cart"} & set(b.get("class") or [])
               for b in formulario.find_all(["button", "input", "a"]))


def _tiene_boton_compra(s) -> bool:
    for formulario in s.find_all("form"):
        accion = formulario.get("action") or ""
        if PATRON_FORM_CARRITO.search(accion):
            return True
        if PATRON_FORM_PRODUCTO.search(accion.split("?")[0].split("#")[0]) and _manda_un_producto(formulario):
            return True
    if s.find(attrs={"name": re.compile(r"^(add-to-cart|addtocart)$", re.I)}):
        return True
    for e in s.find_all(["button", "a", "input"]):
        if e.name == "input" and (e.get("type") or "").lower() not in ("submit", "button", "image"):
            continue
        texto = e.get("value", "") if e.name == "input" else e.get_text(" ", strip=True)
        if texto and PATRON_BOTON_CARRITO.search(texto):
            return True
        if e.name == "a":
            href = e.get("href") or ""
            # «Comprar ahora» en un anuncio suele llevar a una categoría: ahí no se compra nada.
            if ENLACE_AGREGA.search(href) or texto and PATRON_COMPRAR_AHORA.search(texto) and (
                    re.match(r"\s*(/?#|$|javascript:)", href, re.I)  # la sección de compra de una tienda de una página
                    or PATRON_FORM_CARRITO.search(href) or RUTA_DE_COMPRA.search(href) or _marca_de_compra(e)):
                return True
            continue
        if texto and PATRON_COMPRAR_AHORA.search(texto):
            return True
        if e.has_attr("disabled") or e.find_parent("template") is not None:
            continue
        if _marca_de_compra(e):
            return True
        if texto and PATRON_COMPRA_SUELTO.search(texto):
            formulario = e.find_parent("form")
            if (formulario is not None and _manda_un_producto(formulario)
                    or any(_marcado(a) for a in list(e.parents)[:6])):  # VTEX pone la marca en la caja del botón
                return True
    return False


def _buscar_clave(datos, clave: str) -> list[str]:
    if isinstance(datos, dict):
        if clave in datos:
            valor = datos[clave]
            if isinstance(valor, dict):
                return [str(k) for k in valor]
            if isinstance(valor, list):
                return [pg.nombre_de(v) or (str(v.get("id", "")) if isinstance(v, dict) else str(v)) for v in valor]
            return [str(valor)]
        for valor in datos.values():
            encontrado = _buscar_clave(valor, clave)
            if encontrado:
                return encontrado
    elif isinstance(datos, list):
        for valor in datos:
            encontrado = _buscar_clave(valor, clave)
            if encontrado:
                return encontrado
    return []
