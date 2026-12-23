"""Trazados de las líneas para dibujarlas."""
import math


def simplificar(puntos, tolerancia=8.0):
    """Douglas-Peucker en metros; devuelve enteros en cienmilésimas de grado."""
    if len(puntos) > 2:
        k = math.cos(math.radians(puntos[0][0])) * 111195
        xy = [(lo * k, la * 111195) for la, lo in puntos]
        quedan, pila = {0, len(xy) - 1}, [(0, len(xy) - 1)]
        while pila:
            i, j = pila.pop()
            (ax, ay), (bx, by) = xy[i], xy[j]
            dx, dy = bx - ax, by - ay
            l2, peor, n = dx * dx + dy * dy, tolerancia, None
            for m in range(i + 1, j):
                px, py = xy[m]
                t = 0 if not l2 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / l2))
                d = math.hypot(px - ax - t * dx, py - ay - t * dy)
                if d > peor:
                    peor, n = d, m
            if n is not None:
                quedan.add(n)
                pila += [(i, n), (n, j)]
        puntos = [puntos[i] for i in sorted(quedan)]
    return tuple((round(la * 1e5), round(lo * 1e5)) for la, lo in puntos)
