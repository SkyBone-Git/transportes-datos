"""Avisa si el Consorcio cambia el cartel de alguna línea copiada a mano.

    python -m preparar.vigilar            compara con fijos/carteles_huellas.json y falla si algo ha cambiado
    python -m preparar.vigilar --anotar   da por buenos también los de ahora (después de revisar fijos/carteles_es-mad.txt)

El Consorcio tiene varios servidores y a veces cada uno guarda una versión distinta: por eso se admiten varias huellas.
"""
import hashlib
import json
import pathlib
import sys
import time

from .carteles import leer
from .fuentes import bajar

FIJOS = pathlib.Path(__file__).resolve().parents[1] / "fijos"
HUELLAS = FIJOS / "carteles_huellas.json"
WEB = "https://www.crtm.es/datos_lineas/horarios/"


def cambios(antes, ahora):
    """Carteles de `ahora` cuya huella no está entre las conocidas."""
    return sorted(k for k, h in ahora.items() if h not in antes.get(k, []))


def main():
    _, lineas = leer((FIJOS / "carteles_es-mad.txt").read_text(encoding="utf-8"))
    antes, ahora = json.loads(HUELLAS.read_text(encoding="utf-8")), {}
    for nombre in (f"8{n}H{s}.pdf" for n in lineas for s in (1, 2)):
        ahora[nombre] = hashlib.sha256(bajar(WEB + nombre)).hexdigest()
        # Sin prisa: el servidor corta a quien descarga muy seguido.
        time.sleep(3)
    if "--anotar" in sys.argv:
        for k in cambios(antes, ahora):
            antes[k] = antes.get(k, []) + [ahora[k]]
        HUELLAS.write_text(json.dumps(antes, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        return
    if c := cambios(antes, ahora):
        raise SystemExit("El Consorcio ha cambiado estos carteles; hay que repasar fijos/carteles_es-mad.txt:\n  " + "\n  ".join(WEB + x for x in c))
    print(len(ahora), "carteles sin cambios")


if __name__ == "__main__":
    main()
