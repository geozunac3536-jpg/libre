# -*- coding: utf-8 -*-
"""
Memoria del interlocutor: la fuente primaria de consulta.

Guarda lo que tú le des (archivos .xlsx, .txt/.md, texto pegado o páginas por URL) con su contenido íntegro,
su huella `SelloForense.sha256_bytes` y la raíz de Merkle de todas las entradas. Se persiste CIFRADA en
`interlocutor/memoria.vault.json` con el mismo esquema que la bóveda del conector (HKDF-SHA256 + CTR-HMAC-SHA256
+ EtM-HMAC-SHA256), con la llave `OMNIKERNEL_MEMORIA_KEY` (o, si no existe, `OMNIKERNEL_VAULT_KEY`).

El cifrado es determinista (el nonce sale de un HMAC del contenido): la misma memoria con la misma llave produce
el mismo archivo, sin sorteos. Sin llave, la memoria vive solo en RAM durante la sesión.
"""

import base64
import hashlib
import hmac
import json
import os
import sys
from typing import Any, Dict, List, Optional

DIR_AQUI = os.path.dirname(os.path.abspath(__file__))
DIR_REPO = os.path.dirname(DIR_AQUI)
RUTA_MEMORIA_POR_OMISION = os.path.join(DIR_AQUI, "memoria.vault.json")
CABECERA = b"OMNIKERNEL_MEMORIA_VAULT_V1"
SALT = hashlib.sha256(b"OMNIKERNEL_MEMORIA_SALT_V1").digest()
TIPOS = ("xlsx", "texto", "url")


def llave_memoria() -> str:
    return (os.environ.get("OMNIKERNEL_MEMORIA_KEY", "") or os.environ.get("OMNIKERNEL_VAULT_KEY", "")).strip()


def _primitivas():
    if DIR_REPO not in sys.path:
        sys.path.insert(0, DIR_REPO)
    import servidor_mcp_caja_cerrada as c
    return c._hkdf_sha256_par, c._xor_ctr_hmac_sha256


def cifrar(plano: bytes, llave: str) -> Dict[str, Any]:
    hkdf, xor_ctr = _primitivas()
    k_enc, k_mac = hkdf(llave, SALT)
    nonce = hmac.new(k_mac, b"NONCE" + plano, hashlib.sha256).digest()[:16]
    cifrado = xor_ctr(k_enc, nonce, plano)
    tag = hmac.new(k_mac, CABECERA + SALT + nonce + cifrado, hashlib.sha256).digest()
    return {"formato": CABECERA.decode(), "nonce_b64": base64.b64encode(nonce).decode(),
            "tag_hmac_sha256_b64": base64.b64encode(tag).decode(), "ciphertext_b64": base64.b64encode(cifrado).decode()}


def descifrar(boveda: Dict[str, Any], llave: str) -> bytes:
    hkdf, xor_ctr = _primitivas()
    k_enc, k_mac = hkdf(llave, SALT)
    nonce = base64.b64decode(boveda["nonce_b64"])
    cifrado = base64.b64decode(boveda["ciphertext_b64"])
    tag = hmac.new(k_mac, CABECERA + SALT + nonce + cifrado, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, base64.b64decode(boveda["tag_hmac_sha256_b64"])):
        raise PermissionError("Llave de memoria inválida o memoria alterada (fallo HMAC-SHA256).")
    return xor_ctr(k_enc, nonce, cifrado)


class MemoriaOmnikernel:
    """Entradas: {id, nombre, tipo, origen, sha256, bytes, agregado, contenido_b64}."""

    def __init__(self, mod_omni: Any, ruta: Optional[str] = None, persistencia: Any = None) -> None:
        self.ok = mod_omni
        self.ruta = ruta or os.environ.get("OMNIKERNEL_MEMORIA_RUTA", RUTA_MEMORIA_POR_OMISION)
        self.persistencia = persistencia
        self.entradas: List[Dict[str, Any]] = []
        self.cambios_sin_guardar = False
        self.estado_carga = "vacia"
        self.ultima_subida: Optional[Dict[str, Any]] = None
        if self.persistencia is not None:
            remoto = self.persistencia.descargar()  # la copia de la rama manda sobre la del disco
            if remoto:
                with open(self.ruta, "wb") as fh:
                    fh.write(remoto)
        if os.path.isfile(self.ruta):
            llave = llave_memoria()
            if not llave:
                self.estado_carga = "archivo_presente_sin_llave"
            else:
                with open(self.ruta, "r", encoding="utf-8") as fh:
                    boveda = json.load(fh)
                try:
                    self.entradas = json.loads(descifrar(boveda, llave).decode("utf-8"))["entradas"]
                    self.estado_carga = "cargada_desde_boveda"
                except PermissionError:
                    if os.environ.get("OMNIKERNEL_MEMORIA_ESTRICTA", "") == "1":
                        raise
                    self.estado_carga = "boveda_presente_llave_incorrecta"

    # ---------- altas y bajas
    def agregar(self, nombre: str, tipo: str, contenido: bytes, origen: str) -> Dict[str, Any]:
        if tipo not in TIPOS:
            raise ValueError(f"Tipo no admitido: {tipo}")
        sha = self.ok.SelloForense.sha256_bytes(contenido)
        for e in self.entradas:
            if e["sha256"] == sha:
                return {**self._ficha(e), "ya_estaba": True}
        e = {"id": sha[:16], "nombre": nombre, "tipo": tipo, "origen": origen, "sha256": sha, "bytes": len(contenido),
             "agregado": self.ok.timestamp_cst(), "contenido_b64": base64.b64encode(contenido).decode()}
        self.entradas.append(e)
        self.cambios_sin_guardar = True
        return {**self._ficha(e), "ya_estaba": False}

    def quitar(self, ident: str) -> bool:
        antes = len(self.entradas)
        self.entradas = [e for e in self.entradas if e["id"] != ident]
        if len(self.entradas) != antes:
            self.cambios_sin_guardar = True
            return True
        return False

    def contenido(self, e: Dict[str, Any]) -> bytes:
        return base64.b64decode(e["contenido_b64"])

    # ---------- consulta del estado
    @staticmethod
    def _ficha(e: Dict[str, Any]) -> Dict[str, Any]:
        return {k: e[k] for k in ("id", "nombre", "tipo", "origen", "sha256", "bytes", "agregado")}

    def raiz_merkle(self) -> str:
        return self.ok.SelloForense.raiz_merkle([e["sha256"] for e in self.entradas])

    def listar(self, pagina: int = 1, por_pagina: int = 20) -> Dict[str, Any]:
        pagina = max(1, int(pagina))
        ini = (pagina - 1) * por_pagina
        return {"entradas": [self._ficha(e) for e in self.entradas[ini:ini + por_pagina]], "total": len(self.entradas),
                "pagina": pagina, "paginas": max(1, -(-len(self.entradas) // por_pagina)),
                "raiz_merkle_memoria": self.raiz_merkle(), "estado_carga": self.estado_carga,
                "cambios_sin_guardar": self.cambios_sin_guardar,
                "persistencia": ("cifrada_en_github_rama_" + self.persistencia.rama) if (llave_memoria() and self.persistencia)
                else ("cifrada_en_disco" if llave_memoria() else "solo_RAM"),
                "ultima_subida": self.ultima_subida}

    # ---------- persistencia
    def guardar(self, ruta: Optional[str] = None) -> Dict[str, Any]:
        llave = llave_memoria()
        if not llave:
            raise PermissionError("Falta OMNIKERNEL_MEMORIA_KEY u OMNIKERNEL_VAULT_KEY: la memoria queda solo en RAM.")
        destino = ruta or self.ruta
        if os.path.abspath(destino) == os.path.abspath(self.ruta) and self.estado_carga in (
                "archivo_presente_sin_llave", "boveda_presente_llave_incorrecta"):
            raise PermissionError("La bóveda existente no se abrió con esta llave: no se sobrescribe para no perder la memoria.")
        plano = json.dumps({"entradas": self.entradas}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        boveda = cifrar(plano, llave)  # sin metadatos en claro: ni nombres, ni huellas, ni número de entradas
        with open(destino, "w", encoding="utf-8") as fh:
            json.dump(boveda, fh, indent=1, ensure_ascii=False)
        self.cambios_sin_guardar = False
        if self.persistencia is not None and os.path.abspath(destino) == os.path.abspath(self.ruta):
            with open(destino, "rb") as fh:
                self.ultima_subida = self.persistencia.subir(
                    fh.read(), f"Memoria cifrada del interlocutor ({len(self.entradas)} entradas)")
        return {"github": self.ultima_subida,
                "ruta": os.path.relpath(destino, DIR_REPO) if destino.startswith(DIR_REPO) else destino,
                "entradas": len(self.entradas), "raiz_merkle_memoria": self.raiz_merkle(),
                "sha256_archivo": self.ok.SelloForense.sha256_archivo(destino)}
