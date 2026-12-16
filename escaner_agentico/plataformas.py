"""Detección de la plataforma de e-commerce y consejos específicos.

Los consejos reflejan lo que cada plataforma había anunciado a diciembre de 2026.
Revísalos cada trimestre: este mercado cambia rápido.
"""

from __future__ import annotations

import re

# (plataforma, patrones en el HTML, prefijos de encabezados HTTP)
FIRMAS: list[tuple[str, list[str], list[str]]] = [
    ("Shopify", [r"cdn\.shopify\.com", r"Shopify\.theme", r"myshopify\.com"], ["x-shopid", "x-shopify"]),
    ("VTEX", [r"vtexassets\.com", r"vteximg\.com\.br", r"vtex\.com\.br", r"vtex-store", r"__RUNTIME__"], ["x-vtex"]),
    # Solo firmas técnicas (dominios de sus archivos, clases, variables): el nombre suelto también sale en textos
    # de marketing ("funciona con Tiendanube y WooCommerce") y no dice en qué está hecha la tienda.
    ("Tiendanube", [r"mitiendanube\.com", r"nuvemshop\.com"], []),
    ("WooCommerce", [r"wp-content/plugins/woocommerce", r"wc-ajax", r"woocommerce-(?:page|js|no-js)", r"class=\"[^\"]*\bwoocommerce\b"], []),
    ("Magento / Adobe Commerce", [r"data-mage-init", r"Magento_", r"mage/cookies"], ["x-magento"]),
    ("PrestaShop", [r"/modules/ps_", r"\bprestashop\s*=\s*\{"], ["powered-by: prestashop"]),
    ("BigCommerce", [r"cdn11\.bigcommerce\.com", r"bigcommerce\.com/s-"], []),
    ("Salesforce Commerce Cloud", [r"demandware", r"dwanalytics"], []),
    ("Wix", [r"wixstatic\.com", r"static\.parastorage\.com"], ["x-wix"]),
    ("Jumpseller", [r"(?:assets|cdnx?)\.jumpseller\.com"], []),
    ("SAP Commerce", [r"/_ui/responsive/", r"hybris"], []),
]

CONSEJOS = {
    "Shopify": (
        "Shopify ya conecta a sus tiendas con ChatGPT, Microsoft Copilot, AI Mode de Google y "
        "Gemini mediante Agentic Storefronts (Configuración › Canales de venta). La conexión ya "
        "viene incluida; lo que marca la diferencia es la calidad del catálogo, las políticas y que "
        "tu firewall o apps no frenen a los agentes."
    ),
    "VTEX": (
        "VTEX anunció en 2026 su integración con el Universal Commerce Protocol (UCP) de Google para "
        "vender dentro de Gemini y AI Mode, empezando por Estados Unidos. Pregunta a tu gestor de "
        "cuenta cuándo llega a México y deja listos catálogo, políticas y carrito desde ahora."
    ),
    "Tiendanube": (
        "Tiendanube está lanzando funciones para que agentes de IA operen dentro de las tiendas. "
        "Revisa cuáles tienes activas y enfócate en fichas completas, políticas claras y precios "
        "visibles."
    ),
    "WooCommerce": (
        "En WooCommerce casi todo depende de plugins, del tema y del hosting: datos estructurados "
        "completos, feed de productos y reglas del firewall son lo primero que hay que revisar. Es "
        "la plataforma donde más trabajo de implementación suele hacer falta."
    ),
    "Magento / Adobe Commerce": (
        "Adobe anunció soporte para los protocolos UCP y ACP. Revisa tu versión, las extensiones de "
        "datos estructurados y la configuración del CDN o firewall."
    ),
}

CONSEJO_GENERICO = (
    "No identifiqué una plataforma con programa agéntico propio. Las recomendaciones de este "
    "reporte aplican a cualquier tienda; la parte de compra por agentes probablemente requiera "
    "integración a la medida o mediante tu proveedor de pagos."
)


def detectar_plataforma(html: str, encabezados: dict[str, str]) -> str | None:
    muestra = (html or "")[:400_000]
    cabeceras = " ".join(f"{k}: {v}".lower() for k, v in (encabezados or {}).items())
    mejor, mejor_puntos = None, 0
    for nombre, patrones, prefijos in FIRMAS:
        puntos = sum(1 for p in patrones if re.search(p, muestra, re.I))
        puntos += sum(2 for p in prefijos if p in cabeceras)
        if puntos > mejor_puntos:
            mejor, mejor_puntos = nombre, puntos
    return mejor


def consejo_para(plataforma: str | None) -> str:
    return CONSEJOS.get(plataforma or "", CONSEJO_GENERICO)
