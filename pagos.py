"""Cobro del reporte completo con Stripe Checkout (API directa, sin SDK).

Variables de entorno (las pone el dueño en Railway; nunca en el código):
  STRIPE_SECRET_KEY      sk_test_... para pruebas, sk_live_... en producción.
  STRIPE_WEBHOOK_SECRET  whsec_... del endpoint /stripe/webhook (opcional pero recomendado: entrega el reporte
                         aunque el cliente cierre la página después de pagar).

Flujo: /pagar/<folio> crea una sesión de Checkout y manda al cliente a Stripe. Al pagar, Stripe lo regresa a
/pagado/<folio>?session_id=..., donde se confirma el pago contra la API. El webhook es la segunda vía.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time

import requests

API = "https://api.stripe.com/v1"
CLAVE = os.environ.get("STRIPE_SECRET_KEY", "")
SECRETO_WEBHOOK = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
TOLERANCIA = 300  # segundos de diferencia aceptados en la firma del webhook


class ErrorDePago(RuntimeError):
    pass


def configurado() -> bool:
    return CLAVE.startswith(("sk_test_", "sk_live_", "rk_test_", "rk_live_"))


def modo_prueba() -> bool:
    return "_test_" in CLAVE


def _pedir(metodo: str, ruta: str, datos: dict | None = None) -> dict:
    try:
        r = requests.request(metodo, f"{API}{ruta}", data=datos, timeout=20,
                             headers={"Authorization": f"Bearer {CLAVE}"})
    except requests.RequestException as exc:
        raise ErrorDePago(f"No se pudo hablar con Stripe: {type(exc).__name__}") from exc
    cuerpo = r.json() if r.content else {}
    if r.status_code >= 400:
        mensaje = (cuerpo.get("error") or {}).get("message") or f"HTTP {r.status_code}"
        raise ErrorDePago(f"Stripe respondió: {mensaje}")
    return cuerpo


def crear_sesion(folio: str, correo: str | None, tienda: str, centavos: int, url_exito: str,
                 url_cancelar: str) -> str:
    """Crea la sesión de Checkout y devuelve la URL de pago de Stripe."""
    datos = {
        "mode": "payment",
        "locale": "es-419",
        "client_reference_id": folio,
        "metadata[folio]": folio,
        "payment_intent_data[metadata][folio]": folio,
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": "mxn",
        "line_items[0][price_data][unit_amount]": str(centavos),
        "line_items[0][price_data][product_data][name]": f"Reporte completo · {tienda}"[:250],
        "line_items[0][price_data][product_data][description]":
            "Tus prioridades, las 18 revisiones con qué hacer en cada una y qué bots de IA pueden entrar a tu tienda.",
        "success_url": url_exito,
        "cancel_url": url_cancelar,
    }
    if correo:
        datos["customer_email"] = correo
    sesion = _pedir("POST", "/checkout/sessions", datos)
    if not sesion.get("url"):
        raise ErrorDePago("Stripe no regresó la liga de pago.")
    return sesion["url"]


def sesion_pagada(sesion_id: str, folio: str) -> bool:
    """True si la sesión es de ese folio y ya está pagada (Stripe la confirma, no el navegador)."""
    if not sesion_id.startswith("cs_"):
        return False
    sesion = _pedir("GET", f"/checkout/sessions/{sesion_id}")
    return ((sesion.get("metadata") or {}).get("folio") == folio
            and sesion.get("payment_status") in ("paid", "no_payment_required"))


def leer_webhook(cuerpo: bytes, firma: str, secreto: str | None = None, ahora: float | None = None) -> dict | None:
    """Valida la firma Stripe-Signature y devuelve el evento, o None si no es auténtico."""
    secreto = secreto if secreto is not None else SECRETO_WEBHOOK
    if not secreto or not firma:
        return None
    partes: dict[str, list[str]] = {}
    for trozo in firma.split(","):
        k, _, v = trozo.strip().partition("=")
        partes.setdefault(k, []).append(v)
    try:
        marca = int(partes.get("t", [""])[0])
    except ValueError:
        return None
    if abs((ahora or time.time()) - marca) > TOLERANCIA:
        return None
    esperada = hmac.new(secreto.encode(), f"{marca}.".encode() + cuerpo, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(esperada, v) for v in partes.get("v1", [])):
        return None
    try:
        return json.loads(cuerpo)
    except ValueError:
        return None


def folio_pagado(evento: dict) -> tuple[str, str] | None:
    """(folio, id de sesión) si el evento dice que una sesión de Checkout quedó pagada."""
    if evento.get("type") not in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        return None
    sesion = (evento.get("data") or {}).get("object") or {}
    folio = (sesion.get("metadata") or {}).get("folio") or sesion.get("client_reference_id")
    if folio and sesion.get("payment_status") in ("paid", "no_payment_required"):
        return folio, sesion.get("id", "")
    return None
