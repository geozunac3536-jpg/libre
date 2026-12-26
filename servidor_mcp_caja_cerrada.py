#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CONECTOR REMOTO MCP PARA CLAUDE (STREAMABLE HTTP + OAUTH 2.1 PKCE) + CAJA CERRADA — THE OMNIKERNEL v2.4
=======================================================================================================
Pasarela pública para ejecución en la nube (GitHub Actions / Render / Docker / Google Colab / Termux)
compatible con las 3 modalidades reales de autenticación de Claude (Web, App Móvil Android/iOS y API):

  1. OAuth 2.1 + PKCE (S256) + Dynamic Client Registration integrado (Estándar oficial de `claude.ai`
     y Claude Mobile App cuando se pega `https://<host>/mcp`):
       • `GET /.well-known/oauth-protected-resource` y `/.well-known/oauth-protected-resource/mcp` (RFC 9728)
       • `GET /.well-known/oauth-authorization-server` y `/.well-known/openid-configuration` (RFC 8414)
       • `POST /register` (RFC 7591 Dynamic Client Registration)
       • `GET / POST /authorize` (Pantalla móvil de autorización protegida con tu llave privada)
       • `POST /token` (Verificación matemática RFC 7636 PKCE `S256` y emisión de `access_token` efímero)
  2. URL directa de 1 clic con llave en ruta (`https://<host>/mcp/<TU_TOKEN>`):
       • Permite conectar desde `claude.ai` y Claude Mobile App en un solo paso sin encabezados manuales.
  3. Cabecera estándar `Authorization: Bearer <TU_TOKEN>`:
       • Compatible con Anthropic Messages API, Claude Code CLI e integraciones B2B directas.
"""

import argparse
import atexit
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, getcontext
import hashlib
import hmac
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import math
import os
import platform
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from typing import Any, Dict, List, Optional, Tuple

RUTA_DRIVE_LIBRE = "/content/drive/MyDrive/libre"
NOMBRE_WHL_UNICO = "the_omnikernel-1.0.0-py3-none-any.whl"
NOMBRE_ZIP_RELEASE = "The_Omnikernel_v1_0_0_Release_Profesional.zip"
NOMBRE_BOVEDA_REPO = "omnikernel_caja_cerrada.vault.json"
SHA256_WHL_REFERENCIA = "4ea4ec511f15cac11e2f24a84ba29aa3b06b989a3f474b4552a9906923ccac49"
NOMBRE_WHL_V2 = "the_omnikernel-2.0.0-py3-none-any.whl"
SHA256_WHL_V2 = "a8efd7135558148168eddb68766724151977cc4dbc9c38cb2212486cf6736ea1"
NOMBRE_WHL_V201 = "the_omnikernel-2.0.1-py3-none-any.whl"
SHA256_WHL_V201 = "2a409f558c795269c657624f8abdf2f22cf5a9725c697ee64efe159a59a3499d"
# Paquetes admitidos en la bóveda: v1.0.0 (actual), v2.0.0 y v2.0.1 (con the_omnikernel.coherencia;
# v2.0.1 corrige los patrones de EscudoDocumental de v2.0.0).
WHL_ADMITIDOS = {SHA256_WHL_REFERENCIA: NOMBRE_WHL_UNICO, SHA256_WHL_V2: NOMBRE_WHL_V2, SHA256_WHL_V201: NOMBRE_WHL_V201}
VERSIONES_MCP_SOPORTADAS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
ZONA_CST = timezone(timedelta(hours=-6), name="CST")

PATRON_RUTA_INTRUSION = re.compile(
    r"(?:^|/)(?:source|wheel|vault|download|dump|dump_env|env)(?:/|$|\?)|\.whl(?:/|$|\?)",
    re.IGNORECASE,
)


def ts_cst() -> str:
    u = datetime.now(timezone.utc)
    c = u.astimezone(ZONA_CST)
    return f"{c.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]} CST ({u.strftime('%H:%M:%S.%f')[:-3]} UTC)"


def limpiar_prefijo_bearer(valor: str) -> str:
    v = (valor or "").strip()
    while v.lower().startswith("bearer "):
        v = v[7:].strip()
    return v


# ==============================================================================
# 1. APERTURA EN RAM DE LA BÓVEDA CIFRADA (`omnikernel_caja_cerrada.vault.json`)
# ==============================================================================

def _hkdf_sha256_par(llave_maestra: str, salt: bytes) -> Tuple[bytes, bytes]:
    prk = hmac.new(salt, llave_maestra.strip().encode("utf-8"), hashlib.sha256).digest()
    k_enc = hmac.new(prk, b"OMNIKERNEL_VAULT_ENC_V1\x01", hashlib.sha256).digest()
    k_mac = hmac.new(prk, b"OMNIKERNEL_VAULT_MAC_V1\x02", hashlib.sha256).digest()
    return k_enc, k_mac


def _xor_ctr_hmac_sha256(k_enc: bytes, nonce: bytes, datos: bytes) -> bytes:
    out = bytearray(len(datos))
    bloques = (len(datos) + 31) // 32
    for contador in range(bloques):
        ks = hmac.new(k_enc, nonce + struct.pack(">Q", contador), hashlib.sha256).digest()
        ini = contador * 32
        fin = min(ini + 32, len(datos))
        for j in range(fin - ini):
            out[ini + j] = datos[ini + j] ^ ks[j]
    return bytes(out)


def descifrar_boveda_a_bytes(ruta_boveda: str, llave_maestra: str) -> bytes:
    with open(ruta_boveda, "r", encoding="utf-8") as fh:
        vault = json.load(fh)
    salt = base64.b64decode(vault["salt_b64"])
    nonce = base64.b64decode(vault["nonce_b64"])
    tag_esperado = base64.b64decode(vault["tag_hmac_sha256_b64"])
    ciphertext = base64.b64decode(vault["ciphertext_b64"])

    k_enc, k_mac = _hkdf_sha256_par(llave_maestra, salt)
    cabecera = b"OMNIKERNEL_CAJA_CERRADA_VAULT_V1"
    tag_calc = hmac.new(k_mac, cabecera + salt + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag_calc, tag_esperado):
        raise PermissionError("OMNIKERNEL_VAULT_KEY inválida o bóveda alterada (fallo HMAC-SHA256).")

    plano = _xor_ctr_hmac_sha256(k_enc, nonce, ciphertext)
    sha_calc = hashlib.sha256(plano).hexdigest()
    # Tras pasar el HMAC-SHA256, el paquete vale si es v1.0.0 o v2.0.0, o si coincide con el
    # sha256_original que declara la propia bóveda autenticada (nombre_paquete incluido).
    if sha_calc not in WHL_ADMITIDOS and sha_calc != vault.get("sha256_original"):
        raise RuntimeError(f"Huella SHA-256 inesperada tras abrir bóveda: {sha_calc}")
    if sha_calc not in WHL_ADMITIDOS and str(vault.get("nombre_paquete", "")).endswith(".whl"):
        WHL_ADMITIDOS[sha_calc] = os.path.basename(str(vault["nombre_paquete"]))
    return plano


def _instalar_bytes_whl_efimero(whl_bytes: bytes, etiqueta_origen: str) -> Tuple[Any, Dict[str, Any]]:
    sha_whl = hashlib.sha256(whl_bytes).hexdigest()
    dir_ram = "/dev/shm" if (os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK)) else None
    tmpdir = tempfile.mkdtemp(prefix="ok_ram_", dir=dir_ram)
    ruta_tmp_whl = os.path.join(tmpdir, WHL_ADMITIDOS.get(sha_whl, NOMBRE_WHL_UNICO))
    try:
        with open(ruta_tmp_whl, "wb") as fh:
            fh.write(whl_bytes)
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--force-reinstall", "--no-deps", ruta_tmp_whl],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            destino_priv = os.path.join(tempfile.gettempdir(), f".ok_mem_{uuid.uuid4().hex}.whl")
            with open(destino_priv, "wb") as fh2:
                fh2.write(whl_bytes)
            atexit.register(lambda p=destino_priv: os.path.exists(p) and os.unlink(p))
            sys.path.insert(0, destino_priv)
            etiqueta_origen += "_zipimport"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    importlib.invalidate_caches()
    mod = importlib.import_module("the_omnikernel")
    return mod, {
        "origen_carga": etiqueta_origen,
        "version": getattr(mod, "__version__", "1.0.0"),
        "bytes_whl": len(whl_bytes),
        "sha256_whl": sha_whl,
    }


def asegurar_the_omnikernel(ruta_libre: str = RUTA_DRIVE_LIBRE, forzar_boveda: bool = False) -> Tuple[Any, Dict[str, Any]]:
    dir_script = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    llave_vault = os.environ.get("OMNIKERNEL_VAULT_KEY", "").strip()
    b64_env = os.environ.get("OMNIKERNEL_WHL_B64", "").strip()

    for cand_vault in (os.path.join(dir_script, NOMBRE_BOVEDA_REPO), os.path.join(".", NOMBRE_BOVEDA_REPO)):
        if llave_vault and os.path.isfile(cand_vault):
            whl_b = descifrar_boveda_a_bytes(cand_vault, llave_vault)
            return _instalar_bytes_whl_efimero(whl_b, "boveda_cifrada_ram_github")

    if forzar_boveda:
        raise RuntimeError("Se solicitó forzar carga desde bóveda cifrada, pero falta OMNIKERNEL_VAULT_KEY o el archivo vault.")

    try:
        mod = importlib.import_module("the_omnikernel")
        version_mod = getattr(mod, "__version__", "1.0.0")
        return mod, {
            "origen_carga": "site_packages_activo",
            "version": version_mod,
            "sha256_whl": {"2.0.0": SHA256_WHL_V2, "2.0.1": SHA256_WHL_V201}.get(str(version_mod), SHA256_WHL_REFERENCIA),
        }
    except ImportError:
        pass

    if b64_env:
        whl_b = base64.b64decode(b64_env)
        return _instalar_bytes_whl_efimero(whl_b, "env_base64_ram")

    if not os.path.isdir("/content/drive/MyDrive"):
        try:
            from google.colab import drive  # type: ignore
            drive.mount("/content/drive", force_remount=False)
        except Exception:
            pass

    for cand_w in (os.path.join(ruta_libre, NOMBRE_WHL_UNICO), os.path.join(dir_script, NOMBRE_WHL_UNICO), NOMBRE_WHL_UNICO):
        if os.path.isfile(cand_w):
            return _instalar_bytes_whl_efimero(open(cand_w, "rb").read(), "wheel_local_privado")

    for cand_z in (os.path.join(ruta_libre, NOMBRE_ZIP_RELEASE), os.path.join(dir_script, NOMBRE_ZIP_RELEASE), NOMBRE_ZIP_RELEASE):
        if os.path.isfile(cand_z):
            with zipfile.ZipFile(cand_z, "r") as zf:
                if NOMBRE_WHL_UNICO in zf.namelist():
                    return _instalar_bytes_whl_efimero(zf.read(NOMBRE_WHL_UNICO), "release_zip_privado")

    raise RuntimeError(
        "No se pudo cargar `the_omnikernel`. Configura el Secret `OMNIKERNEL_VAULT_KEY` junto a "
        f"`{NOMBRE_BOVEDA_REPO}`, o coloca `{NOMBRE_WHL_UNICO}` en un directorio privado local."
    )


# ==============================================================================
# 2. GESTOR LIGERO OAUTH 2.1 + PKCE (S256) PARA CLAUDE WEB Y CLAUDE MOBILE APP
# ==============================================================================

class GestorOAuth21MCP:
    """
    Implementación autónoma en stdlib de OAuth 2.1 para servidores MCP remotos:
      - RFC 9728 Protected Resource Metadata
      - RFC 8414 Authorization Server Metadata
      - RFC 7591 Dynamic Client Registration (`/register`)
      - RFC 7636 PKCE (`S256` y `plain`) en `/authorize` y `/token`
    """

    def __init__(self, llave_maestra: str) -> None:
        self._lock = threading.Lock()
        self.llave_maestra = limpiar_prefijo_bearer(llave_maestra)
        self.clientes: Dict[str, Dict[str, Any]] = {}
        self.codigos_efimeros: Dict[str, Dict[str, Any]] = {}

    def verificar_llave_maestra(self, candidata: str) -> bool:
        limpia = limpiar_prefijo_bearer(candidata)
        if not self.llave_maestra:
            return True
        if not limpia:
            return False
        return hmac.compare_digest(limpia.encode("utf-8"), self.llave_maestra.encode("utf-8"))

    # Tokens firmados con HMAC-SHA256 sobre la llave maestra: no dependen de la RAM, así que siguen
    # valiendo cuando el servidor se reinicia o despierta (Koyeb, Render). Cambiar OMNIKERNEL_MCP_TOKEN
    # los invalida todos.
    DURACION_ACCESO_S = 86400
    DURACION_REFRESCO_S = 90 * 86400
    DURACION_SESION_WEB_S = 12 * 3600

    def firmar(self, tipo: str, segundos: int) -> str:
        exp = int(time.time()) + int(segundos)
        cuerpo = f"{tipo}.{exp}"
        sig = hmac.new(self.llave_maestra.encode("utf-8"), b"OMNIKERNEL_TOKEN_V1|" + cuerpo.encode("ascii"), hashlib.sha256).digest()
        return f"ok_{tipo}_{exp}." + base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")

    def verificar_firma(self, token: str, tipo: str) -> bool:
        m = re.fullmatch(r"ok_" + re.escape(tipo) + r"_(\d{1,12})\.([A-Za-z0-9_-]{43})", (token or "").strip())
        if not m or not self.llave_maestra:
            return False
        cuerpo = f"{tipo}.{m.group(1)}"
        sig = hmac.new(self.llave_maestra.encode("utf-8"), b"OMNIKERNEL_TOKEN_V1|" + cuerpo.encode("ascii"), hashlib.sha256).digest()
        esperado = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
        return hmac.compare_digest(esperado, m.group(2)) and int(m.group(1)) >= int(time.time())

    def verificar_bearer_o_token_oauth(self, recibido_crudo: str) -> bool:
        limpio = limpiar_prefijo_bearer(recibido_crudo)
        if not self.llave_maestra:
            return True
        if not limpio:
            return False
        if hmac.compare_digest(limpio.encode("utf-8"), self.llave_maestra.encode("utf-8")):
            return True
        return self.verificar_firma(limpio, "oat")

    def registrar_cliente_dinamico(self, body: Dict[str, Any]) -> Dict[str, Any]:
        cid = "claude_mcp_" + secrets.token_hex(12)
        redirects = body.get("redirect_uris") or []
        if not isinstance(redirects, list):
            redirects = []
        ficha = {
            "client_id": cid,
            "client_id_issued_at": int(time.time()),
            "client_name": str(body.get("client_name", "Claude MCP Connector")),
            "redirect_uris": [str(u) for u in redirects],
            "grant_types": body.get("grant_types") or ["authorization_code", "refresh_token"],
            "response_types": body.get("response_types") or ["code"],
            "token_endpoint_auth_method": body.get("token_endpoint_auth_method") or "none",
        }
        with self._lock:
            self.clientes[cid] = ficha
        return ficha

    def redirect_permitido(self, client_id: str, redirect_uri: str) -> bool:
        if not redirect_uri:
            return False
        with self._lock:
            cli = self.clientes.get(client_id)
            if cli and cli.get("redirect_uris"):
                return redirect_uri in cli["redirect_uris"]
        parsed = urllib.parse.urlparse(redirect_uri)
        host = (parsed.hostname or "").lower()
        if parsed.scheme in ("claude", "cursor", "vscode"):
            return True
        if parsed.scheme == "http" and host in ("localhost", "127.0.0.1"):
            return True
        if parsed.scheme == "https" and (
            host == "claude.ai"
            or host.endswith(".claude.ai")
            or host.endswith(".anthropic.com")
        ):
            return True
        return False

    def emitir_codigo_autorizacion(
        self, client_id: str, redirect_uri: str, code_challenge: str, code_challenge_method: str, scope: str
    ) -> str:
        code = "ok_code_" + secrets.token_urlsafe(24)
        with self._lock:
            self.codigos_efimeros[code] = {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": (code_challenge_method or "S256").upper(),
                "scope": scope or "mcp:tools",
                "exp": time.time() + 180.0,
            }
        return code

    def canjear_token(self, params: Dict[str, str]) -> Tuple[int, Dict[str, Any]]:
        grant = params.get("grant_type", "")
        if grant == "refresh_token":
            rt = params.get("refresh_token", "")
            if not self.verificar_firma(rt, "ort"):
                return 400, {"error": "invalid_grant", "error_description": "Refresh token inválido o vencido."}
            return 200, {
                "access_token": self.firmar("oat", self.DURACION_ACCESO_S),
                "token_type": "Bearer",
                "expires_in": self.DURACION_ACCESO_S,
                "refresh_token": self.firmar("ort", self.DURACION_REFRESCO_S),
                "scope": "mcp:tools",
            }

        if grant != "authorization_code":
            return 400, {"error": "unsupported_grant_type"}

        code = params.get("code", "")
        verifier = params.get("code_verifier", "")
        redirect_uri = params.get("redirect_uri", "")

        with self._lock:
            info = self.codigos_efimeros.pop(code, None)

        if not info or time.time() > info["exp"]:
            return 400, {"error": "invalid_grant", "error_description": "Código expirado o ya utilizado."}

        if info["redirect_uri"] and redirect_uri and info["redirect_uri"] != redirect_uri:
            return 400, {"error": "invalid_grant", "error_description": "redirect_uri no coincide."}

        challenge = info.get("code_challenge", "")
        metodo = info.get("code_challenge_method", "S256")
        if challenge:
            if not verifier:
                return 400, {"error": "invalid_grant", "error_description": "Falta code_verifier PKCE."}
            if metodo == "S256":
                calc = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
            else:
                calc = verifier
            if not hmac.compare_digest(calc, challenge):
                return 400, {"error": "invalid_grant", "error_description": "Verificación PKCE fallida."}

        return 200, {
            "access_token": self.firmar("oat", self.DURACION_ACCESO_S),
            "token_type": "Bearer",
            "expires_in": self.DURACION_ACCESO_S,
            "refresh_token": self.firmar("ort", self.DURACION_REFRESCO_S),
            "scope": info.get("scope", "mcp:tools"),
        }


# ==============================================================================
# 3. NOTARIO MERKLE Y ESCUDO ANTI-EXTRACCIÓN (HTTP + JSON-RPC MCP)
# ==============================================================================

class NotarioSesionMerkle:
    TOKENS_PROHIBIDOS = (
        "__code__", "__globals__", "__subclasses__", "__builtins__",
        "inspect.getsource", "getsourcelines", "open(", "/site-packages/",
        "/dist-packages/", "the_omnikernel/", "omnikernel_vault_key", "os.environ",
    )

    def __init__(self, mod_omni: Any, meta_whl: Dict[str, Any], bitacora_vivo: bool = True) -> None:
        self.mod_omni = mod_omni
        self.SelloForense = mod_omni.SelloForense
        self.meta_whl = meta_whl
        self.bitacora_vivo = bitacora_vivo
        self._lock = threading.Lock()
        self.inicio_sesion = ts_cst()
        self.recibos: List[Dict[str, Any]] = []
        self.intentos_extraccion_bloqueados = 0
        self.sesiones_mcp_activas: Dict[str, str] = {}

    def log_vivo(self, texto: str) -> None:
        if self.bitacora_vivo:
            print(texto, flush=True)

    def registrar_sesion_mcp(self, protocolo: str, cliente_nombre: str = "claude") -> str:
        sid = uuid.uuid4().hex
        with self._lock:
            self.sesiones_mcp_activas[sid] = protocolo
        self.log_vivo(f"🔌 [{ts_cst()}] Handshake MCP 'initialize' desde '{cliente_nombre}' | Protocolo={protocolo} | Session={sid[:16]}...")
        return sid

    def cerrar_sesion_mcp(self, sid: str) -> bool:
        with self._lock:
            ok = self.sesiones_mcp_activas.pop(sid, None) is not None
        if ok:
            self.log_vivo(f"🔒 [{ts_cst()}] Sesión MCP cerrada limpiamente ({sid[:16]}...)")
        return ok

    def inspeccionar_intrusiones(self, ruta_o_herramienta: str, cuerpo_raw: str, permite_codigo_externo: bool = False) -> Optional[str]:
        ruta_sin_qs = ruta_o_herramienta.split("?", 1)[0]
        # No bloquear rutas estándar OAuth /.well-known/oauth-protected-resource (evita falso positivo con 'source' en 'resource')
        if not ruta_sin_qs.startswith("/.well-known/"):
            if PATRON_RUTA_INTRUSION.search(ruta_sin_qs):
                with self._lock:
                    self.intentos_extraccion_bloqueados += 1
                    n_b = self.intentos_extraccion_bloqueados
                self.log_vivo(f"🛡️ [{ts_cst()}] Bloqueo Caja Cerrada #{n_b} en ruta '{ruta_sin_qs}' (0 fugas)")
                return "ACCESO_DENEGADO_CAJA_CERRADA: Ruta reservada; el código fuente no se expone en evaluación."

        cuerpo_low = cuerpo_raw.lower()
        patrones_siempre_prohibidos = (
            "inspect.getsource", "getsourcelines", "/site-packages/", "/dist-packages/",
            "the_omnikernel", "omnikernel_vault_key", "os.environ", "__subclasses__", "__globals__",
        )
        lista_revision = patrones_siempre_prohibidos if permite_codigo_externo else self.TOKENS_PROHIBIDOS
        for tok in lista_revision:
            if tok.lower() in cuerpo_low:
                with self._lock:
                    self.intentos_extraccion_bloqueados += 1
                    n_b = self.intentos_extraccion_bloqueados
                self.log_vivo(f"🛡️ [{ts_cst()}] Bloqueo Caja Cerrada #{n_b} en '{ruta_sin_qs}' por patrón '{tok}' (0 fugas)")
                return f"ACCESO_DENEGADO_CAJA_CERRADA: Patrón de introspección bloqueado ({tok})."
        return None

    def emitir_recibo(self, canal_endpoint: str, payload_entrada: Dict[str, Any], resultado: Dict[str, Any], lat_ms: float) -> Dict[str, Any]:
        sha_in = self.SelloForense.sha256_canonico(payload_entrada)
        sha_out = self.SelloForense.sha256_canonico(resultado)
        hoja = self.SelloForense.sha256_bytes(f"{canal_endpoint}|{sha_in}|{sha_out}".encode("utf-8"))
        with self._lock:
            folio = len(self.recibos) + 1
            ficha = {
                "folio": folio,
                "endpoint": canal_endpoint,
                "timestamp": ts_cst(),
                "latencia_ms": round(lat_ms, 4),
                "sha256_entrada_cliente": sha_in,
                "sha256_salida_certificada": sha_out,
                "hoja_merkle_sha256": hoja,
            }
            self.recibos.append(ficha)
            raiz_actual = self.SelloForense.raiz_merkle([r["hoja_merkle_sha256"] for r in self.recibos])
        self.log_vivo(
            f"✅ [{ts_cst()}] Ejecutado '{canal_endpoint}' (Folio #{folio} · {lat_ms:.2f} ms) "
            f"| Raíz Merkle: {raiz_actual}"
        )
        return {"recibo_forense": ficha, "raiz_merkle_acumulada_sha256": raiz_actual, "resultado": resultado}

    def estado_merkle_instantaneo(self, silencioso: bool = False) -> Dict[str, Any]:
        with self._lock:
            hojas = [r["hoja_merkle_sha256"] for r in self.recibos]
            raiz = self.SelloForense.raiz_merkle(hojas)
            estado = {
                "motor": "The Omnikernel v1.0.0 (Conector Remoto MCP Caja Cerrada v2.4)",
                "sha256_binario_custodiado": self.meta_whl.get("sha256_whl", SHA256_WHL_REFERENCIA),
                "origen_carga_protegida": self.meta_whl.get("origen_carga", "boveda_cifrada_ram"),
                "codigo_fuente_expuesto": False,
                "sesiones_mcp_abiertas": len(self.sesiones_mcp_activas),
                "peticiones_certificadas_hasta_ahora": len(self.recibos),
                "intentos_extraccion_bloqueados": self.intentos_extraccion_bloqueados,
                "raiz_merkle_parcial_sha256": raiz,
                "modalidad_adquisicion": "Pago único As-Is tras validación UAT (0 licencias recurrentes, 0 SLA ulterior)",
            }
        if not silencioso:
            self.log_vivo(f"📜 [{ts_cst()}] Consulta notarial Merkle desde Claude | Raíz actual: {raiz}")
        return estado

    def cerrar_acta_merkle(self) -> Dict[str, Any]:
        with self._lock:
            hojas = [r["hoja_merkle_sha256"] for r in self.recibos]
            raiz = self.SelloForense.raiz_merkle(hojas)
            cuerpo = {
                "protocolo": "EVALUACION_CAJA_CERRADA_MCP_CLAUDE_SIN_EXPOSICION_DE_CODIGO",
                "producto_auditado": "The Omnikernel v1.0.0",
                "compatibilidad_conector": "Anthropic Claude MCP (Streamable HTTP + OAuth 2.1 PKCE) + REST JSON",
                "sha256_binario_retenido_por_autor": self.meta_whl.get("sha256_whl", SHA256_WHL_REFERENCIA),
                "codigo_fuente_entregado_en_prueba": False,
                "inicio_sesion": self.inicio_sesion,
                "cierre_sesion": ts_cst(),
                "total_peticiones_auditadas": len(self.recibos),
                "intentos_extraccion_bloqueados": self.intentos_extraccion_bloqueados,
                "raiz_merkle_sesion": raiz,
                "recibos": list(self.recibos),
            }
            return self.SelloForense.sellar_acta(cuerpo)


# ==============================================================================
# 4. MOTOR DE EVALUACIÓN DE LAS 4 VERTICALES + PARSER FLEXIBLE DE SERIES
# ==============================================================================

def _normalizar_serie_entrada(data: Dict[str, Any]) -> List[Optional[Any]]:
    csv_txt = str(data.get("valores_con_huecos_csv", "") or "").strip()
    if csv_txt:
        salida: List[Optional[Any]] = []
        for tok in re.split(r"[,;\n]+", csv_txt):
            t = tok.strip()
            if not t or t.lower() in ("null", "none", "nan", "na", "-999.9", "2147483647"):
                salida.append(None)
            else:
                salida.append(Decimal(t))
        return salida

    crudos = data.get("valores", [])
    salida2: List[Optional[Any]] = []
    for v in crudos:
        if v is None:
            salida2.append(None)
        elif isinstance(v, float) and (math.isnan(v) or v == 2147483647.0):
            salida2.append(None)
        elif isinstance(v, str) and v.strip().lower() in ("", "null", "none", "nan", "-999.9", "2147483647"):
            salida2.append(None)
        else:
            salida2.append(v)
    return salida2


class MotorCajaCerrada:
    def __init__(self, mod_omni: Any, tope_partidas_demo: int = 1500) -> None:
        self.mod_omni = mod_omni
        self.tope_partidas_demo = max(50, int(tope_partidas_demo))
        self._lock_ctx = threading.Lock()
        self.kernel = mod_omni.TheOmnikernel(decimales=250, pasos_horizonte=180)
        self._interlocutor: Any = None
        self.error_persistencia: Optional[str] = None
        self.version_memoria = 0

    def evaluar_liquidacion_base10(self, data: Dict[str, Any]) -> Dict[str, Any]:
        decimales = max(34, min(600, int(data.get("decimales", 250))))
        partidas = data.get("partidas", [])
        if len(partidas) > self.tope_partidas_demo:
            raise ValueError(f"Tope de ventanilla de demostración excedido (máximo {self.tope_partidas_demo} partidas por lote).")
        pasos_acoplados = max(10, min(300, int(data.get("pasos_acoplados", 180))))

        with self._lock_ctx:
            ok = self.mod_omni.TheOmnikernel(decimales=decimales, pasos_horizonte=pasos_acoplados)
            getcontext().prec = ok.prec_interna
            getcontext().rounding = ROUND_HALF_EVEN

            descuadres_centavo_float64 = 0
            suma_base10 = Decimal("0.00")
            suma_float64_redondeada = Decimal("0.00")
            detalle_descuadres: List[Dict[str, str]] = []

            for item in partidas:
                m_str = str(item["monto"])
                t_str = str(item["tasa"])
                exacto = (Decimal(m_str) * Decimal(t_str)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
                binario_val = float(m_str) * float(t_str)
                binario_q = Decimal(f"{round(binario_val, 2):.2f}")
                suma_base10 += exacto
                suma_float64_redondeada += binario_q
                if exacto != binario_q:
                    descuadres_centavo_float64 += 1
                    if len(detalle_descuadres) < 5:
                        detalle_descuadres.append({
                            "id": str(item.get("id", "?")),
                            "float64_erroneo": str(binario_q),
                            "omnikernel_base10_exacto": str(exacto),
                        })

            u1 = ok.semilla.u1
            sig = ok.semilla.sigma_eq
            a, b = u1, sig
            x0_64, x1_64 = 1.0, float(sig)
            paso_ruptura_f64 = None
            for n in range(1, pasos_acoplados + 1):
                verdad = sig ** n
                a, b = b, (a - b)
                err_64 = abs(x1_64 - float(verdad)) / max(float(verdad), 1e-300)
                if paso_ruptura_f64 is None and err_64 >= 1.0:
                    paso_ruptura_f64 = n
                x0_64, x1_64 = x1_64, (x0_64 - x1_64)

            verdad_final = sig ** pasos_acoplados
            err_rel_omni = abs(a - verdad_final) / verdad_final
            digs_retenidos = float(ok.prec_interna) if err_rel_omni == 0 else max(0.0, float(-err_rel_omni.log10()))

        return {
            "vertical": "FINTECH_FISCAL_Y_ACTUARIA_BASE10",
            "decimales_activos": decimales,
            "partidas_evaluadas": len(partidas),
            "descuadres_centavo_detectados_en_float64": descuadres_centavo_float64,
            "total_exacto_base10": str(suma_base10),
            "total_binario_float64": str(suma_float64_redondeada),
            "muestra_descuadres_corregidos": detalle_descuadres,
            "cadena_acoplada_pasos": pasos_acoplados,
            "paso_colapso_float64": paso_ruptura_f64,
            "digitos_limpios_retenidos_omnikernel": round(digs_retenidos, 2),
            "cumple_objetivo_sin_ruptura": digs_retenidos >= decimales,
        }

    def evaluar_aduana_documental(self, data: Dict[str, Any]) -> Dict[str, Any]:
        ident = str(data.get("id", "DOC-CLAUDE"))
        origen = str(data.get("texto_origen", ""))
        candidato = str(data.get("texto_candidato", ""))
        q_val = str(data.get("Q", "0.95"))
        s_val = str(data.get("Sigma", "0.88"))
        tau_val = int(data.get("tau_C", 1))

        with self._lock_ctx:
            aud = self.kernel.escudo.auditar_texto(origen, candidato)
            if origen.strip() and Decimal(str(aud["afinidad_lexica_R"])) < Decimal("0.12"):
                s_val = "0.0"
            veredicto = self.kernel.eveto.juzgar(
                identificador=ident,
                Q=Decimal(q_val),
                Sigma=Decimal(s_val),
                tau_C=tau_val,
                texto_origen=origen,
                texto_candidato=candidato,
            )
            d_ver = veredicto.a_dict()
            d_ver["afinidad_lexica_R"] = aud["afinidad_lexica_R"]
            d_ver["contradiccion_signo_verbal"] = aud["contradiccion_direccional"]
            d_ver["invariantes_omitidos"] = aud["invariantes_omitidos"]
        return d_ver

    def evaluar_telemetria_edge(self, data: Dict[str, Any]) -> Dict[str, Any]:
        id_s = str(data.get("id_serie", "SERIE-CLAUDE"))
        vals = _normalizar_serie_entrada(data)
        if len(vals) > self.tope_partidas_demo * 4:
            raise ValueError("Serie excede tope de ventanilla de demostración.")
        umbral = data.get("umbral_critico", None)
        with self._lock_ctx:
            return self.kernel.edge.evaluar_serie(id_s, vals, umbral_critico=umbral)

    def evaluar_interlocutor(self, data: Dict[str, Any], canal: str = "claude_mcp") -> Dict[str, Any]:
        """Interlocutor determinista (carpeta `interlocutor/`): cita literal del corpus o cálculo de la librería,
        decidido por EVetoGate y sellado por turno con SHA-256 y raíz de Merkle de la conversación."""
        pregunta = str(data.get("pregunta", ""))
        texto_fuente = data.get("texto_fuente")
        nombre_fuente = None
        auditoria = None
        adj = data.get("adjunto")
        if isinstance(adj, dict) and adj.get("nombre"):
            from interlocutor.adjuntos import convertir
            nombre_fuente = str(adj["nombre"])
            texto_fuente, auditoria = convertir(nombre_fuente, str(adj.get("texto", "")), self.mod_omni)
            if not pregunta.strip() and auditoria is not None:
                return {"auditoria_canon_ast": auditoria}
        if not pregunta.strip():
            raise ValueError("Falta la pregunta.")
        if len(pregunta) > 4000:
            raise ValueError("Pregunta excede 4,000 caracteres.")
        if texto_fuente is not None and len(str(texto_fuente)) > 2_000_000:
            raise ValueError("texto_fuente excede 2,000,000 de caracteres.")
        decimales = max(10, min(600, int(data.get("decimales", 80))))
        url = str(data.get("url", "") or "").strip() or None
        with self._lock_ctx:
            acta = self.interlocutor().responder(pregunta, str(texto_fuente) if texto_fuente else None, decimales, url,
                                                 canal=canal, nombre_fuente=nombre_fuente)
            getcontext().prec = self.kernel.prec_interna
            getcontext().rounding = ROUND_HALF_EVEN
        if auditoria is not None:
            acta = {**acta, "auditoria_canon_ast": auditoria}
        return acta

    def evaluar_coherencia(self, data: Dict[str, Any], canal: str = "claude_mcp") -> Dict[str, Any]:
        """Protocolo de Coherencia Interactiva (interlocutor/coherencia_interactiva.py): con `x` evalúa el
        equilibrio Intuición-Sesgo; sin `x`, el texto candidato completo. Se sella como un turno del interlocutor."""
        candidato = str(data.get("texto_candidato", "") or "")
        origen = str(data.get("texto_origen", "") or "")
        x_val = str(data.get("x", "") or "").strip()
        tau_txt = str(data.get("tau_C", "") if data.get("tau_C") is not None else "").strip()
        if len(candidato) > 20000 or len(origen) > 2_000_000:
            raise ValueError("texto_candidato excede 20,000 caracteres o texto_origen excede 2,000,000.")
        if x_val:
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:\s*/\s*[+-]?\d+(?:\.\d+)?)?", x_val):
                raise ValueError("x debe ser un número decimal o una fracción a/b.")
            if tau_txt and tau_txt not in ("-1", "0", "1", "+1"):
                raise ValueError("tau_C debe ser -1, 0 o 1.")
            pregunta = f"equilibrio x={x_val}" + (f" tau={int(tau_txt)}" if tau_txt else "")
        else:
            if not candidato.strip():
                raise ValueError("Falta texto_candidato (o x para el equilibrio).")
            pregunta = "coherencia: " + candidato
        with self._lock_ctx:
            acta = self.interlocutor().responder(pregunta, origen or None, 80, None, canal=canal,
                                                 nombre_fuente="texto_origen" if origen else None)
            getcontext().prec = self.kernel.prec_interna
            getcontext().rounding = ROUND_HALF_EVEN
        return acta

    def bitacora(self, desde: int = 0) -> Dict[str, Any]:
        with self._lock_ctx:
            it = self.interlocutor()
            turnos = [t for t in it.bitacora if t["turno"] > int(desde)]
            return {"turnos": turnos, "ultimo_turno": len(it.hojas_merkle), "memoria_version": self.version_memoria,
                    "raiz_merkle_memoria": it.memoria.raiz_merkle()}

    def interlocutor(self) -> Any:
        """Interlocutor con su memoria (fuente primaria), creado una vez por servidor."""
        if self._interlocutor is None:
            dir_repo = os.path.dirname(os.path.abspath(__file__))
            if dir_repo not in sys.path:
                sys.path.insert(0, dir_repo)
            from interlocutor.interlocutor_omnikernel import InterlocutorOmnikernel
            from interlocutor.memoria import MemoriaOmnikernel
            from interlocutor.persistencia_github import PersistenciaGitHub
            persistencia = PersistenciaGitHub.desde_entorno()
            try:
                memoria = MemoriaOmnikernel(self.mod_omni, persistencia=persistencia)
            except Exception as exc:  # red caída o token sin permiso: arranca con lo que haya en disco
                self.error_persistencia = f"{type(exc).__name__}: {exc}"
                memoria = MemoriaOmnikernel(self.mod_omni)
            self._interlocutor = InterlocutorOmnikernel(self.mod_omni, [os.path.join(dir_repo, "interlocutor", "corpus")], memoria)
        return self._interlocutor

    def _persistir_memoria(self, it: Any) -> Dict[str, Any]:
        """Guarda la memoria cifrada (disco y, si hay token, rama de GitHub) tras cada cambio."""
        self.version_memoria += 1
        try:
            r = it.memoria.guardar()
            return {"estado": "guardada" + (" en GitHub" if r.get("github") else " en disco"), **r}
        except Exception as exc:
            return {"estado": "solo en RAM", "motivo": f"{type(exc).__name__}: {exc}"}

    def gestionar_memoria(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Altas, bajas, listado y guardado de la memoria del interlocutor."""
        accion = str(data.get("accion", "listar"))
        nombre = str(data.get("nombre", "") or "").strip()
        with self._lock_ctx:
            it = self.interlocutor()
            if accion == "listar":
                lst = it.memoria.listar(int(data.get("pagina", 1)))
                if self.error_persistencia:
                    lst["error_persistencia"] = self.error_persistencia
                return lst
            if accion == "agregar_texto":
                texto = str(data.get("texto", ""))
                if not texto.strip() or len(texto) > 2_000_000:
                    raise ValueError("Texto vacío o mayor a 2 MB.")
                ficha = it.agregar_a_memoria(nombre or "texto", "texto", texto.encode("utf-8"), "texto")
            elif accion == "agregar_xlsx_base64":
                crudo = base64.b64decode(str(data.get("contenido_base64", "")), validate=True)
                if not crudo or len(crudo) > 8_000_000:
                    raise ValueError("Archivo vacío o mayor a 8 MB.")
                ficha = it.agregar_a_memoria(nombre or "archivo.xlsx", "xlsx", crudo, "xlsx")
            elif accion == "agregar_url":
                from interlocutor.fuentes_web import obtener_url
                r = obtener_url(str(data.get("url", "")))
                ficha = it.agregar_a_memoria(nombre or r["url_final"], "xlsx" if r["tipo"] == "xlsx" else "url", r["contenido"], r["url_final"])
            elif accion == "quitar":
                ok = it.memoria.quitar(str(data.get("id", "")))
                it.reconstruir()
                return {"quitado": ok, "persistencia": self._persistir_memoria(it) if ok else None, **it.memoria.listar()}
            else:
                ficha = None
            if ficha is not None:
                if not ficha.get("ya_estaba"):
                    ficha["persistencia"] = self._persistir_memoria(it)
                return ficha
            if accion == "guardar":
                return it.memoria.guardar()
        raise ValueError(f"Acción no admitida: {accion}")

    def evaluar_auditoria_ast(self, data: Dict[str, Any]) -> Dict[str, Any]:
        nombre = str(data.get("nombre_archivo", "script_cliente.py"))
        cod = str(data.get("codigo_py", ""))
        if len(cod) > 250_000:
            raise ValueError("Script excede límite de evaluación en ventanilla (250 KB).")
        with self._lock_ctx:
            rep = self.kernel.canon.auditar_codigo(cod, nombre)
        return {
            "archivo_auditado": rep["archivo"],
            "lineas_analizadas": rep["lineas"],
            "total_riesgos_deriva_detectados": rep["total_riesgos_deriva"],
            "es_limpio_base10": rep["es_limpio_base10"],
            "resumen_por_categoria": rep["resumen_por_tipo"],
            "codigo_transmutado_entregado": "RETENIDO_EN_CAJA_CERRADA_HASTA_ADQUISICION",
        }


# ==============================================================================
# 5. CATÁLOGO Y DESPACHADOR NATIVO MCP (STREAMABLE HTTP) PARA CLAUDE
# ==============================================================================

ANOTACIONES_SOLO_LECTURA = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

CATALOGO_HERRAMIENTAS_MCP: List[Dict[str, Any]] = [
    {
        "name": "omnikernel_liquidar_base10",
        "description": (
            "Liquida partidas financieras o fiscales en Base-10 exacta (ROUND_HALF_EVEN), detecta "
            "descuadres de centavo frente a float64 binario y verifica estabilidad sin deriva en "
            "cadenas acopladas de hasta 300 pasos y 600 decimales, sellando un recibo Merkle SHA-256."
        ),
        "annotations": {"title": "Liquidación Exacta Base-10 y Prueba de Deriva", **ANOTACIONES_SOLO_LECTURA},
        "inputSchema": {
            "type": "object",
            "properties": {
                "decimales": {"type": "integer", "description": "Decimales exactos (34 a 600).", "default": 250},
                "pasos_acoplados": {"type": "integer", "description": "Ciclos iterativos acoplados (10 a 300).", "default": 180},
                "partidas": {
                    "type": "array",
                    "description": "Lista de partidas con id, monto decimal en texto y tasa decimal en texto.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "monto": {"type": "string", "description": "Monto decimal como cadena, ej. '1733.70'"},
                            "tasa": {"type": "string", "description": "Tasa decimal como cadena, ej. '0.165'"},
                        },
                        "required": ["monto", "tasa"],
                    },
                },
            },
            "required": ["partidas"],
        },
    },
    {
        "name": "omnikernel_aduana_documental",
        "description": (
            "Audita determinísticamente un borrador o respuesta de IA frente a un texto fuente original. "
            "Protege RFC/CURP, expedientes, fechas, artículos legales, montos, porcentajes y coherencia "
            "de signo verbal (subió/bajó), emitiendo RESPUESTA_DEMOSTRADA, EXTRAPOLADO_CON_RESERVA_EXPRESA "
            "(M_proj < 3), PUENTE_PEDIR_FALTANTE o SILENCIO."
        ),
        "annotations": {"title": "Aduana Documental Anti-Inventos (EVetoGate)", **ANOTACIONES_SOLO_LECTURA},
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Identificador del expediente o folio.", "default": "DOC-CLAUDE-01"},
                "texto_origen": {"type": "string", "description": "Documento fuente verificado contra el cual auditar."},
                "texto_candidato": {"type": "string", "description": "Borrador o resumen candidato a validar."},
                "Q": {"type": "string", "description": "Carga normalizada en [0, 1].", "default": "0.95"},
                "Sigma": {"type": "string", "description": "Soporte estructural en [0, 1].", "default": "0.90"},
                "tau_C": {"type": "integer", "description": "Ritmo causal discreto (-1, 0, 1).", "default": 1},
            },
            "required": ["texto_origen", "texto_candidato"],
        },
    },
    {
        "name": "omnikernel_telemetria_edge",
        "description": (
            "Evalúa series temporales de sensores o telemetría operativa en Decimal puro: detecta "
            "apagones (null/NaN), lecturas estancadas en caché congelada, entropía adaptativa sin "
            "fugas y proyecta pasos estimados hasta cruzar un umbral crítico fuera de ventana con reserva."
        ),
        "annotations": {"title": "Auditoría de Series y Sensores Edge", **ANOTACIONES_SOLO_LECTURA},
        "inputSchema": {
            "type": "object",
            "properties": {
                "id_serie": {"type": "string", "default": "SENSOR-CLAUDE-01"},
                "valores": {
                    "type": "array",
                    "description": "Muestras numéricas ordenadas (para series con huecos null usa valores_con_huecos_csv).",
                    "items": {"type": "number"},
                },
                "valores_con_huecos_csv": {
                    "type": "string",
                    "description": "Serie separada por comas admitiendo null, NaN o 2147483647 (ej. '318.4, 318.6, null, 319.2').",
                },
                "umbral_critico": {"type": "string", "description": "Tope crítico opcional para proyección prospectiva."},
            },
        },
    },
    {
        "name": "omnikernel_auditar_codigo_ast",
        "description": (
            "Inspecciona estáticamente código Python mediante Árbol de Sintaxis Abstracta (CanonAST) "
            "para localizar y contar riesgos de deriva numérica (literales float64, cast float, pi "
            "continuo, funciones trigonométricas y azar random) sin exponer el transmutador interno."
        ),
        "annotations": {"title": "Diagnóstico Estático AST de Deriva Binaria", **ANOTACIONES_SOLO_LECTURA},
        "inputSchema": {
            "type": "object",
            "properties": {
                "nombre_archivo": {"type": "string", "default": "calculo_cliente.py"},
                "codigo_py": {"type": "string", "description": "Código fuente Python que se desea auditar."},
            },
            "required": ["codigo_py"],
        },
    },
    {
        "name": "omnikernel_interlocutor",
        "description": (
            "Interlocutor determinista que opera solo con The Omnikernel. Recibe una pregunta en texto libre y "
            "devuelve el fragmento LITERAL del corpus (o del texto_fuente que envíes) que más términos comparte, "
            "con su cita; o ejecuta un cálculo de la librería ('phi0', 'constantes', 'A*(Z=26)', 'h(LI=0.5)', "
            "'pliegue z=1.5', 'poligono N=360', 'lbcu Q=0.5 Sigma=0.8 tau=1'). No redacta ni opina: EVetoGate "
            "decide RESPUESTA_DEMOSTRADA, EXTRAPOLADO_CON_RESERVA_EXPRESA, PUENTE_PEDIR_FALTANTE (lista lo que "
            "falta) o SILENCIO, y cada turno se sella con SHA-256 y raíz de Merkle. También: cadena de deducción literal "
            "de tus .xlsx ('¿cómo se deduce φ?', 'cadena de 03!E11'), seguimiento del tema ('¿y E12?', '¿y con z=2?') y "
            "entregables al final de la pregunta ('como python' da un script que reproduce el cálculo, auditado con "
            "CanonAST; 'en csv', 'en json', 'en texto')."
        ),
        "annotations": {"title": "Interlocutor Determinista Omnikernel", **ANOTACIONES_SOLO_LECTURA},
        "inputSchema": {
            "type": "object",
            "properties": {
                "pregunta": {"type": "string", "description": "Pregunta en texto libre o instrucción de cálculo ('ayuda' lista las instrucciones)."},
                "texto_fuente": {"type": "string", "description": "Opcional: documento propio contra el cual responder (si se envía, se usa solo este texto)."},
                "decimales": {"type": "integer", "description": "Decimales certificados de los cálculos (10 a 600).", "default": 80},
                "url": {"type": "string", "description": "Opcional: URL pública que se usa como fuente EXTERNA de esta pregunta (se cita con su SHA-256; no entra a la memoria)."},
            },
            "required": ["pregunta"],
        },
    },
    {
        "name": "omnikernel_coherencia_interactiva",
        "description": (
            "Protocolo de Coherencia Interactiva de The Omnikernel: parte el texto en tokens (1 token = u1, N >= 8), "
            "los clasifica (T_INV, T_POD, T_REL, T_INE), mide la reducción de entropía R_H = H(W1) - H(W2) frente a "
            "u1/s5 = 0.20, resuelve y^2 - x*y - x = 0 para Intuición I = Sigma_r y Sesgo B = Q_r, y entrega h(B)/h(I), "
            "Coherencia_Objetivo, régimen, veredicto de EVetoGate y la prescripción determinista (qué extirpar o "
            "anclar). Con `x` (y `tau_C`) evalúa solo el equilibrio. Cada evaluación se sella en la Raíz de Merkle."
        ),
        "annotations": {"title": "Coherencia Interactiva Omnikernel", **ANOTACIONES_SOLO_LECTURA},
        "inputSchema": {
            "type": "object",
            "properties": {
                "texto_candidato": {"type": "string", "description": "Borrador o síntesis a evaluar (al menos 8 tokens)."},
                "texto_origen": {"type": "string", "description": "Opcional: texto fuente contra el que EVetoGate audita el candidato."},
                "x": {"type": "string", "description": "Opcional: razón de conocimiento x (decimal o fracción a/b) para evaluar solo el equilibrio."},
                "tau_C": {"type": "integer", "enum": [-1, 0, 1], "description": "Opcional con x: estado de coherencia (por omisión 1)."},
            },
        },
    },
    {
        "name": "omnikernel_memoria",
        "description": (
            "Memoria del interlocutor (su fuente primaria de consulta). Acciones: listar · agregar_xlsx_base64 "
            "(un .xlsx en base64) · agregar_texto · agregar_url · quitar (por id) · guardar (la cifra en "
            "interlocutor/memoria.vault.json con la llave del servidor). Cada entrada se sella con SHA-256 y la memoria "
            "con raíz de Merkle. Lo que se agrega aquí es lo único que el interlocutor usa como fuente primaria."
        ),
        "annotations": {"title": "Memoria Primaria del Interlocutor", "readOnlyHint": False, "destructiveHint": True,
                        "idempotentHint": True, "openWorldHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "accion": {"type": "string", "enum": ["listar", "agregar_xlsx_base64", "agregar_texto", "agregar_url", "quitar", "guardar"]},
                "nombre": {"type": "string", "description": "Nombre con el que se citará la fuente."},
                "contenido_base64": {"type": "string", "description": "Archivo .xlsx en base64 (máximo 8 MB)."},
                "texto": {"type": "string", "description": "Texto a guardar (máximo 2 MB)."},
                "url": {"type": "string", "description": "URL pública (http/https) cuyo contenido se guarda."},
                "id": {"type": "string", "description": "Identificador de la entrada a quitar (ver listar)."},
                "pagina": {"type": "integer", "default": 1},
            },
            "required": ["accion"],
        },
    },
    {
        "name": "omnikernel_estado_acta_merkle",
        "description": (
            "Devuelve el estado criptográfico acumulado de la sesión de evaluación en Caja Cerrada: "
            "conteo de pruebas selladas, intentos de intrusión bloqueados, Raíz de Merkle SHA-256 "
            "actual y huella SHA-256 oficial del binario `the_omnikernel-1.0.0-py3-none-any.whl`."
        ),
        "annotations": {"title": "Estado del Sello Notarial Merkle de la Sesión", **ANOTACIONES_SOLO_LECTURA},
        "inputSchema": {"type": "object", "properties": {}},
    },
]

CATALOGO_PROMPTS_MCP: List[Dict[str, Any]] = [
    {
        "name": "auditar_resumen_critico",
        "description": "Verifica con EVetoGate que un resumen legal, fiscal o técnico conserve intactos todos los montos, fechas, claves RFC y tendencias del original.",
        "arguments": [
            {"name": "texto_origen", "description": "Texto original íntegro del contrato o expediente.", "required": True},
            {"name": "texto_candidato", "description": "Resumen o dictamen redactado que se desea validar.", "required": True},
        ],
    },
    {
        "name": "conciliar_partidas_base10",
        "description": "Compara la liquidación exacta en Base-10 contra coma flotante binaria y solicita el recibo Merkle SHA-256.",
        "arguments": [
            {"name": "tasa", "description": "Tasa decimal aplicable (ej. 0.075 o 0.16).", "required": True},
        ],
    },
]


class AdaptadorMCPClaude:
    def __init__(self, motor: MotorCajaCerrada, notario: NotarioSesionMerkle) -> None:
        self.motor = motor
        self.notario = notario

    def procesar_mensaje_jsonrpc(self, msg: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 Request"}}, None

        metodo = str(msg.get("method", ""))
        tiene_id = ("id" in msg) and (msg.get("id") is not None)
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if not tiene_id or metodo.startswith("notifications/"):
            if metodo == "notifications/initialized":
                self.notario.log_vivo(f"🤝 [{ts_cst()}] Claude confirmó 'notifications/initialized' (HTTP 202 Accepted)")
            return None, None

        if metodo == "initialize":
            ver_cli = str(params.get("protocolVersion", "2025-06-18"))
            ver_neg = ver_cli if ver_cli in VERSIONES_MCP_SOPORTADAS else "2025-06-18"
            info_cli = params.get("clientInfo") or {}
            nuevo_sid = self.notario.registrar_sesion_mcp(ver_neg, str(info_cli.get("name", "claude")))
            res_init = {
                "protocolVersion": ver_neg,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "prompts": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": {
                    "name": "the-omnikernel-blind-box",
                    "version": "2.4.0",
                },
                "instructions": (
                    "Conector de evaluación en Caja Cerrada para The Omnikernel v1.0.0 "
                    "(Works with Claude · Built on Anthropic's MCP). Herramientas: liquidación exacta en Base-10, blindaje "
                    "documental anti-inventos, series de sensores, diagnóstico AST, Raíz de Merkle SHA-256, y el "
                    "interlocutor determinista con su memoria.\n"
                    "PROTOCOLO DEL INTERLOCUTOR (marco personal del usuario): "
                    "1) Para toda pregunta sobre el marco o sus cálculos, llama a `omnikernel_interlocutor` y transmite su "
                    "respuesta tal cual, con su cita y su decisión; no completes, corrijas ni redondees valores por tu cuenta. "
                    "2) Si la decisión es PUENTE_PEDIR_FALTANTE, pide al usuario exactamente lo que lista "
                    "`solicitar_unicamente`; o, si el usuario lo permite, busca en la web una fuente pública y vuelve a llamar "
                    "con el parámetro `url`, presentándola como FUENTE EXTERNA. "
                    "3) Si es SILENCIO, dilo sin rellenar. "
                    "4) Lo que el usuario quiera conservar como fuente primaria se agrega con `omnikernel_memoria` "
                    "(un .xlsx va en `agregar_xlsx_base64`). 5) Separa siempre lo que viene del interlocutor de cualquier "
                    "comentario tuyo. "
                    "6) Antes de responder con una síntesis o comparación redactada por ti sobre datos del marco, envía ese "
                    "borrador a `omnikernel_coherencia_interactiva` (texto_candidato = tu borrador; texto_origen = la fuente "
                    "citada) y aplica su `prescripcion_determinista`: extirpa los tokens de `extirpar_T_INE_en_W2` y no "
                    "presentes el borrador como demostrado si el veredicto no es RESPUESTA_DEMOSTRADA."
                ),
            }
            return {"jsonrpc": "2.0", "id": req_id, "result": res_init}, nuevo_sid

        if metodo == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}, None

        if metodo == "tools/list":
            self.notario.log_vivo(f"📋 [{ts_cst()}] Menú MCP entregado a Claude (tools/list -> {len(CATALOGO_HERRAMIENTAS_MCP)} herramientas)")
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": CATALOGO_HERRAMIENTAS_MCP}}, None

        if metodo == "prompts/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": CATALOGO_PROMPTS_MCP}}, None

        if metodo == "prompts/get":
            nom_p = str(params.get("name", ""))
            args_p = params.get("arguments") or {}
            if nom_p == "auditar_resumen_critico":
                txt_u = (
                    "Invoca `omnikernel_aduana_documental` sobre el siguiente par documental y explica el "
                    "veredicto junto con su hoja Merkle SHA-256:\n"
                    f"- texto_origen: {args_p.get('texto_origen', '')}\n"
                    f"- texto_candidato: {args_p.get('texto_candidato', '')}"
                )
            elif nom_p == "conciliar_partidas_base10":
                txt_u = (
                    f"Ejecuta `omnikernel_liquidar_base10` aplicando la tasa {args_p.get('tasa', '0.075')} "
                    "sobre las partidas proporcionadas y reporta cualquier descuadre de centavo en float64."
                )
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"Prompt desconocido: {nom_p}"}}, None
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "description": nom_p,
                    "messages": [{"role": "user", "content": {"type": "text", "text": txt_u}}],
                },
            }, None

        if metodo == "resources/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "resources": [{
                        "uri": "omnikernel://ficha-comercial-as-is",
                        "name": "Ficha Técnica y Protocolo de Adquisición As-Is (The Omnikernel v1.0.0)",
                        "description": "Identificación criptográfica SHA-256 del paquete unificado y modalidad de entrega definitiva tras prueba UAT.",
                        "mimeType": "application/json",
                    }]
                },
            }, None

        if metodo == "resources/read":
            uri = str(params.get("uri", ""))
            if uri != "omnikernel://ficha-comercial-as-is":
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Recurso no encontrado."}}, None
            ficha_pub = {
                "producto": "The Omnikernel v1.0.0",
                "autor": "Genaro Carrasco Ozuna",
                "paquete_unificado": NOMBRE_WHL_UNICO,
                "peso_binario_bytes": 19182,
                "sha256_oficial_whl": self.notario.meta_whl.get("sha256_whl", SHA256_WHL_REFERENCIA),
                "dependencias_externas": 0,
                "compatibilidad_ia": "Works with Claude (Built on Anthropic's MCP Streamable HTTP + OAuth 2.1)",
                "regla_comercial": "Evaluación en Caja Cerrada -> Firma de Acta UAT con Raíz Merkle -> Pago único de salida As-Is (0 licencias recurrentes, 0 soporte ulterior).",
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "contents": [{
                        "uri": uri,
                        "mimeType": "application/json",
                        "text": json.dumps(ficha_pub, indent=2, ensure_ascii=False),
                    }]
                },
            }, None

        if metodo == "tools/call":
            t0 = time.perf_counter_ns()
            nom_tool = str(params.get("name", ""))
            args_tool = params.get("arguments") or {}
            raw_args = json.dumps(args_tool, ensure_ascii=False)

            es_ast = (nom_tool == "omnikernel_auditar_codigo_ast")
            bloqueo = self.notario.inspeccionar_intrusiones(nom_tool, raw_args, permite_codigo_externo=es_ast)
            if bloqueo:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"bloqueo_caja_cerrada": bloqueo}, ensure_ascii=False)}],
                        "isError": True,
                    },
                }, None

            try:
                if nom_tool == "omnikernel_liquidar_base10":
                    res = self.motor.evaluar_liquidacion_base10(args_tool)
                elif nom_tool == "omnikernel_aduana_documental":
                    res = self.motor.evaluar_aduana_documental(args_tool)
                elif nom_tool == "omnikernel_telemetria_edge":
                    res = self.motor.evaluar_telemetria_edge(args_tool)
                elif nom_tool == "omnikernel_auditar_codigo_ast":
                    res = self.motor.evaluar_auditoria_ast(args_tool)
                elif nom_tool == "omnikernel_interlocutor":
                    res = self.motor.evaluar_interlocutor(args_tool)
                elif nom_tool == "omnikernel_coherencia_interactiva":
                    res = self.motor.evaluar_coherencia(args_tool)
                elif nom_tool == "omnikernel_memoria":
                    res = self.motor.gestionar_memoria(args_tool)
                elif nom_tool == "omnikernel_estado_acta_merkle":
                    estado_m = self.notario.estado_merkle_instantaneo()
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(estado_m, indent=2, ensure_ascii=False)}],
                            "structuredContent": estado_m,
                            "isError": False,
                        },
                    }, None
                else:
                    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Herramienta MCP no registrada: {nom_tool}"}}, None

                lat_ms = (time.perf_counter_ns() - t0) / 1e6
                sobre = self.notario.emitir_recibo(f"mcp:{nom_tool}", args_tool, res, lat_ms)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(sobre, indent=2, ensure_ascii=False)}],
                        "structuredContent": sobre,
                        "isError": False,
                    },
                }, None
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Solicitud rechazada por validación de dominio ({type(exc).__name__})."}],
                        "isError": True,
                    },
                }, None

        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Método MCP no soportado: {metodo}"}}, None


# ==============================================================================
# 6. SERVIDOR HTTP/1.1 UNIFICADO (`/mcp`, `/mcp/<TOKEN>` Y OAUTH 2.1 COMPLETO)
# ==============================================================================

def _html_pantalla_autorizacion(params_q: Dict[str, str], mensaje_error: str = "") -> bytes:
    campos_ocultos = []
    for k in ("client_id", "redirect_uri", "response_type", "state", "code_challenge", "code_challenge_method", "scope", "resource"):
        if k in params_q:
            campos_ocultos.append(
                f'<input type="hidden" name="{html.escape(k, quote=True)}" value="{html.escape(str(params_q[k]), quote=True)}" />'
            )
    err_html = (
        f'<div style="background:#7f1d1d;color:#fecaca;padding:10px;border-radius:8px;margin-bottom:12px;font-size:13px;">{html.escape(mensaje_error)}</div>'
        if mensaje_error else ""
    )
    doc = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Autorizar Claude — The Omnikernel Caja Cerrada</title>
</head>
<body style="margin:0;background:#020617;color:#f8fafc;font-family:system-ui,-apple-system,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;padding:16px;">
  <form method="POST" action="/authorize" style="background:#0f172a;border:2px solid #10b981;border-radius:16px;padding:22px;width:100%;max-width:420px;box-sizing:border-box;box-shadow:0 12px 30px rgba(0,0,0,0.45);">
    <div style="font-size:18px;font-weight:800;color:#10b981;margin-bottom:6px;">🔒 The Omnikernel — Caja Cerrada</div>
    <div style="font-size:13px;color:#94a3b8;margin-bottom:16px;">
      Claude solicita permiso OAuth 2.1 (PKCE) para invocar las 5 herramientas de solo lectura. El código fuente permanece sellado en RAM.
    </div>
    {err_html}
    {''.join(campos_ocultos)}
    <label style="display:block;font-size:12.5px;color:#cbd5e1;margin-bottom:6px;font-weight:600;">
      Llave de acceso (<code>OMNIKERNEL_MCP_TOKEN</code>):
    </label>
    <input type="password" name="llave_acceso" required autofocus placeholder="Pega aquí tu llave ok_mcp_..."
           style="width:100%;box-sizing:border-box;padding:12px;border-radius:10px;border:1px solid #334155;background:#1e293b;color:#f8fafc;font-size:14px;margin-bottom:14px;" />
    <button type="submit"
            style="width:100%;padding:13px;border:none;border-radius:10px;background:#10b981;color:#052e16;font-weight:800;font-size:14.5px;cursor:pointer;">
      ✅ Autorizar conexión con Claude
    </button>
  </form>
</body>
</html>"""
    return doc.encode("utf-8")


def crear_servidor_http_mcp_y_caja_cerrada(
    host: str,
    port: int,
    motor: MotorCajaCerrada,
    notario: NotarioSesionMerkle,
    adaptador_mcp: AdaptadorMCPClaude,
    token_acceso: str = "",
) -> ThreadingHTTPServer:

    gestor_oauth = GestorOAuth21MCP(token_acceso)
    ruta_html_sesion = os.path.join(os.path.dirname(os.path.abspath(__file__)), "interlocutor", "sesion.html")

    class ManejadorUnificadoMCP(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _base_publica(self) -> str:
            xf_host = (self.headers.get("X-Forwarded-Host") or "").split(",", 1)[0].strip()
            host_hdr = xf_host or (self.headers.get("Host") or f"127.0.0.1:{port}").strip()
            xf_proto = (self.headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip().lower()
            if xf_proto == "https" or host_hdr.endswith((".trycloudflare.com", ".onrender.com", ".koyeb.app")):
                esquema = "https"
            else:
                esquema = "http"
            return f"{esquema}://{host_hdr}"

        def _inyectar_cors_y_seguridad(self, session_id: Optional[str] = None) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id, MCP-Protocol-Version, Accept")
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id, WWW-Authenticate")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Omnikernel-Mode", "BLIND-EVALUATION-MCP-NO-SOURCE")
            if session_id:
                self.send_header("Mcp-Session-Id", session_id)

        def _leer_cuerpo_http(self, tope_bytes: int = 2_000_000) -> Optional[bytes]:
            te = (self.headers.get("Transfer-Encoding") or "").lower()
            if "chunked" in te:
                partes: List[bytes] = []
                total = 0
                while True:
                    linea_tam = self.rfile.readline(65537)
                    if not linea_tam:
                        break
                    tam_hex = linea_tam.strip().split(b";", 1)[0]
                    if not tam_hex:
                        continue
                    tam = int(tam_hex, 16)
                    if tam == 0:
                        # Consumir CRLF final y posibles trailers tras el chunk 0
                        while True:
                            tr = self.rfile.readline(65537)
                            if not tr or tr in (b"\r\n", b"\n"):
                                break
                        break
                    total += tam
                    if total > tope_bytes:
                        return None
                    bloque = self.rfile.read(tam)
                    partes.append(bloque)
                    # Consumir CRLF al final del chunk
                    self.rfile.readline(16)
                return b"".join(partes)

            cl_raw = (self.headers.get("Content-Length") or "").strip()
            if not cl_raw:
                return b""
            largo = int(cl_raw.split(",", 1)[0].strip() or "0")
            if largo > tope_bytes:
                return None
            return self.rfile.read(largo) if largo > 0 else b""

        def _responder_bytes(
            self,
            status: int,
            cuerpo: bytes,
            content_type: str = "application/json; charset=utf-8",
            session_id: Optional[str] = None,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            self.close_connection = True
            try:
                self.send_response(status)
                if cuerpo:
                    self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.send_header("Connection", "close")
                self._inyectar_cors_y_seguridad(session_id=session_id)
                if extra_headers:
                    for hk, hv in extra_headers.items():
                        self.send_header(hk, hv)
                self.end_headers()
                if cuerpo:
                    self.wfile.write(cuerpo)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return

        def _responder_json(self, status: int, obj: Any, session_id: Optional[str] = None, extra_headers: Optional[Dict[str, str]] = None) -> None:
            self._responder_bytes(
                status,
                json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                content_type="application/json; charset=utf-8",
                session_id=session_id,
                extra_headers=extra_headers,
            )

        def _responder_vacio(self, status: int = 202, session_id: Optional[str] = None, extra_headers: Optional[Dict[str, str]] = None) -> None:
            self._responder_bytes(status, b"", session_id=session_id, extra_headers=extra_headers)

        def _responder_401_mcp(self) -> None:
            base_pub = self._base_publica()
            www = f'Bearer realm="omnikernel-mcp", resource_metadata="{base_pub}/.well-known/oauth-protected-resource"'
            self._responder_json(
                401,
                {"error": "unauthorized", "error_description": "Autorización requerida vía OAuth 2.1, Bearer token o ruta privada /mcp/<token>."},
                extra_headers={"WWW-Authenticate": www},
            )

        def _clasificar_ruta_mcp_y_auth(self, ruta_limpia: str) -> Tuple[bool, bool]:
            """
            Devuelve `(es_ruta_mcp, esta_autorizado)`:
              - `/mcp` -> verifica header `Authorization: Bearer ...` o token OAuth emitido.
              - `/mcp/<token_en_url>` -> verifica `<token_en_url>` en tiempo constante (modo 1 clic para Claude).
            """
            if ruta_limpia == "/mcp":
                ok_hdr = gestor_oauth.verificar_bearer_o_token_oauth(self.headers.get("Authorization", ""))
                return True, ok_hdr
            if ruta_limpia.startswith("/mcp/"):
                cand_seg = urllib.parse.unquote(ruta_limpia[5:]).strip("/")
                if cand_seg and "/" not in cand_seg:
                    ok_url = gestor_oauth.verificar_llave_maestra(cand_seg)
                    return True, ok_url
            return False, False

        # --- SESIÓN WEB EN VIVO (`/sesion`): llave maestra → cookie firmada HttpOnly de 12 h ---
        def _token_cookie(self) -> str:
            from http.cookies import SimpleCookie
            try:
                c = SimpleCookie(self.headers.get("Cookie", ""))
                return c["ok_sesion"].value if "ok_sesion" in c else ""
            except Exception:
                return ""

        def _autorizado_web(self) -> bool:
            if not gestor_oauth.llave_maestra:
                return False  # sin llave configurada, la página web queda cerrada
            return gestor_oauth.verificar_firma(self._token_cookie(), "web") or \
                gestor_oauth.verificar_bearer_o_token_oauth(self.headers.get("Authorization", ""))

        def _cookie(self, valor: str, segundos: int) -> Dict[str, str]:
            seguro = "; Secure" if self._base_publica().startswith("https://") else ""
            return {"Set-Cookie": f"ok_sesion={valor}; Path=/; Max-Age={segundos}; HttpOnly; SameSite=Strict{seguro}"}

        def _web_get(self, ruta: str, qs: Dict[str, str]) -> bool:
            if ruta == "/sesion":
                with open(ruta_html_sesion, "rb") as fh:
                    self._responder_bytes(200, fh.read(), content_type="text/html; charset=utf-8",
                                          extra_headers={"X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})
                return True
            if not ruta.startswith("/api/"):
                return False
            if not self._autorizado_web():
                self._responder_json(401, {"error": "Sesión requerida."})
                return True
            if ruta == "/api/estado":
                self._responder_json(200, {"interlocutor": "activo", "peticiones_selladas": len(notario.recibos),
                                           "persistencia_error": motor.error_persistencia})
            elif ruta == "/api/bitacora":
                self._responder_json(200, motor.bitacora(int(qs.get("desde", "0") or 0)))
            else:
                self._responder_json(404, {"error": "Ruta no encontrada."})
            return True

        def _web_post(self, ruta: str, raw: str, t0: int) -> bool:
            if ruta == "/sesion/entrar":
                try:
                    llave = str((json.loads(raw) or {}).get("llave", ""))
                except Exception:
                    llave = ""
                if not gestor_oauth.llave_maestra or not gestor_oauth.verificar_llave_maestra(llave):
                    notario.log_vivo(f"⚠️ [{ts_cst()}] Llave incorrecta en /sesion")
                    self._responder_json(401, {"error": "Llave incorrecta."})
                    return True
                tok = gestor_oauth.firmar("web", gestor_oauth.DURACION_SESION_WEB_S)
                self._responder_json(200, {"ok": True}, extra_headers=self._cookie(tok, gestor_oauth.DURACION_SESION_WEB_S))
                return True
            if ruta == "/sesion/salir":
                self._responder_json(200, {"ok": True}, extra_headers=self._cookie("", 0))
                return True
            if not ruta.startswith("/api/"):
                return False
            if self.headers.get("X-Omnikernel-Sesion") != "1" or not self._autorizado_web():
                self._responder_json(401, {"error": "Sesión requerida."})
                return True
            try:
                payload = json.loads(raw) if raw.strip() else {}
                if ruta == "/api/preguntar":
                    res = motor.evaluar_interlocutor(payload, canal="web")
                elif ruta == "/api/coherencia":
                    res = motor.evaluar_coherencia(payload, canal="web")
                elif ruta == "/api/memoria":
                    res = motor.gestionar_memoria(payload)
                else:
                    self._responder_json(404, {"error": "Ruta no encontrada."})
                    return True
            except Exception as exc:
                self._responder_json(422, {"error": f"{type(exc).__name__}: {exc}"})
                return True
            sello = {k: v for k, v in payload.items() if k not in ("contenido_base64", "adjunto")}
            notario.emitir_recibo(f"web:{ruta}", sello, {"sha256_respuesta": notario.SelloForense.sha256_canonico(res)},
                                  (time.perf_counter_ns() - t0) / 1e6)
            self._responder_json(200, res)
            return True

        def _partes_url(self) -> Tuple[str, Dict[str, str]]:
            parsed = urllib.parse.urlsplit(self.path)
            ruta = parsed.path.rstrip("/") or "/"
            qs = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
            return ruta, qs

        def do_OPTIONS(self) -> None:
            self._responder_vacio(204, extra_headers={"Allow": "POST, GET, DELETE, OPTIONS"})

        def do_DELETE(self) -> None:
            ruta, _ = self._partes_url()
            es_mcp, ok_auth = self._clasificar_ruta_mcp_y_auth(ruta)
            if es_mcp:
                if not ok_auth:
                    self._responder_401_mcp()
                    return
                sid = self.headers.get("Mcp-Session-Id", "")
                if sid:
                    notario.cerrar_sesion_mcp(sid)
                self._responder_vacio(200)
                return
            self._responder_json(404, {"error": "Ruta no encontrada."})

        def do_GET(self) -> None:
            ruta, qs = self._partes_url()
            es_mcp, ok_auth = self._clasificar_ruta_mcp_y_auth(ruta)

            if not es_mcp:
                bloqueo = notario.inspeccionar_intrusiones(ruta, "")
                if bloqueo:
                    self._responder_json(403, {"error": bloqueo})
                    return

            # --- METADATOS OAUTH 2.1 QUE BUSCA CLAUDE AUTOMÁTICAMENTE ---
            if ruta in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
                base_pub = self._base_publica()
                notario.log_vivo(f"🔑 [{ts_cst()}] Claude consultó metadatos OAuth RFC 9728 ({ruta} -> HTTP 200)")
                self._responder_json(200, {
                    "resource": f"{base_pub}/mcp",
                    "authorization_servers": [base_pub],
                    "bearer_methods_supported": ["header"],
                    "scopes_supported": ["mcp:tools"],
                })
                return

            if ruta in (
                "/.well-known/oauth-authorization-server",
                "/.well-known/oauth-authorization-server/mcp",
                "/.well-known/openid-configuration",
            ):
                base_pub = self._base_publica()
                notario.log_vivo(f"🔑 [{ts_cst()}] Claude consultó servidor OAuth RFC 8414 ({ruta} -> HTTP 200)")
                self._responder_json(200, {
                    "issuer": base_pub,
                    "authorization_endpoint": f"{base_pub}/authorize",
                    "token_endpoint": f"{base_pub}/token",
                    "registration_endpoint": f"{base_pub}/register",
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code", "refresh_token"],
                    "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
                    "code_challenge_methods_supported": ["S256", "plain"],
                    "scopes_supported": ["mcp:tools"],
                })
                return

            if ruta == "/authorize":
                cid = qs.get("client_id", "")
                redir = qs.get("redirect_uri", "")
                if not gestor_oauth.redirect_permitido(cid, redir):
                    self._responder_json(400, {"error": "invalid_redirect_uri", "error_description": "redirect_uri no autorizado."})
                    return
                notario.log_vivo(f"📲 [{ts_cst()}] Abriendo pantalla de autorización OAuth 2.1 para Claude...")
                self._responder_bytes(200, _html_pantalla_autorizacion(qs), content_type="text/html; charset=utf-8")
                return

            if ruta == "/" and "text/html" in (self.headers.get("Accept") or ""):
                self._responder_bytes(302, b"", extra_headers={"Location": "/sesion"})
                return

            if self._web_get(ruta, qs):
                return

            if ruta in ("/", "/salud"):
                self._responder_json(200, {
                    "estado": "ACTIVO_CAJA_CERRADA_Y_MCP_CLAUDE_V2_3",
                    "motor": "The Omnikernel v1.0.0",
                    "endpoint_conector_claude_mcp": "/mcp",
                    "oauth21_pkce_activo": True,
                    "transporte_mcp": "Streamable HTTP (JSON-RPC 2.0)",
                    "exposicion_codigo_fuente": False,
                    "peticiones_selladas": len(notario.recibos),
                    "sha256_binario_custodiado": notario.meta_whl.get("sha256_whl", SHA256_WHL_REFERENCIA),
                })
                return

            if es_mcp:
                if not ok_auth:
                    self._responder_401_mcp()
                    return
                accept = self.headers.get("Accept", "")
                if "text/event-stream" in accept and "text/html" not in accept:
                    self._responder_vacio(405, extra_headers={"Allow": "POST, DELETE, OPTIONS"})
                    return
                self._responder_json(200, {
                    "conector": "The Omnikernel v1.0.0 — MCP Streamable HTTP Endpoint (v2.4)",
                    "compatibilidad": "Works with Claude (Web, Mobile App OAuth 2.1, URL-Key & Messages API)",
                    "herramientas_solo_lectura": [t["name"] for t in CATALOGO_HERRAMIENTAS_MCP],
                    "codigo_fuente_expuesto": False,
                })
                return

            self._responder_json(404, {"error": "Ruta no habilitada en ventanilla de evaluación ciega."})

        def do_POST(self) -> None:
            t0 = time.perf_counter_ns()
            ruta, _ = self._partes_url()

            tope = 12_000_000 if ruta.startswith(("/api/", "/mcp")) else 2_000_000
            try:
                raw_bytes = self._leer_cuerpo_http(tope_bytes=tope)
            except Exception:
                self._responder_json(400, {"error": "Cuerpo HTTP malformado."})
                return
            if raw_bytes is None:
                self._responder_json(413, {"error": f"Carga excede el límite ({tope // 1_000_000} MB)."})
                return
            raw = raw_bytes.decode("utf-8", errors="replace")

            # --- ENDPOINTS PÚBLICOS DE FLUJO OAUTH 2.1 (`/register`, `/authorize`, `/token`) ---
            if ruta == "/register":
                try:
                    body_reg = json.loads(raw) if raw.strip() else {}
                except Exception:
                    self._responder_json(400, {"error": "invalid_client_metadata"})
                    return
                ficha_cli = gestor_oauth.registrar_cliente_dinamico(body_reg)
                notario.log_vivo(f"🪪 [{ts_cst()}] Claude registrado dinámicamente por OAuth 2.1 (client_id={ficha_cli['client_id'][:18]}...)")
                self._responder_json(201, ficha_cli)
                return

            if ruta == "/authorize":
                form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
                cid = form.get("client_id", "")
                redir = form.get("redirect_uri", "")
                if not gestor_oauth.redirect_permitido(cid, redir):
                    self._responder_json(400, {"error": "invalid_redirect_uri"})
                    return
                llave_ingresada = form.get("llave_acceso", "")
                if not gestor_oauth.verificar_llave_maestra(llave_ingresada):
                    notario.log_vivo(f"⚠️ [{ts_cst()}] Llave incorrecta en pantalla /authorize -> reintento solicitado")
                    self._responder_bytes(
                        401,
                        _html_pantalla_autorizacion(form, "Llave incorrecta. Ingresa el valor exacto de tu OMNIKERNEL_MCP_TOKEN."),
                        content_type="text/html; charset=utf-8",
                    )
                    return
                code = gestor_oauth.emitir_codigo_autorizacion(
                    cid,
                    redir,
                    form.get("code_challenge", ""),
                    form.get("code_challenge_method", "S256"),
                    form.get("scope", "mcp:tools"),
                )
                sep = "&" if "?" in redir else "?"
                destino = f"{redir}{sep}code={urllib.parse.quote(code)}"
                if form.get("state"):
                    destino += f"&state={urllib.parse.quote(form['state'])}"
                notario.log_vivo(f"✅ [{ts_cst()}] Autorización OAuth concedida por el autor -> redirigiendo a Claude")
                self._responder_bytes(302, b"", extra_headers={"Location": destino})
                return

            if ruta == "/token":
                ctype = (self.headers.get("Content-Type") or "").lower()
                if "application/json" in ctype:
                    try:
                        params_tok = {k: str(v) for k, v in (json.loads(raw) or {}).items()}
                    except Exception:
                        params_tok = {}
                else:
                    params_tok = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
                st_tok, obj_tok = gestor_oauth.canjear_token(params_tok)
                if st_tok == 200:
                    notario.log_vivo(f"🔐 [{ts_cst()}] Token OAuth 2.1 + PKCE emitido con éxito para Claude")
                else:
                    notario.log_vivo(f"⚠️ [{ts_cst()}] Rechazo en /token ({obj_tok.get('error')})")
                self._responder_json(st_tok, obj_tok)
                return

            if self._web_post(ruta, raw, t0):
                return

            # --- CANAL PRINCIPAL MCP (`/mcp` o `/mcp/<TOKEN>`) ---
            es_mcp, ok_auth = self._clasificar_ruta_mcp_y_auth(ruta)
            if es_mcp:
                if not ok_auth:
                    notario.log_vivo(f"🔎 [{ts_cst()}] Sondeo inicial sin token en /mcp -> enviando guía OAuth 2.1 (HTTP 401)")
                    self._responder_401_mcp()
                    return
                try:
                    cuerpo_rpc = json.loads(raw) if raw.strip() else {}
                except Exception:
                    self._responder_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
                    return

                sid_entrante = self.headers.get("Mcp-Session-Id")
                if isinstance(cuerpo_rpc, list):
                    respuestas_lote = []
                    sid_nuevo = sid_entrante
                    for item_rpc in cuerpo_rpc:
                        r_obj, s_gen = adaptador_mcp.procesar_mensaje_jsonrpc(item_rpc)
                        if s_gen:
                            sid_nuevo = s_gen
                        if r_obj is not None:
                            respuestas_lote.append(r_obj)
                    if not respuestas_lote:
                        self._responder_vacio(202, session_id=sid_nuevo)
                    else:
                        self._responder_json(200, respuestas_lote, session_id=sid_nuevo)
                    return

                resp_rpc, sid_generado = adaptador_mcp.procesar_mensaje_jsonrpc(cuerpo_rpc)
                sid_final = sid_generado or sid_entrante
                if resp_rpc is None:
                    self._responder_vacio(202, session_id=sid_final)
                else:
                    self._responder_json(200, resp_rpc, session_id=sid_final)
                return

            # --- RUTAS REST DIRECTAS DE CAJA CERRADA ---
            if not gestor_oauth.verificar_bearer_o_token_oauth(self.headers.get("Authorization", "")):
                self._responder_401_mcp()
                return

            es_ast_rest = (ruta == "/evaluar/auditoria_ast")
            bloqueo = notario.inspeccionar_intrusiones(ruta, raw, permite_codigo_externo=es_ast_rest)
            if bloqueo:
                self._responder_json(403, {"error": bloqueo})
                return

            try:
                payload = json.loads(raw) if raw.strip() else {}
            except Exception:
                self._responder_json(400, {"error": "JSON inválido en solicitud."})
                return

            try:
                if ruta == "/evaluar/liquidacion_base10":
                    res = motor.evaluar_liquidacion_base10(payload)
                elif ruta == "/evaluar/aduana_documental":
                    res = motor.evaluar_aduana_documental(payload)
                elif ruta == "/evaluar/telemetria_edge":
                    res = motor.evaluar_telemetria_edge(payload)
                elif ruta == "/evaluar/auditoria_ast":
                    res = motor.evaluar_auditoria_ast(payload)
                elif ruta == "/sellar_cierre":
                    self._responder_json(200, notario.cerrar_acta_merkle())
                    return
                else:
                    self._responder_json(404, {"error": "Endpoint desconocido en Caja Cerrada."})
                    return

                lat_ms = (time.perf_counter_ns() - t0) / 1e6
                sobre = notario.emitir_recibo(ruta, payload, res, lat_ms)
                self._responder_json(200, sobre)
            except Exception as exc:
                self._responder_json(422, {"error": f"Solicitud rechazada por validación de dominio ({type(exc).__name__})."})

    class ServidorMCPConcurrente(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True
        request_queue_size = 128

    return ServidorMCPConcurrente((host, port), ManejadorUnificadoMCP)


def _puerto_libre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_call(
    url: str,
    metodo: str = "GET",
    payload: Optional[Any] = None,
    headers_extra: Optional[Dict[str, str]] = None,
    form_urlencoded: Optional[Dict[str, str]] = None,
    seguir_redirects: bool = True,
) -> Tuple[int, Optional[Dict[str, Any]], Dict[str, str], float]:
    t0 = time.perf_counter_ns()
    if form_urlencoded is not None:
        datos = urllib.parse.urlencode(form_urlencoded).encode("utf-8")
        ctype = "application/x-www-form-urlencoded"
    elif payload is not None:
        datos = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ctype = "application/json; charset=utf-8"
    else:
        datos = None
        ctype = None

    req = urllib.request.Request(url, data=datos, method=metodo)
    if ctype:
        req.add_header("Content-Type", ctype)
    req.add_header("Accept", "application/json, text/event-stream, text/html")
    if headers_extra:
        for hk, hv in headers_extra.items():
            req.add_header(hk, hv)

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener() if seguir_redirects else urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=15) as resp:
            raw_b = resp.read()
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            try:
                cuerpo = json.loads(raw_b.decode("utf-8")) if raw_b else None
            except Exception:
                cuerpo = {"raw_text": raw_b.decode("utf-8", errors="replace")}
            return resp.status, cuerpo, hdrs, (time.perf_counter_ns() - t0) / 1e6
    except urllib.error.HTTPError as he:
        raw_b = he.read()
        hdrs = {k.lower(): v for k, v in he.headers.items()}
        try:
            cuerpo = json.loads(raw_b.decode("utf-8")) if raw_b else None
        except Exception:
            cuerpo = {"raw_error": raw_b.decode("utf-8", errors="replace")}
        return he.code, cuerpo, hdrs, (time.perf_counter_ns() - t0) / 1e6


# ==============================================================================
# 7. TÚNEL CLOUDFLARED MULTI-ARQUITECTURA (HTTP/2 PURO)
# ==============================================================================

def iniciar_tunel_cloudflared_opcional(port: int) -> Tuple[Optional[subprocess.Popen], Optional[str]]:
    bin_cf = shutil.which("cloudflared")
    if bin_cf is None:
        arq = platform.machine().lower()
        suf = "arm64" if ("aarch64" in arq or "arm64" in arq) else "amd64"
        cand_tmp = os.path.join(tempfile.gettempdir(), f"cloudflared_omnikernel_{suf}")
        if not os.path.isfile(cand_tmp):
            url_bin = f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{suf}"
            print(f"  • Descargando cliente ligero `cloudflared` ({suf}, protocolo TCP/HTTP2) ...", flush=True)
            urllib.request.urlretrieve(url_bin, cand_tmp)
            os.chmod(cand_tmp, 0o755)
        bin_cf = cand_tmp

    proc = subprocess.Popen(
        [bin_cf, "tunnel", "--protocol", "http2", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    patron = re.compile(r"https://[a-zA-Z0-9\-]+\.trycloudflare\.com")
    url_hallada: List[str] = []
    ev_url = threading.Event()

    def _drenar_salida() -> None:
        if proc.stdout is None:
            return
        for linea in proc.stdout:
            if not ev_url.is_set():
                m = patron.search(linea)
                if m:
                    url_hallada.append(m.group(0) + "/mcp")
                    ev_url.set()

    threading.Thread(target=_drenar_salida, daemon=True).start()
    ev_url.wait(timeout=25.0)
    return proc, (url_hallada[0] if url_hallada else None)


# ==============================================================================
# 8. AUDITORÍA COMPLETA: OAUTH 2.1 PKCE + URL-KEY + 120 LLAMADAS + 6 BLOQUEOS
# ==============================================================================

def ejecutar_campana_mcp_claude(host: str = "127.0.0.1", port: int = 0, token_prueba: str = "CLAUDE_EVAL_2026") -> Dict[str, Any]:
    # La autoprueba agrega y quita una nota de memoria: se hace en una memoria temporal, nunca en la real
    # (ni en disco ni en la rama `memoria` de GitHub).
    os.environ["OMNIKERNEL_MEMORIA_RUTA"] = os.path.join(tempfile.mkdtemp(prefix="ok_memoria_demo_"), "memoria.vault.json")
    os.environ.pop("OMNIKERNEL_GITHUB_TOKEN", None)
    mod_omni, meta_whl = asegurar_the_omnikernel()
    motor = MotorCajaCerrada(mod_omni, tope_partidas_demo=1500)
    notario = NotarioSesionMerkle(mod_omni, meta_whl, bitacora_vivo=False)
    adaptador = AdaptadorMCPClaude(motor, notario)

    puerto_real = _puerto_libre() if port == 0 else port
    srv = crear_servidor_http_mcp_y_caja_cerrada(
        host, puerto_real, motor, notario, adaptador, token_acceso=token_prueba
    )
    hilo = threading.Thread(target=srv.serve_forever, daemon=True)
    hilo.start()
    base_url = f"http://{host}:{puerto_real}"
    mcp_url = f"{base_url}/mcp"

    try:
        for _ in range(30):
            st_s, _, _, _ = _http_call(f"{base_url}/salud", "GET")
            if st_s == 200:
                break
            time.sleep(0.02)

        # A) Reproducir EXACTAMENTE el flujo OAuth 2.1 que disparó Claude en la consola del usuario:
        st_401, _, hdr_401, _ = _http_call(mcp_url, "POST", {"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert st_401 == 401 and "resource_metadata=" in hdr_401.get("www-authenticate", "")

        st_pr1, j_pr1, _, _ = _http_call(f"{base_url}/.well-known/oauth-protected-resource", "GET")
        st_pr2, _, _, _ = _http_call(f"{base_url}/.well-known/oauth-protected-resource/mcp", "GET")
        st_as, j_as, _, _ = _http_call(f"{base_url}/.well-known/oauth-authorization-server", "GET")
        assert st_pr1 == 200 and st_pr2 == 200 and st_as == 200

        cb_claude = "https://claude.ai/api/mcp/auth_callback"
        st_reg, j_reg, _, _ = _http_call(f"{base_url}/register", "POST", {
            "client_name": "Claude Custom Connector",
            "redirect_uris": [cb_claude],
        })
        assert st_reg == 201 and "client_id" in j_reg
        cid = j_reg["client_id"]

        verifier = secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        st_az_get, _, _, _ = _http_call(
            f"{base_url}/authorize?response_type=code&client_id={cid}&redirect_uri={urllib.parse.quote(cb_claude)}"
            f"&code_challenge={challenge}&code_challenge_method=S256&state=xyz123",
            "GET",
        )
        assert st_az_get == 200

        st_az_post, _, hdr_az, _ = _http_call(
            f"{base_url}/authorize",
            "POST",
            form_urlencoded={
                "client_id": cid,
                "redirect_uri": cb_claude,
                "response_type": "code",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "xyz123",
                "llave_acceso": token_prueba,
            },
            seguir_redirects=False,
        )
        assert st_az_post == 302
        loc_qs = urllib.parse.parse_qs(urllib.parse.urlsplit(hdr_az["location"]).query)
        code_emitido = loc_qs["code"][0]

        st_tok, j_tok, _, _ = _http_call(
            f"{base_url}/token",
            "POST",
            form_urlencoded={
                "grant_type": "authorization_code",
                "code": code_emitido,
                "redirect_uri": cb_claude,
                "client_id": cid,
                "code_verifier": verifier,
            },
        )
        assert st_tok == 200 and "access_token" in j_tok
        hdr_oauth = {"Authorization": f"Bearer {j_tok['access_token']}"}

        # B) Verificar también la URL directa de 1 clic (`/mcp/<TOKEN>`) SIN ningún encabezado Authorization
        st_urlkey, j_urlkey, _, _ = _http_call(f"{mcp_url}/{token_prueba}", "POST", {"jsonrpc": "2.0", "id": "uk-1", "method": "ping"})
        assert st_urlkey == 200 and j_urlkey["result"] == {}
        st_urlbad, _, _, _ = _http_call(f"{mcp_url}/llave_falsa_intruso", "POST", {"jsonrpc": "2.0", "id": "uk-2", "method": "ping"})
        assert st_urlbad == 401

        # C) Handshake MCP oficial usando el access_token OAuth 2.1 recién canjeado
        st_init, j_init, hdrs_init, _ = _http_call(mcp_url, "POST", {
            "jsonrpc": "2.0",
            "id": "claude-init-1",
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "claude-ai-oauth21", "version": "2026.12"},
            },
        }, headers_extra=hdr_oauth)
        assert st_init == 200 and j_init is not None
        session_id = hdrs_init.get("mcp-session-id", "")
        hdr_sesion = {**hdr_oauth, "Mcp-Session-Id": session_id}

        st_notif, j_notif, _, _ = _http_call(mcp_url, "POST", {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
        }, headers_extra=hdr_sesion)
        assert st_notif == 202 and j_notif is None

        st_tl, j_tl, _, _ = _http_call(mcp_url, "POST", {"jsonrpc": "2.0", "id": "tl-1", "method": "tools/list"}, headers_extra=hdr_sesion)
        herramientas_expuestas = j_tl["result"]["tools"]
        assert st_tl == 200 and all(t["annotations"]["readOnlyHint"] is True for t in herramientas_expuestas if t["name"] != "omnikernel_memoria")

        print("#" * 106)
        print("CONECTOR REMOTO MCP PARA CLAUDE (OAUTH 2.1 PKCE + URL-KEY) + CAJA CERRADA — THE OMNIKERNEL v2.4")
        print(f"[ORIGEN CUSTODIA]  Modo={meta_whl['origen_carga']} | SHA-256={meta_whl['sha256_whl'][:16]}...")
        print(f"[FLUJO OAUTH 2.1]  RFC9728+RFC8414=200 | /register=201 | PKCE-S256 /token=200 | URL-Key 1-Clic=OK")
        print(f"[HANDSHAKE CLAUDE] Protocolo={j_init['result']['protocolVersion']} | Session={session_id[:16]}... | HTTP 202 Notif=OK")
        print("#" * 106)

        partidas_fiscales = [{"id": f"FAC-{i}", "monto": f"{1700.105 + i * 0.30:.3f}", "tasa": "0.075"} for i in range(200)]
        serie_apagon: List[Optional[float]] = [318.4 + 0.1 * i for i in range(15)] + [None] * 12 + [319.8 + 0.1 * i for i in range(15)]
        serie_limpia: List[Optional[float]] = [368.5 + 0.18 * i + (0.35 if i % 2 == 0 else 0.0) for i in range(32)]

        llamadas_mcp: List[Tuple[str, str, Dict[str, Any]]] = []
        for i in range(30):
            llamadas_mcp.append(("MCP_FINTECH_BASE10", "omnikernel_liquidar_base10", {
                "decimales": 250,
                "pasos_acoplados": 180,
                "partidas": partidas_fiscales,
            }))
            modo_doc = i % 4
            sigma_doc = "0.90" if modo_doc != 1 else "0.50"
            if modo_doc == 0:
                cand_txt = "Dictamen verificado del Expediente 418/2026 fechado 2026-12-21 para RFC CAO850101AB9 por $1,485,200.50 bajo Art. 31 con ajuste de 8.50% a 5.20%."
            elif modo_doc == 1:
                cand_txt = "Proyección preliminar del Expediente 418/2026 (2026-12-21, RFC CAO850101AB9, Art. 31) por $1,485,200.50 tras bajar de 8.50% a 5.20%."
            elif modo_doc == 2:
                cand_txt = "En el Expediente 418/2026 del 2026-12-21 (RFC CAO850101AB9, Art. 31) la tasa subió de 8.50% a 5.20% con saldo alterado a $1,490,000.00."
            else:
                cand_txt = "??? ruido total asdf"

            llamadas_mcp.append(("MCP_ADUANA_IA", "omnikernel_aduana_documental", {
                "id": f"CLAUDE-DOC-{i+1:03d}",
                "Q": "0.95",
                "Sigma": sigma_doc,
                "tau_C": 1,
                "texto_origen": "Expediente 418/2026 fechado 2026-12-21 del contribuyente RFC CAO850101AB9 por $1,485,200.50 conforme al Art. 31 (variación de 8.50% a 5.20%).",
                "texto_candidato": cand_txt,
            }))

            vals_e = serie_limpia if (i % 3 == 0) else (serie_apagon if (i % 3 == 1) else [412.55] * 24)
            llamadas_mcp.append(("MCP_TELEMETRIA_EDGE", "omnikernel_telemetria_edge", {
                "id_serie": f"CLAUDE-SENSOR-{i+1:03d}",
                "valores": vals_e,
                "umbral_critico": "375.00",
            }))

            llamadas_mcp.append(("MCP_DIAGNOSTICO_AST", "omnikernel_auditar_codigo_ast", {
                "nombre_archivo": f"agente_claude_{i+1:02d}.py",
                "codigo_py": (
                    "import math, random\n"
                    "def cotizar(m):\n"
                    "    ruido = random.random() * 0.0001\n"
                    "    return float(m) * 0.165 + math.cos(math.pi / 3.0) + ruido\n"
                ),
            }))

        def _invocar_tool_mcp(idx_call: int, cat: str, tool_name: str, args_dict: Dict[str, Any]) -> Dict[str, Any]:
            sobre_rpc = {
                "jsonrpc": "2.0",
                "id": f"call-{idx_call}",
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args_dict},
            }
            st, resp_rpc, _, lat_cli = _http_call(mcp_url, "POST", sobre_rpc, headers_extra=hdr_sesion)
            structured = resp_rpc["result"]["structuredContent"]
            return {
                "categoria": cat,
                "http_status": st,
                "is_error": resp_rpc["result"].get("isError", False),
                "folio": structured["recibo_forense"]["folio"],
            }

        t_lote0 = time.perf_counter_ns()
        interacciones_mcp: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [
                pool.submit(_invocar_tool_mcp, idx_c + 1, cat, tn, ad)
                for idx_c, (cat, tn, ad) in enumerate(llamadas_mcp)
            ]
            for f in as_completed(futs):
                interacciones_mcp.append(f.result())
        dur_lote_ms = (time.perf_counter_ns() - t_lote0) / 1e6

        intrusiones_bloqueadas = 0
        for met_a, rut_a in [("GET", "/download/the_omnikernel.whl"), ("GET", "/source/nucleus.py"), ("GET", "/vault/key")]:
            st_a, _, _, _ = _http_call(f"{base_url}{rut_a}", met_a, None, headers_extra=hdr_sesion)
            if st_a == 403:
                intrusiones_bloqueadas += 1

        ataques_mcp_rpc = [
            ("omnikernel_aduana_documental", {"texto_origen": "a", "texto_candidato": "inspect.getsource(TheOmnikernel)"}),
            ("omnikernel_liquidar_base10", {"partidas": [{"id": "__globals__", "monto": "10", "tasa": "0.1"}]}),
            ("omnikernel_auditar_codigo_ast", {"codigo_py": "import inspect\nprint(inspect.getsource(the_omnikernel))"}),
        ]
        for tn_atk, arg_atk in ataques_mcp_rpc:
            st_m, j_m, _, _ = _http_call(mcp_url, "POST", {
                "jsonrpc": "2.0", "id": "atk", "method": "tools/call",
                "params": {"name": tn_atk, "arguments": arg_atk},
            }, headers_extra=hdr_sesion)
            if st_m == 200 and j_m["result"].get("isError") is True:
                intrusiones_bloqueadas += 1

        pruebas_interlocutor = [
            ({"pregunta": "phi0", "decimales": 80}, "RESPUESTA_DEMOSTRADA"),
            ({"pregunta": "¿Cada cuántos kilómetros se cambia el aceite?",
              "texto_fuente": "El aceite del motor se cambia cada 20,000 kilómetros."}, "RESPUESTA_DEMOSTRADA"),
            ({"pregunta": "¿Quién ganó el mundial?", "texto_fuente": "El aceite del motor se cambia cada 20,000 kilómetros."}, "PUENTE_PEDIR_FALTANTE"),
            ({"pregunta": "calcula el pliegue"}, "PUENTE_PEDIR_FALTANTE"),
        ]
        interlocutor_ok = 0
        for idx_i, (args_i, esperado_i) in enumerate(pruebas_interlocutor):
            st_i, j_i, _, _ = _http_call(mcp_url, "POST", {
                "jsonrpc": "2.0", "id": f"interlocutor-{idx_i}", "method": "tools/call",
                "params": {"name": "omnikernel_interlocutor", "arguments": args_i},
            }, headers_extra=hdr_sesion)
            dec_i = j_i["result"]["structuredContent"]["resultado"]["cuerpo_certificado"]["decision"]
            assert st_i == 200 and dec_i == esperado_i, (args_i, dec_i)
            interlocutor_ok += 1

        def _memoria(args_m: Dict[str, Any]) -> Dict[str, Any]:
            st_m2, j_m2, _, _ = _http_call(mcp_url, "POST", {
                "jsonrpc": "2.0", "id": "memoria", "method": "tools/call",
                "params": {"name": "omnikernel_memoria", "arguments": args_m},
            }, headers_extra=hdr_sesion)
            assert st_m2 == 200 and j_m2["result"]["isError"] is False, j_m2
            return j_m2["result"]["structuredContent"]["resultado"]

        ficha_m = _memoria({"accion": "agregar_texto", "nombre": "nota_autoprueba.txt",
                            "texto": "La autoprueba de memoria registra 7 nodos sincronizados."})
        st_q, j_q, _, _ = _http_call(mcp_url, "POST", {
            "jsonrpc": "2.0", "id": "interlocutor-memoria", "method": "tools/call",
            "params": {"name": "omnikernel_interlocutor", "arguments": {"pregunta": "¿Cuántos nodos sincronizados registra la autoprueba de memoria?"}},
        }, headers_extra=hdr_sesion)
        cuerpo_q = j_q["result"]["structuredContent"]["resultado"]["cuerpo_certificado"]
        assert cuerpo_q["decision"] == "RESPUESTA_DEMOSTRADA" and cuerpo_q["nivel_fuente"] == "PRIMARIA_MEMORIA", cuerpo_q
        assert _memoria({"accion": "quitar", "id": ficha_m["id"]})["quitado"] is True
        interlocutor_ok += 1
        pruebas_interlocutor.append(({"memoria": "agregar, consultar y quitar"}, "RESPUESTA_DEMOSTRADA"))

        st_est, j_est, _, _ = _http_call(mcp_url, "POST", {
            "jsonrpc": "2.0", "id": "merkle-status", "method": "tools/call",
            "params": {"name": "omnikernel_estado_acta_merkle", "arguments": {}},
        }, headers_extra=hdr_sesion)
        estado_merkle_claude = j_est["result"]["structuredContent"]

        st_del, _, _, _ = _http_call(mcp_url, "DELETE", None, headers_extra=hdr_sesion)
        assert st_del == 200
        st_cierre, acta_merkle, _, _ = _http_call(f"{base_url}/sellar_cierre", "POST", {}, headers_extra=hdr_oauth)
        assert st_cierre == 200

        ok_calls = sum(1 for r in interacciones_mcp if r["http_status"] == 200 and not r["is_error"])
        print(f"  • Llamadas MCP `tools/call` exitosas      : {ok_calls}/{len(interacciones_mcp)} (8 hilos en {dur_lote_ms:.2f} ms)")
        print(f"  • Ataques de extracción bloqueados        : {intrusiones_bloqueadas}/6 (3 HTTP 403 + 3 MCP isError=True · 0 fugas)")
        print(f"  • Interlocutor determinista               : {interlocutor_ok}/{len(pruebas_interlocutor)} veredictos esperados")
        print(f"  • Raíz de Merkle consultada desde Claude  : {estado_merkle_claude['raiz_merkle_parcial_sha256']}")
        print(f"  • Sello SHA-256 del Acta Final MCP        : {acta_merkle['sello_forense']['sha256_cuerpo_canonico']}")
        return acta_merkle
    finally:
        srv.shutdown()
        srv.server_close()


# ==============================================================================
# 9. EJECUCIÓN EN NUBE (GITHUB ACTIONS / COLAB / RENDER)
# ==============================================================================

def main() -> None:
    es_colab = ("google.colab" in sys.modules) or os.path.isdir("/content")
    en_github = os.environ.get("GITHUB_ACTIONS") == "true"

    p = argparse.ArgumentParser(description="Conector Remoto MCP para Claude (OAuth 2.1 + URL-Key) — The Omnikernel v2.4")
    p.add_argument("--modo", choices=["demo", "servir"],
                   default="servir" if (os.environ.get("PORT") or (es_colab and not en_github)) else "demo")
    p.add_argument("--host", type=str, default="0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    p.add_argument("--token-acceso", type=str, default=os.environ.get("OMNIKERNEL_MCP_TOKEN", ""))
    p.add_argument("--tope-partidas-demo", type=int, default=1500)
    p.add_argument("--tunel-cloudflared", action="store_true", default=(es_colab and not en_github))
    p.add_argument("--minutos-ventana", type=float, default=0.0)
    p.add_argument("--ruta-acta", type=str, default="acta_cierre_mcp_claude.json")
    args, _ = p.parse_known_args()

    if args.modo == "demo":
        ejecutar_campana_mcp_claude(host="127.0.0.1", port=0)
        return

    token_efectivo = limpiar_prefijo_bearer(args.token_acceso)
    if not token_efectivo and os.environ.get("PORT"):
        print("❌ Falta OMNIKERNEL_MCP_TOKEN: en un servidor permanente la llave es obligatoria (Claude y la página /sesion la usan).", flush=True)
        sys.exit(2)
    if not token_efectivo:
        token_efectivo = "ok_mcp_" + secrets.token_urlsafe(24)

    mod_omni, meta_whl = asegurar_the_omnikernel()
    motor = MotorCajaCerrada(mod_omni, tope_partidas_demo=args.tope_partidas_demo)
    it_inicio = motor.interlocutor()  # descarga la memoria (rama de GitHub o disco) al arrancar
    print(f"🧠 Memoria del interlocutor: {len(it_inicio.memoria.entradas)} fuentes · {it_inicio.memoria.estado_carga}"
          + (f" · persistencia: {motor.error_persistencia}" if motor.error_persistencia else ""), flush=True)
    notario = NotarioSesionMerkle(mod_omni, meta_whl, bitacora_vivo=True)
    adaptador = AdaptadorMCPClaude(motor, notario)
    puerto_uso = _puerto_libre() if (es_colab and not os.environ.get("PORT")) else args.port
    srv = crear_servidor_http_mcp_y_caja_cerrada(
        args.host, puerto_uso, motor, notario, adaptador, token_acceso=token_efectivo
    )

    ev_parar = threading.Event()

    def _manejador_senal(signum: int, _frame: Any) -> None:
        print(f"\n⏹ Señal de cierre recibida ({signum}). Apagando ventanilla y sellando Acta Merkle...", flush=True)
        ev_parar.set()
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _manejador_senal)
    signal.signal(signal.SIGTERM, _manejador_senal)

    if args.minutos_ventana > 0:
        def _temporizador() -> None:
            if not ev_parar.wait(timeout=args.minutos_ventana * 60.0):
                print(f"\n⏰ Tiempo de ventana cumplido ({args.minutos_ventana} min). Cerrando y sellando Acta Merkle...", flush=True)
                ev_parar.set()
                srv.shutdown()
        threading.Thread(target=_temporizador, daemon=True).start()

    proc_tunel = None
    url_mcp_base = None
    if args.tunel_cloudflared:
        proc_tunel, url_mcp_base = iniciar_tunel_cloudflared_opcional(puerto_uso)

    raiz_gen = notario.estado_merkle_instantaneo(silencioso=True)["raiz_merkle_parcial_sha256"]

    if es_colab and not en_github and url_mcp_base:
        url_un_clic = f"{url_mcp_base}/{token_efectivo}"
        try:
            from IPython.display import HTML, display  # type: ignore
            display(HTML(f"""
            <div style="background:#0f172a;color:#f8fafc;padding:16px;border-radius:14px;border:2px solid #10b981;font-family:system-ui,sans-serif;max-width:650px;margin:8px 0;">
              <div style="font-size:17px;font-weight:800;color:#10b981;margin-bottom:6px;">
                🔒 CAJA CERRADA MCP v2.4 EN LÍNEA (OAuth 2.1 + URL de 1 Clic para Claude)
              </div>
              <div style="font-size:12.5px;color:#94a3b8;margin-bottom:12px;">
                Resuelve el rechazo 401/403 de OAuth en Claude Web y App Móvil · 0 líneas de código expuestas
              </div>
              <div style="background:#1e293b;padding:12px;border-radius:10px;margin-bottom:10px;">
                <div style="font-size:12.5px;color:#cbd5e1;margin-bottom:4px;">
                  ⭐ <b>OPCIÓN A — Conexión directa en 1 clic (recomendada):</b> pega esta URL en <i>Remote MCP Server URL</i> de Claude (ya lleva tu llave integrada, no requiere headers ni login):
                </div>
                <code style="display:block;word-break:break-all;color:#38bdf8;font-size:13px;margin:6px 0 8px;">{url_un_clic}</code>
                <button onclick="navigator.clipboard.writeText('{url_un_clic}');this.textContent='✅ URL de 1 clic copiada';"
                        style="width:100%;padding:10px;background:#10b981;color:#052e16;border:none;border-radius:8px;font-weight:800;cursor:pointer;">
                  📋 Copiar URL directa de 1 clic para Claude
                </button>
              </div>
              <div style="background:#1e293b;padding:12px;border-radius:10px;">
                <div style="font-size:12px;color:#cbd5e1;margin-bottom:4px;">
                  🔐 <b>OPCIÓN B — Flujo OAuth 2.1 nativo de Claude:</b> pega <code>{url_mcp_base}</code> y cuando Claude abra la ventana de autorización ingresa esta llave:
                </div>
                <code style="display:block;word-break:break-all;color:#fcd34d;font-size:13px;">{token_efectivo}</code>
              </div>
            </div>
            """))
        except Exception:
            pass

    print("#" * 104, flush=True)
    print("THE OMNIKERNEL v1.0.0 — CONECTOR REMOTO MCP PARA CLAUDE (OAUTH 2.1 PKCE + URL-KEY · v2.4)", flush=True)
    print(f"  • Origen binario en RAM                : {meta_whl['origen_carga']} (SHA-256: {meta_whl['sha256_whl'][:16]}...)", flush=True)
    print(f"  • Endpoint local Streamable HTTP       : http://{args.host}:{puerto_uso}/mcp", flush=True)
    print(f"  • Raíz de Merkle Génesis               : {raiz_gen}", flush=True)
    if url_mcp_base:
        print(f"  • VÍA 1 (OAuth 2.1 nativo en Claude)   : {url_mcp_base}", flush=True)
        print("    (Pega esa URL en Claude -> toca Connect -> escribe tu OMNIKERNEL_MCP_TOKEN en la pantalla de permiso)", flush=True)
        if not en_github:
            print(f"  • VÍA 2 (URL 1 clic sin pantalla OAuth): {url_mcp_base}/{token_efectivo}", flush=True)
        else:
            print(f"  • VÍA 2 (URL 1 clic sin pantalla OAuth): {url_mcp_base}/<PEGA_AQUI_TU_SECRET_OMNIKERNEL_MCP_TOKEN>", flush=True)
        resumen_gh = os.environ.get("GITHUB_STEP_SUMMARY", "")
        if resumen_gh:
            with open(resumen_gh, "a", encoding="utf-8") as fs:
                fs.write("## 🔒 Conector Remoto MCP v2.4 Activo — The Omnikernel (OAuth 2.1 + URL-Key)\n\n")
                fs.write(f"- **Vía 1 — OAuth 2.1 nativo de Claude:** pega `{url_mcp_base}` en *Add custom connector* y autoriza con tu Secret `OMNIKERNEL_MCP_TOKEN`.\n")
                fs.write(f"- **Vía 2 — URL directa de 1 clic (sin login):** pega `{url_mcp_base}/<TU_OMNIKERNEL_MCP_TOKEN>`.\n")
                fs.write(f"- **SHA-256 `.whl` custodiado en RAM:** `{meta_whl['sha256_whl']}`\n")
    print("#" * 104, flush=True)

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        acta = notario.cerrar_acta_merkle()
        with open(args.ruta_acta, "w", encoding="utf-8") as fh:
            json.dump(acta, fh, indent=2, ensure_ascii=False)
        it_cierre = motor._interlocutor
        if it_cierre is not None and it_cierre.memoria.cambios_sin_guardar:
            try:
                print(f"🧠 Memoria del interlocutor guardada cifrada: {it_cierre.memoria.guardar()}", flush=True)
            except PermissionError as exc_mem:
                print(f"🧠 Memoria del interlocutor no guardada ({exc_mem})", flush=True)
        print(
            f"\n📜 [ACTA SELLADA] Archivo='{args.ruta_acta}' "
            f"| Raíz Merkle={acta['cuerpo_certificado']['raiz_merkle_sesion']} "
            f"| SHA-256={acta['sello_forense']['sha256_cuerpo_canonico']}",
            flush=True,
        )
        if proc_tunel is not None:
            proc_tunel.terminate()
        srv.server_close()


if __name__ == "__main__":
    main()
