"""Por qué importa estar listo para los agentes de IA: datos públicos y la estimación de Al Cien para México.

Todo lo que ve el cliente sobre el mercado (analogía con Google, cifras y gráfica) sale de aquí, para que
la página, los correos y el reporte digan exactamente lo mismo. Si actualizas una cifra, cambia su fuente.

Cómo se arma la estimación:
- Comercio electrónico minorista en México: 2024 y 2025 son datos de la AMVO; de 2026 en adelante suponemos
  que el crecimiento baja de 17% a 12% anual (más lento que el 21.7% promedio de 2021-2025 que reporta la AMVO).
- Parte que pasa por un agente de IA (que recomienda o compra por el cliente): sube hasta 15% en 2030, el punto
  medio del rango de Morgan Stanley para EE.UU. (10% base, 20% optimista). En México el uso de asistentes de IA
  al comprar ya es alto (42%, Adyen), así que no suponemos que vayamos más lento que EE.UU.
"""

from __future__ import annotations

from datetime import date

ECOMMERCE_REAL = {2024: 789.7, 2025: 941.0}                 # miles de millones de pesos, AMVO
CRECIMIENTO = {2026: 0.17, 2027: 0.15, 2028: 0.14, 2029: 0.13, 2030: 0.12}   # supuesto de Al Cien
PARTE_AGENTES = {2024: 0.005, 2025: 0.01, 2026: 0.025, 2027: 0.05, 2028: 0.08, 2029: 0.115, 2030: 0.15}

CIFRAS = [
    {"cifra": "42%", "texto": "de los compradores en México ya usa asistentes de IA al comprar.",
     "fuente": "Adyen, Retail Report 2026"},
    {"cifra": "+693%", "texto": "creció el tráfico que llega a tiendas en línea desde herramientas de IA en la "
                                 "temporada navideña 2025, y esas visitas compran 31% más.",
     "fuente": "Adobe Analytics, EE.UU."},
    {"cifra": "10–20%", "texto": "del comercio electrónico de EE.UU. podría pasar por agentes de IA en 2030.",
     "fuente": "Morgan Stanley"},
]

FUENTES = [
    ("AMVO, Estudio de Venta Online 2026", "https://www.amvo.org.mx/"),
    ("Adyen, Retail Report 2026", "https://www.adyen.com/es_MX/index-reports/retail"),
    ("Adobe, temporada navideña 2025", "https://news.adobe.com/news/2026/01/adobe-holiday-shopping-season"),
    ("Morgan Stanley, estimación de comercio agéntico (dic. 2025)", None),
]

TITULO = "Lo que fue Google hace 20 años, hoy son los agentes de IA"
ANALOGIA = [
    "Hace 20 años la regla era «si no estás en Google, no existes». Los negocios que se hicieron fáciles de "
    "encontrar ahí se quedaron con los clientes nuevos; los que llegaron tarde pagaron más por alcanzarlos.",
    "Hoy pasa lo mismo con la IA: cada vez más gente le pide a ChatGPT, Gemini o Claude que le recomiende o le "
    "compre algo, en lugar de buscar en Google y abrir diez pestañas. Si el agente no puede leer tu tienda, "
    "recomienda la de tu competencia.",
]
ANTES_AHORA = [
    {"cuando": "En 2005, con Google", "como": "El cliente busca, ve diez ligas y elige.",
     "gana": "Ganaba quien salía en la primera página."},
    {"cuando": "Hoy, con agentes de IA", "como": "El cliente pregunta y el agente le da una o dos opciones, o compra por él.",
     "gana": "Gana la tienda que el agente puede leer, comparar y comprar."},
]
METODO = ("Cómo lo calculamos: comercio electrónico en México de $790 mil millones en 2024 y $941 mil millones "
          "en 2025 (AMVO). De 2026 en adelante suponemos que crece de 17% a 12% al año, más lento que el 21.7% "
          "promedio de 2021–2025. La parte que pasa por agentes sube hasta 15% en 2030, el punto medio del "
          "rango de Morgan Stanley para EE.UU. (10–20%). Es una estimación, no una promesa.")


def serie() -> list[dict]:
    """Año, comercio electrónico total y la parte que pasa por agentes (miles de millones de pesos)."""
    total, filas = None, []
    for anio in sorted(PARTE_AGENTES):
        total = ECOMMERCE_REAL.get(anio) or total * (1 + CRECIMIENTO[anio])
        parte = PARTE_AGENTES[anio]
        filas.append({"anio": anio, "total": total, "parte": parte, "agentes": total * parte,
                      "estimado": anio not in ECOMMERCE_REAL})
    tope = max(f["agentes"] for f in filas)
    for f in filas:
        f["proporcion"] = f["agentes"] / tope                 # 0-1, para dibujar las barras
        f["etiqueta"] = f"${f['agentes']:,.0f}"
        f["porcentaje"] = f"{f['parte'] * 100:.1f}".rstrip("0").rstrip(".") + "%"
    return filas


def anio_actual() -> int:
    """Año de hoy: la gráfica rotula «Hoy» sobre esta barra. Se calcula al dibujar para que no se quede viejo."""
    return date.today().year


def contexto() -> dict:
    filas = serie()
    ultimo = filas[-1]
    return {
        "titulo": TITULO, "analogia": ANALOGIA, "antes_ahora": ANTES_AHORA, "cifras": CIFRAS, "serie": filas,
        "grafica_titulo": "Compras en línea en México que podrían pasar por un agente de IA",
        "grafica_subtitulo": "Miles de millones de pesos al año. Estimación de Al Cien con datos de la AMVO y Morgan Stanley.",
        "conclusion": (f"En {ultimo['anio']}, cerca de {round(ultimo['parte'] * 100)} de cada 100 pesos que se "
                       f"gasten en línea en México podrían pasar por un agente de IA: unos {ultimo['etiqueta']} mil "
                       "millones al año. Las tiendas que estén listas antes se quedan con esos clientes."),
        "metodo": METODO, "fuentes": FUENTES,
    }
