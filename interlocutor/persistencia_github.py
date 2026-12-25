# -*- coding: utf-8 -*-
"""
Persistencia de la memoria cifrada en una rama de GitHub (API REST de contenidos, solo biblioteca estándar).

Por qué: en Koyeb y Render el disco del contenedor se borra al dormir o reiniciar. La memoria cifrada se guarda
en la rama `memoria` del propio repositorio (no en `main`, para no provocar un redeploy en cada guardado) y se
descarga al arrancar. En GitHub solo viaja el archivo ya cifrado.

Variables:
  OMNIKERNEL_GITHUB_TOKEN  token con permiso de escritura de contenidos en el repositorio (fine-grained: Contents RW)
  OMNIKERNEL_GITHUB_REPO   propietario/repositorio (por omisión geozunac3536-jpg/libre)
  OMNIKERNEL_GITHUB_RAMA   rama donde vive la memoria (por omisión memoria)
"""

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

API = "https://api.github.com"
RUTA_EN_REPO = "interlocutor/memoria.vault.json"


class PersistenciaGitHub:
    def __init__(self, token: str, repo: str = "geozunac3536-jpg/libre", rama: str = "memoria",
                 ruta: str = RUTA_EN_REPO) -> None:
        self.token, self.repo, self.rama, self.ruta = token.strip(), repo.strip(), rama.strip(), ruta

    @classmethod
    def desde_entorno(cls) -> Optional["PersistenciaGitHub"]:
        token = os.environ.get("OMNIKERNEL_GITHUB_TOKEN", "").strip()
        if not token:
            return None
        return cls(token, os.environ.get("OMNIKERNEL_GITHUB_REPO", "geozunac3536-jpg/libre"),
                   os.environ.get("OMNIKERNEL_GITHUB_RAMA", "memoria"))

    def _api(self, metodo: str, ruta: str, cuerpo: Optional[Dict[str, Any]] = None, crudo: bool = False) -> Tuple[int, Any]:
        datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
        req = urllib.request.Request(API + ruta, data=datos, method=metodo, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github.raw+json" if crudo else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "InterlocutorOmnikernel",
            **({"Content-Type": "application/json"} if datos else {}),
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                b = r.read()
                return r.status, (b if crudo else (json.loads(b) if b else None))
        except urllib.error.HTTPError as e:
            return e.code, None

    def _ruta_contenido(self) -> str:
        return f"/repos/{self.repo}/contents/{urllib.parse.quote(self.ruta)}"

    def descargar(self) -> Optional[bytes]:
        """Bytes del archivo en la rama, o None si la rama o el archivo aún no existen."""
        st, b = self._api("GET", self._ruta_contenido() + "?ref=" + urllib.parse.quote(self.rama), crudo=True)
        if st == 200:
            return b
        if st == 404:
            return None
        raise RuntimeError(f"GitHub respondió {st} al descargar la memoria.")

    def _asegurar_rama(self) -> None:
        st, _ = self._api("GET", f"/repos/{self.repo}/git/ref/heads/{urllib.parse.quote(self.rama)}")
        if st == 200:
            return
        st, info = self._api("GET", f"/repos/{self.repo}")
        if st != 200:
            raise RuntimeError(f"GitHub respondió {st} al leer el repositorio.")
        st, ref = self._api("GET", f"/repos/{self.repo}/git/ref/heads/{urllib.parse.quote(info['default_branch'])}")
        if st != 200:
            raise RuntimeError(f"GitHub respondió {st} al leer la rama principal.")
        st, _ = self._api("POST", f"/repos/{self.repo}/git/refs", {"ref": f"refs/heads/{self.rama}", "sha": ref["object"]["sha"]})
        if st not in (201, 422):  # 422: otra instancia la creó al mismo tiempo
            raise RuntimeError(f"GitHub respondió {st} al crear la rama {self.rama}.")

    def subir(self, contenido: bytes, mensaje: str) -> Dict[str, Any]:
        self._asegurar_rama()
        st, meta = self._api("GET", self._ruta_contenido() + "?ref=" + urllib.parse.quote(self.rama))
        cuerpo = {"message": mensaje, "branch": self.rama, "content": base64.b64encode(contenido).decode("ascii")}
        if st == 200 and isinstance(meta, dict) and meta.get("sha"):
            cuerpo["sha"] = meta["sha"]
        st, r = self._api("PUT", self._ruta_contenido(), cuerpo)
        if st not in (200, 201):
            raise RuntimeError(f"GitHub respondió {st} al subir la memoria.")
        return {"repo": self.repo, "rama": self.rama, "ruta": self.ruta, "commit": (r or {}).get("commit", {}).get("sha")}
