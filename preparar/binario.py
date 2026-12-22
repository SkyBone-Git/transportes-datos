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


def leer(datos):
    """Lo contrario de `escribir`. Lo usa el recolector para comparar cada tren con su horario."""
    i = 0

    def u():
        nonlocal i
        v = n = 0
        while True:
            c = datos[i]
            i += 1
            v |= (c & 127) << n
            if c < 128:
                return v
            n += 7

    def s():
        v = u()
        return v // 2 if v % 2 == 0 else -(v + 1) // 2

    def t():
        nonlocal i
        n = u()
        i += n
        return datos[i - n:i].decode("utf-8")

    if datos[:4] != b"TPB1":
        raise ValueError("No es un paquete de horarios")
    i = 4
    if u() != VERSION:
        raise ValueError("Versión de paquete desconocida")
    p = {"region": t(), "zona_horaria": t(), "dia_base": u(), "dias": u(), "meta": json.loads(t())}
    p["operadores"] = [(t(), t()) for _ in range(u())]
    p["lineas"] = [{"id": t(), "operador": u(), "corto": t(), "largo": t(), "modo": MODOS[u()], "color": u(), "color_texto": u(),
                    "vivo": t(), "aproximada": u() == 1} for _ in range(u())]
    p["paradas"] = []
    lat = lon = 0
    for _ in range(u()):
        x = {"id": t(), "codigo": t(), "nombre": t(), "detalle": t()}
        lat += s()
        lon += s()
        p["paradas"].append(x | {"lat": lat / 1e6, "lon": lon / 1e6, "tipo": u(), "madre": u() - 1, "zona": t(), "silla": u(), "vivo": t(),
                                 "transbordo_s": u(), "entrada_s": u()})
    p["servicios"] = []
    ancho = (p["dias"] + 7) // 8
    for _ in range(u()):
        p["servicios"].append(int.from_bytes(datos[i:i + ancho], "little"))
        i += ancho
    p["formas"] = []
    for _ in range(u()):
        puntos, lat, lon = [], 0, 0
        for _ in range(u()):
            lat += s()
            lon += s()
            puntos.append((lat, lon))
        p["formas"].append(tuple(puntos))
    p["perfiles"] = []
    for _ in range(u()):
        perfil, antes = [], 0
        for _ in range(u()):
            llega = antes + u()
            antes = llega + u()
            perfil += [llega, antes]
        p["perfiles"].append(tuple(perfil))
    p["patrones"] = []
    for _ in range(u()):
        x = {"linea": u(), "sentido": u(), "destino": t(), "paradas": []}
        antes = 0
        for _ in range(u()):
            antes += s()
            x["paradas"].append(antes)
        x |= {"subir_hasta": u(), "forma": u() - 1, "viajes": []}
        con_ref, n, antes = u() == 1, u(), 0
        for _ in range(n):
            antes += u()
            x["viajes"].append((antes, u(), u(), t() if con_ref else ""))
        p["patrones"].append(x)
    if i != len(datos):
        raise ValueError("Sobran datos al final del paquete")
    return p
