"""Línea de comandos del escáner.

  python -m escaner_agentico https://tienda.com
  python -m escaner_agentico https://tienda.com https://competidor.com      (agrega un comparativo)
  python -m escaner_agentico --lote tiendas.txt --salida estudio            (estudio de mercado + CSV)
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .escaner import PILARES, EscaneoFallido, escanear
from .reporte import a_json, escribir_csv, fila_csv, fila_error, html_reporte


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")[:60] or "sitio"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="escaner_agentico",
                                description="Revisa si una tienda en línea está lista para agentes de IA.")
    p.add_argument("urls", nargs="*", help="Tienda(s) a revisar. Con varias, también se genera un comparativo.")
    p.add_argument("--lote", type=Path, help="Archivo de texto con una URL por línea (para estudios).")
    p.add_argument("--producto", action="append", default=[],
                   help="URL de una ficha de producto de la primera tienda (se puede repetir).")
    p.add_argument("--max-productos", type=int, default=4, help="Fichas a revisar por tienda (4 por defecto).")
    p.add_argument("--salida", type=Path, default=Path("reportes"), help="Carpeta de salida (reportes/).")
    p.add_argument("--marca", help="Tu marca, para el encabezado del reporte.")
    p.add_argument("--contacto", help="Liga o dato para el botón final, p. ej. https://wa.me/5215512345678")
    p.add_argument("--cta", help="Texto del bloque final del reporte.")
    p.add_argument("--sin-prueba-agentes", action="store_true",
                   help="No hacer la prueba en vivo identificándose como agentes de IA.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = p.parse_args(argv)

    urls = list(args.urls)
    if args.lote:
        lineas = args.lote.read_text(encoding="utf-8").splitlines()
        urls += [l.strip() for l in lineas if l.strip() and not l.strip().startswith("#")]
    if not urls:
        p.error("indica al menos una URL o un archivo con --lote")

    args.salida.mkdir(parents=True, exist_ok=True)
    resultados, filas = [], []
    usados: set[str] = set()
    for i, url in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {url} …", flush=True)
        try:
            r = escanear(url, productos=args.producto if i == 1 else None,
                         max_productos=args.max_productos, probar_agentes=not args.sin_prueba_agentes)
        except EscaneoFallido as exc:
            print(f"    no se pudo: {exc}")
            filas.append(fila_error(url, str(exc)))
            continue
        except KeyboardInterrupt:
            print("\nInterrumpido.")
            break
        except Exception as exc:  # una tienda rara no tira el lote: las demás siguen
            print(f"    error interno: {type(exc).__name__}: {exc}")
            filas.append(fila_error(url, f"error interno: {type(exc).__name__}"))
            continue
        resultados.append(r)
        filas.append(fila_csv(r))
        nombre = _slug(urlsplit(r.url_final).netloc)
        if nombre in usados:  # dos tiendas que redirigen al mismo dominio: cada una con su reporte
            nombre = f"{nombre}-{i}"
        usados.add(nombre)
        reporte = html_reporte([r], marca=args.marca, contacto=args.contacto, cta=args.cta)
        (args.salida / f"reporte-{nombre}.html").write_text(reporte, encoding="utf-8")
        (args.salida / f"reporte-{nombre}.json").write_text(a_json(r), encoding="utf-8")
        pilares = " · ".join(f"{n.split()[0].lower()} {r.pilares[c] if r.pilares[c] is not None else '—'}"
                             for c, n in PILARES.items())
        print(f"    {r.puntaje}/100 · {r.nivel} · {pilares} · cobertura {r.cobertura}%")

    if len(resultados) > 1:
        comparativo = html_reporte(resultados, marca=args.marca, contacto=args.contacto, cta=args.cta)
        (args.salida / "comparativo.html").write_text(comparativo, encoding="utf-8")
    if args.lote or len(urls) > 1:
        escribir_csv(filas, args.salida / "resultados.csv")
    print(f"\nListo. Reportes en: {args.salida.resolve()}")
    return 0 if resultados else 1


if __name__ == "__main__":
    sys.exit(main())
