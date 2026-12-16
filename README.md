# Escáner de comercio agéntico (v0.1)

Revisa si una tienda en línea está lista para que los agentes de IA (ChatGPT, Gemini, Perplexity, Claude, Copilot) la **encuentren, entiendan su catálogo y puedan comprar**. Entrega un puntaje de 0 a 100, las tres cosas que hay que arreglar primero y un reporte en español listo para mandar al cliente.

Sirve para las tres piezas del negocio:

1. **Gancho gratis** — la versión web (`web.py`): el prospecto pone su URL (y la de un competidor), deja su contacto y recibe su reporte.
2. **Auditoría pagada** — corres el escáner, lo complementas con revisión manual y vendes el plan de arreglos.
3. **Estudio de mercado** — `--lote` escanea 30–50 tiendas mexicanas y saca un CSV para publicar tu propio estudio.

## Instalación

Necesitas Python 3.10 o más nuevo.

```bash
pip install -r requirements.txt
```

## Uso desde la terminal

```bash
# Una tienda
python -m escaner_agentico https://tienda.com.mx --marca "Tu Marca" --contacto "https://wa.me/5215512345678"

# Contra sus competidores (genera además comparativo.html)
python -m escaner_agentico https://cliente.mx https://competidor1.mx https://competidor2.mx

# Estudio de mercado: un archivo con una URL por línea → resultados.csv + un reporte por tienda
python -m escaner_agentico --lote tiendas.txt --salida estudio
```

Opciones útiles: `--producto URL` (si el escáner no encuentra fichas solo), `--max-productos 6`, `--cta "texto del cierre"`, `--sin-prueba-agentes`.

Los reportes quedan en `reportes/` (HTML para el cliente y JSON con todo el detalle). Un escaneo hace unas 20–30 peticiones y tarda de 10 a 40 segundos por tienda.

## Versión web (el gancho gratis)

```bash
ESCANER_MARCA="Al Cien" ESCANER_CONTACTO="https://wa.me/52XXXXXXXXXX" \
ESCANER_AVISO_PRIVACIDAD="https://tudominio.mx/privacidad" python web.py
# abre http://127.0.0.1:8000
```

- La página de inicio es la landing de Al Cien (`escaner_agentico/plantillas/landing.html`): formulario en dos pasos
  (primero la URL, luego el contacto), reporte de ejemplo, cómo escaneamos y preguntas frecuentes.
- `ESCANER_CONTACTO` con una liga `https://` (WhatsApp o calendario) muestra el botón "Platícanos tu caso por WhatsApp".

- Cada escaneo guarda el contacto en `leads.csv` (fecha, nombre, correo, WhatsApp, URL, puntaje y competidor).
- Límite de 5 escaneos por IP por hora (`ESCANER_LIMITE_HORA`).
- En modo web el escáner **se niega a visitar IPs privadas** (protección contra SSRF). `ESCANER_PERMITIR_LOCAL=1` solo para pruebas.
- Se publica en Railway: los pasos están en `CLAUDE.md` (proyecto, volumen en `/data`, variables y dominio).
  Arranca con `gunicorn web:app`; `gunicorn.conf.py` toma el puerto de `PORT` y `/salud` sirve de healthcheck.
- `/privacidad` trae un borrador de aviso de privacidad (obligatorio en México al pedir datos personales):
  complétalo con `ESCANER_RESPONSABLE` y `ESCANER_CORREO_PRIVACIDAD` y revísalo con un abogado.
- Los contactos se descargan en `/admin/contactos.csv` con la clave de `ESCANER_ADMIN_CLAVE`.

## Qué revisa (18 puntos, 100 en total)

| Pilar | Revisión | Puntos |
|---|---|---|
| **Acceso de agentes (26)** | robots.txt legible | 2 |
| | Bots de búsqueda de IA permitidos en robots.txt | 10 |
| | El sitio deja entrar a agentes que se identifican (prueba en vivo con ChatGPT-User, OAI-SearchBot, PerplexityBot, Claude-User) | 11 |
| | HTTPS y tiempo de respuesta | 3 |
| **Catálogo legible (40)** | Sitemap disponible y sano (sin 404 ni otros dominios) | 4 |
| | Sitemap actualizado | 4 |
| | Datos estructurados de producto (schema.org) | 8 |
| | Precio, moneda y disponibilidad legibles | 8 |
| | Códigos de producto (GTIN/SKU) y marca | 4 |
| | Ficha visible sin JavaScript | 8 |
| | Envíos y devoluciones en datos estructurados | 4 |
| **Confianza y políticas (14)** | Políticas de envíos y devoluciones legibles | 7 |
| | Datos de la empresa y contacto | 4 |
| | Metadatos de las fichas | 3 |
| **Capacidad de compra (20)** | Perfil de compra para agentes (UCP en `/.well-known/ucp`) | 5 |
| | Carrito legible sin JavaScript | 6 |
| | Botón de compra en el HTML | 5 |
| | Sin CAPTCHA en el camino de compra | 4 |

Informativos (no suman ni restan): bots de entrenamiento bloqueados (GPTBot, ClaudeBot…) y `llms.txt`.

**Puntaje:** se calcula sobre lo que sí se pudo evaluar; la *cobertura* dice qué porcentaje del total se revisó. Niveles: 85+ Listo para agentes · 70+ Bien encaminado · 50+ Visible con fricción · 30+ Difícil de leer · menos de 30 Invisible para agentes.

## Límites (dilos en la venta, generan confianza)

- Lee el HTML **sin ejecutar JavaScript**, igual que muchos rastreadores. Es justo lo que se quiere medir, pero no reemplaza probar con un agente con navegador.
- La prueba en vivo manda el nombre del agente desde tu servidor. Si el firewall del cliente valida la IP real de cada agente, puede bloquear la prueba y dejar pasar al agente verdadero: confírmalo en sus registros.
- Algunos sitios grandes bloquean cualquier visita automatizada (por la huella del navegador, no por el nombre). El reporte lo marca con cobertura baja: ahí entra la revisión manual.
- Los pesos son una propuesta de producto, no un estándar. Ajústalos en `escaner_agentico/escaner.py`.
- Los consejos por plataforma (`plataformas.py`) reflejan lo anunciado a diciembre de 2026. Revísalos cada trimestre.

## Pruebas

```bash
python -m pytest -q                 # 15 pruebas contra tiendas falsas locales
python -m pruebas.tiendas_demo      # levanta Casa Nopal (:8701) y MegaShop Demo (:8702) para jugar
```

## Siguiente versión

- Comparar el HTML crudo contra la página renderizada con navegador (Playwright) para mostrar qué se pierde sin JavaScript.
- Prueba de compra con un agente real hasta antes de pagar.
- Medición de visibilidad: qué responden ChatGPT, Gemini y Perplexity a las preguntas de la categoría (base del monitoreo mensual).
- Re-escaneo mensual con correo automático y versión «marca blanca» para agencias.
