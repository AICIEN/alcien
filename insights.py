"""Contenido editorial inicial de Aicien Insights; evita promesas no verificables."""

CATEGORIAS = [
    {"slug": "fundamentos", "nombre": "Fundamentos", "descripcion": "Conceptos clave del comercio agéntico."},
    {"slug": "estrategia", "nombre": "Estrategia", "descripcion": "Decisiones de negocio para el ecommerce."},
    {"slug": "tecnologia", "nombre": "Tecnología", "descripcion": "Protocolos, integraciones e infraestructura."},
    {"slug": "readiness", "nombre": "Readiness", "descripcion": "Evaluación y preparación técnica."},
    {"slug": "investigacion", "nombre": "Investigación", "descripcion": "Datos y observaciones del ecosistema."},
]

ARTICULOS = [
    {
        "slug": "que-es-el-comercio-agentico-y-que-cambia-para-ecommerce",
        "categoria": "fundamentos",
        "titulo": "Qué es el comercio agéntico y qué cambia para ecommerce",
        "bajada": "Los agentes de IA empiezan a participar en el descubrimiento y la evaluación de productos. Entender el cambio exige separar la conversación comercial de la infraestructura que hace posible una compra.",
        "fecha": "2026-12-20", "lectura": "7 min",
        "secciones": [
            {"h": "Del buscador al agente que ayuda a comprar", "p": [
                "En el ecommerce tradicional, una persona busca un producto, compara opciones y navega por distintas tiendas hasta decidir. En una experiencia asistida por IA, parte de ese trabajo puede ocurrir dentro de una conversación: la persona explica qué necesita y un asistente ayuda a investigar, comparar y, cuando existen integraciones compatibles, avanzar en la compra.",
                "A ese conjunto de experiencias se le suele llamar comercio agéntico (agentic commerce). No significa que todas las compras ya sean autónomas ni que cualquier asistente pueda completar un checkout. Describe una evolución en la que el software puede ejecutar tareas comerciales con cierto grado de autonomía y bajo instrucciones o autorizaciones humanas."
            ]},
            {"h": "Cuatro capacidades que conviene no confundir", "p": [
                "La conversación puede parecer una sola experiencia, pero detrás hay capacidades distintas. Una tienda puede ser fácil de encontrar y difícil de interpretar; puede publicar un catálogo legible y no ofrecer una integración de compra."
            ], "bullets": [
                "Descubrimiento: que un sistema pueda localizar la tienda, sus páginas y sus productos.",
                "Interpretación: que pueda entender títulos, variantes, precios, moneda, disponibilidad, políticas y datos de producto.",
                "Confianza: que encuentre información coherente sobre el negocio, envíos, devoluciones y contacto.",
                "Transacción: que existan interfaces e integraciones para consultar disponibilidad, gestionar un carrito o iniciar una compra de forma compatible y segura."
            ]},
            {"h": "Qué puede hacer hoy una tienda", "p": [
                "El primer paso no es instalar cada tecnología nueva que aparece en redes. Es asegurarse de que la información comercial básica sea accesible, consistente y mantenible. Una ficha con nombre claro, precio, moneda, disponibilidad, variantes y políticas explícitas ayuda tanto a personas como a sistemas automatizados.",
                "Después conviene revisar cómo se accede al sitio, qué instrucciones publica robots.txt, si el catálogo puede leerse sin depender por completo de JavaScript y si los datos estructurados coinciden con lo que ve el usuario. Estas mejoras no garantizan recomendaciones de asistentes, pero reducen fricción técnica."
            ]},
            {"h": "Lo que todavía no se puede prometer", "p": [
                "No existe una configuración universal que garantice que ChatGPT, Gemini o cualquier otro asistente recomiende una tienda. Cada sistema tiene sus propias fuentes, políticas, modelos, acuerdos e integraciones. Tampoco basta con publicar un archivo o adoptar un protocolo para demostrar que una compra real funcionará de principio a fin.",
                "Por eso es importante distinguir entre preparación técnica, visibilidad observada y resultados comerciales. Son preguntas relacionadas, pero requieren métodos de medición diferentes."
            ]},
            {"h": "Por dónde empezar", "p": [
                "Haz un inventario de las páginas y datos que sostienen la compra: catálogo, precios, inventario, políticas, identidad del comercio y mecanismos de contacto. Corrige primero los errores que afectan a clientes y rastreadores por igual. Después evalúa si una integración adicional responde a un caso de uso real de tu negocio."
            ]}
        ],
        "fuentes": [
            {"nombre": "Schema.org — Product", "url": "https://schema.org/Product"},
            {"nombre": "Google Search Central — datos estructurados de producto", "url": "https://developers.google.com/search/docs/appearance/structured-data/product"}
        ]
    },
    {
        "slug": "como-evaluar-si-tu-tienda-esta-preparada-para-agentes-de-ia",
        "categoria": "readiness",
        "titulo": "Cómo evaluar si tu tienda está preparada para agentes de IA",
        "bajada": "Una evaluación útil no debería reducir la preparación a un único archivo o a una puntuación. Estas son las capas que conviene revisar y los límites de cada prueba.",
        "fecha": "2026-12-20", "lectura": "8 min",
        "secciones": [
            {"h": "Readiness no es una certificación", "p": [
                "La preparación para experiencias de comercio asistidas por IA es un conjunto de condiciones técnicas y operativas. No es un sello oficial ni una garantía de que un asistente vaya a mostrar, recomendar o vender tus productos.",
                "Una evaluación responsable debe explicar qué observó, cómo lo observó, qué no pudo comprobar y qué impacto práctico podría tener cada hallazgo."
            ]},
            {"h": "1. Acceso: ¿se puede llegar al contenido?", "p": [
                "Revisa que el sitio responda de forma consistente por HTTPS, que robots.txt sea accesible y que sus reglas no bloqueen por accidente los rastreadores que el negocio sí desea permitir. También conviene probar respuestas HTTP con identificadores de bots conocidos."
            ], "bullets": [
                "Un permiso en robots.txt no demuestra que el firewall permita la conexión.",
                "Una respuesta HTTP exitosa a un user-agent no demuestra que el crawler real, desde su infraestructura, tenga acceso.",
                "Las reglas de WAF, CDN, rate limiting y protección contra abuso pueden cambiar el resultado."
            ]},
            {"h": "2. Catálogo: ¿la información se entiende?", "p": [
                "Las páginas de producto deberían exponer nombre, descripción, identificadores, marca, variantes, precio, moneda y disponibilidad de forma clara. Los datos estructurados pueden ayudar a expresar esa información, siempre que correspondan al contenido visible y estén actualizados.",
                "También hay que revisar sitemap, enlaces internos y la dependencia de JavaScript. Una prueba que solo lee HTML inicial no puede describir todo lo que aparece después de ejecutar la aplicación en el navegador."
            ]},
            {"h": "3. Confianza: ¿las reglas del comercio son claras?", "p": [
                "La tienda debe explicar quién vende, cómo contactar al negocio, cuánto tarda el envío, cuánto cuesta y bajo qué condiciones acepta devoluciones. La ausencia de información o las contradicciones entre páginas aumentan la incertidumbre de personas y sistemas."
            ]},
            {"h": "4. Transacción: ¿qué parte del proceso está integrada?", "p": [
                "Un carrito visible, un botón de compra o la presencia de un documento de protocolo no demuestran por sí solos que un agente pueda completar una transacción. La capacidad real depende de endpoints, autenticación, inventario, métodos de pago, controles de riesgo y pruebas de extremo a extremo.",
                "Los protocolos emergentes, como UCP, deben evaluarse con sus especificaciones y pruebas de conformidad. Detectar un documento con estructura parecida no equivale a validar una implementación."
            ]},
            {"h": "Convierte hallazgos en prioridades", "p": [
                "Ordena las correcciones por impacto en el cliente, riesgo, esfuerzo y dependencia. Corregir precios incorrectos o políticas contradictorias suele tener más valor inmediato que perseguir una integración experimental sin demanda comprobada.",
                "Una puntuación puede resumir señales observables, pero siempre debe acompañarse de cobertura, evidencia y limitaciones. Si una prueba no pudo acceder a una página, eso no debería presentarse como si hubiera confirmado que la tienda carece de la capacidad."
            ]}
        ],
        "fuentes": [
            {"nombre": "Google Search Central — datos estructurados de producto", "url": "https://developers.google.com/search/docs/appearance/structured-data/product"},
            {"nombre": "Robots Exclusion Protocol (RFC 9309)", "url": "https://www.rfc-editor.org/rfc/rfc9309"}
        ]
    },
    {
        "slug": "ucp-mcp-y-checkout-por-que-no-son-lo-mismo",
        "categoria": "tecnologia",
        "titulo": "UCP, MCP y checkout: por qué no son lo mismo",
        "bajada": "Los protocolos que conectan modelos, herramientas y comercios resuelven problemas distintos. Confundirlos lleva a promesas técnicas que una integración todavía no puede cumplir.",
        "fecha": "2026-12-20", "lectura": "6 min",
        "secciones": [
            {"h": "Un ecosistema, varias capas", "p": [
                "El comercio con agentes necesita conectar sistemas que fueron diseñados por separado: asistentes, herramientas, catálogos, inventarios, carritos, pagos y plataformas ecommerce. No hay una sola especificación que resuelva automáticamente todas esas capas."
            ]},
            {"h": "MCP conecta modelos con herramientas y contexto", "p": [
                "Model Context Protocol (MCP) define una forma estandarizada para que aplicaciones de IA se conecten con herramientas y fuentes de contexto. Puede servir para exponer operaciones o información a un asistente, pero no es por sí mismo un protocolo universal de checkout ni una autorización para cobrar."
            ]},
            {"h": "UCP busca interoperabilidad en comercio", "p": [
                "Universal Commerce Protocol (UCP) se plantea como una interfaz común para que agentes y comercios intercambien capacidades comerciales. Su adopción y compatibilidad deben comprobarse en implementaciones concretas: publicar un archivo de descubrimiento no demuestra que los servicios anunciados funcionen ni que el flujo de pago sea interoperable."
            ]},
            {"h": "El checkout sigue siendo un sistema crítico", "p": [
                "Una compra requiere más que descubrir un producto: confirmar precio e inventario, gestionar variantes, calcular envío e impuestos, aplicar controles antifraude, autenticar al comprador y obtener autorización de pago. Cada paso tiene implicaciones de seguridad, privacidad y responsabilidad.",
                "Por eso una prueba de readiness que analiza páginas públicas puede identificar señales, pero no debe afirmar que realizó una compra real. Para validar transacciones se necesita un entorno de prueba autorizado y una integración específica."
            ]},
            {"h": "Cómo decidir qué implementar", "p": [
                "Empieza por el caso de uso: ¿quieres que un asistente encuentre mejor tu catálogo, consulte disponibilidad, cree un carrito o complete un pedido? Define quién inicia cada acción, qué datos se comparten, cómo se autentica, qué confirmación exige el comprador y cómo se revierte un error.",
                "Después selecciona el protocolo o la integración que resuelva esa necesidad. Evita implementar una tecnología solo porque está de moda: el estándar debe encajar con tu plataforma, tus operaciones y el comportamiento que realmente quieres habilitar."
            ]}
        ],
        "fuentes": [
            {"nombre": "Model Context Protocol — documentación oficial", "url": "https://modelcontextprotocol.io/"},
            {"nombre": "Universal Commerce Protocol — documentación", "url": "https://ucp.dev/"}
        ]
    }
]

    ,
    {
        "slug": "como-priorizar-tu-roadmap-de-ai-commerce-sin-perseguir-hype",
        "categoria": "estrategia",
        "titulo": "Cómo priorizar tu roadmap de AI Commerce sin perseguir hype",
        "bajada": "No todas las tiendas necesitan una integración agéntica mañana. Una hoja de ruta útil empieza por los problemas de clientes y operaciones que ya existen.",
        "fecha": "2026-12-20", "lectura": "6 min",
        "secciones": [
            {"h": "Empieza por el problema, no por el protocolo", "p": [
                "La velocidad con la que aparecen nuevos estándares y productos puede crear presión para implementar algo antes de entender para qué sirve. En ecommerce, la pregunta no debería ser «¿ya tenemos UCP?» sino «¿qué tarea comercial queremos habilitar y para quién?»",
                "Un asistente que ayuda a comparar productos, una integración que consulta inventario y un checkout delegado son casos de uso distintos. Cada uno requiere datos, permisos, integraciones y controles diferentes."
            ]},
            {"h": "Ordena el trabajo en tres horizontes", "bullets": [
                "Ahora: corrige información que ya afecta a tus compradores: precios inconsistentes, variantes incompletas, inventario desactualizado, políticas difíciles de encontrar y páginas lentas o inaccesibles.",
                "Después: estructura el catálogo y las operaciones para que otros sistemas puedan consultar datos fiables: identificadores, atributos, disponibilidad, envíos, devoluciones y endpoints documentados.",
                "Explora: prueba integraciones con agentes y protocolos en un entorno controlado, con objetivos y criterios de éxito explícitos antes de abrirlas a clientes."
            ]},
            {"h": "Evalúa impacto, esfuerzo y riesgo", "p": [
                "Una mejora debe priorizarse por el efecto que puede tener en la experiencia y en el negocio, el esfuerzo para implementarla y el riesgo que introduce. Una ficha de producto con precio equivocado merece atención antes que una demo de compra autónoma que no está conectada con el inventario real.",
                "Incluye dependencias operativas: quién mantiene los datos, qué equipo responde ante errores, cómo se registran consentimientos y qué ocurre cuando un servicio externo no está disponible."
            ]},
            {"h": "Define cómo sabrás si funcionó", "p": [
                "No uses una sola métrica como sustituto de todas las demás. La calidad de catálogo, la tasa de errores de integración, el tiempo para encontrar información, la conversión y el uso de una experiencia asistida responden a preguntas diferentes.",
                "Antes de desarrollar, documenta una línea base y define qué cambio esperas observar. Si todavía no tienes tráfico o volumen suficiente, realiza un piloto acotado y recoge evidencia cualitativa en lugar de atribuir resultados que no puedes demostrar."
            ]},
            {"h": "Una hoja de ruta pragmática", "p": [
                "Audita primero lo que ya tienes, corrige los datos comerciales críticos y valida la calidad de las páginas públicas. Luego elige un caso de uso estrecho, define sus riesgos y prueba una integración con usuarios reales. Escala solo cuando el flujo sea confiable y exista evidencia de valor."
            ]}
        ],
        "fuentes": [
            {"nombre": "Google Search Central — datos estructurados de producto", "url": "https://developers.google.com/search/docs/appearance/structured-data/product"},
            {"nombre": "NIST — AI Risk Management Framework", "url": "https://www.nist.gov/itl/ai-risk-management-framework"}
        ]
    },
    {
        "slug": "que-nos-dice-un-estudio-tecnico-de-tiendas-y-que-no",
        "categoria": "investigacion",
        "titulo": "Qué nos dice un estudio técnico de tiendas — y qué no",
        "bajada": "Un benchmark puede mostrar patrones de infraestructura y contenido. No puede, por sí solo, explicar qué recomienda un asistente ni predecir ventas.",
        "fecha": "2026-12-20", "lectura": "5 min",
        "secciones": [
            {"h": "Una fotografía, no una verdad permanente", "p": [
                "Un estudio técnico observa un conjunto de sitios bajo ciertas condiciones y en una fecha concreta. Los resultados describen esa muestra y esa metodología; no representan automáticamente a todo el mercado ni permanecen vigentes para siempre.",
                "En ecommerce, las páginas cambian con frecuencia: catálogo, precios, políticas, plataformas, reglas de robots y configuraciones de firewall pueden modificarse después de una medición."
            ]},
            {"h": "Qué sí puede revelar", "bullets": [
                "Si ciertas páginas responden a solicitudes HTTP realizadas durante la prueba.",
                "Si el HTML público contiene datos estructurados y señales comerciales específicas.",
                "Si existen documentos como robots.txt, sitemap o perfiles de integración detectables.",
                "Qué errores o patrones se repiten dentro de la muestra evaluada."
            ]},
            {"h": "Qué no demuestra", "bullets": [
                "Que ChatGPT, Gemini o Perplexity recomienden o vayan a recomendar una tienda.",
                "Que un rastreador real pueda acceder desde cualquier IP o infraestructura.",
                "Que un protocolo detectado sea conforme o que sus servicios funcionen.",
                "Que un agente pueda completar una compra real, ni que esos hallazgos causen un aumento de ventas."
            ]},
            {"h": "Lee siempre el método junto con el resultado", "p": [
                "Para interpretar un benchmark, revisa cómo se seleccionaron las tiendas, cuándo se ejecutaron las pruebas, qué señales se midieron, qué umbrales se usaron y cuántos casos quedaron sin evaluar. La cobertura importa: una prueba que no pudo acceder a una página no debe confundirse con una confirmación de que la capacidad no existe.",
                "En el [estudio de Aicien](/estudio) publicamos el alcance, la metodología y las limitaciones de la fotografía histórica. Los resultados son señales técnicas observadas, no una clasificación de calidad comercial."
            ]},
            {"h": "La investigación útil se puede repetir", "p": [
                "La siguiente medición debe conservar definiciones comparables, registrar cambios metodológicos y distinguir mejoras reales de cambios en la muestra. Publicar limitaciones no debilita un estudio: permite que otras personas entiendan qué se midió y qué queda pendiente."
            ]}
        ],
        "fuentes": [
            {"nombre": "Estudio técnico de Aicien", "url": "/estudio"}
        ]
    }

POR_SLUG = {a["slug"]: a for a in ARTICULOS}
POR_CATEGORIA = {c["slug"]: c for c in CATEGORIAS}
