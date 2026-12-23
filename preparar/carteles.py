"""Líneas interurbanas cuyo horario no viene en los datos abiertos: salidas del cartel oficial y paradas de la red.

El cartel (`fijos/carteles_es-mad.txt`, explicado allí) da las salidas; la capa M8_Red, el recorrido de cada variante.
Las horas de las paradas intermedias se reparten según la distancia y la velocidad de cada tramo, así que la línea queda
marcada como aproximada. Si a una línea le falta algo se queda sin horario, como hasta ahora, y las demás siguen.
"""
import collections
import datetime as dt
import math
import re

from .fuentes import capa
from .trazos import simplificar

TIPOS = {"LJ", "V", "LV", "S", "DF", "SDF", "diario", "Vv", "nVSv", "nVv", "nS", "nDJ"}
CERCA_M = 150


def minutos(hora):
    h, m = hora.split(":")
    if int(m) > 59:
        raise ValueError(f"Hora rara: {hora}")
    return int(h) * 60 + int(m)


def salidas(texto):
    """«6:15t 7:00-9:00/30 10-12:00,20c» → [(minuto, nota)], sin repetidas."""
    r = set()
    for x in texto.split():
        if m := re.fullmatch(r"(\d+:\d\d)-(\d+:\d\d)/(\d+)(?:-(\d+))?", x):
            a, b = minutos(m[1]), minutos(m[2])
            cada = (int(m[3]) + int(m[4] or m[3])) / 2
            if b <= a or not m[4] and (b - a) % cada:
                raise ValueError(f"No cuadra: {x}")
            n = max(1, round((b - a) / cada))
            r |= {(a + round((b - a) * i / n), "") for i in range(n + 1)}
        elif m := re.fullmatch(r"(\d+)(?:-(\d+))?:(\d\d[a-z]*(?:,\d\d[a-z]*)*)", x):
            for h in range(int(m[1]), int(m[2] or m[1]) + 1):
                r |= {(minutos(f"{h}:{y[:2]}"), y[2:]) for y in m[3].split(",")}
        else:
            raise ValueError(f"No entiendo «{x}»")
    return sorted(r)


def leer(texto):
    """Devuelve (curso, {línea: {fecha, sentidos}})."""
    curso, lineas, s, bloque = {"cursos": [], "sin": []}, {}, None, None
    for n, cruda in enumerate(texto.splitlines(), 1):
        l = cruda.split("#")[0].strip()
        if not l:
            continue
        que, _, resto = l.partition(" ")
        try:
            if que == "linea":
                nombre, fecha = resto.split()
                linea = lineas[nombre] = {"fecha": fecha, "quita": [], "sentidos": {}}
                s = bloque = None
            elif que in ("curso", "sinclase"):
                curso["cursos" if que == "curso" else "sin"].append(tuple(dt.date.fromisoformat(x) for x in resto.split()))
            elif que == "sentido":
                s = linea["sentidos"][int(resto)] = {"quita": list(linea["quita"]), "baja": None, "tabla": None, "va": {}, "bloques": []}
                bloque = None
            elif que == "quita":
                (s or linea)["quita"].append(resto)
            elif que == "baja":
                s["baja"] = resto
            elif que == "tabla":
                s["tabla"] = [x.strip() for x in resto.split("|")]
            elif que == "va":
                m = re.fullmatch(r"(\S+) (\w+)(?: (\d+))?: (.+)", resto)
                (bloque["va"] if bloque else s["va"])["" if m[1] == "-" else m[1]] = {"codigo": m[2], "min": int(m[3] or 0), "destino": m[4]}
            elif "=" in l:
                cabeza, _, horas = l.partition("=")
                dias, *mas = cabeza.split()
                if dias not in TIPOS or len(mas) != len(set(mas)):
                    raise ValueError("días desconocidos")
                bloque = {"dias": dias, "lectivo": None, "epoca": None, "salidas": [], "filas": [], "va": {}}
                for x in mas:
                    if x in ("lec", "nolec"):
                        bloque["lectivo"] = x == "lec"
                    else:
                        bloque["epoca"] = tuple(tuple(int(y) for y in reversed(z.split("/"))) for z in x.split("-"))
                bloque["salidas"] = salidas(horas)
                s["bloques"].append(bloque)
                if not s["tabla"]:
                    bloque = None
            else:
                fila = l.split()
                if not s["tabla"] or len(fila) != len(s["tabla"]):
                    raise ValueError("fila que no cuadra con la tabla")
                bloque["filas"].append(fila)
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            raise ValueError(f"carteles, línea {n}: «{cruda}»: {e}") from e
    return curso, lineas


def lectivo(d, curso):
    if any(a <= d <= b for a, b in curso["sin"]):
        return False
    for a, b in curso["cursos"]:
        if a <= d <= b:
            return True
        if a.year == d.year and d.month > 6 or b.year == d.year and d.month <= 8:
            return False
    # Curso del que aún no hay calendario: lo habitual.
    return ((9, 8) <= (d.month, d.day) or (d.month, d.day) <= (6, 20)) and not (12, 23) <= (d.month, d.day) and (d.month, d.day) > (1, 7)


def circula(d, bloque, festivos, curso):
    """¿Sale ese día? En las de noche, `d` es el día en que empieza la noche."""
    if bloque["epoca"]:
        a, b = bloque["epoca"]
        x = (d.month, d.day)
        if not (a <= x <= b if a <= b else x >= a or x <= b):
            return False
    if bloque["lectivo"] is not None and lectivo(d, curso) != bloque["lectivo"]:
        return False
    k, w = bloque["dias"], d.weekday()
    fiesta, vispera = d in festivos, d + dt.timedelta(days=1) in festivos
    labor = w < 5 and not fiesta
    animada = w in (4, 5) or vispera
    return {"diario": True, "LV": labor, "LJ": labor and w < 4, "V": labor and w == 4, "Vv": labor and animada,
            "S": w == 5 and not fiesta, "DF": w == 6 or fiesta, "SDF": w >= 5 or fiesta,
            "nVSv": animada, "nVv": animada and w != 5, "nS": w == 5, "nDJ": not animada}[k]


def metros(a, b):
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(x, math.radians(b[0] - a[0])) * 6371008.8


def recorridos(elementos, paradas, prefijo):
    """Por variante: paradas del GTFS en orden (con la de origen, que la capa no trae), minutos acumulados y trazado."""
    grupos = collections.defaultdict(list)
    for e in elementos:
        a = e["attributes"]
        grupos[a["CODIGOSUBLINEA"], a["CODIGOITINERARIO"]].append((a["NUMEROORDEN"], a, (e.get("geometry") or {}).get("paths") or []))
    r = {}
    for (codigo, _), tramos in sorted(grupos.items()):
        tramos.sort(key=lambda t: t[0])
        if [t[0] for t in tramos] != list(range(2, len(tramos) + 2)):
            continue
        trazo, pasos, t = [], [], 0.0
        for _, a, caminos in tramos:
            trazo += [(y, x) for c in caminos for x, y in c]
            v = a["VELOCIDADTRAMOANTERIOR"] or 0
            t += max(a["LONGITUDTRAMOANTERIOR"] or 0, 0) * 0.06 / (v if 10 <= v <= 100 else 40)
            pasos.append((prefijo + a["CODIGOESTACION"], a["DENOMINACION"] + "|" + (a["MUNICIPIO"] or ""), t))
        if not trazo:
            continue
        origen, lejos = min(((i, metros(trazo[0], p)) for i, (_, p) in paradas.items()), key=lambda x: x[1])
        if lejos > CERCA_M:
            continue
        pasos.insert(0, (origen, paradas[origen][0], 0.0))
        r[codigo] = {"pasos": [p for i, p in enumerate(pasos) if p[0] in paradas and (i == 0 or p[0] != pasos[i - 1][0])], "trazo": simplificar(trazo)}
    return r


def repartir(pasos, puntos):
    """Hora de cada parada entre los puntos conocidos [(posición, llega, sale)], según los minutos de la capa."""
    r = [None] * len(pasos)
    for i, a, b in puntos:
        r[i] = (a * 60, b * 60)
    for (i, _, b), (j, c, _) in zip(puntos, puntos[1:]):
        t0, t1 = pasos[i][2], pasos[j][2]
        if c <= b or j <= i:
            raise ValueError(f"horas imposibles en {pasos[j][1]}")
        for k in range(i + 1, j):
            f = (pasos[k][2] - t0) / (t1 - t0) if t1 > t0 else (k - i) / (j - i)
            r[k] = (round((b + (c - b) * f) * 60),) * 2
    return r


def viajes_de(s, red):
    """Los viajes de un sentido: [(bloque, código, destino, [(parada, llega, sale)], sube_hasta)]."""
    def recorrido(va):
        if va["codigo"] not in red:
            raise ValueError(f"falta el recorrido {va['codigo']}")
        return [p for p in red[va["codigo"]]["pasos"] if not any(q in p[1] for q in s["quita"])]

    def sube_hasta(pasos):
        return next((i for i, p in enumerate(pasos) if s["baja"] and s["baja"] in p[1]), len(pasos))

    # El cartel da los minutos totales de la variante principal; las demás van al mismo ritmo.
    ritmo = next((v["min"] / recorrido(v)[-1][2] for v in s["va"].values() if v["min"]), 1.0)
    r = []
    for b in s["bloques"]:
        noche = b["dias"][0] == "n"
        for m, nota in b["salidas"]:
            va = s["va"][nota]
            pasos = recorrido(va)
            m += 24 * 60 if noche and m < 12 * 60 else 0
            r.append((b, va, [(p[0], *[round((m + p[2] * ritmo) * 60)] * 2) for p in pasos], sube_hasta(pasos)))
        for fila in b["filas"]:
            con = [i for i, x in enumerate(fila) if x not in "->"]
            clave = f"{con[0] + 1}-{con[-1] + 1}" + (">" if ">" in fila else "")
            va = b["va"].get(clave) or s["va"][clave]
            pasos = recorrido(va)
            puntos, antes = [], 0
            for i in con:
                if fila[i] == ".":
                    continue
                m = minutos(fila[i])
                m += 24 * 60 if noche and not puntos and m < 12 * 60 else 0
                while m < antes:
                    m += 24 * 60
                if puntos and m - antes > 180:
                    raise ValueError(f"horas imposibles: {fila}")
                if i in (con[0], con[-1]):
                    donde = 0 if i == con[0] else len(pasos) - 1
                else:
                    donde = next((k for k, p in enumerate(pasos) if s["tabla"][i] in p[1] and k >= (puntos[-1][0] if puntos else 0)), None)
                    if donde is None:
                        raise ValueError(f"{va['codigo']} no pasa por {s['tabla'][i]}")
                if puntos and puntos[-1][0] == donde:
                    puntos[-1] = (donde, puntos[-1][1], m)
                else:
                    puntos.append((donde, m, m))
                antes = m
            r.append((b, va, [(p[0], *h) for p, h in zip(pasos, repartir(pasos, puntos))], sube_hasta(pasos)))
    return r


def añadir(cfg, texto, g, con_horario, rutas, base, dias, festivos, carpeta=None):
    """Viajes de las líneas sin horario, con la misma forma que los del GTFS: (viajes, pasos, formas, límites de subida)."""
    curso, lineas = leer(texto)
    ruta_de = {r["corto"]: k for k, r in rutas.items()}
    faltan = [n for n in lineas if n in ruta_de and ruta_de[n] not in con_horario]
    viajes, pasos, formas, limites = {}, {}, {}, {}
    if not faltan:
        return viajes, pasos, formas, limites
    paradas = {f["stop_id"]: (f["stop_name"], (float(f["stop_lat"]), float(f["stop_lon"]))) for f in g.filas("stops.txt")}
    lista = ",".join(f"'{n}'" for n in faltan)
    elementos = capa(cfg["servicio"], cfg["capa"], cfg["numero"], carpeta, f"NUMEROLINEAUSUARIO IN ({lista})")
    por_linea = collections.defaultdict(list)
    for e in elementos:
        por_linea[e["attributes"]["NUMEROLINEAUSUARIO"]].append(e)
    for n in faltan:
        try:
            red = recorridos(por_linea[n], paradas, cfg["prefijo"])
            v, p, f, l = {}, {}, {}, {}
            for sentido, s in lineas[n]["sentidos"].items():
                for i, (bloque, va, lista_pasos, sube) in enumerate(viajes_de(s, red)):
                    bits = sum(1 << d for d in range(dias) if circula(base + dt.timedelta(days=d), bloque, festivos, curso))
                    if not bits:
                        continue
                    t, forma = f"cartel:{n}:{sentido}:{i}", f"cartel:{va['codigo']}"
                    v[t] = [ruta_de[n], bits, va["destino"], sentido - 1, forma]
                    p[t] = [(k, a, b, x) for k, (x, a, b) in enumerate(lista_pasos)]
                    f[forma] = red[va["codigo"]]["trazo"]
                    l[ruta_de[n], sentido - 1, tuple(x[0] for x in lista_pasos)] = sube
        except (ValueError, KeyError, IndexError, ZeroDivisionError) as e:
            print(f"AVISO: la línea {n} se queda sin el horario de su cartel: {e!r}", flush=True)
            continue
        viajes |= v
        pasos |= p
        formas |= f
        limites |= l
    return viajes, pasos, formas, limites
