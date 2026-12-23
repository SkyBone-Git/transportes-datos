"""Días con horario especial y cortes que no vienen en los horarios publicados.

Se escriben a mano en `regiones/es-mad-especiales.json`, con su fuente. Quitan viajes que no van a circular: es peor
mandar a alguien a una estación cerrada que no proponerle el último tren.
"""
import datetime as dt


def _segundos(hora):
    h, m = hora.split(":")
    return int(h) * 3600 + int(m) * 60


def _bits(desde, hasta, base, dias):
    a, b = ((dt.date.fromisoformat(x) - base).days for x in (desde, hasta))
    return sum(1 << i for i in range(max(a, 0), min(b, dias - 1) + 1))


def _sin(viajes, dias, vale):
    """Quita esos días a los viajes que no valen."""
    r = []
    for v in viajes:
        servicio = v[1] if vale(v[0]) else v[1] & ~dias
        if servicio:
            r.append((v[0], servicio, *v[2:]))
    return r


def horarios(reglas, lineas, patrones, base, dias):
    por_id = {x["id"]: x for x in lineas}
    for r in reglas:
        bits = _bits(r["dia"], r["dia"], base, dias)
        desde, hasta = _segundos(r.get("desde", "00:00")), _segundos(r.get("hasta", "48:00"))
        for p in patrones if bits else []:
            l = por_id[p["linea"]]
            if l["operador"] == r["operador"] and not (r.get("sin_nocturnos") and l["corto"].startswith("N")):
                p["viajes"] = _sin(p["viajes"], bits, lambda h: desde <= h <= hasta)
    return [p for p in patrones if p["viajes"]]


def cortes(reglas, paradas, patrones, base, dias):
    """Línea circular cortada entre dos estaciones: esos días va y viene por el otro lado."""
    nuevos = []
    for r in reglas:
        bits = _bits(r["desde"], r["hasta"], base, dias)
        tocados = [p for p in patrones if p["linea"] == r["linea"]] if bits else []
        for p in tocados:
            nombres = [paradas[x]["nombre"] for x in p["paradas"]]
            extremos = set(r["entre"])
            if not extremos <= set(nombres) or r["cerrada"] not in nombres:
                raise ValueError(f"Corte de {r['linea']}: no encuentro sus estaciones")
            # Del primer extremo al otro sin pasar por la parte cerrada.
            i, j = next((i, j) for i in range(len(nombres)) for j in range(i + 1, len(nombres))
                        if {nombres[i], nombres[j]} == extremos and not extremos & set(nombres[i + 1:j]) and r["cerrada"] not in nombres[i:j])
            quedan = []
            for h, servicio, perfil, ref in p["viajes"]:
                if servicio & bits:
                    cero = perfil[i * 2]
                    quedan.append((h, servicio & bits, tuple(x - cero for x in perfil[i * 2:(j + 1) * 2]), ref))
            nuevos.append(p | {"destino": nombres[j], "paradas": p["paradas"][i:j + 1], "subir_hasta": j - i + 1, "viajes": quedan})
            p["viajes"] = _sin(p["viajes"], bits, lambda h: False)
    return [p for p in patrones + nuevos if p["viajes"]]


def avisos(lista, base, dias):
    return [a for a in lista if _bits(a["desde"], a["hasta"], base, dias)]
