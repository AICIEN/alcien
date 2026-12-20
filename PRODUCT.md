# Aicien — Product & Business Model

## Positioning

Aicien es una empresa de **AI Commerce Enablement**: evalúa y ayuda a preparar la infraestructura de ecommerce para que los sistemas de IA puedan descubrir una tienda, interpretar su oferta comercial y acceder a información útil durante la experiencia de compra. No promete posiciones en respuestas de IA ni garantiza compras autónomas.

## Offer architecture

1. **Aicien Scanner — gratuito y disponible.** Diagnóstico automatizado inicial basado en señales técnicas observables. El resultado es una fotografía del sitio, no una certificación ni una prueba completa de experiencia agéntica.
2. **Aicien Audit — servicio consultivo.** Evaluación más profunda, revisión de hallazgos y hoja de ruta priorizada. Alcance y precio se cotizan según catálogo, plataforma y complejidad; no se asume que el escáner automatiza todo el trabajo de auditoría.
3. **Aicien Connect — implementación por proyecto.** Acompañamiento técnico para ejecutar mejoras acordadas. Cada proyecto define plataforma, entregables, responsables, dependencias, precio y calendario.
4. **Aicien Monitor — piloto / en validación.** Concepto de seguimiento periódico. No debe venderse como producto automatizado de disponibilidad general hasta validar operación, alertas y métricas.

El reporte automatizado de pago existente puede mantenerse como producto de autoservicio de entrada, diferenciado de Aicien Audit. No romper su flujo de checkout hasta validar una transición comercial.

## Commercial principles

- Vender resultados verificables y trabajo delimitado, no promesas de ranking o visibilidad garantizada.
- Trabajar con las plataformas existentes del comercio; no posicionar Aicien como reemplazo de Shopify, VTEX, WooCommerce o proveedores de pago.
- Priorizar servicios y aprendizaje de clientes antes de construir una plataforma SaaS amplia.
- Los precios de Audit y Connect se determinan por alcance; cualquier rango interno es hipótesis hasta validarse con ventas.
- Monitor permanece como piloto hasta que el proceso recurrente sea real y medible.

## Measurement boundaries

El Scanner no ejecuta JavaScript como navegador, no inicia sesión, no realiza compras reales ni valida por sí solo la experiencia completa de un agente. Sus puntuaciones son una metodología propia y no un estándar de la industria.

<!-- impeccable:product-schema 1 -->

<!-- Escrito el 13 dic 2026 a partir de CLAUDE.md y del encargo del dueño, sin entrevista aparte: todo lo de aquí
     ya estaba decidido en esas dos fuentes. Si algo cambia, cámbialo aquí y en CLAUDE.md. -->

## Platform

web

## Users

Dueños y responsables de ecommerce medianos y grandes en México (Shopify, VTEX, WooCommerce, Tiendanube y Magento). Necesitan entender si los sistemas de IA pueden descubrir su tienda, interpretar su catálogo y acceder a información comercial útil durante una experiencia de compra.

## Product Purpose

El embudo actual comienza con Aicien Scanner (gratuito), continúa con el reporte automatizado de $199 MXN (precio de lanzamiento documentado; antes $225) y puede convertir a servicios consultivos o de implementación. El Tablero guiado ($1,000 MXN, servicio acompañado que se entrega manualmente) sigue siendo una oferta operativa existente. Aicien Audit y Aicien Connect estructuran la evolución consultiva y de implementación. Aicien Monitor permanece en validación. Éxito: escaneos cualificados, compras del reporte y oportunidades de servicios; no solo volumen de formularios.

## Positioning

Aicien se posiciona como una empresa de AI Commerce Enablement. El Scanner evalúa señales técnicas observables relacionadas con acceso, catálogo, confianza e información asociada a la compra mediante 18 revisiones ponderadas y una metodología propia. El estudio de 100 tiendas mexicanas y el resultado de aicien.com.mx (94/100, medido el 13 dic 2026) son activos de evidencia, no una certificación ni un estándar de mercado.

## Capabilities and Constraints

- 18 revisiones ponderadas en 4 áreas (entrar, entender, confiar, comprar), más comprobaciones informativas que no suman ni restan; puntaje 0 a 100 y cinco niveles propios.
- El escaneo corre en segundo plano y la página muestra la etapa real en la que va.
- Solo consulta páginas públicas; no inicia sesión, no ejecuta JavaScript ni realiza compras; máximo 60 peticiones por escaneo.
- El puntaje gratuito muestra el resultado general; el reporte automatizado contiene el detalle.
- La metodología evalúa señales del sitio, no la presencia de una tienda en respuestas de asistentes ni la experiencia completa de compra de un agente.
- El estado de Stripe debe verificarse en la configuración antes de describirlo como modo de prueba o producción.

## Brand Commitments

- La marca pública y el repositorio todavía usan dos denominaciones: el sitio/logotipo muestran "Al Cien" y la estrategia/portfolio se documentan como "Aicien". Esta arquitectura de marca está pendiente de definición; no renombrar el logotipo ni migrar todas las páginas sin una decisión explícita.
- Fondo Alabaster #F7F4EC, texto Carbón #111111, Plus Jakarta Sans.
- Un solo color de acento a la vez, el del nivel: Grana #9E1B1B (0–49), Cempasúchil #F4C430 (50–84),
  Agave #1E6B4B (85–100). El Cempasúchil no va como texto sobre Alabaster: va como bloque detrás de texto Carbón.
- El marco de escaneo de 4 esquinas es el recurso de la marca; los corchetes del logo son ese marco.
- Voz: español de México, claro, sin tecnicismos sin traducir, sin humo de IA. Cada "Escanear mi tienda gratis"
  de la landing lleva su línea con "porque".
- Prohibido: gradientes, brillos, glassmorphism, robots, cerebros, íconos de stock, etiquetas en mayúsculas,
  textos separados con punto medio, una palabra resaltada en otro color, tarjetas de cifras en fila, números
  grandes fuera del estudio, imágenes, personas o UI generadas con IA.

## Evidence on Hand

- Estudio de 100 tiendas grandes de México (10 dic 2026): `escaner_agentico/estudio.py`.
- Escaneo real de aicien.com.mx (13 dic 2026, 94/100): `muestra/aicien-2026-12-13.json`.
- Grabación real del escáner escaneando aicien.com.mx (13 dic 2026): `static/escaneo-aicien.mp4`, con su
  primer cuadro (`escaneo-aicien.jpg`) y el último (`escaneo-aicien-resultado.jpg`).
- No hay testimonios, clientes ni casos publicados: no se inventan.

## Product Principles

1. Probar, no prometer: todo lo que se muestra es el escáner real o está marcado como ejemplo.
2. El escaneo gratis es la puerta: nada distrae del formulario.
3. Medir, no inferir: distinguir con claridad entre acceso técnico, interpretación de contenido, visibilidad en respuestas de IA y compra agéntica real. Son capacidades relacionadas, pero no equivalentes.

## Accessibility & Inclusion

WCAG AA de contraste, foco visible, todo usable con teclado y `prefers-reduced-motion` respetado.
