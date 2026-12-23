import datetime as dt
import io
import zipfile

import pytest

from preparar import metro
from preparar.binario import Escritor
from preparar.construir import comparar, enderezar, leer_gtfs, simplificar
from preparar.gtfs import Gtfs, calendario, segundos, ultimo_dia

CFG = {"clave": "x", "modo": "cercanias", "prefijo_parada": "x:", "prefijo_linea": "10T", "guardar_viaje": True}


def zip_de(**archivos):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in archivos.items():
            z.writestr(n + ".txt", t)
    return Gtfs(b.getvalue())


def ejemplo(stop_times):
    return zip_de(
        routes="route_id,route_short_name,route_long_name,route_type,route_color ,route_text_color   \n10T1C1,C1  ,A -B,2,FF0000,FFFFFF \n40T1C1,C1,Otra,2,,\n",
        stops="stop_id,stop_name,stop_lat,stop_lon,wheelchair_boarding   \n1,Uno,40.0,-3.0,1  \n2,Dos,40.1,-3.1,0\n3,Tres,40.2,-3.2,0\n",
        trips="route_id,service_id,trip_id,trip_headsign,shape_id   \n10T1C1,L,t1,,\n10T1C1,L,t2,,\n40T1C1,L,t9,,\n10T1C1,NUNCA,t3,,\n",
        calendar="service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date    \nL,1,1,1,1,1,0,0,20261201,20261231 \n",
        calendar_dates="service_id,date,exception_type\nL,20261225,2\nL,20261226,1\n",
        stop_times=stop_times)


CAB = "trip_id,arrival_time,departure_time,stop_id,stop_sequence     \n"


def test_calendario_con_festivos_y_dias_sueltos():
    b = calendario(ejemplo(CAB), dt.date(2026, 12, 21), 7)["L"]  # lunes 21
    assert [b >> i & 1 for i in range(7)] == [1, 1, 1, 1, 0, 1, 0]
    assert ultimo_dia(ejemplo(CAB)) == dt.date(2026, 12, 31)


def test_agrupa_viajes_iguales_y_filtra_otras_provincias():
    st = CAB + "".join(f"{t},{h}:00:00,{h}:00:00,1,1\n{t},{h}:10:00,{h}:11:00,2,2\n{t},{h}:20:00,{h}:20:00,3,3\n" for t, h in (("t1", "08"), ("t2", "25"), ("t9", "09")))
    lineas, paradas, patrones, raros = leer_gtfs(CFG, ejemplo(st), dt.date(2026, 12, 21), 7)
    assert [x["id"] for x in lineas] == ["x:C1"] and lineas[0]["largo"] == "Uno - Tres"
    assert len(paradas) == 3 and raros == 0 and len(patrones) == 1
    v = patrones[0]["viajes"]
    assert [x[0] for x in v] == [8 * 3600, 25 * 3600]           # pasada la medianoche sigue en el mismo día
    assert v[0][2] == v[1][2] == (0, 0, 600, 660, 1200, 1200)   # mismo perfil para los dos
    assert patrones[0]["destino"] == "Tres"


def test_endereza_segundos_pero_descarta_saltos_grandes():
    assert enderezar([(0, 101, 101, "a"), (1, 100, 100, "b")])[1][1:3] == (101, 101)
    st = CAB + "t1,08:00:00,08:00:00,1,1\nt1,07:00:00,07:00:00,2,2\n"
    assert leer_gtfs(CFG, ejemplo(st), dt.date(2026, 12, 21), 7)[3] == 1


def test_numeros_del_binario():
    e = Escritor()
    e.u(300); e.s(-1); e.s(1); e.t("ñ")
    assert bytes(e.b) == b"\xac\x02\x01\x02\x02\xc3\xb1"
    with pytest.raises(ValueError):
        e.u(-1)


def test_simplificar_quita_lo_recto():
    assert len(simplificar([(40.0, -3.0), (40.001, -3.0), (40.002, -3.0)])) == 2
    assert len(simplificar([(40.0, -3.0), (40.001, -3.01), (40.002, -3.0)])) == 3


def tramo(linea, sentido, orden, est, m=1000, v=36):
    return {"attributes": {"NUMEROLINEAUSUARIO": linea, "SENTIDO": sentido, "CODIGOITINERARIO": int(sentido), "NUMEROORDEN": orden,
                           "CODIGOESTACION": est, "LONGITUDTRAMOANTERIOR": m, "VELOCIDADTRAMOANTERIOR": v, "DENOMINACION": est}}


def test_metro_completa_la_cabecera():
    r = metro.recorridos([tramo("1", "1", 2, "B"), tramo("1", "1", 3, "C"), tramo("1", "2", 2, "B"), tramo("1", "2", 3, "A")])
    assert r[0]["estaciones"] == ["A", "B", "C"] and r[0]["segundos"] == [0, 100, 200]
    c = metro.recorridos([tramo("6-1", "1", 2, "B"), tramo("6-1", "1", 3, "A")])
    assert c[0]["estaciones"] == ["A", "B", "A"] and c[0]["circular"]


def test_metro_une_el_trazado_de_los_tramos():
    def con(t, *puntos):
        t["geometry"] = {"paths": [[[lo, la] for la, lo in puntos]]}
        return t
    l = [con(tramo("1", "1", 2, "B"), (40.0, -3.0), (40.1, -3.1)), con(tramo("1", "1", 3, "C"), (40.1, -3.1), (40.2, -3.0)),
         tramo("1", "2", 2, "B"), tramo("1", "2", 3, "A")]
    r = metro.recorridos(l)
    assert r[0]["trazo"] == [(40.0, -3.0), (40.1, -3.1), (40.1, -3.1), (40.2, -3.0)]
    assert r[1]["trazo"] == []  # sin geometría, sin trazado


def test_metro_madrugada_va_al_final_del_dia():
    h = metro.salidas([[0, 3600, 900], [21600, 23400, 600]])
    assert h == [21600, 22200, 22800, 86400, 87300, 88200, 89100]


def test_nombres():
    assert metro.titulo("PLAZA DE CASTILLA") == "Plaza de Castilla"
    assert metro.titulo("AV.EUROPA-EST.GETAFE CENTRO") == "Av. Europa-Est. Getafe Centro"
    assert metro.titulo("PZA.CUESTAS-UNED (A.MADRID)") == "Pza. Cuestas-Uned (A.Madrid)"
    assert [metro.nombre_corto(x) for x in ("9A", "10b", "6-1", "R", "12-2")] == ["9", "10", "6", "R", "12"]
    assert segundos("7:00:05") == 25205


def test_no_publica_si_caen_los_datos():
    antes = {"emt": {"lineas": 200, "paradas": 4000, "viajes": 80000}, "accesos": 1000}
    assert comparar(antes, antes) == []
    assert len(comparar({"emt": {"lineas": 100, "paradas": 4000, "viajes": 80000}, "accesos": 10}, antes)) == 2
    assert comparar({"accesos": 1000}, antes) == ["falta emt"]
