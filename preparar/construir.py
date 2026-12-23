"""Construye el paquete de una región.

    python -m preparar.construir regiones/es-mad.json --salida salida [--copias fuentes] [--hoy 2026-12-22]
"""
import argparse
import collections
import concurrent.futures
import datetime as dt
import gzip
import hashlib
import json
import math
import os
import pathlib
import time

from . import carteles, especiales, metro
from .binario import escribir
from .trazos import simplificar
from .fuentes import bajar_o_copia, capa
from .gtfs import EPOCA, Gtfs, calendario, fecha, segundos, ultimo_dia

RAIZ = pathlib.Path(__file__).resolve().parents[1]
MODO_VIVO = {"metro_ligero": "10", "bus_urbano": "6", "interurbano": "8", "bus_municipal": "9", "cercanias": "5"}
COLOR_MODO = {"interurbano": 0x007A33, "bus_municipal": 0xC8102E, "bus_urbano": 0x0178BC, "metro_ligero": 0x3A7DDA, "cercanias": 0xE5202A}
TRANSBORDO = {"cercanias": (240, 120), "metro_ligero": (90, 30)}
# Festivos nacionales y de la Comunidad que conocemos; los del horario de Metro Ligero se añaden solos.
FESTIVOS = ["2026-12-25", "2027-01-01", "2027-01-06", "2027-03-25", "2027-03-26", "2027-05-01", "2027-10-12",
            "2027-11-01", "2027-12-06", "2027-12-08", "2027-12-25"]


def distancia(la1, lo1, la2, lo2):
    x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
    return math.hypot(x, math.radians(la2 - la1)) * 6371008.8


def color(texto, defecto):
    try:
        return int(texto, 16) if len(texto) == 6 else defecto
    except ValueError:
        return defecto


def enderezar(lista, margen=300):
    """Corrige pasos que retroceden unos segundos (errores de redondeo del horario original)."""
    salida = []
    for orden, llega, sale, parada in lista:
        antes = salida[-1][2] if salida else 0
        if antes - margen <= llega < antes:
            llega = antes
        salida.append((orden, llega, max(llega, sale), parada))
    return salida


def repartir(lista, donde):
    """Algunos viajes de autobús traen la misma hora en muchas paradas seguidas, como si se llegara al instante.

    Se reparte el tiempo según la distancia, sin adelantar nunca una hora publicada. Devuelve (pasos, ¿se ha estimado algo?).
    Las horas van redondeadas a minutos, así que dos paradas cercanas con la misma hora son normales.
    """
    saltos = [distancia(*donde[a[3]], *donde[b[3]]) for a, b in zip(lista, lista[1:])]
    malos, i = set(), 0
    while i < len(saltos):
        j, metros = i, 0
        while j < len(saltos) and lista[j + 1][1] <= lista[j][2]:
            metros += saltos[j]
            j += 1
        if metros > 1000:
            malos.update(range(i, j))
        i = max(j, i + 1)
    if not malos:
        return lista, False
    salida = [lista[0]]
    for i, (orden, llega, sale, parada) in enumerate(lista[1:]):
        if i in malos:
            # Unos 18 km/h entre paradas de ciudad y 50 km/h por carretera, en línea recta.
            llega = max(llega, salida[-1][2] + round(saltos[i] / (14 if saltos[i] > 1500 else 5)))
        llega = max(llega, salida[-1][2] + round(saltos[i] / 30))
        salida.append((orden, llega, max(llega, sale), parada))
    return salida, True


def posible(lista, donde):
    """Viajes de autobús rotos en origen. Devuelve los pasos (recalculados si iba a más de 100 km/h) o `None` si no tiene arreglo.

    Los hay con varios viajes pegados en uno (18 horas pasando una y otra vez por las mismas paradas) y con 30 km en un minuto.
    """
    veces = collections.Counter(p[3] for p in lista)
    dura = lista[-1][1] - lista[0][2]
    if max(veces.values()) > 2 or dura > 5 * 3600:
        return None
    saltos = [distancia(*donde[a[3]], *donde[b[3]]) for a, b in zip(lista, lista[1:])]
    if sum(saltos) < 5000 or sum(saltos) <= dura * 100 / 3.6:
        return lista
    salida = [lista[0]]
    for (orden, _, _, parada), metros in zip(lista[1:], saltos):
        llega = salida[-1][2] + round(metros / (14 if metros > 1500 else 5 if metros < 600 else 9))
        salida.append((orden, llega, llega, parada))
    return salida


def leer_gtfs(cfg, g, base, dias, carpeta=None):
    """Líneas, paradas y patrones de un GTFS, solo con los servicios que circulan en el periodo."""
    modo, clave = cfg["modo"], cfg["clave"]
    bits = calendario(g, base, dias)
    lineas = {}
    for f in g.filas("routes.txt"):
        if f["route_id"].startswith(cfg.get("prefijo_linea", "")):
            corto = f["route_short_name"]
            # Renfe trae una ruta por cada relación: se juntan en la línea (C1, C2…).
            lid = f"{clave}:{corto if modo == 'cercanias' else f['route_id']}"
            vivo = f["route_id"] if f["route_id"].count("__") else f"{MODO_VIVO[modo]}__{corto}___"
            lineas[f["route_id"]] = {
                "id": lid, "operador": clave, "corto": corto, "modo": modo, "vivo": vivo, "aproximada": False,
                "largo": " ".join(f["route_long_name"].split()).replace(" -", " - ").replace("  ", " "),
                "color": color(f.get("route_color", ""), COLOR_MODO[modo]), "color_texto": color(f.get("route_text_color", ""), 0xFFFFFF)}
            if modo == "cercanias":
                lineas[f["route_id"]]["largo"] = ""
    viajes = {}
    for f in g.filas("trips.txt"):
        v = bits.get(f["service_id"], 0)
        if v and f["route_id"] in lineas:
            viajes[f["trip_id"]] = [f["route_id"], v, f.get("trip_headsign", ""), int(f.get("direction_id") or 0), f.get("shape_id", "")]
    pasos = collections.defaultdict(list)
    for f in g.filas("stop_times.txt"):
        t = f["trip_id"]
        if t in viajes and (f["arrival_time"] or f["departure_time"]):
            llega = segundos(f["arrival_time"] or f["departure_time"])
            pasos[t].append((int(f["stop_sequence"]), llega, max(llega, segundos(f["departure_time"] or f["arrival_time"])), f["stop_id"]))
    formas_usadas = {v[4] for t, v in viajes.items() if t in pasos}
    formas = collections.defaultdict(list)
    for f in g.filas("shapes.txt"):
        if f["shape_id"] in formas_usadas:
            formas[f["shape_id"]].append((int(f["shape_pt_sequence"]), float(f["shape_pt_lat"]), float(f["shape_pt_lon"])))
    formas = {k: simplificar([(a, b) for _, a, b in sorted(v)]) for k, v in formas.items()}
    limites = {}
    if cfg.get("carteles"):
        vivas = {v[0] for t, v in viajes.items() if t in pasos}
        with open(RAIZ / cfg["carteles"]["archivo"], encoding="utf-8") as f:
            texto = f.read()
        try:
            mas = carteles.añadir(cfg["carteles"], texto, g, vivas, lineas, base, dias, {fecha_local(f) for f in FESTIVOS}, carpeta)
        except (OSError, KeyError) as e:
            print(f"AVISO: sin los horarios de los carteles: {e!r}", flush=True)
            mas = {}, {}, {}, {}
        viajes |= mas[0]
        pasos |= mas[1]
        formas |= mas[2]
        limites = mas[3]
        for ruta in {v[0] for v in mas[0].values()}:
            lineas[ruta]["aproximada"] = True

    pref = cfg["prefijo_parada"]
    donde = {f["stop_id"]: (float(f["stop_lat"]), float(f["stop_lon"])) for f in g.filas("stops.txt")} if modo != "cercanias" else {}
    estimados, todos = collections.Counter(), collections.Counter()
    patrones, usadas, raros, rehechos = {}, set(), 0, 0
    for t, lista in pasos.items():
        lista = enderezar(sorted(lista))
        ruta, v, cartel, sentido, forma = viajes[t]
        if len(lista) < 2 or any(b[1] < a[2] for a, b in zip(lista, lista[1:])):
            raros += 1
            continue
        if donde:
            lista, estimado = repartir(lista, donde)
            buena = posible(lista, donde)
            if not buena:
                raros += 1
                continue
            rehechos += buena is not lista
            todos[ruta] += 1
            estimados[ruta] += estimado or buena is not lista
            lista = buena
        inicio = lista[0][2]
        perfil = tuple(x for i, p in enumerate(lista) for x in ((0, 0) if i == 0 else (p[1] - inicio, p[2] - inicio)))
        paradas = tuple(p[3] for p in lista)
        usadas.update(paradas)
        k = (lineas[ruta]["id"], sentido, paradas)
        x = patrones.setdefault(k, {"carteles": collections.Counter(), "formas": collections.Counter(), "viajes": [],
                                    "subir_hasta": limites.get((ruta, sentido, paradas), len(paradas))})
        x["carteles"][cartel] += 1
        if forma in formas:
            x["formas"][formas[forma]] += 1
        x["viajes"].append((inicio, v, perfil, t if cfg.get("guardar_viaje") else ""))

    for ruta, n in estimados.items():
        if n > todos[ruta] / 2:
            lineas[ruta]["aproximada"] = True
    if rehechos:
        print(f"{clave}: {rehechos} viajes imposibles (más de 100 km/h), con la duración recalculada", flush=True)
    if estimados.total():
        print(f"{clave}: {estimados.total()} viajes sin horas intermedias, repartidas por distancia", flush=True)

    paradas = []
    for f in g.filas("stops.txt"):
        if f["stop_id"] not in usadas:
            continue
        cod = f.get("stop_code") or f["stop_id"]
        cambio, entrada = TRANSBORDO.get(modo, (60, 0))
        vivo = f["stop_id"][4:] if f["stop_id"].startswith("par_") else (f"6_{f['stop_id']}" if clave == "emt" else "")
        nombre = " ".join(f["stop_name"].split())
        paradas.append({"id": pref + f["stop_id"], "codigo": cod, "nombre": metro.titulo(nombre) if nombre.replace("º", "").replace("ª", "").isupper() else nombre,
                        "detalle": f.get("stop_desc", ""), "lat": float(f["stop_lat"]), "lon": float(f["stop_lon"]), "tipo": 0,
                        "madre": None, "zona": f.get("zone_id") or cfg.get("zona", ""), "silla": int(f.get("wheelchair_boarding") or 0),
                        "vivo": vivo, "transbordo_s": cambio, "entrada_s": entrada})
    nombres = {p["id"]: p["nombre"] for p in paradas}
    salida = []
    for (lid, sentido, sec), x in patrones.items():
        cartel = x["carteles"].most_common(1)[0][0] or nombres.get(pref + sec[-1], "")
        salida.append({"linea": lid, "sentido": sentido, "destino": metro.titulo(cartel) if cartel.replace("º", "").replace("ª", "").isupper() else cartel,
                       "paradas": [pref + s for s in sec], "subir_hasta": x["subir_hasta"],
                       "forma": x["formas"].most_common(1)[0][0] if x["formas"] else None, "viajes": x["viajes"]})
    usan = {p["linea"] for p in salida}
    unicas = {x["id"]: x for x in lineas.values() if x["id"] in usan}
    if modo == "cercanias":
        for x in unicas.values():
            largo = max((p for p in salida if p["linea"] == x["id"]), key=lambda p: (len(p["viajes"]) * len(p["paradas"])))
            x["largo"] = f"{nombres[largo['paradas'][0]]} - {nombres[largo['paradas'][-1]]}"
    return list(unicas.values()), paradas, salida, raros


def leer_accesos(servicio, nombre, prefijo, paradas, carpeta):
    """Bocas y ascensores, colgados de la parada más cercana del mismo prefijo (y estación, si es Metro)."""
    candidatas = [p for p in paradas if p["id"].startswith(prefijo) and p["tipo"] == 0]
    salida = []
    for e in capa(servicio, nombre, 1, carpeta):
        a, geo = e["attributes"], e.get("geometry")
        if not geo or not isinstance(geo.get("x"), (int, float)):
            continue
        la, lo = geo["y"], geo["x"]
        madre = min(candidatas, key=lambda p: distancia(la, lo, p["lat"], p["lon"]), default=None)
        if nombre == "M4_Red":
            madre = next((p for p in candidatas if p["codigo"] == a["CODIGOESTACION"]), None)
        if not madre or distancia(la, lo, madre["lat"], madre["lon"]) > 700:
            continue
        calle = " ".join(x for x in [a.get("TIPOVIA"), a.get("PARTICULA"), a.get("NOMBREVIA"), a.get("NUMEROPORTAL")] if x)
        horario = f"{a.get('HORAAPERTURA') or ''}-{a.get('HORACIERRE') or ''}".strip("-")
        apto = (a.get("ACCESOMINUSVALIDOS") or "") in ("A", "R", "S")
        salida.append({"id": f"acc:{a['IDACCESO']}", "codigo": "", "nombre": a["DENOMINACION"] or calle, "detalle": f"{calle}|{horario}",
                       "lat": la, "lon": lo, "tipo": 1, "madre": madre["id"], "zona": "", "silla": 1 if apto else 2, "vivo": "",
                       "transbordo_s": 0, "entrada_s": 0})
    # La estación es accesible si tiene al menos una boca que lo sea.
    aptas = {x["madre"] for x in salida if x["silla"] == 1}
    con_bocas = {x["madre"] for x in salida}
    for p in candidatas:
        if p["id"] in aptas and not p.get("anden_inaccesible"):
            p["silla"] = 1
        elif p["id"] in con_bocas:
            p["silla"] = 2
    return salida


def fecha_local(texto):
    return dt.date.fromisoformat(texto)


def preparar_gtfs(c, hoy, base, dias, carpeta):
    t0 = time.time()
    g = Gtfs(bajar_o_copia(c["url"], c["clave"] + ".zip", carpeta))
    ultimo = ultimo_dia(g)
    if not ultimo or ultimo < hoy:
        raise ValueError(f"{c['clave']}: el horario está caducado (último día {ultimo})")
    ls, ps, pt, raros = leer_gtfs(c, g, base, dias, carpeta)
    n = sum(len(p["viajes"]) for p in pt)
    if n < c["minimo_viajes"]:
        raise ValueError(f"{c['clave']}: solo {n} viajes; se esperaban al menos {c['minimo_viajes']}")
    festivos = set()
    if c["clave"] == "ml":
        festivos = {fecha(f["date"]) for f in g.filas("calendar_dates.txt") if f["exception_type"] == "1" and f["service_id"].endswith("I13")}
    informe = {"lineas": len(ls), "paradas": len(ps), "patrones": len(pt), "viajes": n, "descartados": raros, "hasta": ultimo.isoformat()}
    con = {x["corto"] for x in ls}
    if c["modo"] == "interurbano":
        informe["sin_horario"] = sorted({f["route_short_name"] for f in g.filas("routes.txt")} - con)
    print(f"{c['clave']}: {informe} ({time.time() - t0:.0f} s)", flush=True)
    return ls, ps, pt, informe, festivos


def construir(cfg, raiz, hoy, carpeta=None):
    # Se empieza un día antes: de madrugada aún circulan servicios de ayer.
    base = hoy - dt.timedelta(days=1)
    dias = cfg["dias"]
    lineas, paradas, patrones, fuentes, informe = [], {}, [], [], {}
    festivos = {fecha_local(f) for f in FESTIVOS}
    # Cada horario en su propio proceso: el más lento (interurbanos) marca el tiempo total.
    with concurrent.futures.ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as procesos:
        tareas = [procesos.submit(preparar_gtfs, c, hoy, base, dias, carpeta) for c in cfg["gtfs"]]
        resultados = [t.result() for t in tareas]
    for c, (ls, ps, pt, inf, fest) in zip(cfg["gtfs"], resultados):
        festivos |= fest
        lineas += ls
        patrones += pt
        for p in ps:
            paradas.setdefault(p["id"], p)
        fuentes.append({k: c[k] for k in ("nombre", "autor", "web", "licencia", "comercial")} | {"hasta": inf["hasta"], "fecha": hoy.isoformat()})
        informe[c["clave"]] = inf

    m = cfg.get("metro")
    aparcamientos = []
    if m:
        ls, ps, pt = metro.construir(m, raiz, carpeta, base, dias, festivos)
        lineas = ls + lineas
        for p in ps:
            paradas[p["id"]] = p
        patrones = pt + patrones
        fuentes.insert(0, {k: m[k] for k in ("nombre", "autor", "web", "licencia", "comercial")} | {
            "fecha": hoy.isoformat(), "nota": "Frecuencias aproximadas: el CRTM ya no publica el horario de Metro."})
        informe["metro"] = {"lineas": len(ls), "paradas": len(ps), "patrones": len(pt), "viajes": sum(len(p["viajes"]) for p in pt)}
        lista = list(paradas.values())
        for e in capa(m["servicio"], "M5_Red", 0, carpeta):
            z, geo = e["attributes"].get("CORONATARIFARIA"), e["geometry"]
            for p in lista:
                if z and p["id"].startswith("renfe:") and not p["zona"] and distancia(geo["y"], geo["x"], p["lat"], p["lon"]) < 400:
                    p["zona"] = z
        accesos = leer_accesos(m["servicio"], "M4_Red", "crtm:par_4_", lista, carpeta)
        for nombre, prefijo in cfg["accesos"]:
            accesos += leer_accesos(m["servicio"], nombre, prefijo + ("par_10_" if nombre == "M10_Red" else ""), lista, carpeta)
        for a in accesos:
            paradas[a["id"]] = a
        informe["accesos"] = len(accesos)
        for e in capa(m["servicio"], cfg["aparcamientos"], 0, carpeta):
            a = e["attributes"]
            if a.get("Latitud") and a.get("Longitud"):
                aparcamientos.append({"nombre": a["EMPLAZAMIENTO"], "municipio": a["MUNICIPIO"], "plazas": a["PLAZAS"] or 0,
                                      "pago": a["PAGO"] or "", "zona": a["CORONA_TARIFARIA"] or "", "lat": round(a["Latitud"], 6), "lon": round(a["Longitud"], 6)})
        print("metro:", informe["metro"], "accesos:", informe["accesos"], "aparcamientos:", len(aparcamientos), flush=True)

    especial = {}
    if cfg.get("especiales"):
        with open(f"{raiz}/{cfg['especiales']}", encoding="utf-8") as f:
            especial = json.load(f)
        patrones = especiales.horarios(especial["horarios"], lineas, patrones, base, dias)
        patrones = especiales.cortes(especial["cortes"], paradas, patrones, base, dias)

    with open(f"{raiz}/{cfg['tarifas']}", encoding="utf-8") as f:
        tarifas = json.load(f)
    meta = {"nombre": cfg["nombre"], "creado": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "centro": cfg["centro"],
            "limites": cfg["limites"], "fuentes": fuentes, "tarifas": tarifas, "aparcamientos": aparcamientos,
            "sin_horario": [x for c in cfg["gtfs"] for x in informe[c["clave"]].get("sin_horario", [])],
            "avisos": especiales.avisos(especial.get("avisos", []), base, dias),
            "festivos": sorted(f.isoformat() for f in festivos if base <= f < base + dt.timedelta(days=dias))}
    return numerar(cfg, meta, base, dias, lineas, paradas, patrones), informe


def numerar(cfg, meta, base, dias, lineas, paradas, patrones):
    """Cambia identificadores por posiciones y agrupa lo repetido."""
    lista = sorted(paradas.values(), key=lambda p: (p["tipo"], round(p["lat"], 2), p["lon"]))
    pos = {p["id"]: i for i, p in enumerate(lista)}
    for p in lista:
        p["madre"] = pos[p["madre"]] if p["madre"] else -1
    ops = [(k, v) for k, v in cfg["operadores"].items()]
    pos_op = {k: i for i, (k, _) in enumerate(ops)}
    for x in lineas:
        x["operador"] = pos_op[x["operador"]]
    pos_linea = {x["id"]: i for i, x in enumerate(lineas)}
    servicios, formas, perfiles = {}, {}, {}
    salida = []
    for p in patrones:
        viajes = {(s, servicios.setdefault(v, len(servicios)), perfiles.setdefault(perf, len(perfiles)), ref) for s, v, perf, ref in p["viajes"]}
        salida.append({**p, "linea": pos_linea[p["linea"]], "paradas": [pos[q] for q in p["paradas"]],
                       "forma": formas.setdefault(p["forma"], len(formas)) if p["forma"] else -1, "viajes": sorted(viajes)})
    return {"region": cfg["id"], "zona_horaria": cfg["zona_horaria"], "dia_base": (base - EPOCA).days, "dias": dias, "meta": meta,
            "operadores": ops, "lineas": lineas, "paradas": lista, "servicios": list(servicios), "formas": list(formas),
            "perfiles": list(perfiles), "patrones": salida}


def comparar(informe, anterior, tolerancia=0.4):
    """Avisa si algo cae de golpe respecto al paquete publicado antes."""
    fallos = []
    for clave, antes in (anterior or {}).items():
        ahora = informe.get(clave)
        if ahora is None:
            fallos.append(f"falta {clave}")
        elif isinstance(antes, dict):
            for k in ("lineas", "paradas", "viajes"):
                if ahora[k] < antes[k] * (1 - tolerancia):
                    fallos.append(f"{clave}: {k} baja de {antes[k]} a {ahora[k]}")
        elif ahora < antes * (1 - tolerancia):
            fallos.append(f"{clave} baja de {antes} a {ahora}")
    return fallos


def firmar(datos, ruta_clave):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    texto = os.environ.get("CLAVE_FIRMA", "").encode() or open(ruta_clave, "rb").read()
    clave = serialization.load_pem_private_key(texto, password=None)
    return clave.sign(datos, ec.ECDSA(hashes.SHA256()))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("region")
    a.add_argument("--salida", default="salida")
    a.add_argument("--copias")
    a.add_argument("--hoy")
    a.add_argument("--anterior", help="manifiesto publicado, para comparar")
    a.add_argument("--retrasos", help="tabla de retrasos ya validada (si existe)")
    a.add_argument("--clave", help="clave privada de firma (o variable CLAVE_FIRMA)")
    a.add_argument("--url", default="", help="dirección base donde se publicará el paquete")
    o = a.parse_args()
    with open(o.region, encoding="utf-8") as f:
        cfg = json.load(f)
    if o.copias:
        os.makedirs(o.copias, exist_ok=True)
    try:
        from zoneinfo import ZoneInfo
        hoy = dt.datetime.now(ZoneInfo(cfg["zona_horaria"])).date()
    except Exception:
        hoy = dt.date.today()
    hoy = fecha_local(o.hoy) if o.hoy else hoy
    paquete, informe = construir(cfg, os.path.dirname(os.path.dirname(os.path.abspath(o.region))), hoy, o.copias)
    if o.anterior and os.path.exists(o.anterior):
        with open(o.anterior, encoding="utf-8") as f:
            fallos = comparar(informe, json.load(f).get("informe"))
        if fallos:
            raise SystemExit("NO SE PUBLICA, los datos han cambiado demasiado:\n  " + "\n  ".join(fallos))
    datos = escribir(paquete)
    comprimido = gzip.compress(datos, 9, mtime=0)
    os.makedirs(o.salida, exist_ok=True)
    version = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M")
    nombre = f"{cfg['id']}.tpb.gz"
    with open(f"{o.salida}/{nombre}", "wb") as f:
        f.write(comprimido)
    manifiesto = {"formato": 1, "region": cfg["id"], "nombre": cfg["nombre"], "version": int(version), "archivo": o.url + nombre,
                  "bytes": len(comprimido), "bytes_abierto": len(datos), "sha256": hashlib.sha256(comprimido).hexdigest(),
                  "desde": hoy.isoformat(), "hasta": (hoy + dt.timedelta(days=cfg["dias"] - 2)).isoformat(),
                  "conectores": cfg["conectores"], "informe": informe}
    if o.retrasos and os.path.exists(o.retrasos):
        with open(o.retrasos, "rb") as f:
            tabla = f.read()
        with open(f"{o.salida}/{cfg['id']}.retrasos.json", "wb") as f:
            f.write(tabla)
        manifiesto["retrasos_sha256"] = hashlib.sha256(tabla).hexdigest()
    texto = json.dumps(manifiesto, ensure_ascii=False, indent=1).encode()
    with open(f"{o.salida}/{cfg['id']}.json", "wb") as f:
        f.write(texto)
    if o.clave or os.environ.get("CLAVE_FIRMA"):
        with open(f"{o.salida}/{cfg['id']}.json.firma", "wb") as f:
            f.write(firmar(texto, o.clave))
    print(f"Paquete {len(comprimido) / 1e6:.1f} MB ({len(datos) / 1e6:.1f} MB abierto), "
          f"{len(paquete['patrones'])} patrones, {len(paquete['perfiles'])} perfiles, {len(paquete['servicios'])} servicios, {len(paquete['formas'])} formas")


if __name__ == "__main__":
    main()
