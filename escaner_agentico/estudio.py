"""Estudio Al Cien: 100 tiendas en línea grandes de México, medidas con este mismo escáner.

Las cifras salen de la corrida del 10 de diciembre de 2026 (99 tiendas distintas: RadioShack redirige a Office
Depot). Si se vuelve a medir, se actualizan aquí y se reflejan en /estudio, /ig, el resultado gratis y llms.txt.
Las tiendas con puntaje bajo no se nombran en ninguna página pública.
"""

ESTUDIO = {
    "fecha": "10 de diciembre de 2026",
    "mes": "diciembre 2026",
    "tiendas": 100,
    "distintas": 99,
    "evaluadas": 75,
    "bloquearon_lectura": 19,
    "no_abrieron": 5,
    "listas": 6,
    "promedio": 65,
    "mediana": 69,
    "firewall": {"n": 24, "de": 94, "frase": "1 de cada 4"},
    "firewall_robots_ok": {"n": 19, "de": 24},
    "sin_ucp": {"n": 59, "de": 70, "pct": 84},
    "politicas": {"n": 30, "de": 75, "frase": "4 de cada 10"},
    "sin_js": {"n": 30, "de": 55, "pct": 55},
    "oferta": {"n": 21, "de": 55, "pct": 38},
    "sin_schema": {"n": 14, "de": 55, "frase": "1 de cada 4"},
    # (nombre, tiendas evaluadas, promedio). Muestras chicas: siempre se publican con su número de tiendas.
    "plataformas": [("Shopify", 9, 77), ("VTEX", 14, 76), ("Salesforce Commerce Cloud", 3, 73), ("SAP Commerce", 6, 67),
                    ("Magento / Adobe Commerce", 6, 60), ("Propia o no identificada", 37, 58)],
    "categorias": [("Libros, música, papelería y juguetes", 5, 75), ("Alimentos, vinos y mascotas", 6, 72),
                   ("Hogar, muebles y ferretería", 7, 69), ("Electrónica y telecom", 10, 68),
                   ("Moda, calzado y deporte", 22, 64), ("Belleza", 4, 63), ("Departamentales y autoservicio", 13, 61),
                   ("Otros", 4, 58), ("Farmacias y salud", 4, 56)],
    "mejores": [("Shasa", 93), ("IKEA", 91), ("Pineda Covalin", 89), ("Steren", 88), ("Maskota", 87),
                ("Abasteo", 86), ("Costco", 84), ("Levi's", 84), ("Home Depot", 83), ("Office Depot", 83)],
}
