"""Convierte los pasos guardados en la tabla que usa la app (core/.../predict/DelayModel.kt).

    python -m recolector.aprender --datos /datos --festivos 2026-12-25,2027-01-01

Clave `linea|parada|franja|dia`, con `*` donde se agrupa. Una celda solo sale si acierta más que el horario en días que
no se usaron para calcularla: con pocos datos, la tabla sale vacía y la app sigue con el horario.
"""
import argparse
import datetime as dt
import json
import os
import sqlite3
from collections import defaultdict
from zoneinfo import ZoneInfo

EPOCA = dt.date(1970, 1, 1)
MIN_DIAS = 14          # días guardados antes de aprender nada
MIN_PASOS = 30         # pasos por celda
MIN_DIAS_CELDA = 5     # días distintos por celda
MEJORA = 0.95          # el error tiene que bajar al menos un 5 %
MIN_LINEA = 300        # pasos para decir algo de una línea
PUNTUAL = 180


def franja(hora):
    """Igual que `DelayModel.slot`."""
    return 0 if hora <= 6 else 1 if hora <= 9 else 2 if hora <= 13 else 3 if hora <= 16 else 4 if hora <= 20 else 5


def tipo_dia(fecha, festivos):
    return "F" if fecha in festivos or fecha.weekday() == 6 else "S" if fecha.weekday() == 5 else "L"


def parte(ordenados, p):
    return ordenados[min(len(ordenados) - 1, int(p * len(ordenados)))]


def aprender(bd, festivos, zona):
    festivos = {dt.date.fromisoformat(f) if isinstance(f, str) else f for f in festivos}
    hoy = bd.execute("SELECT max(dia) FROM paso").fetchone()[0]
    dias = [d for (d,) in bd.execute("SELECT DISTINCT dia FROM paso ORDER BY dia")]
    tabla = {"formato": 1, "dias": len(dias), "hasta": (EPOCA + dt.timedelta(days=hoy)).isoformat() if hoy else "", "celdas": {}, "lineas": {}}
    por_linea = defaultdict(list)
    celdas = defaultdict(list)
    for dia, parada, linea, previsto, retraso in bd.execute("SELECT dia, parada, linea, previsto, retraso FROM paso"):
        local = dt.datetime.fromtimestamp(previsto, zona)
        f, d = franja(local.hour), tipo_dia(local.date(), festivos)
        por_linea[linea].append(retraso)
        for clave in (f"{linea}|{parada}|{f}|{d}", f"{linea}|*|{f}|{d}", f"{linea}|*|*|*"):
            celdas[clave].append((dia, retraso))
    for linea, v in por_linea.items():
        if len(v) >= MIN_LINEA:
            v.sort()
            tabla["lineas"][linea] = [round(100 * sum(r < PUNTUAL for r in v) / len(v)), max(0, parte(v, 0.5)), max(0, parte(v, 0.9)), len(v)]
    if len(dias) < MIN_DIAS:
        return tabla
    # Los últimos días se apartan para comprobar.
    corte = dias[-max(3, len(dias) // 5)]
    for clave, v in celdas.items():
        antes = sorted(r for d, r in v if d < corte)
        despues = [r for d, r in v if d >= corte]
        if len(antes) < MIN_PASOS or len(despues) < MIN_PASOS // 5 or len({d for d, _ in v}) < MIN_DIAS_CELDA:
            continue
        medio = parte(antes, 0.5)
        if sum(abs(r - medio) for r in despues) < MEJORA * sum(abs(r) for r in despues):
            todo = sorted(r for _, r in v)
            tabla["celdas"][clave] = [parte(todo, 0.1), parte(todo, 0.5), parte(todo, 0.9), len(todo)]
    return tabla


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--datos", required=True)
    a.add_argument("--festivos", default="")
    o = a.parse_args()
    bd = sqlite3.connect(os.path.join(o.datos, "pasos.sqlite"))
    print(json.dumps(aprender(bd, [f for f in o.festivos.split(",") if f], ZoneInfo("Europe/Madrid")), ensure_ascii=False))


if __name__ == "__main__":
    main()
