"""Apunta con cuánto retraso pasa cada tren de Cercanías por cada estación.

    python -m recolector.recoger --datos /datos [--minutos 5]

Cada minuto lee el archivo público de Renfe. De cada tren solo dice la próxima parada y a qué hora calcula llegar:
se guarda siempre lo último que dijo, que es lo dicho justo antes de llegar. No hay datos de personas.
Una vez al día aprende de lo guardado y, si hay permiso, publica la tabla (ver `aprender.py` y `publicar.py`).
"""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import sqlite3
import sys
import time
from zoneinfo import ZoneInfo

from preparar.binario import leer
from preparar.fuentes import bajar
from recolector import aprender, publicar

PUBLICADO = "https://raw.githubusercontent.com/SkyBone-Git/transportes-datos/publicado/"
TRENES = "https://gtfsrt.renfe.com/trip_updates.json"
EPOCA = dt.date(1970, 1, 1)
CADA = 60
MAXIMO = 3 * 3600
GUARDAR_DIAS = 120

TABLA = """CREATE TABLE IF NOT EXISTS paso (dia INTEGER, viaje TEXT, parada TEXT, linea TEXT, previsto INTEGER, retraso INTEGER, visto INTEGER,
PRIMARY KEY (dia, viaje, parada)) WITHOUT ROWID"""


class Horario:
    """Lo necesario del paquete: por cada tren, sus paradas con hora y los días que circula."""

    def __init__(self, p):
        self.zona = ZoneInfo(p["zona_horaria"])
        self.base, self.dias, self.servicios = p["dia_base"], p["dias"], p["servicios"]
        self.viajes, self.mismo_tren = {}, {}
        for x in p["patrones"]:
            for salida, servicio, perfil, ref in x["viajes"]:
                if ref:
                    horas = p["perfiles"][perfil]
                    self.viajes[ref] = (p["lineas"][x["linea"]]["id"], servicio, {p["paradas"][q]["id"]: salida + horas[2 * i] for i, q in enumerate(x["paradas"])}, salida)
                    self.mismo_tren.setdefault(ref[5:], []).append(ref)

    def inicio(self, dia):
        """Origen de las horas de un día: las 12 menos 12 horas, para que el cambio de hora no lo mueva."""
        d = EPOCA + dt.timedelta(days=dia)
        return int(dt.datetime(d.year, d.month, d.day, 12, tzinfo=self.zona).timestamp()) - 12 * 3600

    def circula(self, servicio, dia):
        return 0 <= dia - self.base < self.dias and self.servicios[servicio] >> (dia - self.base) & 1

    def nombre(self, ref, ahora):
        """De madrugada Renfe nombra los trenes de anoche con el día nuevo: se busca el de ayer. Igual que en `Renfe.kt`."""
        local = dt.datetime.fromtimestamp(ahora, self.zona)
        if ref not in self.viajes or local.hour >= 5 or self.viajes[ref][3] < 18 * 3600:
            return ref
        ayer = (local.date() - EPOCA).days - 1
        return next((r for r in self.mismo_tren[ref[5:]] if self.circula(self.viajes[r][1], ayer)), None)

    def paso(self, ref, parada, hora, ahora):
        """(viaje, dia, linea, previsto, retraso) de un tren en una parada, o None si no casa con el horario."""
        ref = self.nombre(ref, ahora)
        if ref not in self.viajes:
            return None
        linea, servicio, paradas, _ = self.viajes[ref]
        if parada not in paradas:
            return None
        hoy = (dt.datetime.fromtimestamp(ahora, self.zona).date() - EPOCA).days
        mejor = None
        for dia in (hoy, hoy - 1):
            if self.circula(servicio, dia):
                previsto = self.inicio(dia) + paradas[parada]
                if mejor is None or abs(hora - previsto) < abs(mejor[4]):
                    mejor = (ref, dia, linea, previsto, hora - previsto)
        return mejor if mejor and abs(mejor[4]) < MAXIMO else None


def pasos(horario, archivo):
    """Filas para la tabla a partir de una respuesta de Renfe."""
    ahora = int(archivo["header"]["timestamp"])
    filas = []
    for e in archivo.get("entity", []):
        u = e.get("tripUpdate") or {}
        viaje = u.get("trip") or {}
        proxima = next(iter(u.get("stopTimeUpdate") or []), None)
        if not proxima or viaje.get("scheduleRelationship") == "CANCELED":
            continue
        hora = (proxima.get("arrival") or proxima.get("departure") or {}).get("time")
        if not hora:
            continue
        ref, parada = viaje.get("tripId", ""), "renfe:" + str(proxima.get("stopId", ""))
        r = horario.paso(ref, parada, int(hora), ahora)
        # Lejos aún de llegar es solo un pronóstico: se apunta cuando está a punto.
        if r and int(hora) - ahora < 180:
            filas.append((r[1], r[0], parada, r[2], r[3], r[4], ahora))
    return filas


def guardar(bd, filas):
    with bd:
        bd.executemany("INSERT INTO paso VALUES (?,?,?,?,?,?,?) ON CONFLICT (dia, viaje, parada) DO UPDATE SET retraso=excluded.retraso, visto=excluded.visto", filas)


def bajar_horario():
    ficha = json.loads(bajar(PUBLICADO + "es-mad.json"))
    datos = bajar(PUBLICADO + "es-mad.tpb.gz")
    if hashlib.sha256(datos).hexdigest() != ficha["sha256"]:
        raise ValueError("El paquete no coincide con su ficha (se estará publicando)")
    p = leer(gzip.decompress(datos))
    return Horario(p), p["meta"]["festivos"]


def abrir(carpeta):
    bd = sqlite3.connect(os.path.join(carpeta, "pasos.sqlite"))
    bd.execute("PRAGMA journal_mode=WAL")
    bd.execute("PRAGMA synchronous=NORMAL")
    bd.execute(TABLA)
    return bd


def decir(texto):
    print(time.strftime("%d/%m %H:%M:%S"), texto, flush=True)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--datos", required=True)
    a.add_argument("--minutos", type=float, help="para probar: parar pasado este tiempo")
    o = a.parse_args()
    bd = abrir(o.datos)
    fin = time.time() + o.minutos * 60 if o.minutos else float("inf")
    horario = festivos = None
    dia_horario = dia_aprendido = None
    fallos = 0
    while time.time() < fin:
        vuelta = time.time()
        hoy = time.strftime("%Y-%m-%d %H")[:10]
        try:
            if dia_horario != hoy and (horario is None or time.localtime().tm_hour >= 5):
                horario, festivos = bajar_horario()
                dia_horario = hoy
                decir(f"Horario del día: {len(horario.viajes)} trenes")
            filas = pasos(horario, json.loads(bajar(TRENES, intentos=1)))
            guardar(bd, filas)
            if fallos:
                decir(f"Vuelve a contestar tras {fallos} fallos")
            fallos = 0
        except Exception as e:  # la red o Renfe fallan a menudo: se sigue intentando
            fallos += 1
            if fallos in (1, 10) or fallos % 60 == 0:
                decir(f"Fallo {fallos}: {type(e).__name__}: {e}")
        # De madrugada, sin trenes, se aprende y se borra lo viejo.
        if dia_aprendido != hoy and time.localtime().tm_hour == 3 and festivos is not None:
            dia_aprendido = hoy
            try:
                with bd:
                    bd.execute("DELETE FROM paso WHERE dia < ?", ((dt.date.today() - EPOCA).days - GUARDAR_DIAS,))
                tabla = aprender.aprender(bd, festivos, horario.zona)
                decir(f"Aprendido: {len(tabla['celdas'])} celdas, {len(tabla['lineas'])} líneas")
                decir(publicar.publicar(tabla))
            except Exception as e:
                decir(f"No se ha podido aprender o publicar: {type(e).__name__}: {e}")
        time.sleep(max(1, min(CADA * min(max(fallos, 1), 5) - (time.time() - vuelta), max(1, fin - time.time()))))
    n, trenes = bd.execute("SELECT count(*), count(DISTINCT viaje) FROM paso").fetchone()
    decir(f"Fin de la prueba: {n} pasos de {trenes} trenes")


if __name__ == "__main__":
    sys.exit(main())
