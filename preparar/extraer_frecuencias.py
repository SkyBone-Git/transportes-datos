"""Solo se usó una vez: saca las frecuencias del último GTFS de Metro a fijos/metro_frecuencias.json.

    python -m preparar.extraer_frecuencias RUTA_GTFS.zip
"""
import collections
import json
import sys

from .gtfs import Gtfs, segundos

TIPOS = {"4_I14": "L-J", "4_I15": "V", "4_I12": "S", "4_I13": "F"}


def main(ruta):
    with open(ruta, "rb") as f:
        g = Gtfs(f.read())
    paradas = collections.defaultdict(list)
    for f in g.filas("stop_times.txt"):
        paradas[f["trip_id"]].append((int(f["stop_sequence"]), f["stop_id"].rsplit("_", 1)[-1]))
    ventanas = collections.defaultdict(list)
    for f in g.filas("frequencies.txt"):
        ventanas[f["trip_id"]].append([segundos(f["start_time"]), segundos(f["end_time"]), int(f["headway_secs"])])
    series = {}
    for f in g.filas("trips.txt"):
        est = tuple(e for _, e in sorted(paradas[f["trip_id"]]))
        s = series.setdefault((f["route_id"], f["direction_id"], est), {})
        s.setdefault(TIPOS[f["service_id"]], []).extend(ventanas[f["trip_id"]])
    datos = {
        "origen": "GTFS de Metro publicado por el CRTM, versión 20250527. Powered by CRTM (https://www.crtm.es)",
        "nota": "La línea 3 no venía en ese horario (obras): usa las frecuencias de la línea 1.",
        "sustitutas": {"3": "1"},
        "series": [{"linea": r.split("__")[1].rstrip("_"), "sentido": int(d), "estaciones": list(e),
                    "dias": {k: sorted(v) for k, v in dias.items()}} for (r, d, e), dias in sorted(series.items())],
    }
    with open("fijos/metro_frecuencias.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(datos, f, ensure_ascii=False, separators=(",", ":"))
    for s in datos["series"]:
        print(s["linea"], s["sentido"], len(s["estaciones"]), {k: len(v) for k, v in s["dias"].items()})


if __name__ == "__main__":
    main(sys.argv[1])
