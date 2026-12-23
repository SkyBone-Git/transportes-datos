import datetime as dt
import pathlib

import pytest

from preparar import carteles, vigilar

TEXTO = (pathlib.Path(__file__).resolve().parents[1] / "fijos/carteles_es-mad.txt").read_text(encoding="utf-8")
CURSO, LINEAS = carteles.leer(TEXTO)
FIESTAS = {dt.date(2026, 12, 25), dt.date(2027, 1, 1), dt.date(2027, 1, 6)}


def horas(linea, sentido, dia):
    """Salidas de cabecera de un día según el cartel."""
    r = []
    for b in LINEAS[linea]["sentidos"][sentido]["bloques"]:
        if carteles.circula(dia, b, FIESTAS, CURSO):
            r += [f"{m // 60}:{m % 60:02}{n}" for m, n in b["salidas"]]
            r += [next(x for x in f if x not in "->") for f in b["filas"]]
    return r


def test_salidas():
    assert carteles.salidas("6:15t 7:00-8:00/30 10-11:00,20c") == [(375, "t"), (420, ""), (450, ""), (480, ""), (600, ""), (620, "c"), (660, ""), (680, "c")]
    assert [m for m, _ in carteles.salidas("6:00-7:00/10-20")] == [360, 375, 390, 405, 420]
    for malo in ("7:00-8:00/25", "8:00-7:00/10", "7:61", "hola"):
        with pytest.raises(ValueError):
            carteles.salidas(malo)


def test_estan_las_19_lineas_y_cada_nota_tiene_recorrido():
    assert len(LINEAS) == 19
    for n, l in LINEAS.items():
        assert set(l["sentidos"]) == {1, 2}, n
        for s in l["sentidos"].values():
            for b in s["bloques"]:
                assert b["salidas"] or b["filas"], n
                assert all(x in s["va"] for _, x in b["salidas"]), n


def test_ningun_dia_queda_repetido_ni_vacio():
    """Una línea diaria tiene salidas todos los días del año; las de laborables, ninguna en festivo."""
    for i in range(365):
        d = dt.date(2026, 12, 23) + dt.timedelta(days=i)
        for n in ("223", "224", "224A", "226", "227", "229", "720", "721", "722", "724", "725", "726", "N702", "N908"):
            for s in (1, 2):
                h = horas(n, s, d)
                assert h, (n, s, d)
                if n not in ("721", "724", "725", "726"):
                    assert len(h) == len(set(h)), (n, s, d)
    assert not horas("723", 1, dt.date(2027, 1, 6)) and not horas("728", 1, dt.date(2026, 12, 25))


def test_dias():
    b = lambda dias, **k: {"dias": dias, "lectivo": None, "epoca": None} | k
    si = lambda d, x: carteles.circula(d, x, FIESTAS, CURSO)
    nochebuena, navidad, sabado = dt.date(2026, 12, 24), dt.date(2026, 12, 25), dt.date(2026, 12, 26)
    assert si(nochebuena, b("LJ")) and si(nochebuena, b("Vv")) and si(nochebuena, b("nVSv")) and not si(nochebuena, b("nDJ"))
    assert not si(navidad, b("LV")) and si(navidad, b("DF")) and si(navidad, b("nVv")) and not si(navidad, b("Vv"))
    assert si(sabado, b("S")) and not si(sabado, b("DF")) and si(sabado, b("nS")) and not si(sabado, b("nVv"))
    verano = b("LV", epoca=((7, 16), (8, 31)))
    assert si(dt.date(2027, 7, 16), verano) and not si(dt.date(2027, 9, 1), verano)
    curso = b("LV", epoca=((9, 1), (7, 15)))
    assert si(nochebuena, curso) and si(dt.date(2027, 7, 15), curso) and not si(dt.date(2027, 7, 16), curso)


def test_dias_de_clase():
    clase = lambda *d: carteles.lectivo(dt.date(*d), CURSO)
    assert clase(2026, 12, 22) and not clase(2026, 12, 23) and not clase(2027, 1, 8) and clase(2027, 1, 11)
    assert not clase(2027, 6, 21) and not clase(2027, 9, 1) and clase(2027, 9, 20) and not clase(2027, 12, 27) and clase(2028, 5, 10)


def test_reparte_entre_las_horas_del_cartel():
    pasos = [("a", "A", 0), ("b", "B", 10), ("c", "C", 20), ("d", "D", 40)]
    assert carteles.repartir(pasos, [(0, 60, 60), (2, 90, 100), (3, 110, 110)]) == [(3600, 3600), (4500, 4500), (5400, 6000), (6600, 6600)]
    with pytest.raises(ValueError):
        carteles.repartir(pasos, [(0, 60, 60), (3, 60, 60)])


def tramo(codigo, orden, parada, y0, y1, vel=40):
    return {"attributes": {"NUMEROLINEAUSUARIO": "9", "CODIGOSUBLINEA": codigo, "CODIGOITINERARIO": "1", "NUMEROORDEN": orden, "CODIGOESTACION": parada,
                           "DENOMINACION": parada, "MUNICIPIO": "", "LONGITUDTRAMOANTERIOR": (y1 - y0) * 111195, "VELOCIDADTRAMOANTERIOR": vel},
            "geometry": {"paths": [[[-3.7, y0], [-3.7, y1]]]}}


def test_viaje_completo_y_linea_incompleta(monkeypatch):
    class G:
        def filas(self, _):
            return [{"stop_id": f"p_{n}", "stop_name": n, "stop_lat": str(y), "stop_lon": "-3.7"} for n, y in (("O", 40.0), ("X", 40.01), ("Z", 40.03))]
    capa = [tramo("901", 2, "X", 40.0, 40.01, -1), tramo("901", 3, "Z", 40.01, 40.03)]
    monkeypatch.setattr(carteles, "capa", lambda *a: capa)
    cfg = {"servicio": "", "capa": "", "numero": 2, "prefijo": "p_"}
    texto = "linea 9 010101\nsentido 1\nbaja Z\nva - 901 30: Fin\nLV = 7:00 8:00\nnVSv = 1:00\n"
    rutas = {"r9": {"corto": "9"}}
    v, p, f, l = carteles.añadir(cfg, texto, G(), set(), rutas, dt.date(2026, 12, 23), 3, FIESTAS)
    assert [x[1] for x in v.values()] == [0b011, 0b011, 0b110]
    assert [(x[1], x[3]) for x in p["cartel:9:1:0"]] == [(25200, "p_O"), (25800, "p_X"), (27000, "p_Z")]
    assert p["cartel:9:1:2"][0][1] == 25 * 3600 and list(l.values()) == [2] and len(f) == 1
    # Con horario en los datos abiertos, el cartel no se usa; si falta el recorrido, la línea se queda sin horario.
    assert carteles.añadir(cfg, texto, G(), {"r9"}, rutas, dt.date(2026, 12, 23), 3, FIESTAS)[0] == {}
    assert carteles.añadir(cfg, texto.replace("901", "902"), G(), set(), rutas, dt.date(2026, 12, 23), 3, FIESTAS)[0] == {}


def test_vigilante():
    assert vigilar.cambios({"a": ["0", "1"], "b": ["2"]}, {"a": "1", "b": "3", "c": "4"}) == ["b", "c"]
