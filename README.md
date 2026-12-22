# transportes-datos

Horarios abiertos de transporte público preparados para consultarlos en el móvil, también sin conexión.
Cada madrugada se descargan las fuentes oficiales, se comprueban y se publica un paquete por región en la rama
[`publicado`](../../tree/publicado). Si algo no cuadra (horario caducado, faltan líneas…) se conserva el anterior.

| Archivo | Qué es |
|---|---|
| `es-mad.json` | Manifiesto: versión, huella, fechas y resumen |
| `es-mad.json.firma` | Firma del manifiesto (ECDSA P-256, SHA-256) |
| `es-mad.tpb.gz` | Paquete binario (formato en `preparar/binario.py`) |

Añadir una región: un archivo en `regiones/` con sus fuentes GTFS. Origen y condiciones: [LICENCIAS.md](LICENCIAS.md).

```
pip install -r requisitos.txt pytest
python -m pytest pruebas
python -m preparar.construir regiones/es-mad.json --copias fuentes
```
