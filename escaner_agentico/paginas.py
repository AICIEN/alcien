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


CLAVES_GTIN = ("gtin", "gtin8", "gtin12", "gtin13", "gtin14", "isbn")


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
    # "https://schema.org/Product", "schema:Product" y "product" dicen lo mismo
    return {re.split(r"[/:#]", str(t))[-1].lower() for t in valor}


# ---------------------------------------------------------------- JSON-LD

def jsonld(s: BeautifulSoup) -> list[dict]:
    """Todos los nodos JSON-LD de la página, aplanados (incluye @graph y anidados)."""
    nodos: list[dict] = []
    for etiqueta in s.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        crudo = (etiqueta.string or etiqueta.get_text() or "").strip()
        crudo = re.sub(r"^\s*<!--|-->\s*$", "", crudo).strip()
        # Algunos complementos de WordPress lo envuelven en CDATA, a veces comentado: //<![CDATA[ … //]]>
        crudo = re.sub(r"^(//|/\*)?\s*<!\[CDATA\[\s*(\*/)?|(//|/\*)?\s*\]\]>\s*(\*/)?$", "", crudo).strip()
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


def producto_principal(nodos: list[dict], h1: str = "", direcciones: tuple[str, ...] = ()) -> tuple[dict | None, bool]:
    """(producto de la ficha, si cuelga de una lista). De todos los marcados en la página se queda con el de nivel
    superior, el que se llama como el encabezado o el que dice ser esta dirección; los de listas y relacionados, al final."""
    productos = [p for p in productos_jsonld(nodos) if trae_datos(p)]
    if not productos:
        return None, False
    ajenos = secundarios(nodos)
    rutas = {_ruta_limpia(d) for d in direcciones if d} - {""}

    def puntos(p: dict) -> int:
        valores = [p.get(k) for k in ("url", "@id", "mainEntityOfPage")]
        suya = {_ruta_limpia(v.get("@id") if isinstance(v, dict) else v) for v in valores if v}
        return (8 * (id(p) not in ajenos) + 4 * mismo_nombre(nombre_de(p.get("name")), h1) + 4 * bool(suya & rutas)
                + 2 * bool(p.get("offers") or p.get("hasVariant")))
    mejor = max(productos, key=puntos)
    return mejor, id(mejor) in ajenos


def tipo_en_minusculas(nodo: dict | None) -> bool:
    return any(re.split(r"[/:#]", str(t))[-1] == "product" for t in lista((nodo or {}).get("@type")))


def trae_datos(p: dict) -> bool:
    """Un bloque Product vacío (o que solo trae calificaciones) no describe ningún producto."""
    return any(p.get(k) for k in ("offers", "hasVariant", "sku", "mpn", "productID", *CLAVES_GTIN)) or bool(
        nombre_de(p.get("name")).strip() and any(p.get(k) for k in ("image", "description", "brand")))


def _ruta_limpia(url: str) -> str:
    try:
        return urlsplit(str(url)).path.rstrip("/").lower()
    except ValueError:
        return ""


def mismo_nombre(a: str, b: str) -> bool:
    """¿Hablan del mismo producto? Vale si comparten la mayoría de las palabras del más corto."""
    na, nb = normalizar(a), normalizar(b)
    if not na or not nb:
        return False
    pa, pb = palabras(na), palabras(nb)
    return na == nb or bool(pa and pb) and len(pa & pb) >= 0.7 * min(len(pa), len(pb))


def es_empresa(nodo: dict) -> bool:
    t = tipos(nodo)
    return bool(t & TIPOS_EMPRESA) or any(x.endswith(("organization", "store", "business")) for x in t)


def nombre_empresa(empresa: dict | None) -> str:
    return next((str(v).strip() for v in ((empresa or {}).get("name"), (empresa or {}).get("legalName"))
                 if isinstance(v, (str, int)) and re.search(r"\w", str(v))), "")


def contacto_empresa(empresa: dict | None) -> bool:
    """Trae teléfono, correo o domicilio de verdad, no las claves vacías de una plantilla."""
    def lleno(valor) -> bool:
        if isinstance(valor, dict):
            return any(lleno(v) for k, v in valor.items() if not k.startswith("@") and k not in (
                "contactType", "availableLanguage", "areaServed", "addressCountry"))
        if isinstance(valor, list):
            return any(lleno(v) for v in valor)
        return bool(re.search(r"\w", str(valor or "")))
    return any(lleno((empresa or {}).get(k)) for k in ("telephone", "email", "contactPoint", "address"))


def empresa_jsonld(nodos: list[dict], sitio: str = "") -> dict | None:
    """El bloque de empresa más completo entre los de nivel superior: no vale el de una marca, un sello o un vendedor
    cualquiera. Si ninguno trae nombre, quien publica el sitio (VTEX lo escribe así: WebSite → publisher) o el vendedor
    que se llama como el dominio."""
    ajenos = secundarios(nodos)
    empresas = [n for n in nodos if es_empresa(n) and set(n) - {"@type", "@id", "@context"}]
    editores = {id(x) for n in nodos if tipos(n) & {"website", "webpage"} for x in lista(n.get("publisher"))}
    grupos = ([n for n in empresas if id(n) not in ajenos], [n for n in empresas if id(n) in editores],
              [n for n in empresas if _se_llama_como(nombre_empresa(n), sitio)])
    mejores = [max(g, key=lambda n: 2 * bool(nombre_empresa(n)) + contacto_empresa(n)) for g in grupos if g]
    return next((n for n in mejores if nombre_empresa(n)), mejores[0] if mejores else None)


def _se_llama_como(nombre: str, sitio: str) -> bool:
    """«Surtidora Departamental» y surtidoradepartamental.com"""
    junto = unicodedata.normalize("NFKD", html_lib.unescape(nombre).lower()).encode("ascii", "ignore").decode()
    junto = re.sub(r"[\W_]", "", junto.replace("&", "and"))
    try:
        dominio = (urlsplit(sitio).hostname or "").removeprefix("www.").split(".")[0].replace("-", "")
    except ValueError:
        return False
    return len(junto) >= 3 and len(dominio) >= 3 and (junto in dominio or dominio in junto)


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


_NUMERO = re.compile(r"\d+(?:[.,\s'’]\d{3}(?!\d))*(?:[.,]\d+)?")


def numero(valor) -> float | None:
    """El monto que dice un precio escrito como sea: 3450, «$ 3,450.00», «1.299,00», «12,50», «499.000000». None si no
    trae un número que se pueda leer (NaN, infinito, 1e400, «Consultar»)."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        try:
            return float(valor) if math.isfinite(valor) else None
        except OverflowError:
            return None
    texto = html_lib.unescape(str(valor)).strip()
    if re.fullmatch(r"[-+]?\d*\.?\d+e[-+]?\d+", texto, re.I):  # notación científica
        n = float(texto)
        return n if math.isfinite(n) else None
    m = _NUMERO.search(texto[:200])
    if not m or re.search(r"-\s*$", texto[:m.start()]):
        return None
    monto = re.sub(r"[\s'’]", "", m.group(0))
    separadores = re.findall(r"[.,]", monto)
    if separadores:
        ultimo = separadores[-1]
        entero, _, resto = monto.rpartition(ultimo)
        # El último separador es el decimal si lo que sigue no son tres dígitos, o si antes se usó el otro para los miles.
        if len(resto) != 3 or len(set(separadores)) == 2 or entero == "0":
            monto = re.sub(r"[.,]", "", entero) + "." + resto
        else:
            monto = re.sub(r"[.,]", "", monto)
    return float(monto)


def montos(oferta: dict) -> list[float]:
    """Todos los montos que declara una oferta, en orden de preferencia (incluye los que valen 0)."""
    valores = [oferta.get("price"), oferta.get("lowPrice")]
    valores += [s.get("price") for s in lista(oferta.get("priceSpecification")) if isinstance(s, dict)]
    return [n for n in (numero(v) for v in valores) if n is not None]


def precio_de(oferta: dict) -> float | None:
    """El primer precio mayor que 0: un precio de 0 no es un precio (un agente leería «gratis»)."""
    return next((n for n in montos(oferta) if n > 0), None)


def codigo_de_barras(valor) -> str | None:
    """El GTIN si de verdad lo es: 8, 12, 13 o 14 dígitos (o un ISBN de 10) con su dígito verificador correcto. Varias
    plataformas escriben ahí su número interno, a veces relleno con ceros («00000003»)."""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    es_numero = isinstance(valor, int) and not isinstance(valor, bool)
    codigo = re.sub(r"[\s-]", "", str(valor or "")).upper()
    if re.fullmatch(r"\d{9}[\dX]", codigo) and not es_numero:
        suma = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(codigo))
        return codigo if suma % 11 == 0 and int(codigo[:9]) else None
    if not re.fullmatch(r"[0-9]+", codigo):
        return None
    if es_numero and 9 <= len(codigo) < 12:
        codigo = codigo.zfill(12)  # un número pierde los ceros de la izquierda
    if len(codigo) not in (8, 12, 13, 14) or codigo.startswith("000") and len(codigo) == 8 or len(codigo.lstrip("0")) < 7:
        return None
    suma = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(reversed(codigo)))
    return codigo if suma % 10 == 0 else None


def es_de_uso_interno(gtin: str) -> bool:
    """Los que empiezan con 2 los puede inventar cualquier tienda: no identifican al producto afuera."""
    return gtin[-13:].startswith("2") if len(gtin) >= 13 else len(gtin) in (8, 12) and gtin.startswith("2")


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


TIPO_PRODUCTO_MICRO = re.compile(r"schema\.org/(Product|IndividualProduct|ProductGroup)\b", re.I)
CAMPOS_MICRO = ("name", "price", "lowPrice", "priceCurrency", "availability", "sku", "mpn", "productID", "brand",
                "gtin", "gtin8", "gtin12", "gtin13", "gtin14", "isbn")
MINIATURA = re.compile(r"miniature|related|relacionad|carousel|slider|upsell|cross-?sell|product-(item|card|grid)", re.I)


def microdata_producto(s: BeautifulSoup, html: str = "", h1: str = "") -> dict | None:
    """El producto de la ficha escrito en microdata. Si hay varios marcados, gana el que se llama como el encabezado; las
    miniaturas de relacionados, al final."""
    raices = s.find_all(attrs={"itemtype": TIPO_PRODUCTO_MICRO})
    hallados = [(_leer_micro(raiz), raiz) for raiz in raices]
    hallados = [(datos, raiz) for datos, raiz in hallados if any(datos.values())]

    def puntos(par) -> int:
        datos, raiz = par
        return (4 * mismo_nombre(datos["name"] or "", h1) - 3 * _es_miniatura(raiz)
                - 3 * (raiz.find_parent(attrs={"itemtype": TIPO_PRODUCTO_MICRO}) is not None)
                + sum(bool(datos[k]) for k in ("price", "priceCurrency", "availability")))
    mejor = max(hallados, key=puntos) if hallados else None
    if (mejor is None or puntos(mejor) < 1) and TIPO_PRODUCTO_MICRO.search(etiqueta_body(html)):
        # Magento marca el producto en <body>. Si la página trae un elemento de cuerpo dentro del encabezado (el píxel de
        # Facebook, por ejemplo), el lector abre el cuerpo antes de tiempo y pierde esa marca.
        datos = _leer_micro(None, s)
        if any(datos.values()):
            return datos
    return mejor[0] if mejor else None


def _es_miniatura(raiz) -> bool:
    return any(MINIATURA.search(" ".join(e.get("class") or []) if isinstance(e.get("class"), list) else str(e.get("class") or ""))
               for e in [raiz, *list(raiz.parents)[:3]])


def _leer_micro(raiz, pagina=None) -> dict:
    """Los datos de un producto en microdata, sin tomar los de otro que venga adentro (relacionados, reseñas, migajas)."""
    datos: dict = dict.fromkeys(CAMPOS_MICRO)
    flojos: dict = {}
    for e in (raiz if raiz is not None else pagina).find_all(attrs={"itemprop": True}):
        valor_prop = e["itemprop"]
        props = set((" ".join(valor_prop) if isinstance(valor_prop, list) else str(valor_prop)).split()) & set(CAMPOS_MICRO)
        if not props:
            continue
        duenos = []
        for padre in e.parents:
            if padre is raiz:
                break
            if padre.has_attr("itemscope"):
                duenos.append(str(padre.get("itemtype") or ""))
        if any(TIPO_PRODUCTO_MICRO.search(d) for d in duenos):
            continue
        valor = (e.get("content") or e.get("href") or (e.get("value") if e.name in ("data", "meter", "input") else None)
                 or e.get_text(" ", strip=True) or None)
        de_oferta = all(re.search(r"Offer|PriceSpecification", d) for d in duenos)
        for p in props:
            destino = datos if (de_oferta and (not duenos or p not in ("name", "brand"))) else flojos
            if valor and not destino.get(p):
                destino[p] = valor
    # Lo que cuelga de otra cosa (una marca, una reseña) solo se usa si no había nada mejor, y nunca como nombre.
    for p, valor in flojos.items():
        if p != "name" and not datos[p]:
            datos[p] = valor
    return datos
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


_MARCO = re.compile(r"(^|[-_\s])(header|footer|menu|navbar|nav|navigation|breadcrumbs?|cookies?|minicart|mini-cart|drawer|"
                    r"announcement|topbar|newsletter)([-_\s]|$)", re.I)


def texto_propio(html: str) -> str:
    """Lo que dice la página en sí: sin el encabezado, el menú, el pie ni los cajones que salen en todas."""
    s = sopa(html)
    for e in s(["header"]):  # uno que abarca el pie está mal cerrado: adentro viene toda la página
        if e.find_parent(["main", "article", "form"]) is None and e.find(["main", "footer"]) is None:
            e.decompose()
    for e in s(["script", "style", "noscript", "template", "svg", "head", "nav", "footer", "aside"]):
        e.decompose()
    total = len(s.get_text(" "))
    for e in s(["div", "section", "ul"]):
        if e.decomposed:
            continue
        marcas = " ".join([e.get("id") or "", e.get("role") or "", *(e.get("class") or [])])
        # Un contenedor que abarca casi todo («page-with-header») no es el marco, aunque lo nombre.
        if _MARCO.search(marcas) and e.find(["main", "h1"]) is None and e.find_parent("main") is None \
                and len(e.get_text(" ")) < 0.6 * total:
            e.decompose()
    return re.sub(r"\s+", " ", s.get_text(" ")).strip()


_TIPOGRAFIA = str.maketrans({"″": '"', "“": '"', "”": '"', "„": '"', "’": "'", "‘": "'", "′": "'", "–": "-", "—": "-", "×": "x"})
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
    comunes = len(del_h1 & palabras(n))
    return len(h) >= 6 and h in t and bool(del_h1) and (
        comunes >= 0.6 * len(del_h1) or comunes >= 3 and comunes >= 0.4 * len(del_h1))


def precio_en_texto(precio, texto: str) -> bool:
    """Busca el precio en el texto aceptando separadores de miles (1,299 / 1.299 / 1 299) y centavos opcionales. Uno
    menor a 10 necesita el signo de pesos a un lado: un «1» suelto está en cualquier página."""
    valor = numero(precio)
    if valor is None or valor <= 0:
        return False
    digitos = str(int(valor))
    grupos: list[str] = []
    while digitos:
        grupos.insert(0, digitos[-3:])
        digitos = digitos[:-3]
    patron = re.compile(r"(?<![\d.,])" + r"[\s.,'’]?".join(grupos) + r"(?:[.,]\s?(\d{1,2}))?(?![.,]?\d)")
    centavos = round((valor - int(valor)) * 100)
    for m in patron.finditer(texto):
        if m.group(1) and abs(int(m.group(1).ljust(2, "0")) - centavos) > 1:
            continue  # es otro precio: 1,299.50 no es 1,299
        if valor >= 10 or MONEDA_ANTES.search(texto[max(0, m.start() - 6):m.start()]) or MONEDA_DESPUES.match(texto[m.end():]):
            return True
    return False


MONEDA_ANTES = re.compile(r"(\$|MXN|USD|€|£)\s?$", re.I)
MONEDA_DESPUES = re.compile(r"\s?(MXN|USD|pesos|€|£|\$)", re.I)
PRECIO_GENERICO = re.compile(r"(?:\$|MXN|US\$|€)\s?(\d[\d.,]*)")


# Lo que va justo antes de un monto que no es el precio: «envío gratis desde $999», «Subtotal: $0.00»
ANUNCIO_DE_ENVIO = re.compile(r"\b(ENV[IÍ]OS?|SHIPPING|COMPRAS?|PEDIDOS?|ORDERS?)\b.{0,40}\b(DESDE|EN|DE|A|OVER|SOBRE|MAYOR(ES)?|"
                              r"M[IÍ]NIM[OA])\s*$|(TOTAL|CARRITO|CUP[OÓ]N|CART)\W{0,5}$", re.I)


def precio_junto_al_nombre(nombres: list[str], texto: str) -> bool:
    """Sin precio en los datos: ¿se ve un monto enseguida del nombre del producto? Uno suelto en la página puede ser el
    anuncio de «envío gratis desde $999»."""
    t = normalizar(texto)
    for nombre in {normalizar(n)[:40] for n in nombres if n and len(normalizar(n)) >= 3}:
        pos = t.find(nombre)
        while pos >= 0:
            cerca = t[pos:pos + 1000].upper()
            if any((numero(m.group(1)) or 0) > 0 and not ANUNCIO_DE_ENVIO.search(cerca[max(0, m.start() - 60):m.start()])
                   for m in PRECIO_GENERICO.finditer(cerca)):
                return True
            pos = t.find(nombre, pos + len(nombre))
    return False


_WHATSAPP = re.compile(r"(?:api|web|www|chat)?\.?whatsapp\.(?:com|net)/|whatsapp://send|wa\.me/|wa\.link/", re.I)
CONTACTO_EN_SCRIPT = re.compile(r"wa\.me/(?:\+?\d{8}|message/)|(?:api|web)\.whatsapp\.com/send[^\"'\s<>]{0,40}phone=\+?\d{8}|"
                                r"wa\.link/\w|href=[\\\"' ]{1,3}tel:\+?[\d(]", re.I)


def es_contacto(href: str) -> bool:
    """Un enlace para hablar con la tienda. El botón de «compartir por WhatsApp» no lleva a ella: no cuenta."""
    href = html_lib.unescape(href).strip().lower()
    if href.startswith(("tel:", "mailto:")):
        # «mailto:?subject=…» es para compartir la página por correo
        return bool(re.search(r"\w", href.split(":", 1)[1].split("?")[0]))
    if not _WHATSAPP.search(href):
        return False
    if re.search(r"wa\.link/\w|wa\.me/[\w+]", href):  # un grupo o un canal no es para hablar con la tienda
        return True
    return bool(re.search(r"[?&]phone=(%2b|\+|\s)*\d", href))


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

    def red(*propiedades: str) -> str:  # para redes: la norma dice «property», pero muchos temas escriben «name»
        return next((v for p in propiedades for a in ("property", "name") if (v := meta(a, p))), "")

    canonical = s.find("link", rel=re.compile(r"^canonical$", re.I))
    h1 = s.find("h1")
    return {
        "titulo": s.title.get_text(strip=True) if s.title else "",
        "descripcion": meta("name", "description"),
        "canonical": (canonical.get("href") or "").strip() if canonical else "",
        "og_titulo": red("og:title"),
        "og_descripcion": red("og:description"),
        "og_imagen": red("og:image", "og:image:secure_url", "og:image:url"),
        "og_tipo": red("og:type"),
        "og_sitio": red("og:site_name"),
        "precio_og": red("product:price:amount", "og:price:amount"),
        "moneda_og": red("product:price:currency", "og:price:currency"),
        "disponibilidad_og": red("product:availability", "og:availability"),
        "h1": h1.get_text(" ", strip=True) if h1 else "",
    }
