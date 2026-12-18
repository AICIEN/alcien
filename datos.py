"""Contactos (leads) y estadísticas del sitio en SQLite, junto al volumen de Railway (/data/alcien.db).

Tablas: leads (un renglón por escaneo), visitas (una por página vista; también los bots) y eventos
(clics, secciones vistas y pasos del embudo). Las visitas y los eventos los llena medicion.py.
paginas guarda la huella de cada página pública y desde cuándo la tiene (el lastmod del sitemap).

Cada escaneo es una fila con su folio y un token secreto: el token va en las ligas de los correos
(/resultado, /pagar, /reporte, /baja) para que nadie pueda ver el reporte de otro adivinando folios.

Los campos *_en guardan cuándo pasó algo (UTC, ISO). Para no mandar un correo dos veces aunque haya
varios procesos de gunicorn, cada envío primero "reclama" su campo (lo llena solo si estaba vacío).
"""

from __future__ import annotations

import csv
import io
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

COLUMNAS = [
    "folio", "token", "fecha", "nombre", "correo", "whatsapp", "url", "tienda", "puntaje", "nivel",
    "competidor", "puntaje_competidor",
    "correo_puntaje_en", "aviso_dueno_en", "recordatorio1_en", "recordatorio2_en",
    "pagado_en", "pago_origen", "stripe_sesion", "correo_reporte_en", "aviso_pago_en",
    "agenda_clic_en", "seguimiento_en", "baja_en", "visitante", "origen",
]
CAMPOS_FECHA = {c for c in COLUMNAS if c.endswith("_en")}
EXPORTAR = ["fecha", "folio", "nombre", "correo", "whatsapp", "url", "puntaje", "nivel", "competidor",
            "puntaje_competidor", "origen", "pagado_en", "pago_origen", "correo_puntaje_en", "recordatorio1_en",
            "recordatorio2_en", "agenda_clic_en", "seguimiento_en", "baja_en"]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS leads (
  folio TEXT PRIMARY KEY, token TEXT NOT NULL, fecha TEXT NOT NULL,
  nombre TEXT, correo TEXT, whatsapp TEXT, url TEXT, tienda TEXT, puntaje INTEGER, nivel TEXT,
  competidor TEXT, puntaje_competidor INTEGER,
  correo_puntaje_en TEXT, aviso_dueno_en TEXT, recordatorio1_en TEXT, recordatorio2_en TEXT,
  pagado_en TEXT, pago_origen TEXT, stripe_sesion TEXT, correo_reporte_en TEXT, aviso_pago_en TEXT,
  agenda_clic_en TEXT, seguimiento_en TEXT, baja_en TEXT, visitante TEXT, origen TEXT
);
CREATE INDEX IF NOT EXISTS leads_fecha ON leads(fecha);

CREATE TABLE IF NOT EXISTS visitas (
  id INTEGER PRIMARY KEY, fecha TEXT NOT NULL, visitante TEXT, sesion TEXT, tipo TEXT NOT NULL,
  ruta TEXT, folio TEXT, fuente TEXT, medio TEXT, referente TEXT,
  utm_source TEXT, utm_medium TEXT, utm_campaign TEXT, utm_content TEXT, utm_term TEXT,
  dispositivo TEXT, navegador TEXT, sistema TEXT, idioma TEXT, zona TEXT, pantalla INTEGER
);
CREATE INDEX IF NOT EXISTS visitas_fecha ON visitas(fecha);
CREATE INDEX IF NOT EXISTS visitas_visitante ON visitas(visitante, fecha);

CREATE TABLE IF NOT EXISTS eventos (
  id INTEGER PRIMARY KEY, fecha TEXT NOT NULL, visitante TEXT, sesion TEXT, tipo TEXT NOT NULL,
  ruta TEXT, objetivo TEXT, destino TEXT, folio TEXT
);
CREATE INDEX IF NOT EXISTS eventos_fecha ON eventos(fecha);
CREATE TABLE IF NOT EXISTS trabajos (
  id TEXT PRIMARY KEY, fecha TEXT NOT NULL, actualizado TEXT NOT NULL, estado TEXT NOT NULL,
  etapa TEXT, paso TEXT, avance REAL, liga TEXT, error TEXT
);

-- Redes y anuncios de Meta (los llena redes.py). Métricas orgánicas de cada publicación, su foto del día,
-- los anuncios con su publicación y sus resultados por día, y la cuenta por día.
CREATE TABLE IF NOT EXISTS meta_publicaciones (
  id TEXT PRIMARY KEY, red TEXT NOT NULL, tipo TEXT, fecha TEXT, texto TEXT, liga TEXT, miniatura TEXT,
  codigo TEXT, alcance INTEGER, vistas INTEGER, me_gusta INTEGER, comentarios INTEGER, comentarios_cien INTEGER,
  compartidos INTEGER, guardados INTEGER, interacciones INTEGER, visitas_perfil INTEGER, seguidores INTEGER,
  extras_en TEXT, comentarios_en TEXT, actualizado TEXT
);
CREATE TABLE IF NOT EXISTS meta_publicaciones_dia (
  publicacion TEXT NOT NULL, dia TEXT NOT NULL, alcance INTEGER, vistas INTEGER, interacciones INTEGER,
  comentarios INTEGER, comentarios_cien INTEGER, actualizado TEXT, PRIMARY KEY (publicacion, dia)
);
CREATE TABLE IF NOT EXISTS meta_anuncios (
  id TEXT PRIMARY KEY, nombre TEXT, campana_id TEXT, campana TEXT, objetivo TEXT, conjunto_id TEXT,
  conjunto TEXT, estado TEXT, publicacion TEXT, liga TEXT, creado TEXT, actualizado TEXT
);
CREATE TABLE IF NOT EXISTS meta_anuncios_dia (
  anuncio TEXT NOT NULL, dia TEXT NOT NULL, gasto REAL, impresiones INTEGER, alcance INTEGER, frecuencia REAL,
  clics INTEGER, clics_liga INTEGER, vistas_destino INTEGER, interacciones INTEGER, comentarios INTEGER,
  reacciones INTEGER, conversaciones INTEGER, reproducciones INTEGER, seguidores INTEGER, actualizado TEXT,
  PRIMARY KEY (anuncio, dia)
);
CREATE TABLE IF NOT EXISTS meta_cuenta_dia (
  red TEXT NOT NULL, dia TEXT NOT NULL, seguidores INTEGER, alcance INTEGER, vistas INTEGER,
  visitas_perfil INTEGER, clics_sitio INTEGER, interacciones INTEGER, actualizado TEXT, PRIMARY KEY (red, dia)
);
CREATE TABLE IF NOT EXISTS meta_sincronizaciones (
  id INTEGER PRIMARY KEY, fecha TEXT NOT NULL, ok INTEGER NOT NULL, segundos REAL, detalle TEXT, uso_api REAL,
  espera_api INTEGER
);
CREATE TABLE IF NOT EXISTS reportes_diarios (dia TEXT PRIMARY KEY, mandado_en TEXT NOT NULL);
-- Tareas de Meta que corren una vez al día (por ejemplo, volver a pedir 28 días de anuncios).
CREATE TABLE IF NOT EXISTS meta_tareas (clave TEXT PRIMARY KEY, fecha TEXT NOT NULL);
-- Escaneos que el dueño hizo por alguien que le escribió por mensaje: de qué red y publicación vinieron.
CREATE TABLE IF NOT EXISTS meta_atribuciones (folio TEXT PRIMARY KEY, red TEXT NOT NULL, publicacion TEXT, fecha TEXT);
CREATE TABLE IF NOT EXISTS paginas (ruta TEXT PRIMARY KEY, huella TEXT NOT NULL, fecha TEXT NOT NULL);
"""
COLUMNAS_VISITA = ["fecha", "visitante", "sesion", "tipo", "ruta", "folio", "fuente", "medio", "referente",
                   "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term",
                   "dispositivo", "navegador", "sistema", "idioma", "zona", "pantalla"]
COLUMNAS_EVENTO = ["fecha", "visitante", "sesion", "tipo", "ruta", "objetivo", "destino", "folio"]
_TABLAS = {"visitas": COLUMNAS_VISITA, "eventos": COLUMNAS_EVENTO}


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def a_fecha(texto: str | None) -> datetime | None:
    if not texto:
        return None
    fecha = datetime.fromisoformat(texto)
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)


class Base:
    def __init__(self, ruta: Path):
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        with self._conexion() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(ESQUEMA)
            # Bases creadas antes de la medición: agrega las columnas nuevas de leads.
            existentes = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
            for columna in ("visitante", "origen"):
                if columna not in existentes:
                    try:
                        c.execute(f"ALTER TABLE leads ADD COLUMN {columna} TEXT")
                    except sqlite3.OperationalError:
                        pass  # otro proceso de gunicorn la agregó al mismo tiempo
            # Columnas que llegaron después a las tablas de Meta.
            for tabla, columna, tipo in (("meta_anuncios", "frecuencia_7d", "REAL"), ("meta_anuncios", "alcance_7d", "INTEGER"),
                                         ("meta_anuncios_dia", "acciones", "TEXT"),
                                         ("meta_sincronizaciones", "uso_api", "REAL"),
                                         ("meta_sincronizaciones", "espera_api", "INTEGER")):
                if columna not in {r["name"] for r in c.execute(f"PRAGMA table_info({tabla})")}:
                    try:
                        c.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")
                    except sqlite3.OperationalError:
                        pass

    @contextmanager
    def _conexion(self):
        c = sqlite3.connect(self.ruta, timeout=15, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    # ---------- altas y consultas ----------

    def crear(self, datos: dict) -> dict:
        """Guarda un contacto nuevo con folio y token propios. Devuelve la fila completa."""
        fila = {c: datos.get(c) for c in COLUMNAS}
        fila["fecha"] = fila["fecha"] or ahora()
        fila["token"] = fila["token"] or secrets.token_urlsafe(16)
        with self._conexion() as c:
            for _ in range(20):
                fila["folio"] = datos.get("folio") or secrets.token_hex(3).upper()
                try:
                    c.execute(f"INSERT INTO leads ({','.join(COLUMNAS)}) VALUES ({','.join('?' * len(COLUMNAS))})",
                              [fila[k] for k in COLUMNAS])
                    return fila
                except sqlite3.IntegrityError:
                    if datos.get("folio"):
                        raise
        raise RuntimeError("no se pudo generar un folio único")

    def obtener(self, folio: str) -> dict | None:
        with self._conexion() as c:
            r = c.execute("SELECT * FROM leads WHERE folio = ?", (folio.upper(),)).fetchone()
        return dict(r) if r else None

    def escaneos_desde(self, desde: str) -> list[dict]:
        """Correo y tienda de cada escaneo desde una fecha (ISO), para los topes por tienda y por correo."""
        with self._conexion() as c:
            return [dict(r) for r in c.execute("SELECT fecha, correo, url FROM leads WHERE fecha >= ?", (desde,))]

    def listar(self, limite: int = 500) -> list[dict]:
        with self._conexion() as c:
            return [dict(r) for r in c.execute("SELECT * FROM leads ORDER BY fecha DESC LIMIT ?", (limite,))]

    def todos(self) -> list[dict]:
        with self._conexion() as c:
            return [dict(r) for r in c.execute("SELECT * FROM leads ORDER BY fecha")]

    # ---------- marcas de tiempo ----------

    def reclamar(self, folio: str, campo: str, cuando: str | None = None) -> bool:
        """Llena `campo` solo si estaba vacío. True si este proceso lo reclamó (y debe hacer el envío)."""
        assert campo in CAMPOS_FECHA
        with self._conexion() as c:
            cur = c.execute(f"UPDATE leads SET {campo} = ? WHERE folio = ? AND {campo} IS NULL",
                            (cuando or ahora(), folio))
            return cur.rowcount == 1

    def soltar(self, folio: str, campo: str) -> None:
        """Deshace un reclamo (el envío falló) para que se reintente."""
        assert campo in CAMPOS_FECHA
        with self._conexion() as c:
            c.execute(f"UPDATE leads SET {campo} = NULL WHERE folio = ?", (folio,))

    def poner(self, folio: str, **valores) -> None:
        columnas = [k for k in valores if k in COLUMNAS and k not in ("folio", "token")]
        if not columnas:
            return
        with self._conexion() as c:
            c.execute(f"UPDATE leads SET {', '.join(f'{k} = ?' for k in columnas)} WHERE folio = ?",
                      [valores[k] for k in columnas] + [folio])

    def marcar_pagado(self, folio: str, origen: str, sesion: str | None = None) -> bool:
        """Marca el pago una sola vez. True si es la primera vez (hay que mandar el reporte)."""
        with self._conexion() as c:
            cur = c.execute("UPDATE leads SET pagado_en = ?, pago_origen = ?, stripe_sesion = COALESCE(?, stripe_sesion) "
                            "WHERE folio = ? AND pagado_en IS NULL", (ahora(), origen, sesion, folio))
            return cur.rowcount == 1

    # ---------- escaneos en segundo plano ----------
    # Viven en la base (no en memoria) porque gunicorn corre varios procesos: el que escanea y el que contesta
    # "¿cómo va?" pueden ser distintos.

    def crear_trabajo(self, id_: str) -> None:
        with self._conexion() as c:
            c.execute("DELETE FROM trabajos WHERE fecha < datetime('now', '-2 days')")
            c.execute("INSERT INTO trabajos (id, fecha, actualizado, estado, etapa, paso, avance) "
                      "VALUES (?, ?, ?, 'corriendo', 'entrar', 'Preparando el escaneo', 0)", (id_, ahora(), ahora()))

    def actualizar_trabajo(self, id_: str, **valores) -> None:
        valores["actualizado"] = ahora()
        columnas = ", ".join(f"{k} = ?" for k in valores)
        with self._conexion() as c:
            c.execute(f"UPDATE trabajos SET {columnas} WHERE id = ?", [*valores.values(), id_])

    def trabajo(self, id_: str) -> dict | None:
        with self._conexion() as c:
            r = c.execute("SELECT * FROM trabajos WHERE id = ?", (id_,)).fetchone()
            return dict(r) if r else None

    # ---------- fechas de las páginas públicas (lastmod del sitemap) ----------

    def fechas_paginas(self, huellas: dict[str, str], hoy: str) -> dict[str, str]:
        """Fecha del último cambio de cada página: la guardada si su huella sigue igual; si cambió (o es nueva), hoy."""
        fechas = {}
        with self._conexion() as c:
            c.execute("BEGIN IMMEDIATE")  # dos procesos de gunicorn al arrancar: uno espera al otro
            try:
                previas = {r["ruta"]: r for r in c.execute("SELECT ruta, huella, fecha FROM paginas")}
                for ruta, huella in huellas.items():
                    previa = previas.get(ruta)
                    if previa and previa["huella"] == huella:
                        fechas[ruta] = previa["fecha"]
                    else:
                        c.execute("INSERT OR REPLACE INTO paginas (ruta, huella, fecha) VALUES (?, ?, ?)",
                                  (ruta, huella, hoy))
                        fechas[ruta] = hoy
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
        return fechas

    # ---------- visitas y eventos ----------

    def anotar(self, tabla: str, fila: dict) -> None:
        columnas = _TABLAS[tabla]
        with self._conexion() as c:
            c.execute(f"INSERT INTO {tabla} ({','.join(columnas)}) VALUES ({','.join('?' * len(columnas))})",
                      [fila.get(k) for k in columnas])

    def consultar(self, sql: str, parametros=()) -> list[dict]:
        with self._conexion() as c:
            return [dict(r) for r in c.execute(sql, parametros)]

    def ejecutar(self, sql: str, parametros=()) -> int:
        """Una orden de escritura; devuelve cuántas filas tocó."""
        with self._conexion() as c:
            return c.execute(sql, parametros).rowcount

    def guardar(self, tabla: str, fila: dict, llaves: tuple[str, ...]) -> None:
        """Inserta o actualiza por llave (solo las columnas que trae la fila)."""
        columnas = list(fila)
        cambios = ", ".join(f"{k}=excluded.{k}" for k in columnas if k not in llaves) or f"{llaves[0]}={llaves[0]}"
        with self._conexion() as c:
            c.execute(f"INSERT INTO {tabla} ({','.join(columnas)}) VALUES ({','.join('?' * len(columnas))}) "
                      f"ON CONFLICT ({','.join(llaves)}) DO UPDATE SET {cambios}", [fila[k] for k in columnas])

    def csv_tabla(self, tabla: str) -> str:
        columnas = _TABLAS[tabla]
        salida = io.StringIO()
        escritor = csv.writer(salida)
        escritor.writerow(columnas)
        with self._conexion() as c:
            for fila in c.execute(f"SELECT {','.join(columnas)} FROM {tabla} ORDER BY fecha"):
                escritor.writerow([_celda(v) for v in fila])
        return salida.getvalue()

    # ---------- exportar e importar ----------

    def csv(self) -> str:
        salida = io.StringIO()
        escritor = csv.DictWriter(salida, fieldnames=EXPORTAR, extrasaction="ignore")
        escritor.writeheader()
        for fila in self.todos():
            escritor.writerow({k: _celda(fila.get(k)) for k in EXPORTAR})
        return salida.getvalue()

    def importar_csv(self, ruta: Path) -> int:
        """Pasa a la base los contactos del leads.csv viejo (una sola vez: si la base ya tiene datos, no hace nada)."""
        if not ruta.exists():
            return 0
        with self._conexion() as c:
            if c.execute("SELECT COUNT(*) FROM leads").fetchone()[0]:
                return 0
        n = 0
        with open(ruta, newline="", encoding="utf-8") as archivo:
            for fila in csv.DictReader(archivo):
                if not fila.get("correo"):
                    continue
                fecha = a_fecha(fila.get("fecha"))
                self.crear({
                    "fecha": fecha.isoformat(timespec="seconds") if fecha else None,
                    "folio": (fila.get("folio") or "").upper() or None,
                    "nombre": fila.get("nombre"), "correo": fila.get("correo"), "whatsapp": fila.get("whatsapp"),
                    "url": fila.get("url"), "tienda": fila.get("url"), "puntaje": _entero(fila.get("puntaje")),
                    "nivel": fila.get("nivel"), "competidor": fila.get("competidor"),
                    "puntaje_competidor": _entero(fila.get("puntaje_competidor")),
                    # Ya pasó el momento de esos correos: que no se manden ahora.
                    "correo_puntaje_en": "importado", "aviso_dueno_en": "importado",
                })
                n += 1
        return n


def _entero(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _celda(valor):
    """Evita que Excel ejecute fórmulas escritas por un visitante (=, +, -, @)."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor
