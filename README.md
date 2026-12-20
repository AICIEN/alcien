# Aicien — AI Commerce Enablement

Aicien evalúa y ayuda a preparar tiendas en línea para un ecosistema donde los asistentes y agentes de IA participan en el descubrimiento, evaluación y compra de productos. El escáner es el punto de entrada del producto, no la totalidad de la propuesta de valor.

## Modelo de oferta

- **Aicien Scanner:** diagnóstico técnico inicial gratuito.
- **Aicien Audit:** auditoría consultiva profunda y hoja de ruta priorizada; servicio cotizado por alcance.
- **Aicien Connect:** implementación por proyecto, con entregables y tiempos acordados.
- **Aicien Monitor:** seguimiento recurrente en fase piloto; no se presenta como producto automatizado de disponibilidad general.

El escáner mide señales observables del sitio. No certifica preparación integral, no realiza compras reales y no garantiza que un asistente recomiende o utilice una tienda.

## AI Commerce Insights

El centro editorial vive en `/insights` y reúne cinco líneas: Fundamentos, Estrategia, Tecnología, Readiness e Investigación. Cada artículo tiene URL canónica, metadatos para compartir, datos estructurados Article y enlaces a sus fuentes. El feed RSS está disponible en `/feed.xml`; el hub y sus artículos se incorporan al sitemap y a `llms.txt`.

El contenido editorial explica el ecosistema y sus límites. No presenta las señales técnicas del scanner como garantía de visibilidad, recomendaciones o ventas.

## Scanner — funcionamiento actual

Evalúa señales técnicas que pueden facilitar que sistemas de IA accedan a una tienda, interpreten su catálogo y encuentren información comercial relevante. Entrega un puntaje metodológico de 0 a 100, tres prioridades y un reporte en español. No ejecuta JavaScript, no realiza compras reales y no garantiza recomendaciones ni visibilidad en asistentes.

El embudo y la oferta se organizan así:

1. **Aicien Scanner:** diagnóstico técnico inicial gratuito.
2. **Reporte completo:** producto automatizado de autoservicio; precio de lanzamiento documentado de $199 MXN, sujeto a la configuración comercial vigente. No equivale a una auditoría consultiva.
3. **Tablero guiado:** servicio acompañado existente, entregado manualmente; no debe describirse como un panel SaaS ni como monitoreo automatizado.
4. **Aicien Audit:** revisión consultiva y hoja de ruta priorizada, cotizada según alcance.
5. **Aicien Connect:** implementación por proyecto con entregables acordados.
6. **Aicien Monitor:** concepto de seguimiento periódico en fase piloto; no está disponible como producto automatizado general.

### Operación manual del Tablero guiado

Cada compra nueva genera un aviso interno para contactar al cliente y un correo de confirmación. El equipo puede gestionar el cumplimiento desde `/admin/tablero` (protegido con `ESCANER_ADMIN_CLAVE`): Por contactar → Contactado → Diagnóstico en curso → Ruta enviada → Cambios en curso → En revisión → Completado. El campo de nota conserva el siguiente paso y el contexto operativo. Este flujo es deliberadamente humano; no simula automatización ni afirma que Aicien ejecuta cambios dentro de la tienda.

El estudio de mercado (`--lote`) permite analizar tiendas mexicanas y producir datos para investigación propia.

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
| **Capacidad de compra (20)** | Perfil UCP con estructura básica en `/.well-known/ucp` (versión, servicios y manejadores de pago) | 5 |
| | Carrito legible sin JavaScript | 6 |
| | Botón de compra en el HTML | 5 |
| | Señales de CAPTCHA en el HTML público de páginas revisadas (inicio, fichas y carrito) | 4 |

Informativos (no suman ni restan): bots de entrenamiento bloqueados (GPTBot, ClaudeBot…) y `llms.txt`.

**Puntaje:** se calcula sobre lo que sí se pudo evaluar; la *cobertura* dice qué porcentaje del total se revisó. Los niveles técnicos son: 85–100 Base técnica sólida · 70–84 Señales favorables · 50–69 Con fricción técnica · 30–49 Barreras importantes · 0–29 Barreras críticas. No es una certificación ni un estándar de la industria.

## Límites (dilos en la venta, generan confianza)

- Lee el HTML **sin ejecutar JavaScript**. Esto permite medir qué está disponible en el código inicial, pero no reemplaza probar la tienda con un agente que use navegador.
- La prueba en vivo manda el nombre del agente desde tu servidor. Si el firewall del cliente valida la IP real de cada agente, puede bloquear la prueba y dejar pasar al agente verdadero: confírmalo en sus registros.
- Algunos sitios grandes bloquean cualquier visita automatizada (por la huella del navegador, no por el nombre). El reporte lo marca con cobertura baja: ahí entra la revisión manual.
- Los pesos son una propuesta de producto, no un estándar. Ajústalos en `escaner_agentico/escaner.py`.
- Los consejos por plataforma (`plataformas.py`) reflejan lo anunciado a diciembre de 2026. Revísalos cada trimestre.

## Pruebas

```bash
python -m pytest -q                 # suite de regresión, seguridad y tiendas demo locales
python -m pruebas.tiendas_demo      # levanta Casa Nopal (:8701) y MegaShop Demo (:8702) para jugar
```

## Siguiente versión

- Comparar el HTML crudo contra la página renderizada con navegador (Playwright) para mostrar qué se pierde sin JavaScript.
- Prueba de compra con un agente real hasta antes de pagar.
- Medición de visibilidad: qué responden ChatGPT, Gemini y Perplexity a las preguntas de la categoría (base del monitoreo mensual).
- Re-escaneo mensual con correo automático y versión «marca blanca» para agencias.
