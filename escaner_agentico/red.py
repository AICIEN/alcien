"""Cliente HTTP del escáner.

Hace pocas peticiones por sitio, mide tiempos, sigue redirecciones a mano (para poder
validar cada destino) y, en modo seguro, se niega a visitar IPs privadas. El modo
seguro es obligatorio cuando el escáner corre como página pública (evita SSRF).

En modo seguro la dirección se revisa dos veces: antes de cada petición (para dar un
mensaje claro) y otra vez al abrir la conexión, que se abre a la misma IP que se revisó.
Así un dominio no puede contestar una IP pública en la revisión y una interna después.
"""

from __future__ import annotations

import codecs
import ipaddress
import math
import re
import socket
import threading
import time
import zlib
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, NameResolutionError, NewConnectionError
from urllib3.util import connection as _conexion

from .paginas import texto_visible

UA_NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Cadenas de user agent con las que se identifican los agentes de IA. Para los
# firewalls lo que cuenta es el token (ChatGPT-User, PerplexityBot, etc.).
UA_AGENTES = {
    "ChatGPT-User": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; "
                    "ChatGPT-User/1.0; +https://openai.com/bot",
    "OAI-SearchBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; "
                     "OAI-SearchBot/1.0; +https://openai.com/searchbot",
    "PerplexityBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; "
                     "PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
    "Claude-User": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; "
                   "Claude-User/1.0; +Claude-User@anthropic.com)",
}

CABECERAS_BASE = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-MX,es;q=0.9,en;q=0.8",
}

# Señales de páginas de desafío (captcha / "verifica que eres humano") de los
# proveedores de seguridad más comunes.
MARCAS_RETO = (
    "cf_chl_opt", "<title>just a moment", "attention required! | cloudflare",
    "captcha-delivery.com", "px-captcha", "request unsuccessful. incapsula",
)
# Estas también salen en páginas normales (junto a un formulario de boletín o contacto): solo cuentan si la respuesta
# trae un código de bloqueo o la página casi no dice nada más.
FRASES_RETO = ("cf-chl", "verify you are human", "verifica que eres humano", "are you a robot")
PALABRAS_DE_RETO = 120

ESTADOS_BLOQUEO = {401, 403, 406, 429, 451, 503}

# Modo seguro: una tienda pública contesta en los puertos de siempre.
PUERTOS_PERMITIDOS = {80, 443}
NOMBRES_INTERNOS = ("localhost", ".localhost", ".internal", ".local", ".lan", ".home.arpa")
NAT64 = ipaddress.ip_network("64:ff9b::/96")
NO_PERMITIDO = "destino no permitido"
TARDO = "la respuesta tardó demasiado"
SIN_PETICIONES = "se alcanzó el límite de peticiones del escaneo"
SIN_TIEMPO = "se acabó el tiempo del escaneo"

# Sockets que abrió cada hilo en modo seguro, para que el vigía pueda cortarlos.
_hilo = threading.local()


def _sockets_del_hilo() -> list:
    if not hasattr(_hilo, "sockets"):
        _hilo.sockets = []
    return _hilo.sockets


class _Vigia:
    """Corta una petición que se pasa de tiempo. El timeout de requests cuenta entre un byte y otro, así que un
    servidor que manda gota a gota lo esquiva; esto pone un tope de reloj a toda la petición."""

    def __init__(self, segundos: float):
        self.corto = False
        self._sockets = _sockets_del_hilo()
        self._respuesta = None
        self._reloj = threading.Timer(segundos, self._cortar)
        self._reloj.daemon = True
        self._reloj.start()

    def vigilar(self, respuesta) -> None:
        self._respuesta = respuesta

    def _cortar(self) -> None:
        self.corto = True
        sockets = list(self._sockets)
        try:
            sockets.append(self._respuesta.raw._connection.sock)
        except AttributeError:
            pass
        for s in sockets:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass

    def parar(self) -> None:
        self._reloj.cancel()


@dataclass
class Respuesta:
    url: str
    url_final: str
    estado: int | None
    encabezados: dict[str, str]
    contenido: bytes
    texto: str
    segundos: float
    error: str | None = None
    redirecciones: list[str] = field(default_factory=list)
    recortada: bool = False  # pesaba más que el tope y solo se leyó el principio

    @property
    def ok(self) -> bool:
        return self.error is None and self.estado is not None and 200 <= self.estado < 300

    @property
    def es_reto(self) -> bool:
        muestra = self.texto[:30000].lower()
        if any(marca in muestra for marca in MARCAS_RETO):
            return True
        return any(frase in muestra for frase in FRASES_RETO) and (
            self.estado in (403, 429, 503) or len(texto_visible(self.texto).split()) < PALABRAS_DE_RETO)

    @property
    def bloqueada(self) -> bool:
        return self.estado in ESTADOS_BLOQUEO or self.es_reto

    @property
    def leible(self) -> bool:
        """Respondió bien y no es una página de desafío."""
        return self.ok and not self.es_reto


class Cliente:
    def __init__(self, timeout: float = 15, pausa: float = 0.25, max_bytes: int = 4_000_000,
                 max_peticiones: int = 60, modo_seguro: bool = False, limite_total: float = 300,
                 limite_respuesta: float = 30):
        self.sesion = requests.Session()
        if modo_seguro:
            # Sin proxies ni .netrc del entorno, y cada conexión vuelve a revisar la IP a la que se abre.
            self.sesion.trust_env = False
            adaptador = _AdaptadorSeguro()
            self.sesion.mount("http://", adaptador)
            self.sesion.mount("https://", adaptador)
        self.timeout = timeout
        self.pausa = pausa
        self.max_bytes = max_bytes
        self.max_peticiones = max_peticiones
        self.modo_seguro = modo_seguro
        self.limite_total = limite_total          # segundos para todo el escaneo de una tienda
        self.limite_respuesta = limite_respuesta  # segundos para bajar una sola respuesta
        self._arranque: float | None = None
        self.peticiones = 0
        self._cache: dict[tuple[str, str], Respuesta] = {}

    def obtener(self, url: str, ua: str = UA_NAVEGADOR, usar_cache: bool = True) -> Respuesta:
        clave = (url, ua)
        if usar_cache and clave in self._cache:
            return self._cache[clave]
        respuesta = self._obtener(url, ua)
        self._cache[clave] = respuesta
        return respuesta

    def _obtener(self, url: str, ua: str) -> Respuesta:
        inicio = time.perf_counter()
        dormido = 0.0  # pausas y esperas que pone el escáner: no son lentitud de la tienda
        actual = url
        redirecciones: list[str] = []
        cabeceras = dict(CABECERAS_BASE)
        cabeceras["User-Agent"] = ua

        def fallo(mensaje: str, estado: int | None = None) -> Respuesta:
            return Respuesta(url, actual, estado, {}, b"", "", max(0.0, time.perf_counter() - inicio - dormido),
                             error=mensaje, redirecciones=redirecciones)

        reintentos = 1
        if self._arranque is None:
            self._arranque = inicio
        for intento in range(8):
            if self.modo_seguro and not destino_permitido(actual):
                return fallo(NO_PERMITIDO)
            if not intento and self.peticiones >= self.max_peticiones:
                return fallo(SIN_PETICIONES)
            if time.perf_counter() - self._arranque > self.limite_total:
                return fallo(SIN_TIEMPO)
            if self.peticiones and self.pausa:
                dormido += _dormir(self.pausa)
            self.peticiones += not intento  # una dirección que redirige cuenta como una sola petición
            espera = 0.0
            vigia = _Vigia(self.limite_respuesta)  # tope de tiempo para esta petición, aunque llegue gota a gota
            try:
                try:
                    r = self.sesion.get(actual, headers=cabeceras, timeout=self.timeout,
                                        allow_redirects=False, stream=True)
                except requests.RequestException as exc:
                    return fallo(TARDO if vigia.corto else _resumen_error(exc))
                vigia.vigilar(r)

                if r.status_code == 429 and reintentos:
                    # Nos frenó por ir rápido (lo hace Shopify, entre otros): esperamos y probamos una vez más.
                    reintentos -= 1
                    espera = _segundos_de_espera(r.headers.get("retry-after"))
                    r.close()
                elif r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    r.close()
                    try:
                        siguiente = urljoin(actual, r.headers["location"])
                        urlsplit(siguiente).port
                    except ValueError:
                        return fallo("redirección inválida", r.status_code)
                    redirecciones.append(siguiente)
                    actual = siguiente
                else:
                    contenido = bytearray()
                    try:
                        for trozo in r.iter_content(65536):
                            contenido.extend(trozo)
                            if len(contenido) > self.max_bytes:
                                break
                    except requests.RequestException as exc:
                        r.close()
                        return fallo(TARDO if vigia.corto else _resumen_error(exc), r.status_code)
                    r.close()
                    if vigia.corto:
                        return fallo(TARDO, r.status_code)
                    break
            finally:
                vigia.parar()
            if espera:
                dormido += _dormir(espera)
        else:
            return fallo("demasiadas redirecciones")

        datos = bytes(contenido)
        if datos[:2] == b"\x1f\x8b":  # sitemaps .xml.gz, con tope: unos KB comprimidos pueden ser GB
            try:
                datos = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(datos, self.max_bytes)
            except zlib.error:
                pass
        encabezados = {k.lower(): v for k, v in r.headers.items()}
        return Respuesta(url, actual, r.status_code, encabezados, datos,
                         _decodificar(datos, encabezados.get("content-type", "")),
                         max(0.0, time.perf_counter() - inicio - dormido), redirecciones=redirecciones,
                         recortada=len(contenido) > self.max_bytes)


def _dormir(segundos: float) -> float:
    """Espera y devuelve cuánto esperó de verdad."""
    antes = time.perf_counter()
    time.sleep(segundos)
    return time.perf_counter() - antes





def _segundos_de_espera(pedido: str | None) -> float:
    """Lo que pide Retry-After, entre 1 y 6 segundos. Si viene vacío, como fecha o como «NaN», 2 segundos."""
    try:
        segundos = float(pedido or "2")
    except ValueError:
        return 2.0
    return min(max(segundos, 1.0), 6.0) if math.isfinite(segundos) else 2.0


def destino_permitido(url: str) -> bool:
    """Solo http(s), puertos 80 y 443, hacia IPs públicas. Protege la versión web contra SSRF."""
    try:
        partes = urlsplit(url)
        if partes.scheme not in ("http", "https") or not partes.hostname:
            return False
        puerto = partes.port or (443 if partes.scheme == "https" else 80)
        direcciones_publicas(partes.hostname, puerto)
    except (OSError, UnicodeError, ValueError):
        return False
    return True


def ip_publica(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True solo si es una IP de internet: nada privado, local, reservado, compartido (100.64/10) ni
    una IPv4 interna escrita dentro de una IPv6 (::ffff:, 6to4, Teredo o NAT64)."""
    if isinstance(ip, ipaddress.IPv6Address):
        dentro = [ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())]
        if ip in NAT64:
            dentro.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
        if any(v4 is not None and not ip_publica(v4) for v4 in dentro):
            return False
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                                 or ip.is_multicast or ip.is_unspecified)


class DestinoNoPermitido(OSError):
    pass


def direcciones_publicas(host: str, puerto: int) -> list[str]:
    """Resuelve el nombre y devuelve sus IPs si TODAS son públicas; si no, DestinoNoPermitido."""
    nombre = host.lower().rstrip(".")
    if puerto not in PUERTOS_PERMITIDOS or nombre == NOMBRES_INTERNOS[0] or nombre.endswith(NOMBRES_INTERNOS[1:]):
        raise DestinoNoPermitido(nombre)
    ips: list[str] = []
    for info in socket.getaddrinfo(nombre, puerto, type=socket.SOCK_STREAM):
        ip = str(info[4][0]).split("%")[0]
        if not ip_publica(ipaddress.ip_address(ip)):
            raise DestinoNoPermitido(nombre)
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise DestinoNoPermitido(nombre)
    return ips


def _conectar(conexion: HTTPConnection):
    """Abre el socket a una IP que se acaba de revisar (y no a una segunda resolución del nombre)."""
    try:
        ips = direcciones_publicas(conexion._dns_host, conexion.port)
    except DestinoNoPermitido as exc:
        raise NewConnectionError(conexion, NO_PERMITIDO) from exc
    except socket.gaierror as exc:
        raise NameResolutionError(conexion.host, conexion, exc) from exc
    error: Exception | None = None
    for ip in ips:
        try:
            sock = _conexion.create_connection((ip, conexion.port), conexion.timeout,
                                               source_address=conexion.source_address,
                                               socket_options=conexion.socket_options)
            abiertos = _sockets_del_hilo()
            abiertos[:] = [s for s in abiertos if s.fileno() != -1]
            abiertos.append(sock)
            return sock
        except socket.timeout as exc:
            error = ConnectTimeoutError(conexion, f"Connection to {conexion.host} timed out.")
        except OSError as exc:
            error = NewConnectionError(conexion, f"Failed to establish a new connection: {exc}")
    raise error  # type: ignore[misc]


class _ConexionSegura(HTTPConnection):
    def _new_conn(self):
        return _conectar(self)


class _ConexionSeguraTLS(HTTPSConnection):  # el certificado y el SNI siguen siendo los del nombre
    def _new_conn(self):
        return _conectar(self)


class _PoolSeguro(HTTPConnectionPool):
    ConnectionCls = _ConexionSegura


class _PoolSeguroTLS(HTTPSConnectionPool):
    ConnectionCls = _ConexionSeguraTLS


class _AdaptadorSeguro(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": _PoolSeguro, "https": _PoolSeguroTLS}


def _decodificar(datos: bytes, content_type: str) -> str:
    # Marca invisible de inicio (BOM), de archivos guardados en Windows: dice la codificación y no es parte del texto.
    for marca, codificacion in ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                                (codecs.BOM_UTF16_BE, "utf-16-be")):
        if datos.startswith(marca):
            return datos[len(marca):].decode(codificacion, errors="replace")
    m = re.search(r"charset=['\"]?([\w-]+)", content_type or "", re.I)
    if m:
        try:
            return datos.decode(m.group(1), errors="replace")
        except LookupError:
            pass
    try:
        return datos.decode("utf-8")
    except UnicodeDecodeError:
        return datos.decode("latin-1", errors="replace")


def _resumen_error(exc: Exception) -> str:
    if NO_PERMITIDO in str(exc):
        return NO_PERMITIDO
    if isinstance(exc, requests.exceptions.SSLError):
        return "error de certificado SSL"
    if isinstance(exc, requests.exceptions.Timeout):
        return "tiempo de espera agotado"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "no se pudo conectar"
    return type(exc).__name__
