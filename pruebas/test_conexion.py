"""Pruebas de la conexión segura con la tienda: cortes, rechazos, certificados y el segundo intento.

El servidor de prueba vive en 127.0.0.1 y contesta por cualquier nombre que termine en .prueba: no se usa la red real.
"""

from __future__ import annotations

import shutil
import socket
import ssl
import struct
import subprocess
import threading
import time

import pytest
import requests
from urllib3.exceptions import MaxRetryError
from urllib3.exceptions import SSLError as ErrorTLS

from escaner_agentico import red
from escaner_agentico.escaner import EscaneoFallido, escanear
from escaner_agentico.red import Cliente, Respuesta

RECHAZO_TLS = bytes.fromhex("15030300020228")  # la alerta «handshake_failure»
TLS13 = 0x1301                                 # un cifrado que solo se ofrece en TLS 1.3: lo trae el primer saludo
ESTACIONADA = ('<html><head><title>tienda.prueba</title></head><body><script>'
               'i.append(s,document.createTextNode("This domain is for sale"))</script></body></html>')


@pytest.fixture(scope="module")
def certificado(tmp_path_factory):
    """Certificado de un día para tienda.prueba, sin autoridad. Se crea aquí para no guardar una llave en el repo."""
    if not shutil.which("openssl"):
        pytest.skip("falta openssl para crear el certificado de prueba")
    carpeta = tmp_path_factory.mktemp("certificado")
    cert, llave = str(carpeta / "cert.pem"), str(carpeta / "llave.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
                    "/CN=tienda.prueba", "-addext", "subjectAltName=DNS:tienda.prueba", "-keyout", llave, "-out", cert],
                   check=True, capture_output=True)
    return cert, llave


@pytest.fixture
def servidor(monkeypatch):
    """Levanta un servidor que el modo seguro toma por una tienda pública. Regresa su dirección y la lista de saludos
    que recibió: los cifrados que ofreció cada conexión."""
    original = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, *a, **k: original("127.0.0.1" if host.endswith(".prueba") else host, *a, **k))
    monkeypatch.setattr(red, "ip_publica", lambda ip: True)
    oyentes = []

    def levantar(atender):
        oyente = socket.create_server(("127.0.0.1", 0))
        oyentes.append(oyente)
        puerto = oyente.getsockname()[1]
        monkeypatch.setattr(red, "PUERTOS_PERMITIDOS", {80, 443, puerto})
        saludos: list[set[int]] = []

        def escuchar():
            while True:
                try:
                    conexion, _ = oyente.accept()
                except OSError:
                    return
                with conexion:
                    conexion.settimeout(5)
                    saludos.append(_cifrados(conexion.recv(4096, socket.MSG_PEEK)))
                    try:
                        atender(conexion, saludos)
                    except OSError:
                        pass
        threading.Thread(target=escuchar, daemon=True).start()
        return f"https://tienda.prueba:{puerto}/", saludos
    yield levantar
    for oyente in oyentes:
        oyente.close()


def _cifrados(saludo: bytes) -> set[int]:
    """Los cifrados que ofrece un ClientHello (RFC 8446, sección 4.1.2)."""
    i = 5 + 4 + 2 + 32      # encabezados, versión y número al azar
    i += 1 + saludo[i]      # identificador de la sesión
    fin = i + 2 + int.from_bytes(saludo[i:i + 2], "big")
    return {int.from_bytes(saludo[j:j + 2], "big") for j in range(i + 2, fin, 2)}


def _cerrar(conexion, saludos):
    conexion.recv(65536)  # con todo leído, el cierre es normal


def _reiniciar(conexion, saludos):
    conexion.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))  # cierra con un reset


def _rechazar(conexion, saludos):
    conexion.recv(65536)
    conexion.sendall(RECHAZO_TLS)


def _callar(conexion, saludos):
    conexion.recv(65536)
    conexion.recv(1)  # hasta que el cliente se canse


def _contestar(certificado, encabezados=b"200 OK", cuerpo=b"<html>Hola</html>"):
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(*certificado)

    def atender(conexion, saludos):
        with contexto.wrap_socket(conexion, server_side=True) as segura:
            segura.recv(65536)
            segura.sendall(b"HTTP/1.1 %s\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s"
                           % (encabezados, len(cuerpo), cuerpo))
    return atender


def _solo_comunes(contestar, espera=0.0):
    """Como juguetron.com: corta el saludo de fábrica de Python y contesta los demás."""
    def atender(conexion, saludos):
        if TLS13 in saludos[-1]:
            time.sleep(espera)
            _cerrar(conexion, saludos)
        else:
            contestar(conexion, saludos)
    return atender


def _cliente(certificado=None, **opciones) -> Cliente:
    c = Cliente(pausa=0, modo_seguro=True, **opciones)
    if certificado:
        c.sesion.verify = certificado[0]  # la autoridad en la que confía esta prueba
    return c


# ------------------------------------------------------------------ cortes y rechazos

@pytest.mark.parametrize("como, error", [
    (_cerrar, red.CORTADA), (_reiniciar, red.CORTADA), (_rechazar, red.SIN_HTTPS),
])
def test_corte_o_rechazo_se_intenta_una_vez_mas_y_no_culpa_al_certificado(servidor, como, error):
    url, saludos = servidor(como)
    c = _cliente()
    r = c.obtener(url)
    assert r.error == error and r.estado is None and "certificado" not in r.error
    assert len(saludos) == c.peticiones == 2 and TLS13 in saludos[0] and TLS13 not in saludos[1]
    # El segundo intento es uno por sitio, no uno por página
    assert c.obtener(url + "robots.txt").error == error and len(saludos) == 3


def test_el_segundo_saludo_entra(servidor, certificado):
    url, saludos = servidor(_solo_comunes(_contestar(certificado), espera=0.6))
    c = _cliente(certificado)
    r = c.obtener(url)
    assert r.ok and r.texto == "<html>Hola</html>" and c.peticiones == len(saludos) == 2
    assert r.segundos < 0.6  # el intento que falló no cuenta como lentitud de la tienda
    # Lo demás de la tienda se pide ya con el saludo que funcionó
    assert c.obtener(url + "robots.txt").ok and len(saludos) == 3 and TLS13 not in saludos[2]


def test_cuenta_el_primer_rechazo_si_el_segundo_dice_menos(servidor):
    """Corta el primer saludo y ya no contesta el segundo: lo que sabemos de la tienda es que cortó."""
    url, saludos = servidor(_solo_comunes(_callar))
    assert _cliente(timeout=0.5).obtener(url).error == red.CORTADA and len(saludos) == 2


def test_el_rechazo_de_un_sitio_no_se_le_achaca_al_siguiente(servidor, certificado, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as s:
        cerrado = s.getsockname()[1]
    url, saludos = servidor(_solo_comunes(
        _contestar(certificado, b"301 Moved\r\nLocation: https://tienda.prueba:%d/" % cerrado)))
    monkeypatch.setattr(red, "PUERTOS_PERMITIDOS", red.PUERTOS_PERMITIDOS | {cerrado})
    r = _cliente(certificado).obtener(url)
    assert r.error == "no se pudo conectar" and r.url_final == f"https://tienda.prueba:{cerrado}/"


def test_si_ya_nos_dejo_entrar_no_se_cambia_el_saludo(servidor, certificado):
    """Una tienda que abre bien y luego corta a un agente no lo hace por el saludo."""
    contestar = _contestar(certificado)
    url, saludos = servidor(lambda conexion, s: (contestar if len(s) == 1 else _cerrar)(conexion, s))
    c = _cliente(certificado)
    assert c.obtener(url).ok
    assert c.obtener(url, ua="ChatGPT-User").error == red.CORTADA
    assert len(saludos) == 2 and TLS13 in saludos[1]


def test_si_tarda_no_se_intenta_otra_vez(servidor):
    url, saludos = servidor(_callar)
    assert _cliente(timeout=0.5).obtener(url).error == "tiempo de espera agotado" and len(saludos) == 1


# ------------------------------------------------------------------ el segundo intento no baja la guardia

def test_el_segundo_saludo_revisa_la_ip_al_conectar(servidor, monkeypatch):
    """Si entre un intento y otro el nombre pasa a una IP interna, la conexión no se abre."""
    monkeypatch.setattr(red, "destino_permitido", lambda url: True)  # que solo quede la revisión de la conexión

    def cortar(conexion, saludos):
        _cerrar(conexion, saludos)
        monkeypatch.setattr(red, "ip_publica", lambda ip: False)
    url, saludos = servidor(cortar)
    r = _cliente().obtener(url)
    assert r.estado is None and len(saludos) == 1


def test_el_segundo_saludo_revisa_el_certificado(servidor, certificado):
    url, saludos = servidor(_solo_comunes(_contestar(certificado)))
    r = _cliente().obtener(url)
    assert r.error == red.CERTIFICADO_INVALIDO and r.contenido == b"" and len(saludos) == 2
    r = _cliente(certificado).obtener(url.replace("tienda.prueba", "otra.prueba"))
    assert r.error == red.CERTIFICADO_AJENO and r.contenido == b"" and len(saludos) == 4


# ------------------------------------------------------------------ certificados

def test_certificado_invalido_se_dice_y_no_se_intenta_otra_vez(servidor, certificado):
    url, saludos = servidor(_contestar(certificado))
    assert _cliente().obtener(url).error == red.CERTIFICADO_INVALIDO and len(saludos) == 1
    r = _cliente(certificado).obtener(url.replace("tienda.prueba", "otra.prueba"))
    assert r.error == red.CERTIFICADO_AJENO and len(saludos) == 2
    assert _cliente(certificado).obtener(url).ok


@pytest.mark.parametrize("codigo, dice", [  # los códigos con los que OpenSSL explica qué tiene mal el certificado
    (10, red.CERTIFICADO_VENCIDO), (62, red.CERTIFICADO_AJENO), (18, red.CERTIFICADO_INVALIDO),
    (20, red.CERTIFICADO_INVALIDO),
])
def test_que_tiene_mal_el_certificado(codigo, dice):
    original = ssl.SSLCertVerificationError(1, "certificate verify failed")
    original.verify_code = codigo
    envuelto = requests.exceptions.SSLError(MaxRetryError(None, "/", ErrorTLS(original)))
    assert red._resumen_error(envuelto) == dice


# ------------------------------------------------------------------ lo que lee el visitante

def _escanear(respuesta: Respuesta, monkeypatch) -> EscaneoFallido:
    c = Cliente()
    monkeypatch.setattr(c, "obtener", lambda *a, **k: respuesta)
    with pytest.raises(EscaneoFallido) as e:
        escanear("tienda.mx", cliente=c)
    return e.value


@pytest.mark.parametrize("error, dice, motivo", [
    (red.CORTADA, ("rechace las visitas automáticas", "agentes de IA", "proveedor de hosting o de firewall"),
     "La tienda cortó la conexión"),
    (red.SIN_HTTPS, ("no aceptó la conexión segura", "agentes de IA", "proveedor de hosting"),
     "Certificado o https con problemas"),
    (red.CERTIFICADO_VENCIDO, ("ya venció", "agentes de IA", "renueve"), "Certificado o https con problemas"),
    (red.CERTIFICADO_AJENO, ("es de otra dirección", "agentes de IA"), "Certificado o https con problemas"),
    (red.CERTIFICADO_INVALIDO, ("no es válido", "agentes de IA"), "Certificado o https con problemas"),
    ("no se pudo conectar", ("No pudimos abrir", "prueba con www"), "No pudimos leer la tienda"),
])
def test_el_visitante_sabe_que_paso_y_que_pedir(error, dice, motivo, monkeypatch):
    fallo = _escanear(Respuesta("https://tienda.mx/", "https://www.tienda.mx/", None, {}, b"", "", 0.1, error), monkeypatch)
    mensaje = str(fallo)
    assert all(parte in mensaje for parte in dice), mensaje
    assert "tienda.mx" in mensaje and "{" not in mensaje and fallo.motivo == motivo
    assert ("certificado" in mensaje) == (motivo == "Certificado o https con problemas")


def test_direccion_en_venta_no_recibe_puntaje(monkeypatch):
    """juguetron.com, con el segundo intento, ya abre: pero ahí no hay tienda, así que no se le pone calificación."""
    def pagina(html):
        return Respuesta("https://tienda.mx/", "https://tienda.mx/", 200, {}, html.encode(), html, 0.1)
    fallo = _escanear(pagina(ESTACIONADA), monkeypatch)
    assert "En tienda.mx no hay una tienda" in str(fallo) and fallo.motivo == "Dirección sin tienda"
    # Una tienda que solo menciona la frase sí se revisa
    assert not pagina(ESTACIONADA.replace("<body>", '<body><a href="/productos">Productos</a>')).estacionada
