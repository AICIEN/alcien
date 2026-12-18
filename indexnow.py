"""Avisa por IndexNow (Bing y los demás buscadores que lo usan) que cambiaron páginas de Al Cien.

Se corre a mano después de desplegar, nunca solo al arrancar la app:

    railway run python indexnow.py                   # manda todas las URL del sitemap
    railway run python indexnow.py --desde 2026-12-18  # solo las que cambiaron desde esa fecha (su lastmod)

`railway run` le pasa las variables del servicio: ESCANER_INDEXNOW_LLAVE (la llave, de 8 a 128 letras, números o
guiones) y ESCANER_URL_PUBLICA (https://aicien.com.mx). Sin la llave no hace nada y lo dice. Con la llave, la app
sirve /<llave>.txt para que IndexNow compruebe que el sitio es nuestro; el script revisa que ya esté publicada,
lee el sitemap del sitio desplegado (con el lastmod real de cada página) y manda las URL en un solo aviso.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from xml.etree import ElementTree

VARIABLE = "ESCANER_INDEXNOW_LLAVE"
EXTREMO = "https://api.indexnow.org/indexnow"
LLAVE_VALIDA = re.compile(r"^[A-Za-z0-9-]{8,128}$")  # lo que pide el protocolo
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
RESPUESTAS = {
    200: "listo: IndexNow recibió las URL.",
    202: "recibido: IndexNow todavía está comprobando la llave; las URL quedan en espera.",
    400: "IndexNow dice que el aviso está mal formado.",
    403: "IndexNow no aceptó la llave: revisa que /<llave>.txt tenga exactamente la llave.",
    422: "IndexNow dice que alguna URL no es de este sitio o que la llave no coincide.",
    429: "demasiados avisos seguidos: espera un rato antes de volver a intentar.",
}


def llave() -> str | None:
    """La llave de IndexNow si la variable existe y tiene el formato del protocolo; si no, None."""
    valor = os.environ.get(VARIABLE, "").strip()
    return valor if LLAVE_VALIDA.match(valor) else None


def urls_del_sitemap(xml: bytes, desde: str | None = None) -> list[str]:
    """Las <loc> del sitemap; con `desde` (AAAA-MM-DD), solo las que cambiaron ese día o después."""
    urls = []
    for url in ElementTree.fromstring(xml).findall("s:url", NS):
        loc = (url.findtext("s:loc", "", NS) or "").strip()
        lastmod = (url.findtext("s:lastmod", "", NS) or "").strip()
        if loc and (not desde or lastmod[:10] >= desde):
            urls.append(loc)
    return urls


def armar(base: str, llave_: str, urls: list[str]) -> dict:
    """El cuerpo JSON que pide IndexNow. Solo van las URL del mismo dominio que la llave."""
    host = urlsplit(base).hostname
    return {"host": host, "key": llave_, "keyLocation": f"{base}/{llave_}.txt",
            "urlList": [u for u in urls if urlsplit(u).hostname == host]}


def _obtener(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AlCien-IndexNow"}),
                                timeout=20) as r:
        return r.read()


def _enviar(cuerpo: dict) -> int:
    datos = json.dumps(cuerpo).encode("utf-8")
    peticion = urllib.request.Request(EXTREMO, data=datos, method="POST",
                                      headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(peticion, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main(argv: list[str] | None = None) -> int:
    opciones = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    opciones.add_argument("--desde", help="solo las URL con lastmod igual o posterior (AAAA-MM-DD)")
    opciones.add_argument("--base", help="dirección del sitio (si no, ESCANER_URL_PUBLICA)")
    args = opciones.parse_args(argv)

    llave_ = llave()
    if not llave_:
        if os.environ.get(VARIABLE, "").strip():
            print(f"{VARIABLE} no es una llave válida (de 8 a 128 letras, números o guiones). No mandé nada.")
        else:
            print(f"Falta {VARIABLE}: no mandé nada a IndexNow. Ponla en Railway, despliega y vuelve a correr esto.")
        return 0
    base = (args.base or os.environ.get("ESCANER_URL_PUBLICA", "")).strip().rstrip("/")
    if not base.startswith("https://"):
        print("Falta la dirección del sitio: pon ESCANER_URL_PUBLICA (https://...) o usa --base. No mandé nada.")
        return 1
    if args.desde and not re.match(r"^\d{4}-\d{2}-\d{2}$", args.desde):
        print("--desde va como AAAA-MM-DD. No mandé nada.")
        return 1

    try:
        publicada = _obtener(f"{base}/{llave_}.txt").decode("utf-8", "replace").strip()
    except (urllib.error.URLError, OSError) as e:
        publicada = f"error: {e}"
    if publicada != llave_:
        print(f"{base}/{llave_}.txt no devuelve la llave ({publicada[:60]!r}). ¿Ya desplegaste con {VARIABLE}? "
              "No mandé nada.")
        return 1
    try:
        urls = urls_del_sitemap(_obtener(f"{base}/sitemap.xml"), args.desde)
    except (urllib.error.URLError, OSError, ElementTree.ParseError) as e:
        print(f"No pude leer {base}/sitemap.xml: {e}. No mandé nada.")
        return 1

    cuerpo = armar(base, llave_, urls)
    if not cuerpo["urlList"]:
        print("No hay URL que avisar" + (f" con cambios desde {args.desde}." if args.desde else ".") + " No mandé nada.")
        return 0
    codigo = _enviar(cuerpo)
    print(f"Mandé {len(cuerpo['urlList'])} URL a IndexNow ({codigo}): {RESPUESTAS.get(codigo, 'respuesta inesperada.')}")
    for u in cuerpo["urlList"]:
        print(f"  {u}")
    return 0 if codigo in (200, 202) else 1


if __name__ == "__main__":
    sys.exit(main())
