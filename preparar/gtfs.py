"""Lectura tolerante de GTFS (Renfe rellena con espacios hasta las cabeceras)."""
import csv
import datetime as dt
import io
import zipfile

EPOCA = dt.date(1970, 1, 1)
DIAS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class Gtfs:
    def __init__(self, datos):
        self.zip = zipfile.ZipFile(io.BytesIO(datos))
        self.nombres = {n.rsplit("/", 1)[-1]: n for n in self.zip.namelist()}

    def filas(self, archivo):
        if archivo not in self.nombres:
            return
        with self.zip.open(self.nombres[archivo]) as f:
            lector = csv.reader(io.TextIOWrapper(f, "utf-8-sig"))
            cabecera = [c.strip() for c in next(lector)]
            for fila in lector:
                if fila:
                    yield dict(zip(cabecera, (c.strip() for c in fila)))


def fecha(texto):
    return dt.date(int(texto[:4]), int(texto[4:6]), int(texto[6:8]))


def segundos(texto):
    h, m, s = texto.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def calendario(g, base, dias):
    """Por cada servicio, un entero cuyo bit i dice si circula el día base+i."""
    bits = {}
    for f in g.filas("calendar.txt"):
        desde, hasta = fecha(f["start_date"]), fecha(f["end_date"])
        v = 0
        for i in range(dias):
            d = base + dt.timedelta(days=i)
            if desde <= d <= hasta and f[DIAS[d.weekday()]] == "1":
                v |= 1 << i
        # Un mismo servicio puede venir en varias filas con fechas distintas.
        bits[f["service_id"]] = bits.get(f["service_id"], 0) | v
    for f in g.filas("calendar_dates.txt"):
        i = (fecha(f["date"]) - base).days
        if 0 <= i < dias:
            v = bits.get(f["service_id"], 0)
            bits[f["service_id"]] = v | 1 << i if f["exception_type"] == "1" else v & ~(1 << i)
    return bits


def ultimo_dia(g):
    """Última fecha con servicio anunciada por el horario."""
    fechas = [f["end_date"] for f in g.filas("calendar.txt")]
    fechas += [f["date"] for f in g.filas("calendar_dates.txt") if f["exception_type"] == "1"]
    return fecha(max(fechas)) if fechas else None
