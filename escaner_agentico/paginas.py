"""Lectura del HTML tal como lo recibe un agente que no ejecuta JavaScript."""

from __future__ import annotations

import html as html_lib
import json
import math
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

TIPOS_PRODUCTO = {"product", "productgroup", "individualproduct", "productmodel"}
TIPOS_EMPRESA = {"organization", "onlinestore", "store", "localbusiness", "corporation",
                 "onlinebusiness", "clothingstore", "electronicsstore", "homegoodsstore",
                 "departmentstore", "furniturestore", "jewelrystore", "shoestore"}


def sopa(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "lxml")


def lista(valor) -> list:
    if valor is None:
        return []
    return valor if isinstance(valor, list) else [valor]


def tipos(nodo) -> set[str]:
    if not isinstance(nodo, dict):
        return set()
    valor = nodo.get("@type", [])
    if isinstance(valor, str):
        valor = [valor]
    if not isinstance(valor, list):
        return set()
    return {str(t).rsplit("/", 1)[-1].lower() for t in valor}


# ---------------------------------------------------------------- JSON-LD

def jsonld(s: BeautifulSoup) -> list[dict]:
    """Todos los nodos JSON-LD de la página, aplanados (incluye @graph y anidados)."""
    nodos: list[dict] = []
    for etiqueta in s.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        crudo = (etiqueta.string or etiqueta.get_text() or "").strip()
        crudo = re.sub(r"^\s*<!--|-->\s*$", "", crudo).strip()
        if not crudo:
            continue
        datos = None
        for intento in (crudo, re.sub(r",\s*([}\]])", r"\1", crudo)):
            try:
                datos = json.loads(intento, strict=False)
                break
            except (ValueError, RecursionError):  # RecursionError: miles de corchetes anidados
                continue
        if datos is not None:
            _aplanar(datos, nodos)
    return nodos


def _aplanar(obj, salida: list, profundidad: int = 0) -> None:
    if profundidad > 12:
        return
    if isinstance(obj, list):
        for x in obj:
            _aplanar(x, salida, profundidad + 1)
    elif isinstance(obj, dict):
        salida.append(obj)
        for clave, valor in obj.items():
            if clave != "@context" and isinstance(valor, (dict, list)):
                _aplanar(valor, salida, profundidad + 1)


def productos_jsonld(nodos: list[dict]) -> list[dict]:
    return [n for n in nodos if tipos(n) & TIPOS_PRODUCTO]


# Claves que llevan a otra cosa y no al producto de la ficha: relacionados, listas, la marca, el vendedor, reseñas…
CLAVES_AJENAS = ("itemListElement", "item", "isRelatedTo", "isSimilarTo", "isAccessoryOrSparePartFor", "isConsumableFor",
                 "hasVariant", "isVariantOf", "brand", "manufacturer", "seller", "publisher", "provider", "owns",
                 "makesOffer", "hasOfferCatalog", "review", "itemReviewed", "recognizedBy", "mentions", "parentOrganization")


def secundarios(nodos: list[dict]) -> set[int]:
    """id() de los nodos que cuelgan de una lista, de los relacionados, de la marca… (ver CLAVES_AJENAS)."""
    marcados: set[int] = set()
    pila = [v for n in nodos for k, v in n.items() if k in CLAVES_AJENAS]
    while pila:
        x = pila.pop()
        if isinstance(x, list):
            pila.extend(x)
        elif isinstance(x, dict) and id(x) not in marcados:
            marcados.add(id(x))
            pila.extend(x.values())
    return marcados


def empresa_jsonld(nodos: list[dict]) -> dict | None:
    for nodo in nodos:
        if tipos(nodo) & TIPOS_EMPRESA:
            return nodo
    return None


def ofertas(producto: dict) -> list[dict]:
    res: list[dict] = []
    for oferta in lista(producto.get("offers")):
        if not isinstance(oferta, dict):
            continue
        res.append(oferta)
        if "aggregateoffer" in tipos(oferta):
            res.extend(x for x in lista(oferta.get("offers")) if isinstance(x, dict))
    for variante in lista(producto.get("hasVariant")):
        if isinstance(variante, dict):
            res.extend(ofertas(variante))
    return res


def _finito(valor) -> bool:
    """False si el dato es NaN, infinito o un número imposible (1e400): como precio no dice nada."""
    try:
        return math.isfinite(float(str(valor).replace(",", "").strip()))
    except ValueError:
        return True  # no es un número suelto («$ 1,299 MXN»); eso se revisa aparte


def precio_de(oferta: dict):
    for clave in ("price", "lowPrice"):
        if oferta.get(clave) not in (None, "") and _finito(oferta[clave]):
            return oferta[clave]
    for spec in lista(oferta.get("priceSpecification")):
        if isinstance(spec, dict) and spec.get("price") not in (None, "") and _finito(spec["price"]):
            return spec["price"]
    return None


def moneda_de(oferta: dict):
    if oferta.get("priceCurrency"):
        return oferta["priceCurrency"]
    for spec in lista(oferta.get("priceSpecification")):
        if isinstance(spec, dict) and spec.get("priceCurrency"):
            return spec["priceCurrency"]
    return None


def nombre_de(valor) -> str:
    if isinstance(valor, dict):
        return str(valor.get("name") or "")
    if isinstance(valor, list) and valor:
        return nombre_de(valor[0])
    return str(valor or "")


def microdata_producto(s: BeautifulSoup) -> dict | None:
    raiz = s.find(attrs={"itemtype": re.compile(r"schema\.org/(Product|IndividualProduct|ProductGroup)\b", re.I)})
    if raiz is None:
        return None

    def prop(nombre: str):
        etiqueta = raiz.find(attrs={"itemprop": nombre})
        if etiqueta is None:
            return None
        return etiqueta.get("content") or etiqueta.get("href") or etiqueta.get_text(" ", strip=True) or None

    return {k: prop(k) for k in ("name", "price", "priceCurrency", "availability", "sku",
                                 "gtin13", "gtin", "mpn", "brand")}


TIPO_PRODUCTO_MICRO = re.compile(r"schema\.org/(Product|IndividualProduct|ProductGroup)\b", re.I)
PLANTILLA_LISTADO = re.compile(r"\b(tax-product_cat|tax-product_tag|post-type-archive-product|catalog-category-view|"
                               r"catalogsearch-result-index|template-collection|page-type-category)\b|\bid=[\"']category[\"']", re.I)
PLANTILLA_FICHA = re.compile(r"\b(single-product|catalog-product-view|template-product|page-type-product)\b|"
                             r"\bid=[\"']product[\"']", re.I)


def etiqueta_body(html: str) -> str:
    """La etiqueta <body …> tal como viene: las plataformas escriben ahí de qué plantilla es la página."""
    m = re.search(r"<body\b[^>]*>", html or "", re.I)
    return m.group(0) if m else ""


def parece_listado(s: BeautifulSoup, nodos: list[dict], html: str, h1: str) -> bool:
    """¿Es una categoría o un listado y no la ficha de un producto?"""
    body = etiqueta_body(html)
    if PLANTILLA_FICHA.search(body):
        return False
    if PLANTILLA_LISTADO.search(body):
        return True
    ajenos = secundarios(nodos)
    productos = productos_jsonld(nodos)
    propios = [p for p in productos if id(p) not in ajenos]
    micro = [nombre_micro(e) for e in s.find_all(attrs={"itemtype": TIPO_PRODUCTO_MICRO})]
    nombres = [nombre_de(p.get("name")) for p in propios] + micro
    if any(n and h1 and normalizar(n) == normalizar(h1) for n in nombres) or len(propios) == 1:
        return False
    if len({normalizar(n) for n in nombres if n}) > 3:
        return True
    return bool(productos) and not propios and not micro and any(
        tipos(n) & {"itemlist", "collectionpage", "offercatalog"} for n in nodos)


def nombre_micro(etiqueta) -> str:
    nombre = etiqueta.find(attrs={"itemprop": "name"})
    return (nombre.get("content") or nombre.get_text(" ", strip=True)) if nombre else ""


# ---------------------------------------------------------------- texto y enlaces

def texto_visible(html: str) -> str:
    s = sopa(html)
    for etiqueta in s(["script", "style", "noscript", "template", "svg", "head"]):
        etiqueta.decompose()
    return re.sub(r"\s+", " ", s.get_text(" ")).strip()


_TIPOGRAFIA = str.maketrans({"″": '"', "“": '"', "”": '"', "„": '"', "’": "'", "‘": "'", "′": "'", "–": "-", "—": "-"})
SEPARADOR_NOMBRE = re.compile(r"\s*[|·•–—-]\s*|\s:\s")


def normalizar(texto: str) -> str:
    """Minúsculas, sin entidades HTML («Levi&apos;s», a veces escapadas dos veces) y con comillas y guiones parejos."""
    texto = html_lib.unescape(html_lib.unescape(texto or "")).translate(_TIPOGRAFIA)
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", texto).lower()).strip()


def palabras(texto: str) -> set[str]:
    return set(re.findall(r"\w{3,}", normalizar(texto)))


def nombre_en_texto(nombre: str, texto: str, h1: str = "") -> bool:
    """¿Se ve el nombre del producto? Vale tal cual, una de sus partes (los títulos para buscadores traen cola:
    «Campana 76 cm | Envío gratis») o el encabezado de la página, si habla del mismo producto."""
    n, t = normalizar(nombre), normalizar(texto)
    if len(n) < 3:
        return False
    if n[:40] in t or any(len(parte) >= 12 and parte in t for parte in SEPARADOR_NOMBRE.split(n)):
        return True
    h = normalizar(h1)
    del_h1 = palabras(h)
    return len(h) >= 6 and h in t and bool(del_h1) and len(del_h1 & palabras(n)) >= 0.6 * len(del_h1)


def precio_en_texto(precio, texto: str) -> bool:
    """Busca el precio en el texto aceptando separadores de miles (1,299 / 1.299 / 1 299)."""
    try:
        valor = float(str(precio).replace(",", "").strip())
    except ValueError:
        return False
    if not math.isfinite(valor):
        return False
    digitos = str(int(valor))
    grupos: list[str] = []
    while digitos:
        grupos.insert(0, digitos[-3:])
        digitos = digitos[:-3]
    patron = r"[\s.,  ]?".join(grupos)
    return re.search(r"(?<![\d.,])" + patron + r"(?!\d)", texto) is not None


PRECIO_GENERICO = re.compile(r"(\$|MXN|US\$|€)\s?\d[\d.,]*")


def enlaces(s: BeautifulSoup, base: str) -> list[tuple[str, str]]:
    res = []
    for a in s.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#", "whatsapp:", "sms:")):
            continue
        try:
            destino = urljoin(base, href).split("#")[0]
            urlsplit(destino).port  # una plantilla sin rellenar («https://tienda.com:{{port}}/x») truena aquí
        except ValueError:
            continue
        res.append((destino, a.get_text(" ", strip=True)))
    return res


def mismo_sitio(url: str, base: str) -> bool:
    try:
        a, b = urlsplit(url), urlsplit(base)
        host_a = (a.hostname or "").removeprefix("www.")
        host_b = (b.hostname or "").removeprefix("www.")
        return bool(host_a) and host_a == host_b and a.port == b.port
    except ValueError:  # dirección mal escrita: no se puede visitar
        return False


def metadatos(s: BeautifulSoup) -> dict[str, str]:
    def meta(atributo: str, valor: str) -> str:
        etiqueta = s.find("meta", attrs={atributo: re.compile(rf"^{re.escape(valor)}$", re.I)})
        return (etiqueta.get("content") or "").strip() if etiqueta else ""

    canonical = s.find("link", rel="canonical")
    h1 = s.find("h1")
    return {
        "titulo": s.title.get_text(strip=True) if s.title else "",
        "descripcion": meta("name", "description"),
        "canonical": (canonical.get("href") or "").strip() if canonical else "",
        "og_titulo": meta("property", "og:title"),
        "og_imagen": meta("property", "og:image"),
        "og_tipo": meta("property", "og:type"),
        "og_sitio": meta("property", "og:site_name"),
        "precio_og": meta("property", "product:price:amount") or meta("property", "og:price:amount"),
        "h1": h1.get_text(" ", strip=True) if h1 else "",
    }
