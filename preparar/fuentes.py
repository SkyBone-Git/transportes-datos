"""Descarga de las fuentes, con reintentos y copia local opcional para desarrollar."""
import json
import os
import time
import urllib.parse
import urllib.request

AGENTE = "transportes-datos/1.0"
MAXIMO = 400 * 1024 * 1024


def bajar(url, intentos=4):
    if not url.startswith("https://"):
        raise ValueError(f"Solo se admiten direcciones https: {url}")
    for n in range(intentos):
        try:
            peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE})
            with urllib.request.urlopen(peticion, timeout=180) as r:
                datos = r.read(MAXIMO + 1)
            if len(datos) > MAXIMO:
                raise ValueError(f"Descarga demasiado grande: {url}")
            return datos
        except OSError:
            if n == intentos - 1:
                raise
            time.sleep(5 * 3 ** n)


def bajar_o_copia(url, nombre, carpeta=None):
    """Como `bajar`, pero si hay carpeta de copias usa (y guarda) el archivo allí."""
    if not carpeta:
        return bajar(url)
    ruta = os.path.join(carpeta, nombre)
    if not os.path.exists(ruta):
        datos = bajar(url)
        with open(ruta, "wb") as f:
            f.write(datos)
    with open(ruta, "rb") as f:
        return f.read()


def capa(servicio, nombre, numero, carpeta=None):
    """Todos los elementos de una capa de ArcGIS, con sus coordenadas en grados."""
    elementos, desde = [], 0
    while True:
        consulta = urllib.parse.urlencode({
            "where": "1=1", "outFields": "*", "returnGeometry": "true", "outSR": "4326",
            "f": "json", "resultRecordCount": 2000, "resultOffset": desde, "orderByFields": "OBJECTID",
        })
        url = f"{servicio}{nombre}/FeatureServer/{numero}/query?{consulta}"
        pagina = json.loads(bajar_o_copia(url, f"{nombre}_{numero}_{desde}.json", carpeta))
        if "error" in pagina:
            raise OSError(f"La capa {nombre}/{numero} no responde: {pagina['error']}")
        elementos += pagina["features"]
        if not pagina.get("exceededTransferLimit") or not pagina["features"]:
            return elementos
        desde += len(pagina["features"])
