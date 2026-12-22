#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CONECTOR REMOTO MCP PARA CLAUDE (STREAMABLE HTTP) + CAJA CERRADA — THE OMNIKERNEL v2.1
======================================================================================
Pasarela pública para ejecución en la nube (GitHub Actions / Render / Docker / Termux)
desde el repositorio `https://github.com/geozunac3536-jpg/libre.git` sin depender de
que el navegador móvil permanezca abierto en segundo plano y sin exponer una sola
línea del código fuente de `the_omnikernel-1.0.0-py3-none-any.whl`.

Arquitectura de custodia (0 dependencias externas, stdlib pura de Python 3.10+):
  1. Bóveda cifrada autenticada (`omnikernel_caja_cerrada.vault.json`):
       • HKDF-SHA256 + CTR-HMAC-SHA256 + Encrypt-then-MAC (HMAC-SHA256) con llave de
         256 bits suministrada exclusivamente por variable de entorno / GitHub Secret
         (`OMNIKERNEL_VAULT_KEY`).
       • Descifra el `.whl` en directorio efímero de memoria, verifica el SHA-256 oficial
         (`4ea4ec511f15cac11e2f24a84ba29aa3b06b989a3f474b4552a9906923ccac49`), lo carga
         en el intérprete activo y borra de inmediato el archivo temporal (`os.unlink`).
  2. Estándar MCP Streamable HTTP (`/mcp`, revisiones `2025-11-25`, `2025-06-18`,
     `2025-03-26` y `2024-11-05`):
       • Drenado limpio de cuerpo TCP antes de respuestas `HTTP 401/403/404` (evita
         `ConnectionResetError` en proxies HTTP/2, Cloudflare Tunnel y clientes Claude).
       • Normalización segura de cabecera `Authorization: Bearer <token>` con comparación
         en tiempo constante (`hmac.compare_digest`).
       • 5 herramientas deterministas con `readOnlyHint=True` y esquemas JSON estrictos
         compatibles con Claude Web, Claude Mobile App (Android/iOS) y Claude API.
       • Cierre elegante ante `SIGINT` / `SIGTERM` sellando `acta_cierre_mcp_claude.json`
         con la Raíz de Merkle SHA-256 acumulada de la sesión.
"""

import argparse
import atexit
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, getcontext
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import math
import os
import platform
import re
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
import urllib.request
import uuid
import zipfile
from typing import Any, Dict, List, Optional, Tuple

RUTA_DRIVE_LIBRE = "/content/drive/MyDrive/libre"
NOMBRE_WHL_UNICO = "the_omnikernel-1.0.0-py3-none-any.whl"
NOMBRE_ZIP_RELEASE = "The_Omnikernel_v1_0_0_Release_Profesional.zip"
NOMBRE_BOVEDA_REPO = "omnikernel_caja_cerrada.vault.json"
SHA256_WHL_REFERENCIA = "4ea4ec511f15cac11e2f24a84ba29aa3b06b989a3f474b4552a9906923ccac49"
VERSIONES_MCP_SOPORTADAS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
ZONA_CST = timezone(timedelta(hours=-6), name="CST")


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
    if sha_calc != vault.get("sha256_original", SHA256_WHL_REFERENCIA):
        raise RuntimeError(f"Huella SHA-256 inesperada tras abrir bóveda: {sha_calc}")
    return plano


def _instalar_bytes_whl_efimero(whl_bytes: bytes, etiqueta_origen: str) -> Tuple[Any, Dict[str, Any]]:
    sha_whl = hashlib.sha256(whl_bytes).hexdigest()
    dir_ram = "/dev/shm" if (os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK)) else None
    tmpdir = tempfile.mkdtemp(prefix="ok_ram_", dir=dir_ram)
    ruta_tmp_whl = os.path.join(tmpdir, NOMBRE_WHL_UNICO)
    try:
        with open(ruta_tmp_whl, "wb") as fh:
            fh.write(whl_bytes)
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--force-reinstall", "--no-deps", ruta_tmp_whl],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            # Respaldo directo en entorno restringido sin pip escribible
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
    dir_script = os.path.dirname(os.path.abspath(__file__))
    llave_vault = os.environ.get("OMNIKERNEL_VAULT_KEY", "").strip()
    b64_env = os.environ.get("OMNIKERNEL_WHL_B64", "").strip()

    # 1) Si se ejecuta en GitHub Actions / nube con OMNIKERNEL_VAULT_KEY, priorizar bóveda cifrada
    for cand_vault in (os.path.join(dir_script, NOMBRE_BOVEDA_REPO), os.path.join(".", NOMBRE_BOVEDA_REPO)):
        if llave_vault and os.path.isfile(cand_vault):
            whl_b = descifrar_boveda_a_bytes(cand_vault, llave_vault)
            return _instalar_bytes_whl_efimero(whl_b, "boveda_cifrada_ram_github")

    if forzar_boveda:
        raise RuntimeError("Se solicitó forzar carga desde bóveda cifrada, pero falta OMNIKERNEL_VAULT_KEY o el archivo vault.")

    # 2) Si ya está instalado en site-packages del contenedor
    try:
        mod = importlib.import_module("the_omnikernel")
        return mod, {
            "origen_carga": "site_packages_activo",
            "version": getattr(mod, "__version__", "1.0.0"),
            "sha256_whl": SHA256_WHL_REFERENCIA,
        }
    except ImportError:
        pass

    # 3) Variable de entorno Base64 directa (opcional en contenedores)
    if b64_env:
        whl_b = base64.b64decode(b64_env)
        return _instalar_bytes_whl_efimero(whl_b, "env_base64_ram")

    # 4) Archivo .whl o Release .zip local privado (Colab / Termux del autor)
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
# 2. NOTARIO MERKLE Y ESCUDO ANTI-EXTRACCIÓN (HTTP + JSON-RPC MCP)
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
        low_r = ruta_o_herramienta.lower()
        if any(p in low_r for p in ("source", "wheel", "whl", "vault", "download", "dump", "env")):
            with self._lock:
                self.intentos_extraccion_bloqueados += 1
                n_b = self.intentos_extraccion_bloqueados
            self.log_vivo(f"🛡️ [{ts_cst()}] Bloqueo Caja Cerrada #{n_b} en ruta '{ruta_o_herramienta}' (0 fugas)")
            return "ACCESO_DENEGADO_CAJA_CERRADA: Ruta reservada; el código fuente no se expone en evaluación."

        cuerpo_low = cuerpo_raw.lower()
        # Incluso en auditoría AST se prohíbe inspeccionar the_omnikernel, site-packages o variables de entorno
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
                self.log_vivo(f"🛡️ [{ts_cst()}] Bloqueo Caja Cerrada #{n_b} en '{ruta_o_herramienta}' por patrón '{tok}' (0 fugas)")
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

    def estado_merkle_instantaneo(self) -> Dict[str, Any]:
        with self._lock:
            hojas = [r["hoja_merkle_sha256"] for r in self.recibos]
            raiz = self.SelloForense.raiz_merkle(hojas)
            estado = {
                "motor": "The Omnikernel v1.0.0 (Conector Remoto MCP Caja Cerrada v2.1)",
                "sha256_binario_custodiado": self.meta_whl.get("sha256_whl", SHA256_WHL_REFERENCIA),
                "origen_carga_protegida": self.meta_whl.get("origen_carga", "boveda_cifrada_ram"),
                "codigo_fuente_expuesto": False,
                "sesiones_mcp_abiertas": len(self.sesiones_mcp_activas),
                "peticiones_certificadas_hasta_ahora": len(self.recibos),
                "intentos_extraccion_bloqueados": self.intentos_extraccion_bloqueados,
                "raiz_merkle_parcial_sha256": raiz,
                "modalidad_adquisicion": "Pago único As-Is tras validación UAT (0 licencias recurrentes, 0 SLA ulterior)",
            }
        self.log_vivo(f"📜 [{ts_cst()}] Consulta notarial Merkle desde cliente | Raíz actual: {raiz}")
        return estado

    def cerrar_acta_merkle(self) -> Dict[str, Any]:
        with self._lock:
            hojas = [r["hoja_merkle_sha256"] for r in self.recibos]
            raiz = self.SelloForense.raiz_merkle(hojas)
            cuerpo = {
                "protocolo": "EVALUACION_CAJA_CERRADA_MCP_CLAUDE_SIN_EXPOSICION_DE_CODIGO",
                "producto_auditado": "The Omnikernel v1.0.0",
                "compatibilidad_conector": "Anthropic Claude MCP (Streamable HTTP) + REST JSON",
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
# 3. MOTOR DE EVALUACIÓN DE LAS 4 VERTICALES + PARSER FLEXIBLE DE SERIES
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
            if origen.strip() and aud["afinidad_lexica_R"] < 0.12:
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
# 4. CATÁLOGO Y DESPACHADOR NATIVO MCP (STREAMABLE HTTP) PARA CLAUDE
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
                    "description": "Muestras numéricas ordenadas (para series con huecos null puedes usar valores_con_huecos_csv).",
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
                    "version": "2.1.0",
                },
                "instructions": (
                    "Conector de evaluación en Caja Cerrada para The Omnikernel v1.0.0 "
                    "(Works with Claude · Built on Anthropic's MCP). Usa sus 5 herramientas de solo lectura "
                    "para liquidación exacta en Base-10, blindaje documental anti-inventos, series "
                    "de sensores con apagones, diagnóstico AST y consulta en vivo de la Raíz de Merkle SHA-256."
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
                "compatibilidad_ia": "Works with Claude (Built on Anthropic's MCP Streamable HTTP)",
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
# 5. SERVIDOR HTTP/1.1 DUAL SIN RESETEO DE SOCKETS (`/mcp` + `/salud`)
# ==============================================================================

def crear_servidor_http_mcp_y_caja_cerrada(
    host: str,
    port: int,
    motor: MotorCajaCerrada,
    notario: NotarioSesionMerkle,
    adaptador_mcp: AdaptadorMCPClaude,
    token_acceso: str = "",
) -> ThreadingHTTPServer:

    token_limpio = limpiar_prefijo_bearer(token_acceso)

    class ManejadorUnificadoMCP(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _inyectar_cors_y_seguridad(self, session_id: Optional[str] = None) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id, MCP-Protocol-Version, Accept")
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Omnikernel-Mode", "BLIND-EVALUATION-MCP-NO-SOURCE")
            if session_id:
                self.send_header("Mcp-Session-Id", session_id)

        def _responder_json(self, status: int, obj: Any, session_id: Optional[str] = None, extra_headers: Optional[Dict[str, str]] = None) -> None:
            cuerpo = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self._inyectar_cors_y_seguridad(session_id=session_id)
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(cuerpo)

        def _responder_vacio(self, status: int = 202, session_id: Optional[str] = None, extra_headers: Optional[Dict[str, str]] = None) -> None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self._inyectar_cors_y_seguridad(session_id=session_id)
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(hk, hv)
            self.end_headers()

        def _autorizado(self) -> bool:
            if not token_limpio:
                return True
            recibido = limpiar_prefijo_bearer(self.headers.get("Authorization", ""))
            if not recibido:
                return False
            return hmac.compare_digest(recibido.encode("utf-8"), token_limpio.encode("utf-8"))

        def _ruta_limpia(self) -> str:
            base = self.path.split("?", 1)[0]
            return base.rstrip("/") or "/"

        def do_OPTIONS(self) -> None:
            self._responder_vacio(204, extra_headers={"Allow": "POST, GET, DELETE, OPTIONS"})

        def do_DELETE(self) -> None:
            ruta = self._ruta_limpia()
            if ruta == "/mcp":
                if not self._autorizado():
                    self._responder_json(401, {"error": "Bearer token requerido."}, extra_headers={"WWW-Authenticate": "Bearer"})
                    return
                sid = self.headers.get("Mcp-Session-Id", "")
                if sid:
                    notario.cerrar_sesion_mcp(sid)
                self._responder_vacio(200)
                return
            self._responder_json(404, {"error": "Ruta no encontrada."})

        def do_GET(self) -> None:
            bloqueo = notario.inspeccionar_intrusiones(self.path, "")
            if bloqueo:
                self._responder_json(403, {"error": bloqueo})
                return

            ruta = self._ruta_limpia()
            if ruta in ("/", "/salud"):
                self._responder_json(200, {
                    "estado": "ACTIVO_CAJA_CERRADA_Y_MCP_CLAUDE",
                    "motor": "The Omnikernel v1.0.0",
                    "endpoint_conector_claude_mcp": "/mcp",
                    "transporte_mcp": "Streamable HTTP (JSON-RPC 2.0)",
                    "exposicion_codigo_fuente": False,
                    "peticiones_selladas": len(notario.recibos),
                    "sha256_binario_custodiado": notario.meta_whl.get("sha256_whl", SHA256_WHL_REFERENCIA),
                })
                return

            if ruta == "/mcp":
                if not self._autorizado():
                    self._responder_json(401, {"error": "Bearer token requerido."}, extra_headers={"WWW-Authenticate": "Bearer"})
                    return
                accept = self.headers.get("Accept", "")
                if "text/event-stream" in accept and "text/html" not in accept:
                    self._responder_vacio(405, extra_headers={"Allow": "POST, DELETE, OPTIONS"})
                    return
                self._responder_json(200, {
                    "conector": "The Omnikernel v1.0.0 — MCP Streamable HTTP Endpoint",
                    "compatibilidad": "Works with Claude (Custom Connectors, Mobile App & Anthropic Messages API)",
                    "herramientas_solo_lectura": [t["name"] for t in CATALOGO_HERRAMIENTAS_MCP],
                    "codigo_fuente_expuesto": False,
                })
                return

            self._responder_json(404, {"error": "Ruta no habilitada en ventanilla de evaluación ciega."})

        def do_POST(self) -> None:
            t0 = time.perf_counter_ns()
            ruta = self._ruta_limpia()

            # Drenar siempre el cuerpo entrante antes de devolver 401/403/404 para evitar TCP RST (Errno 104)
            largo = int(self.headers.get("Content-Length", "0") or "0")
            if largo > 2_000_000:
                self._responder_json(413, {"error": "Carga excede límite de evaluación (2 MB)."})
                return
            raw_bytes = self.rfile.read(largo) if largo > 0 else b""

            if not self._autorizado():
                notario.log_vivo(f"⚠️ [{ts_cst()}] Petición POST {ruta} sin token válido -> HTTP 401")
                self._responder_json(401, {"error": "Bearer token inválido o ausente."}, extra_headers={"WWW-Authenticate": "Bearer"})
                return

            raw = raw_bytes.decode("utf-8", errors="replace")

            if ruta == "/mcp":
                bloqueo_r = notario.inspeccionar_intrusiones(self.path, "", permite_codigo_externo=True)
                if bloqueo_r:
                    self._responder_json(403, {"error": bloqueo_r})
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

            es_ast_rest = (ruta == "/evaluar/auditoria_ast")
            bloqueo = notario.inspeccionar_intrusiones(self.path, raw, permite_codigo_externo=es_ast_rest)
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
) -> Tuple[int, Optional[Dict[str, Any]], Dict[str, str], float]:
    t0 = time.perf_counter_ns()
    datos = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=datos, method=metodo)
    if datos is not None:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    req.add_header("Accept", "application/json, text/event-stream")
    if headers_extra:
        for hk, hv in headers_extra.items():
            req.add_header(hk, hv)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_b = resp.read()
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            cuerpo = json.loads(raw_b.decode("utf-8")) if raw_b else None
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
# 6. TÚNEL CLOUDFLARED MULTI-ARQUITECTURA (HTTP/2 PURO PARA GITHUB ACTIONS Y ARM64)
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
# 7. AUDITORÍA AUTOMÁTICA DE 120 LLAMADAS CONCURRENTES + 6 ATAQUES BLOQUEADOS
# ==============================================================================

def ejecutar_campana_mcp_claude(host: str = "127.0.0.1", port: int = 0, token_prueba: str = "CLAUDE_EVAL_2026") -> Dict[str, Any]:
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
    hdr_auth = {"Authorization": f"Bearer {token_prueba}"}

    try:
        for _ in range(30):
            st_s, _, _, _ = _http_call(f"{base_url}/salud", "GET")
            if st_s == 200:
                break
            time.sleep(0.02)

        st_no_auth, _, _, _ = _http_call(mcp_url, "POST", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert st_no_auth == 401, f"Se esperaba 401 sin Bearer token y llegó {st_no_auth}"

        # Probar también tolerancia móvil cuando el cliente envía 'Bearer Bearer <token>'
        st_doble, _, _, _ = _http_call(
            mcp_url, "POST", {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            headers_extra={"Authorization": f"Bearer Bearer {token_prueba}"},
        )
        assert st_doble == 200, "Falló tolerancia de doble prefijo Bearer"

        st_init, j_init, hdrs_init, _ = _http_call(mcp_url, "POST", {
            "jsonrpc": "2.0",
            "id": "claude-init-1",
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "claude-ai-custom-connector", "version": "2026.12"},
            },
        }, headers_extra=hdr_auth)
        assert st_init == 200 and j_init is not None
        session_id = hdrs_init.get("mcp-session-id", "")
        assert len(session_id) >= 16, "Falta cabecera Mcp-Session-Id"
        hdr_sesion = {**hdr_auth, "Mcp-Session-Id": session_id}

        st_notif, j_notif, _, _ = _http_call(mcp_url, "POST", {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
        }, headers_extra=hdr_sesion)
        assert st_notif == 202 and j_notif is None

        st_tl, j_tl, _, _ = _http_call(mcp_url, "POST", {"jsonrpc": "2.0", "id": "tl-1", "method": "tools/list"}, headers_extra=hdr_sesion)
        herramientas_expuestas = j_tl["result"]["tools"]
        todas_readonly = all(t["annotations"]["readOnlyHint"] is True for t in herramientas_expuestas)
        assert st_tl == 200 and todas_readonly

        print("#" * 106)
        print("CONECTOR REMOTO MCP PARA CLAUDE (STREAMABLE HTTP) + CAJA CERRADA — THE OMNIKERNEL v2.1")
        print(f"[ORIGEN CUSTODIA]  Modo={meta_whl['origen_carga']} | SHA-256={meta_whl['sha256_whl'][:16]}...")
        print(f"[HANDSHAKE CLAUDE] Protocolo={j_init['result']['protocolVersion']} | Session={session_id[:16]}... | HTTP 202 Notif=OK")
        print(f"[HERRAMIENTAS MCP] {len(herramientas_expuestas)} activas (readOnlyHint=True en todas) | Auth Bearer 401/200=OK")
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
            sigma_doc = "0.90"
            if modo_doc == 0:
                cand_txt = "Dictamen verificado del Expediente 418/2026 fechado 2026-12-21 para RFC CAO850101AB9 por $1,485,200.50 bajo Art. 31 con ajuste de 8.50% a 5.20%."
            elif modo_doc == 1:
                sigma_doc = "0.50"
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
                "endpoint": f"mcp:{tool_name}",
                "http_status": st,
                "is_error": resp_rpc["result"].get("isError", False),
                "latencia_cliente_ms": round(lat_cli, 4),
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

        st_est, j_est, _, _ = _http_call(mcp_url, "POST", {
            "jsonrpc": "2.0", "id": "merkle-status", "method": "tools/call",
            "params": {"name": "omnikernel_estado_acta_merkle", "arguments": {}},
        }, headers_extra=hdr_sesion)
        estado_merkle_claude = j_est["result"]["structuredContent"]

        st_del, _, _, _ = _http_call(mcp_url, "DELETE", None, headers_extra=hdr_sesion)
        assert st_del == 200
        st_cierre, acta_merkle, _, _ = _http_call(f"{base_url}/sellar_cierre", "POST", {}, headers_extra=hdr_auth)
        assert st_cierre == 200

        ok_calls = sum(1 for r in interacciones_mcp if r["http_status"] == 200 and not r["is_error"])
        print(f"  • Llamadas MCP `tools/call` exitosas      : {ok_calls}/{len(interacciones_mcp)} (8 hilos en {dur_lote_ms:.2f} ms)")
        print(f"  • Ataques de extracción bloqueados        : {intrusiones_bloqueadas}/6 (3 HTTP 403 + 3 MCP isError=True · 0 fugas)")
        print(f"  • Raíz de Merkle consultada desde Claude  : {estado_merkle_claude['raiz_merkle_parcial_sha256']}")
        print(f"  • Sello SHA-256 del Acta Final MCP        : {acta_merkle['sello_forense']['sha256_cuerpo_canonico']}")
        return acta_merkle
    finally:
        srv.shutdown()
        srv.server_close()


# ==============================================================================
# 8. EJECUCIÓN EN NUBE (GITHUB ACTIONS / RENDER / DOCKER) CON SEÑALES SIGTERM
# ==============================================================================

def main() -> None:
    p = argparse.ArgumentParser(description="Conector Remoto MCP para Claude + Caja Cerrada — The Omnikernel v2.1")
    p.add_argument("--modo", choices=["demo", "servir"], default="servir" if os.environ.get("PORT") else "demo",
                   help="'demo' ejecuta autoprueba de 120 llamadas; 'servir' expone `/mcp` en vivo.")
    p.add_argument("--host", type=str, default="0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    p.add_argument("--token-acceso", type=str, default=os.environ.get("OMNIKERNEL_MCP_TOKEN", ""),
                   help="Bearer token para proteger el conector en Claude.")
    p.add_argument("--tope-partidas-demo", type=int, default=1500)
    p.add_argument("--tunel-cloudflared", action="store_true",
                   help="Abre túnel HTTPS público trycloudflare.com/mcp sobre HTTP/2.")
    p.add_argument("--minutos-ventana", type=float, default=0.0,
                   help="Si es > 0, cierra automáticamente la ventanilla tras N minutos y sella el acta JSON.")
    p.add_argument("--ruta-acta", type=str, default="acta_cierre_mcp_claude.json")
    args, _ = p.parse_known_args()

    if args.modo == "demo":
        ejecutar_campana_mcp_claude(host="127.0.0.1", port=0)
        return

    mod_omni, meta_whl = asegurar_the_omnikernel()
    motor = MotorCajaCerrada(mod_omni, tope_partidas_demo=args.tope_partidas_demo)
    notario = NotarioSesionMerkle(mod_omni, meta_whl, bitacora_vivo=True)
    adaptador = AdaptadorMCPClaude(motor, notario)
    srv = crear_servidor_http_mcp_y_caja_cerrada(
        args.host, args.port, motor, notario, adaptador, token_acceso=args.token_acceso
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
    url_publica = None
    if args.tunel_cloudflared:
        proc_tunel, url_publica = iniciar_tunel_cloudflared_opcional(args.port)

    print("#" * 104, flush=True)
    print("THE OMNIKERNEL v1.0.0 — CONECTOR REMOTO MCP PARA CLAUDE EN NUBE (CAJA CERRADA v2.1)", flush=True)
    print(f"  • Origen binario en RAM             : {meta_whl['origen_carga']} (SHA-256: {meta_whl['sha256_whl'][:16]}...)", flush=True)
    print(f"  • Endpoint local Streamable HTTP    : http://{args.host}:{args.port}/mcp", flush=True)
    print(f"  • Protección Bearer Token activa    : {bool(limpiar_prefijo_bearer(args.token_acceso))}", flush=True)
    print(f"  • Raíz de Merkle Génesis            : {notario.estado_merkle_instantaneo()['raiz_merkle_parcial_sha256']}", flush=True)
    if url_publica:
        print(f"  • URL PÚBLICA PARA CLAUDE APP / WEB : {url_publica}", flush=True)
        resumen_gh = os.environ.get("GITHUB_STEP_SUMMARY", "")
        if resumen_gh:
            with open(resumen_gh, "a", encoding="utf-8") as fs:
                fs.write("## 🔒 Conector Remoto MCP Activo — The Omnikernel (Caja Cerrada)\n\n")
                fs.write(f"- **Remote MCP Server URL (pegar en Claude):** `{url_publica}`\n")
                fs.write("- **Sign-in method en Claude:** `API key` (`Authorization: Bearer`) usando tu Secret `OMNIKERNEL_MCP_TOKEN`.\n")
                fs.write(f"- **SHA-256 `.whl` custodiado en RAM:** `{meta_whl['sha256_whl']}`\n")
    print("#" * 104, flush=True)

    try:
        srv.serve_forever()
    finally:
        acta = notario.cerrar_acta_merkle()
        with open(args.ruta_acta, "w", encoding="utf-8") as fh:
            json.dump(acta, fh, indent=2, ensure_ascii=False)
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
