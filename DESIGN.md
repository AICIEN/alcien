# Diseño de Al Cien

La página es un escaneo. Un solo marco de cuatro esquinas, el mismo de los corchetes del logo, encuadra lo que se
está midiendo en cada sección, viaja entre secciones y termina otra vez como los corchetes del logo al cierre.
Todo lo demás se queda quieto y callado para que el marco sea lo único que se mueve.

## Color

| Token | Valor | Uso |
|---|---|---|
| `--bg` Alabaster | `#F7F4EC` | Fondo de todas las páginas |
| `--ink` Carbón | `#111111` | Texto, foco, barras de datos |
| `--arena` | fondo de banda | Bandas alternas (lectura, qué revisamos, preguntas) |
| `--carbon` | banda oscura | "Prepara tu tienda", servicios, pie |
| `--grana` | `#9E1B1B` | Nivel 0 a 49 y botones principales (`--grana2` `#7F1515` al pasar el mouse) |
| `--cempa` | `#F4C430` | Nivel 50 a 84. Nunca como texto sobre Alabaster: va de bloque detrás de texto Carbón |
| `--agave` | `#1E6B4B` | Nivel 85 a 100 |

Regla (15 dic 2026, a pedido del dueño: más color): cada sección lleva un color plano de la marca y dentro de cada
sección hay un solo acento. Orden de la landing: inicio (Alabaster con el escaneo sobre campo de color), lectura (arena),
estudio (Grana), por qué importa (Alabaster, gráfica en Carbón con barras Cempasúchil), qué revisamos (Carbón),
reporte (imagen sobre campo Cempasúchil), niveles (arena), servicios (Agave), cómo escaneamos (Alabaster),
preguntas (arena), cierre (Cempasúchil con texto Carbón), pie (Carbón). Texto sobre Grana, Agave y Carbón: Alabaster.
Sobre Cempasúchil: Carbón. Las bandas oscuras llevan la clase `oscura` y el marco se vuelve Alabaster en ellas.
Lo que muestra un nivel sigue su color (41 en Grana, 94 en Agave); en el rango Cempasúchil, número y marco van en Carbón
y el color va de bloque (pastilla o campo). Mientras el escáner trabaja todavía no hay nivel: la pantalla de espera
usa solo Alabaster sobre Carbón.

Prohibido: gradientes, brillos, vidrio esmerilado (`backdrop-filter`), robots, cerebros, íconos de stock.

## Tipografía

Plus Jakarta Sans sola (800 para títulos y cifras, 500 a 700 para texto). Cifras con `tabular-nums`; no hay fuente
mono. Sin etiquetas en mayúsculas, sin textos separados con punto medio, sin flechas en ligas, sin una palabra
resaltada en otro color. Los números grandes solo en el estudio (el 6 de 100).

## El marco (`static/marco.js`)

- Capa fija `.marco-capa` con cuatro esquinas de 6 px de grueso (5 px en celular). No recibe clics.
- Cada sección marca su escena con `data-escena`; dentro, `data-marco` señala qué puede encuadrar.
  Opciones: `data-marco-color` (tinta, grana, cempa, agave, claro), `data-marco-pad`, `data-marco-forma="logo"`.
- Elige el objetivo más cercano al 45 % de la pantalla, con histéresis para no brincar.
- Al cargar (arriba de la página, sin `#ancla`): sale de los corchetes del logo del menú y se cierra sobre el formulario.
- Lectura de la ficha: encuadra nombre, precio, envío y botón; cada fila de la lista "se lee" al encuadrarla
  y al final encuadra el 41. Las filas sin leer se ven tenues, nunca invisibles.
- Responde al visitante: pasar el mouse por una fila encuadra su parte de la ficha; elegir un nivel lo encuadra.
- Al escanear: crece hasta la pantalla de progreso (`escaneo:espera`) y le cede su lugar; `escaneo:cerrada` lo regresa.
- Al cierre se posa en los corchetes del logo grande y estos aparecen (`.tomado`).
- Curvas: `--mueve` (power3.inOut) para viajar, `--sale` (expo.out) para entrar. Viaje 550 ms, primer viaje 850 ms.
- `prefers-reduced-motion: reduce`: el marco salta sin viajar, nada se queda oculto, el video no arranca solo
  y muestra el cuadro del resultado.

## Piezas

- Botón principal (escanear, ver el puntaje, pagar, agendar): Grana con texto Alabaster (7.3:1), radio 10 px, se hunde
  a `scale(.97)` al presionar; hover solo con mouse, en Grana oscuro `#7F1515` (9.5:1). Deshabilitado: gris suave
  `#4A463F` con texto Alabaster (8.5:1), sin opacidad. Cambio N-05 (18 dic 2026). Los correos usan el
  mismo Grana con texto blanco (8:1).
  En bandas oscuras: `btn-claro` (Alabaster con texto Carbón).
- Pastillas: `pild-grana` para lo que el agente no ve; `pild-neutra` (contorno) para lo que sí lee.
- Cifras del estudio: filas apiladas (cifra a la izquierda, explicación a la derecha), nunca tarjetas en fila.
- Producto mostrado: siempre datos reales del escáner. En el inicio, el escaneo de aicien.com.mx (13 dic 2026,
  `muestra/aicien-2026-12-13.json`) se repite en HTML parada por parada: el puntaje suma los puntos de cada parada
  (26 + 39.2 + 14 + 15 = 94) y el campo toma el color del nivel por el que pasa. Corre una vez al verse, se puede
  repetir con su botón y con menos movimiento queda quieto en 94. `static/reporte-aicien.jpg` es el reporte pagado
  real con el diseño actual. El video `static/escaneo-aicien.mp4` ya no sale en la landing: muestra el diseño viejo.
- Cada "Escanear mi tienda gratis" de la landing lleva debajo su línea con "porque".
