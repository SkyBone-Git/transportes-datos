"""Comprueba la tabla que llega de la Raspberry antes de firmarla: es un dato de fuera.

    python -m recolector.validar entrada.json salida.json

Si algo no cuadra, avisa y no escribe nada: los horarios se publican igual, sin tabla.
"""
import json
import re
import sys

CLAVE = re.compile(r"renfe:[A-Za-z0-9]{1,6}\|(\*|renfe:\d{1,6})\|(\*|[0-5])\|(\*|[LSF])")
LINEA = re.compile(r"renfe:[A-Za-z0-9]{1,6}")
MAXIMO = 8_000_000


def entero(v, minimo, maximo):
    return type(v) is int and minimo <= v <= maximo


def validar(datos):
    """Devuelve la tabla rehecha solo con lo conocido, o lanza ValueError."""
    if len(datos) > MAXIMO:
        raise ValueError("demasiado grande")
    t = json.loads(datos)
    if not isinstance(t, dict) or t.get("formato") != 1 or not isinstance(t.get("celdas"), dict) or not isinstance(t.get("lineas"), dict):
        raise ValueError("no tiene la forma esperada")
    for k, v in t["celdas"].items():
        if not (CLAVE.fullmatch(k) and isinstance(v, list) and len(v) == 4 and all(entero(x, -10800, 10800) for x in v[:3])
                and v[0] <= v[1] <= v[2] and entero(v[3], 30, 10**8)):
            raise ValueError(f"celda no válida: {k[:60]!r}")
    for k, v in t["lineas"].items():
        if not (LINEA.fullmatch(k) and isinstance(v, list) and len(v) == 4 and entero(v[0], 0, 100) and all(entero(x, 0, 10800) for x in v[1:3])
                and entero(v[3], 1, 10**8)):
            raise ValueError(f"línea no válida: {k[:60]!r}")
    return json.dumps({"celdas": t["celdas"], "lineas": t["lineas"]}, separators=(",", ":")).encode()


if __name__ == "__main__":
    try:
        with open(sys.argv[1], "rb") as f:
            limpio = validar(f.read(MAXIMO + 1))
    except (OSError, ValueError, RecursionError) as e:
        print(f"Sin tabla de retrasos: {e}")
    else:
        with open(sys.argv[2], "wb") as f:
            f.write(limpio)
        print(f"Tabla de retrasos aceptada: {len(limpio) / 1000:.0f} kB")
