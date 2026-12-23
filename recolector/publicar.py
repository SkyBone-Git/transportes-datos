"""Sube la tabla de retrasos a un repositorio que solo tiene eso.

El permiso de la Raspberry NO debe servir para el repositorio de los horarios: allí está la clave de firma, y quien pudiera
cambiar aquel código podría llevársela. La tarea nocturna recoge esta tabla, la valida como dato y la firma ella.
"""
import base64
import json
import os
import re
import urllib.error
import urllib.request

ARCHIVO = "es-mad.retrasos.json"
# Sin esto GitHub firma con el correo de la cuenta, y el repositorio es público.
QUIEN = {"name": "SkyBone-Git", "email": "189542979+SkyBone-Git@users.noreply.github.com"}


def publicar(tabla, abrir=urllib.request.urlopen):
    repo, ruta = os.environ.get("REPO_RETRASOS", ""), os.environ.get("PERMISO_ARCHIVO", "")
    if not repo or not ruta or not os.path.exists(ruta):
        return "Sin permiso de publicación: la tabla se queda aquí"
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("REPO_RETRASOS no es usuario/repositorio")
    with open(ruta, encoding="utf-8") as f:
        permiso = f.read().strip()
    url = f"https://api.github.com/repos/{repo}/contents/{ARCHIVO}"

    def pedir(metodo, cuerpo=None):
        p = urllib.request.Request(url, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo else None, headers={
            "Authorization": f"Bearer {permiso}", "Accept": "application/vnd.github+json", "User-Agent": "transportes-datos/1.0"})
        with abrir(p, timeout=60) as r:
            return json.loads(r.read())

    datos = json.dumps(tabla, ensure_ascii=False, separators=(",", ":")).encode()
    cuerpo = {"message": f"Retrasos hasta {tabla['hasta']}", "content": base64.b64encode(datos).decode(), "author": QUIEN, "committer": QUIEN}
    try:
        cuerpo["sha"] = pedir("GET")["sha"]
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    pedir("PUT", cuerpo)
    return f"Publicado: {len(datos) / 1000:.0f} kB"
