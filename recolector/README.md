# Recolector de retrasos

Apunta cada minuto con cuánto retraso pasa cada tren de Cercanías Madrid, a partir del archivo público de Renfe
(CC BY 4.0). Sin datos de personas. No abre ningún puerto: solo sale a internet.

- `recoger.py` guarda los pasos (`pasos.sqlite`, 120 días) y de madrugada aprende y publica.
- `aprender.py` hace la tabla. Necesita **al menos 14 días**; la fiabilidad por línea sale antes (300 pasos).
- `publicar.py` la sube a un repositorio **aparte**, con un permiso que solo vale para él. Nunca con uno que valga para este:
  aquí se firma.
- `validar.py` lo usa la tarea nocturna antes de firmar.

Probarlo cinco minutos: `python -m recolector.recoger --datos CARPETA --minutos 5`

En la Raspberry (con permiso de su dueño, siguiendo `raspberry/CLAUDE.md`):

    docker run -d --name transportes --restart unless-stopped --memory 256m --cap-drop ALL \
      --security-opt no-new-privileges --user 1000:1000 --read-only --tmpfs /tmp:size=16m -e TZ=Europe/Madrid \
      -e REPO_RETRASOS=usuario/repositorio -e PERMISO_ARCHIVO=/datos/permiso \
      -v CARPETA:/datos casa/transportes
