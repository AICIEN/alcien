"""Configuración de gunicorn (la carga sola al correr `gunicorn web:app`).

Railway pasa el puerto en la variable PORT. Cada escaneo tarda uno o dos minutos (a veces más) y ocupa un hilo
mientras tanto: 12 hilos por proceso aguantan varios escaneos a la vez. Con hilos (worker gthread) el timeout
solo reinicia procesos colgados; no corta un escaneo largo.
"""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = 12
timeout = 150
accesslog = "-"
# Sin la parte de la dirección que va después del «?» ni la página de origen: ahí viajan los tokens de las ligas
# personales (/resultado/<folio>?t=...), y los registros de Railway no deben guardarlos.
access_log_format = '%(t)s "%(m)s %(U)s" %(s)s %(b)s %(L)ss "%(a)s"'
forwarded_allow_ips = "*"


def post_worker_init(worker):
    """Arranca el revisor de recordatorios (un candado en /data evita que dos procesos choquen)."""
    import embudo
    embudo.iniciar_tareas()
