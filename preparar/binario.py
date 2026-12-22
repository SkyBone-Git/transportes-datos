"""Formato TPB1 del paquete. El lector está en la app (core/.../data/PackageReader.kt): cambiar los dos a la vez."""
import json

VERSION = 1
MODOS = ["metro", "cercanias", "metro_ligero", "bus_urbano", "interurbano", "bus_municipal"]


class Escritor:
    def __init__(self):
        self.b = bytearray()

    def u(self, v):
        """Entero sin signo, 7 bits por byte."""
        if v < 0:
            raise ValueError(f"Negativo: {v}")
        while v > 127:
            self.b.append(v & 127 | 128)
            v >>= 7
        self.b.append(v)

    def s(self, v):
        """Entero con signo."""
        self.u(v * 2 if v >= 0 else -v * 2 - 1)

    def t(self, texto):
        datos = (texto or "").encode("utf-8")
        self.u(len(datos))
        self.b += datos


def escribir(p):
    """`p`: diccionario con region, dia_base, dias, meta, operadores, lineas, paradas, servicios, formas, perfiles, patrones."""
    e = Escritor()
    e.b += b"TPB1"
    e.u(VERSION)
    e.t(p["region"])
    e.t(p["zona_horaria"])
    e.u(p["dia_base"])
    e.u(p["dias"])
    e.t(json.dumps(p["meta"], ensure_ascii=False, separators=(",", ":")))
    e.u(len(p["operadores"]))
    for clave, nombre in p["operadores"]:
        e.t(clave)
        e.t(nombre)
    e.u(len(p["lineas"]))
    for x in p["lineas"]:
        e.t(x["id"]); e.u(x["operador"]); e.t(x["corto"]); e.t(x["largo"]); e.u(MODOS.index(x["modo"]))
        e.u(x["color"]); e.u(x["color_texto"]); e.t(x["vivo"]); e.u(1 if x["aproximada"] else 0)
    e.u(len(p["paradas"]))
    lat = lon = 0
    for x in p["paradas"]:
        e.t(x["id"]); e.t(x["codigo"]); e.t(x["nombre"]); e.t(x["detalle"])
        la, lo = round(x["lat"] * 1e6), round(x["lon"] * 1e6)
        e.s(la - lat); e.s(lo - lon)
        lat, lon = la, lo
        e.u(x["tipo"]); e.u(x["madre"] + 1); e.t(x["zona"]); e.u(x["silla"]); e.t(x["vivo"])
        e.u(x["transbordo_s"]); e.u(x["entrada_s"])
    e.u(len(p["servicios"]))
    for bits in p["servicios"]:
        e.b += bits.to_bytes((p["dias"] + 7) // 8, "little")
    e.u(len(p["formas"]))
    for puntos in p["formas"]:
        e.u(len(puntos))
        lat = lon = 0
        for la, lo in puntos:
            e.s(la - lat); e.s(lo - lon)
            lat, lon = la, lo
    e.u(len(p["perfiles"]))
    for perfil in p["perfiles"]:
        e.u(len(perfil) // 2)
        antes = 0
        for i in range(0, len(perfil), 2):
            e.u(perfil[i] - antes); e.u(perfil[i + 1] - perfil[i])
            antes = perfil[i + 1]
    e.u(len(p["patrones"]))
    for x in p["patrones"]:
        e.u(x["linea"]); e.u(x["sentido"]); e.t(x["destino"]); e.u(len(x["paradas"]))
        antes = 0
        for q in x["paradas"]:
            e.s(q - antes)
            antes = q
        e.u(x["subir_hasta"]); e.u(x["forma"] + 1)
        con_ref = any(v[3] for v in x["viajes"])
        e.u(1 if con_ref else 0)
        e.u(len(x["viajes"]))
        antes = 0
        for salida, servicio, perfil, ref in x["viajes"]:
            e.u(salida - antes); e.u(servicio); e.u(perfil)
            if con_ref:
                e.t(ref)
            antes = salida
    return bytes(e.b)
