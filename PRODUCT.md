# Product

<!-- impeccable:product-schema 1 -->

<!-- Escrito el 13 dic 2026 a partir de CLAUDE.md y del encargo del dueño, sin entrevista aparte: todo lo de aquí
     ya estaba decidido en esas dos fuentes. Si algo cambia, cámbialo aquí y en CLAUDE.md. -->

## Platform

web

## Users

Dueños y responsables de tiendas en línea medianas y grandes de México (Shopify, VTEX, WooCommerce, Tiendanube,
Magento). Llegan desde Instagram, una búsqueda o una recomendación, casi siempre desde el celular, con una duda:
si ChatGPT, Gemini o Perplexity pueden encontrar su tienda, entenderla y comprarle.

## Product Purpose

Al Cien escanea gratis una tienda y le da un puntaje del 0 al 100 en uno o dos minutos. El negocio es el embudo:
escaneo gratis, reporte completo de $199 MXN (precio de lanzamiento, antes $225) pagado con Stripe, y una llamada
para que Al Cien haga la implementación. Éxito: que el visitante escanee su tienda.

## Positioning

Es el único escáner hecho para tiendas de México que revisa la tienda como la recorre un agente de IA (entrar,
entender, confiar, comprar), con 18 revisiones públicas, un estudio propio de 100 tiendas grandes y la misma regla
aplicada a su propio sitio (aicien.com.mx: 94/100).

## Capabilities and Constraints

- 18 revisiones en 4 paradas (entrar, entender, confiar, comprar); puntaje 0 a 100; cinco niveles con nombre propio.
- El escaneo corre en segundo plano y la página muestra la parada real en la que va.
- Solo páginas públicas, sin iniciar sesión, máximo 60 peticiones por escaneo.
- La landing muestra solo el puntaje general gratis; el detalle está en el reporte completo.
- Stripe en producción sigue en modo de prueba por decisión del dueño.

## Brand Commitments

- El nombre siempre se escribe "Al Cien".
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
3. Lo que lee un agente es lo que importa: la página misma tiene que sacar 85 o más en su propio escáner.

## Accessibility & Inclusion

WCAG AA de contraste, foco visible, todo usable con teclado y `prefers-reduced-motion` respetado.
