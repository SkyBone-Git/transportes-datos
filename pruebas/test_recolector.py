import datetime as dt
import io
import json
import random
import urllib.error
from zoneinfo import ZoneInfo

import pytest

from preparar.binario import escribir, leer
from recolector import publicar
from recolector.aprender import aprender
from recolector.recoger import EPOCA, Horario, abrir, guardar, pasos
from recolector.validar import validar

ZONA = ZoneInfo("Europe/Madrid")
LUNES = dt.date(2026, 12, 21)
PAQUETE = {
    "region": "es-mad", "zona_horaria": "Europe/Madrid", "dia_base": (LUNES - EPOCA).days, "dias": 9, "meta": {"festivos": ["2026-12-25"]},
    "operadores": [("renfe", "Renfe")],
    "lineas": [{"id": "renfe:C1", "operador": 0, "corto": "C1", "largo": "Uno - Dos", "modo": "cercanias", "color": 0xFF0000, "color_texto": 0, "vivo": "", "aproximada": False}],
    "paradas": [{"id": f"renfe:{n}", "codigo": str(n), "nombre": f"Ñ{n}", "detalle": "", "lat": round(40.4 + n / 1000, 6), "lon": round(-3.7 - n / 1000, 6), "tipo": 0, "madre": -1, "zona": "A",
                 "silla": 1, "vivo": "", "transbordo_s": 120, "entrada_s": 0} for n in (1, 2)],
    "servicios": [0b100011111], "formas": [((4040000, -370000), (4040100, -370200))], "perfiles": [(0, 0, 600, 660)],
    "patrones": [{"linea": 0, "sentido": 1, "destino": "Dos", "paradas": [1, 0], "subir_hasta": 1, "forma": 0,
                  "viajes": [(8 * 3600, 0, 0, "1055M00001C1"), (24 * 3600 + 1800, 0, 0, "1055M00002C1")]}],
}


def hora(texto):
    return int(dt.datetime.fromisoformat(texto).replace(tzinfo=ZONA).timestamp())


def respuesta(ahora, ref, parada, llega, **viaje):
    return {"header": {"timestamp": str(ahora)}, "entity": [{"id": "x", "tripUpdate": {
        "trip": {"tripId": ref} | viaje, "stopTimeUpdate": [{"arrival": {"time": str(llega)}, "stopId": parada}]}}]}


def test_leer_es_lo_contrario_de_escribir():
    assert leer(escribir(PAQUETE)) == PAQUETE
    with pytest.raises(ValueError):
        leer(escribir(PAQUETE) + b"x")


def test_retraso_y_madrugada_cuentan_en_su_dia():
    h = Horario(leer(escribir(PAQUETE)))
    a = hora("2026-12-22T08:11:00")
    (dia, *_, retraso, _), = pasos(h, respuesta(a, "1055M00001C1", "1", a + 60))
    assert (EPOCA + dt.timedelta(days=dia), retraso) == (dt.date(2026, 12, 22), 120)
    a = hora("2026-12-23T00:41:00")                       # el de las 24:30 del día 22
    (dia, *_, retraso, _), = pasos(h, respuesta(a, "1055M00002C1", "1", a))
    assert (EPOCA + dt.timedelta(days=dia), retraso) == (dt.date(2026, 12, 22), 60)


def test_tren_de_anoche_con_el_nombre_de_hoy():
    p = PAQUETE | {"servicios": [0b10, 0b100], "patrones": [PAQUETE["patrones"][0] | {"viajes": [(85800, 0, 0, "1055M20522C1"), (85800, 1, 0, "1056X20522C1")]}]}
    a = hora("2026-12-23T00:04:00")
    (dia, viaje, *_, retraso, _), = pasos(Horario(p), respuesta(a, "1056X20522C1", "1", a))
    assert (EPOCA + dt.timedelta(days=dia), viaje, retraso) == (dt.date(2026, 12, 22), "1055M20522C1", 240)


def test_ignora_lo_que_no_casa():
    h = Horario(PAQUETE)
    a = hora("2026-12-22T08:10:00")
    assert pasos(h, respuesta(a, "otro", "1", a)) == []
    assert pasos(h, respuesta(a, "1055M00001C1", "9", a)) == []
    assert pasos(h, respuesta(a, "1055M00001C1", "1", a + 900)) == []       # aún lejos: solo es un pronóstico
    assert pasos(h, respuesta(a, "1055M00001C1", "1", a, scheduleRelationship="CANCELED")) == []
    s = hora("2026-12-27T08:10:00")                               # ese día no circula
    assert pasos(h, respuesta(s, "1055M00001C1", "1", s)) == []


def test_se_queda_con_lo_ultimo_dicho(tmp_path):
    bd = abrir(tmp_path)
    guardar(bd, [(1, "t", "p", "l", 100, 30, 1)])
    guardar(bd, [(1, "t", "p", "l", 100, 90, 2)])
    assert bd.execute("SELECT retraso, visto FROM paso").fetchall() == [(90, 2)]


def llenar(bd, dias, retraso):
    azar = random.Random(1)
    primero = (dt.date(2027, 1, 11) - EPOCA).days
    filas = []
    for d in range(primero, primero + dias):
        inicio = int(dt.datetime.combine(EPOCA + dt.timedelta(days=d), dt.time(8), ZONA).timestamp())
        filas += [(d, f"t{n}", "renfe:1", "renfe:C1", inicio + n * 60, retraso(azar), 0) for n in range(40)]
    guardar(bd, filas)


def test_aprende_solo_si_mejora_al_horario(tmp_path):
    for nombre, dias, retraso, hay in (("tarde", 21, lambda a: a.randint(200, 300), True), ("pocos", 10, lambda a: 240, False),
                                       ("azar", 21, lambda a: a.choice((-60, 0, 0, 60)), False)):
        (tmp_path / nombre).mkdir()
        bd = abrir(tmp_path / nombre)
        llenar(bd, dias, retraso)
        t = aprender(bd, [], ZONA)
        assert bool(t["celdas"]) == hay, nombre
        assert t["lineas"]["renfe:C1"][0] == (100 if nombre == "azar" else 0)
        limpio = json.loads(validar(json.dumps(t).encode()))
        if hay:
            p10, p50, p90, n = limpio["celdas"]["renfe:C1|renfe:1|1|L"]
            assert 200 <= p10 <= p50 <= p90 <= 300 and n >= 500


def test_validar_rechaza_lo_raro():
    bien = {"formato": 1, "celdas": {"renfe:C1|*|*|*": [0, 10, 20, 30]}, "lineas": {"renfe:C1": [90, 10, 20, 500]}, "sobra": "<x>"}
    assert b"sobra" not in validar(json.dumps(bien).encode())
    for cambio in ({"formato": 2}, {"celdas": []}, {"celdas": {"../x": [0, 1, 2, 30]}}, {"celdas": {"renfe:C1|*|*|*": [9, 1, 2, 30]}},
                   {"celdas": {"renfe:C1|*|*|*": [0, 1, 99999, 30]}}, {"celdas": {"renfe:C1|*|*|*": [0, True, 2, 30]}}, {"lineas": {"renfe:C1": [101, 0, 0, 5]}}):
        with pytest.raises(ValueError):
            validar(json.dumps(bien | cambio).encode())
    for basura in (b"", b"[]", b"<html>", b"\xff"):
        with pytest.raises(ValueError):
            validar(basura)


def test_publicar_sin_permiso_no_hace_nada_y_con_permiso_actualiza(tmp_path, monkeypatch):
    monkeypatch.delenv("REPO_RETRASOS", raising=False)
    assert "Sin permiso" in publicar.publicar({})
    (tmp_path / "p").write_text("secreto\n")
    monkeypatch.setenv("REPO_RETRASOS", "a/b")
    monkeypatch.setenv("PERMISO_ARCHIVO", str(tmp_path / "p"))
    vistos = []

    def abrir_falso(p, timeout):
        vistos.append(p)
        if p.method == "GET":
            raise urllib.error.HTTPError(p.full_url, 404, "", {}, None)
        return io.BytesIO(b"{}")

    assert "Publicado" in publicar.publicar({"hasta": "2027-01-01"}, abrir_falso)
    assert [p.method for p in vistos] == ["GET", "PUT"] and b"secreto" not in vistos[1].data
    enviado = json.loads(vistos[1].data)  # repositorio público: nunca el correo de la cuenta
    assert all(enviado[k]["email"].endswith("@users.noreply.github.com") for k in ("author", "committer"))
