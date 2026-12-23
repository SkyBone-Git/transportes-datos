"""Metro de Madrid: red actual del CRTM + frecuencias aproximadas del último horario público.

El CRTM dejó de ofrecer el GTFS de Metro. Las capas de la red siguen al día (estaciones, tramos con su
longitud y velocidad), así que los recorridos y tiempos salen de ahí. Las frecuencias son las del último
GTFS publicado (versión 27-05-2025) y por eso todas las líneas van marcadas como aproximadas.
"""
import collections
import datetime as dt
import json
import re

from .fuentes import capa
from .trazos import simplificar

COLORES = {"1": 0x2DBEF0, "2": 0xED1C24, "3": 0xFFD000, "4": 0xB65518, "5": 0x8FD400, "6": 0x98989B, "7": 0xEE7518,
           "8": 0xEC82B1, "9": 0xA60084, "10": 0x005AA9, "11": 0x009B3A, "12": 0xA49800, "R": 0x0055A5}
TEXTO_OSCURO = {"3", "5"}
PARADA_S = 0  # La velocidad que da el CRTM es comercial: ya cuenta el tiempo parado en cada estación.


def titulo(texto):
    """«PLAZA DE CASTILLA» -> «Plaza de Castilla»; «AV.EUROPA-EST.GETAFE» -> «Av. Europa-Est. Getafe»."""
    menores = {"de", "del", "la", "las", "los", "el", "y", "a", "en"}
    texto = re.sub(r"\b(\w{2,})\.(?=\w{2})", r"\1. ", (texto or "").strip().lower())
    texto = " ".join(p if i and p in menores else p[:1].upper() + p[1:] for i, p in enumerate(texto.split()))
    return re.sub(r"(?<=[-/(.])\w", lambda m: m[0].upper(), texto)


def recorridos(tramos):
    """[{linea, sentido, circular, estaciones, segundos}] a partir de los tramos."""
    grupos = collections.defaultdict(list)
    for t in tramos:
        a = t["attributes"]
        a["TRAZO"] = [(la, lo) for p in (t.get("geometry") or {}).get("paths", []) for lo, la in p]
        grupos[a["NUMEROLINEAUSUARIO"], a["SENTIDO"], a["CODIGOITINERARIO"]].append(a)
    por_linea = collections.defaultdict(dict)
    for (linea, sentido, _), lista in grupos.items():
        lista.sort(key=lambda a: a["NUMEROORDEN"])
        por_linea[linea][sentido] = lista
    salida = []
    for linea, sentidos in sorted(por_linea.items()):
        circular = "-" in linea
        for sentido, lista in sorted(sentidos.items()):
            # El primer tramo llega a la segunda estación: la de salida es el final del otro sentido.
            otro = lista if circular else sentidos.get("2" if sentido == "1" else "1")
            if not otro:
                raise ValueError(f"Metro {linea}: falta un sentido")
            estaciones = [otro[-1]["CODIGOESTACION"]] + [a["CODIGOESTACION"] for a in lista]
            tiempos, total = [0], 0.0
            for a in lista:
                metros, kmh = a["LONGITUDTRAMOANTERIOR"], a["VELOCIDADTRAMOANTERIOR"]
                if not metros or not kmh:
                    raise ValueError(f"Metro {linea}: tramo sin longitud o velocidad en {a['DENOMINACION']}")
                total += metros / (kmh / 3.6) + PARADA_S
                tiempos.append(round(total))
            salida.append({"linea": linea, "sentido": int(sentido) - 1, "circular": circular,
                           "estaciones": estaciones, "segundos": tiempos,
                           # Cada tramo va de la estación anterior a la suya. Si falta alguno, mejor sin trazado que con saltos.
                           "trazo": [q for a in lista for q in a["TRAZO"]] if all(len(a["TRAZO"]) > 1 for a in lista) else []})
    return salida


def nombre_corto(linea):
    """«9A», «10b», «6-1» -> «9», «10», «6»: como aparece en los carteles."""
    return linea.split("-")[0].rstrip("abAB") or linea


def transbordo(andenes):
    """Segundos para cambiar de andén y para bajar de la calle, según niveles y distancias."""
    if not andenes:
        return 180, 120
    niveles = [int(a["NIVEL"] or 0) for a in andenes]
    lejos = max(((a["X"] - b["X"]) ** 2 + (a["Y"] - b["Y"]) ** 2) ** 0.5 for a in andenes for b in andenes)
    cambio = 45 + lejos * 1.3 / 1.1 + 25 * (max(niveles) - min(niveles))
    entrada = 40 + 25 * max(abs(n) for n in niveles)
    return round(min(max(cambio, 90), 480)), round(min(max(entrada, 60), 300))


def salidas(ventanas):
    """Horas de salida desde ventanas [inicio, fin, intervalo]; lo de antes de las 5 es del día anterior."""
    v = sorted((a + 86400, b + 86400, c) if a < 5 * 3600 else (a, b, c) for a, b, c in ventanas)
    horas, t = [], None
    for inicio, fin, cada in v:
        t = inicio if t is None or t < inicio - cada else max(t, inicio)
        while t < fin:
            horas.append(t)
            t += cada
    return horas


def frecuencia_de(recorrido, frecuencias):
    """La serie del horario antiguo que más estaciones comparte con este recorrido y va en su sentido."""
    base = nombre_corto(recorrido["linea"])
    mejor, puntos = None, 0
    orden = {e: i for i, e in enumerate(recorrido["estaciones"][:-1] if recorrido["circular"] else recorrido["estaciones"])}
    for f in frecuencias["series"]:
        if f["linea"] != frecuencias["sustitutas"].get(base, base):
            continue
        if base in frecuencias["sustitutas"] or recorrido["circular"]:
            n = 1 if f["sentido"] == recorrido["sentido"] or (recorrido["circular"] and recorrido["linea"][-1] == str(f["sentido"] + 1)) else 0
        else:
            comunes = [orden[e] for e in f["estaciones"] if e in orden]
            n = len(comunes) if len(comunes) > 1 and comunes[0] < comunes[-1] else 0
        if n > puntos:
            mejor, puntos = f, n
    if not mejor:
        raise ValueError(f"Metro {recorrido['linea']}: sin frecuencias")
    return mejor["dias"]


def construir(cfg, raiz, carpeta, base, dias, festivos):
    servicio = cfg["servicio"]
    estaciones = capa(servicio, "M4_Red", 0, carpeta)
    andenes = capa(servicio, "M4_Red", 3, carpeta)
    tramos = capa(servicio, "M4_Red", 4, carpeta)
    with open(f"{raiz}/{cfg['frecuencias']}", encoding="utf-8") as f:
        frecuencias = json.load(f)

    por_estacion = collections.defaultdict(list)
    for a in andenes:
        por_estacion[a["attributes"]["CODIGOESTACION"]].append(a["attributes"])
    paradas = {}
    for e in estaciones:
        a = e["attributes"]
        cod = a["CODIGOESTACION"]
        cambio, entrada = transbordo(por_estacion[cod])
        paradas[cod] = {"id": f"crtm:par_4_{cod}", "codigo": cod, "nombre": titulo(a["DENOMINACION"]), "detalle": "",
                        "lat": e["geometry"]["y"], "lon": e["geometry"]["x"], "tipo": 0, "madre": None,
                        "zona": a["CORONATARIFARIA"] or "", "silla": 0,
                        # Una boca con ascensor no basta: el andén también tiene que ser accesible.
                        "anden_inaccesible": any(x["ACCESOMINUSVALIDOS"] == "N" for x in por_estacion[cod]), "vivo": f"4_{cod}",
                        "transbordo_s": cambio, "entrada_s": entrada}

    servicios = {"L-J": 0, "V": 0, "S": 0, "F": 0}
    for i in range(dias):
        d = base + dt.timedelta(days=i)
        tipo = "F" if d.weekday() == 6 or d in festivos else ["L-J", "L-J", "L-J", "L-J", "V", "S"][d.weekday()]
        servicios[tipo] |= 1 << i

    lineas, patrones = {}, []
    for r in recorridos(tramos):
        corto = nombre_corto(r["linea"])
        if corto not in lineas:
            lineas[corto] = {"id": f"metro:{corto}", "operador": "metro", "corto": corto, "largo": "", "modo": "metro",
                             "color": COLORES.get(corto, 0x003DA5), "color_texto": 0 if corto in TEXTO_OSCURO else 0xFFFFFF,
                             "vivo": f"4__{corto}___", "aproximada": True}
        est, seg = r["estaciones"], r["segundos"]
        faltan = [x for x in est if x not in paradas]
        if faltan:
            raise ValueError(f"Metro {r['linea']}: estaciones desconocidas {faltan}")
        subir = len(est)
        trazo = r["trazo"]
        if r["circular"]:
            # Dos vueltas seguidas para no obligar a bajarse en la cabecera; solo se sube en la primera.
            subir = len(est) - 1
            est = est + est[1:]
            seg = seg + [seg[-1] + x for x in seg[1:]]
            trazo = trazo * 2
        perfil = tuple(v for x in seg for v in (x, x))
        viajes = [(h, servicios[tipo], perfil, "") for tipo, ventanas in frecuencia_de(r, frecuencias).items() if servicios[tipo]
                  for h in salidas(ventanas)]
        destino = "Circular, andén " + r["linea"][-1] if r["circular"] else paradas[est[-1]]["nombre"]
        patrones.append({"linea": f"metro:{corto}", "sentido": r["sentido"], "destino": destino,
                         "paradas": [paradas[x]["id"] for x in est], "subir_hasta": subir, "forma": simplificar(trazo) if trazo else None, "viajes": viajes})
    for x in lineas.values():
        extremos = [p["destino"] for p in patrones if p["linea"] == x["id"]]
        x["largo"] = "Circular" if extremos[0].startswith("Circular") else " - ".join(dict.fromkeys(extremos))
    usadas = {q for p in patrones for q in p["paradas"]}
    return list(lineas.values()), [p for p in paradas.values() if p["id"] in usadas], patrones
