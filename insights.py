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
        "titulo": "El comercio agéntico ya se está construyendo: qué están haciendo las marcas, plataformas y medios de pago",
        "bajada": "Google, Shopify, OpenAI, Stripe, Visa, Mastercard y PayPal están construyendo estándares e infraestructura para que los agentes de IA participen en las compras. Qué ha cambiado, qué sigue limitado y qué pueden hacer hoy las marcas.",
        "fecha": "2026-12-20", "lectura": "10 min",
        "secciones": [
            {"h": "La siguiente evolución del ecommerce no es solo un chatbot", "p": [
                "Durante años, comprar en línea ha seguido una secuencia conocida: una persona entra a una tienda, busca un producto, compara opciones, agrega algo al carrito y paga. La inteligencia artificial ya participa en partes de ese recorrido, pero el cambio que empieza a tomar forma va más allá de poner un asistente conversacional en la página.",
                "El comercio agéntico describe experiencias en las que un sistema de IA puede realizar tareas comerciales en nombre de una persona: investigar opciones, consultar información, comparar productos, preparar un carrito y, cuando existen integraciones y autorizaciones compatibles, iniciar o completar una transacción.",
                "La diferencia importante es que el agente deja de limitarse a responder preguntas. Empieza a interactuar con la infraestructura del comercio. Para que eso funcione hacen falta varias piezas: catálogos comprensibles, información comercial confiable, conexiones entre sistemas, pagos seguros y reglas claras sobre lo que el agente está autorizado a hacer.",
                "Y esas piezas ya se están construyendo. No existe todavía una experiencia universal disponible para todos los comercios y países, pero los anuncios y pilotos de los últimos meses muestran que plataformas, marcas y redes de pago están pasando de la experimentación a preparar integraciones concretas."
            ]},
            {"h": "1. Las plataformas están intentando crear un lenguaje común", "p": [
                "El 11 de enero de 2026, Shopify anunció junto con Google el Universal Commerce Protocol (UCP), un estándar abierto diseñado para conectar agentes de IA con las capacidades comerciales de los negocios. La idea es reducir la necesidad de crear una integración distinta para cada asistente y ordenar cómo se expresan funciones como consultar productos, gestionar carritos y avanzar hacia el checkout.",
                "La importancia de UCP no está solamente en la sigla. Está en el problema que intenta resolver: una experiencia de compra puede comenzar en una conversación, una búsqueda o una recomendación, pero detrás deben seguir funcionando el catálogo, los precios, el inventario, los descuentos, el checkout y la operación del vendedor.",
                "El 10 de diciembre de 2026, Google anunció una expansión del checkout basado en UCP a anuncios de YouTube en Estados Unidos. También comunicó nuevas vías para que comercios se incorporen mediante plataformas como BigCommerce, Salesforce y Shopify. En el caso de Shopify, Google indicó que el checkout directo se ampliaba a todos los comercios elegibles en Estados Unidos, Canadá y Australia.",
                "El alcance geográfico importa: el anuncio de YouTube se refería a Estados Unidos y la expansión de Shopify a comercios elegibles de tres mercados. No significa que cualquier tienda de México pueda activar hoy ese mismo flujo. Sí demuestra que las plataformas están tratando de convertir el comercio agéntico en una capacidad operativa y distribuible."
            ]},
            {"h": "2. Los asistentes están conectando el descubrimiento con los pedidos", "p": [
                "El 29 de septiembre de 2025, OpenAI presentó el pago instantáneo en ChatGPT junto con el Agentic Commerce Protocol (ACP), desarrollado con Stripe. La experiencia inicial permitió a usuarios de Estados Unidos comprar directamente a vendedores de Etsy desde el chat, y OpenAI anunció que se sumarían comerciantes de Shopify.",
                "Una parte especialmente relevante del anuncio fue cómo se reparte la responsabilidad. ChatGPT puede facilitar el pedido, pero el backend del vendedor sigue siendo parte central del proceso: el comercio acepta o rechaza la orden, procesa el pago mediante su proveedor habitual y se ocupa de la logística, las devoluciones y la atención al cliente.",
                "Eso cambia la conversación para las marcas. El objetivo no necesariamente es abandonar la tienda o reemplazar su plataforma actual. En muchos de los modelos que se están desarrollando, la nueva interfaz se conecta con el catálogo y los sistemas que el comercio ya opera."
            ]},
            {"h": "3. Los medios de pago están trabajando en identidad, autorización y confianza", "p": [
                "La capa de pagos es una de las señales más claras de preparación. Visa presentó Intelligent Commerce Connect en abril de 2026 como una integración para conectar agentes y comercios con capacidades de inicio de pago, tokenización, controles de gasto y autenticación. En noviembre amplió su programa Agentic Ready al ecosistema de aceptación, incorporando comercios, plataformas, adquirentes y proveedores de pagos a las pruebas de transacciones iniciadas por agentes.",
                "El 18 de noviembre de 2026, Visa también anunció una fase de Agentic Ready enfocada en América Latina y el Caribe. En esa etapa dijo trabajar con adquirentes, proveedores de servicios de pago, pasarelas y comercios seleccionados, y nombró participantes regionales como Adyen, Afirme, Azul, Banorte, BBVA México, Clip, Kushki México, PayPal y Stripe. La compañía describió pruebas de transacciones iniciadas por agentes en entornos reales, junto con capacidades como credenciales tokenizadas, autenticación y procesamiento.",
                "En el anuncio global de noviembre, Visa indicó que el programa de aceptación arrancaba con más de 140 participantes y que ya había más de 175 emisores participando en 45 mercados. Son cifras de participación en un programa de preparación y pruebas; no equivalen a que todos esos participantes tengan un checkout agéntico disponible para todos sus comercios.",
                "Mastercard comunicó el 24 de marzo de 2026 transacciones de pagos agénticos en vivo y de extremo a extremo en América Latina y el Caribe. Entre los participantes mencionó a Banamex, Santander, Bancolombia, Itaú y otros emisores y procesadores de la región. La compañía describió operaciones con consentimiento del titular de la tarjeta y sobre infraestructura de pagos existente.",
                "PayPal publicó en octubre de 2026 su programa Agent Ready para comercios que operan con PayPal o Braintree. Su documentación describe integraciones para experiencias de ChatGPT mediante ACP y para Google AI Mode y Gemini mediante UCP. Es otra señal de que los proveedores de pago están trabajando en cómo conectar las experiencias de agentes con la aceptación y el procesamiento que ya usan los comercios.",
                "¿Por qué tanto trabajo alrededor del pago? Porque no basta con que una IA encuentre un producto. Antes de cobrar hay que reconocer quién está actuando, comprobar qué autorizó el comprador, proteger sus credenciales, aplicar límites, gestionar fraude y dejar claro quién responde por el pedido. La confianza y el control no son detalles posteriores: son parte de la infraestructura."
            ]},
            {"h": "4. No habrá una sola sigla que resuelva todo", "p": [
                "UCP y ACP son iniciativas diferentes, aunque ambas buscan conectar experiencias basadas en agentes con comercios y pagos. Los programas de Visa, Mastercard y PayPal agregan otras piezas relacionadas con identidad, tokenización, autorización, procesamiento y aceptación. No conviene tratarlos como sinónimos ni asumir que implementar uno habilita automáticamente todos los demás.",
                "También hay diferentes grados de comercio agéntico. Un asistente puede leer una página pública; puede consultar un catálogo mediante una integración; puede preparar un carrito; o puede iniciar un checkout con autorización del comprador. Son capacidades distintas y cada una requiere datos, permisos, controles y pruebas específicas.",
                "Por eso, detectar un archivo de protocolo o permitir el acceso a un rastreador no demuestra que una tienda pueda completar una compra con un agente. La preparación debe evaluarse por capas, sin confundir descubrimiento, interpretación, integración y transacción."
            ]},
            {"h": "5. Qué pueden hacer hoy las marcas y los equipos de ecommerce", "p": [
                "Aunque las integraciones sigan evolucionando, hay trabajo útil que no depende de adivinar qué plataforma dominará. Una tienda con información inconsistente tendrá dificultades para atender a personas, buscadores y agentes por igual. Una tienda con catálogo claro, políticas accesibles y operaciones confiables tendrá una mejor base para conectar nuevos canales."
            ], "bullets": [
                "Catálogo: mantener nombres, descripciones, identificadores, variantes, atributos, precios, moneda y disponibilidad consistentes entre la ficha, los feeds y los sistemas internos.",
                "Información comercial: publicar de forma clara la identidad del vendedor, los costos y tiempos de envío, las devoluciones, garantías y canales de contacto.",
                "Acceso y estructura: asegurar que las páginas clave respondan correctamente, que la información esencial no dependa exclusivamente de elementos difíciles de interpretar y que los datos estructurados coincidan con lo que ve el comprador.",
                "Operación: revisar que inventario, promociones, impuestos, logística y atención al cliente puedan responder con fiabilidad cuando una compra se inicia desde otra interfaz.",
                "Confianza y control: definir cómo reconocer agentes, comprobar consentimiento, establecer límites de gasto, autenticar operaciones, prevenir fraude y resolver incidencias."
            ]},
            {"h": "6. La hoja de ruta sensata empieza por tu tienda actual", "p": [
                "El orden importa. Primero corrige la información que ya afecta a los compradores: productos incompletos, precios incorrectos, inventario desactualizado y políticas difíciles de localizar. Después identifica qué datos y procesos conviene exponer mediante feeds, APIs o integraciones compatibles con tu plataforma y tu proveedor de pagos. Finalmente, prueba un caso de uso concreto con un proveedor y bajo criterios de éxito definidos.",
                "No todas las marcas necesitan habilitar checkout dentro de un asistente mañana. Algunas obtendrán más valor al hacer su catálogo más claro y accesible. Otras querrán experimentar con descubrimiento, comparación, atención o carritos asistidos. La decisión debe partir del cliente, el canal y la capacidad operativa, no de la presión por adoptar cada sigla nueva."
            ]},
            {"h": "Dónde entra Aicien", "p": [
                "Aicien trabaja en la preparación de esa base comercial. Aicien Scanner ofrece un diagnóstico técnico inicial de señales públicas relacionadas con el acceso, el catálogo, la confianza y la información vinculada con la compra. Aicien Audit permite validar los hallazgos con el contexto del negocio y construir una hoja de ruta; Aicien Connect puede implementar las mejoras acordadas.",
                "El alcance es deliberadamente claro: Scanner no reproduce una compra real dentro de ChatGPT, Gemini u otro agente, no mide si una IA recomendará una tienda y no certifica compatibilidad con todos los protocolos. Identifica condiciones técnicas observables para ayudar a decidir qué revisar después.",
                "El comercio agéntico no llegará como un interruptor que todas las tiendas activarán el mismo día. Se está construyendo pieza por pieza. Las marcas que entiendan desde ahora cómo se conectan catálogo, contenido, operaciones y pagos podrán tomar decisiones con evidencia, sin perseguir cada anuncio como si fuera una obligación."
            ]}
        ],
        "fuentes": [
            {"nombre": "OpenAI — Cómpralo en ChatGPT: pago instantáneo y protocolo de comercio agéntico (29 sep 2025)", "url": "https://openai.com/es-419/index/buy-it-in-chatgpt/"},
            {"nombre": "Shopify — The agentic commerce platform y UCP junto con Google (11 ene 2026)", "url": "https://www.shopify.com/news/ai-commerce-at-scale"},
            {"nombre": "Google — UCP checkout expands across Google and more platforms (10 dic 2026)", "url": "https://blog.google/products-and-platforms/products/shopping/ucp-checkout-expansion/"},
            {"nombre": "Visa — Intelligent Commerce Connect (8 abr 2026)", "url": "https://corporate.visa.com/en/sites/visa-perspectives/newsroom/visa-intelligent-commerce-connect-ai-shopping-for-businesses.html"},
            {"nombre": "Visa México — Agentic Ready se amplía a comercios y proveedores de pagos en América Latina y el Caribe (18 nov 2026)", "url": "https://www.visa.com.mx/acerca-de-visa/sala-de-noticias/notas-de-prensa/visa-amplia-agentic-ready-comercio-agentico-america-latina-caribe.html"},
            {"nombre": "Visa — Agentic Ready se amplía al ecosistema de aceptación (17 nov 2026)", "url": "https://corporate.visa.com/content/VISA/visacorporate/global/en/home/sites/visa-perspectives/newsroom/visa-agentic-ready-expansion.html"},
            {"nombre": "Mastercard — Transacciones de pagos agénticos en vivo en América Latina y el Caribe (24 mar 2026)", "url": "https://www.mastercard.com/news/latin-america/es/sala-de-prensa/comunicados-de-prensa/pr-es/2026/marzo/mastercard-impulsa-los-pagos-agenticos-en-america-latina-y-el-caribe-con-transacciones-en-vivo/"},
            {"nombre": "PayPal — Agent Ready overview (13 oct 2026)", "url": "https://developer.paypal.com/agent-ready/overview/"}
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
    } ,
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
                "En el estudio técnico de Aicien publicamos el alcance, la metodología y las limitaciones de la fotografía histórica. Los resultados son señales técnicas observadas, no una clasificación de calidad comercial."
            ]},
            {"h": "La investigación útil se puede repetir", "p": [
                "La siguiente medición debe conservar definiciones comparables, registrar cambios metodológicos y distinguir mejoras reales de cambios en la muestra. Publicar limitaciones no debilita un estudio: permite que otras personas entiendan qué se midió y qué queda pendiente."
            ]}
        ],
        "fuentes": [
            {"nombre": "Estudio técnico de Aicien", "url": "/estudio"}
        ]
    }

]

POR_SLUG = {a["slug"]: a for a in ARTICULOS}
POR_CATEGORIA = {c["slug"]: c for c in CATEGORIAS}
