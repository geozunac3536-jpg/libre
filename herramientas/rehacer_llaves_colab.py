# -*- coding: utf-8 -*-
"""
REHACER LLAVES DEL CONECTOR OMNIKERNEL (para Google Colab)
==========================================================

Úsalo cuando no conoces los valores de los Secrets del repositorio: GitHub no deja leerlos, pero sí
reemplazarlos. Este script, en TU Colab y con TU token de GitHub:

  1. Toma tu `the_omnikernel-1.0.0-py3-none-any.whl` (de Drive o subiéndolo) y verifica su SHA-256.
  2. Genera llaves nuevas: OMNIKERNEL_VAULT_KEY, OMNIKERNEL_MCP_TOKEN y OMNIKERNEL_MEMORIA_KEY.
  3. Vuelve a cifrar el .whl en `omnikernel_caja_cerrada.vault.json` con la llave nueva y comprueba que el
     conector la abre (con su propia función de descifrado).
  4. Guarda las llaves en tu Drive (`MyDrive/libre/LLAVES_OMNIKERNEL.txt`) y te las muestra.
  5. Sube la bóveda nueva al repositorio (rama main) y, si el token lo permite, reemplaza los 3 Secrets y
     enciende el workflow. Si el token no tiene ese permiso, te dice exactamente qué pegar y dónde.

Celda de Colab:
    !git clone -q https://github.com/geozunac3536-jpg/libre /content/libre
    %run /content/libre/herramientas/rehacer_llaves_colab.py

Permisos del token fine-grained (solo para el repositorio libre):
    Contents: Read and write   (obligatorio: sube la bóveda nueva)
    Secrets:  Read and write   (opcional: reemplaza los Secrets por ti)
    Actions:  Read and write   (opcional: enciende el workflow por ti)
"""

import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

REPO = os.environ.get("OMNIKERNEL_GITHUB_REPO", "geozunac3536-jpg/libre")
DIR_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOMBRE_WHL = "the_omnikernel-1.0.0-py3-none-any.whl"
SHA256_WHL = "4ea4ec511f15cac11e2f24a84ba29aa3b06b989a3f474b4552a9906923ccac49"
NOMBRE_WHL_V2 = "the_omnikernel-2.0.0-py3-none-any.whl"
SHA256_WHL_V2 = "a8efd7135558148168eddb68766724151977cc4dbc9c38cb2212486cf6736ea1"
NOMBRE_WHL_V201 = "the_omnikernel-2.0.1-py3-none-any.whl"
SHA256_WHL_V201 = "2a409f558c795269c657624f8abdf2f22cf5a9725c697ee64efe159a59a3499d"
WHL_ADMITIDOS = {SHA256_WHL: NOMBRE_WHL, SHA256_WHL_V2: NOMBRE_WHL_V2, SHA256_WHL_V201: NOMBRE_WHL_V201}  # v1.0.0, v2.0.0, v2.0.1
RUTA_BOVEDA = "omnikernel_caja_cerrada.vault.json"
DIR_DRIVE = "/content/drive/MyDrive/libre"
CABECERA = b"OMNIKERNEL_CAJA_CERRADA_VAULT_V1"

sys.path.insert(0, DIR_REPO)
import servidor_mcp_caja_cerrada as conector  # noqa: E402  (mismas primitivas que usa el conector)


# ------------------------------------------------------------------ GitHub
def api(token: str, metodo: str, ruta: str, cuerpo=None):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request("https://api.github.com" + ruta, data=datos, method=metodo, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "rehacer-llaves-omnikernel",
        **({"Content-Type": "application/json"} if datos else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
            return r.status, (json.loads(b) if b else None)
    except urllib.error.HTTPError as e:
        return e.code, None


def poner_secret(token: str, nombre: str, valor: str) -> int:
    try:
        from nacl import encoding, public
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pynacl"], check=True)
        from nacl import encoding, public
    st, llave = api(token, "GET", f"/repos/{REPO}/actions/secrets/public-key")
    if st != 200:
        return st
    caja = public.SealedBox(public.PublicKey(llave["key"].encode(), encoding.Base64Encoder()))
    cifrado = base64.b64encode(caja.encrypt(valor.encode())).decode()
    st, _ = api(token, "PUT", f"/repos/{REPO}/actions/secrets/{nombre}", {"encrypted_value": cifrado, "key_id": llave["key_id"]})
    return st


# ------------------------------------------------------------------ bóveda
def cifrar_boveda(whl: bytes, llave: str) -> dict:
    salt, nonce = os.urandom(16), os.urandom(16)  # azar solo para el cifrado; ningún cálculo del marco lo usa
    k_enc, k_mac = conector._hkdf_sha256_par(llave, salt)
    cifrado = conector._xor_ctr_hmac_sha256(k_enc, nonce, whl)
    tag = hmac.new(k_mac, CABECERA + salt + nonce + cifrado, hashlib.sha256).digest()
    return {
        "formato": CABECERA.decode(),
        "algoritmo": "HKDF-SHA256 + CTR-HMAC-SHA256 + EtM-HMAC-SHA256 (stdlib pura)",
        "aviso_propiedad": "Binario cifrado de evaluacion en Caja Cerrada (As-Is). Codigo fuente no expuesto.",
        "nombre_paquete": WHL_ADMITIDOS.get(hashlib.sha256(whl).hexdigest(), NOMBRE_WHL),
        "bytes_originales": len(whl),
        "sha256_original": hashlib.sha256(whl).hexdigest(),
        "salt_b64": base64.b64encode(salt).decode(),
        "nonce_b64": base64.b64encode(nonce).decode(),
        "tag_hmac_sha256_b64": base64.b64encode(tag).decode(),
        "ciphertext_b64": base64.b64encode(cifrado).decode(),
    }


def obtener_whl() -> bytes:
    en_colab = "google.colab" in sys.modules or os.path.isdir("/content")
    if en_colab and not os.path.isdir("/content/drive/MyDrive"):
        try:
            from google.colab import drive  # type: ignore
            drive.mount("/content/drive")
        except Exception:
            pass
    candidatos = [os.path.join(d, n) for n in (NOMBRE_WHL_V201, NOMBRE_WHL_V2, NOMBRE_WHL) for d in (DIR_DRIVE, os.getcwd())]
    for ruta in candidatos:
        if os.path.isfile(ruta):
            print(f"• .whl encontrado en {ruta}")
            return open(ruta, "rb").read()
    if en_colab:
        from google.colab import files  # type: ignore
        print(f"• No encontré {NOMBRE_WHL_V201}, {NOMBRE_WHL_V2} ni {NOMBRE_WHL} en Drive. Súbelo ahora:")
        subidos = files.upload()
        for nombre, datos in subidos.items():
            if nombre.endswith(".whl"):
                return datos
    raise SystemExit(f"No encontré {NOMBRE_WHL_V201}, {NOMBRE_WHL_V2} ni {NOMBRE_WHL}. Ponlo en {DIR_DRIVE} o en la carpeta actual.")


# ------------------------------------------------------------------ principal
def principal() -> None:
    print("=" * 72 + "\nREHACER LLAVES DEL CONECTOR OMNIKERNEL\n" + "=" * 72)
    token = os.environ.get("OMNIKERNEL_GITHUB_TOKEN", "").strip() or getpass.getpass("Token de GitHub (no se muestra): ").strip()
    st, info = api(token, "GET", f"/repos/{REPO}")
    if st != 200:
        raise SystemExit(f"El token no abre {REPO} (GitHub respondió {st}). Revisa que sea para ese repositorio.")
    print(f"• Token válido para {REPO}")

    whl = obtener_whl()
    sha = hashlib.sha256(whl).hexdigest()
    if sha not in WHL_ADMITIDOS:
        raise SystemExit(f"El .whl no es el esperado.\n  SHA-256 recibido: {sha}\n  SHA-256 admitidos: {SHA256_WHL} (v1.0.0) · {SHA256_WHL_V2} (v2.0.0) · {SHA256_WHL_V201} (v2.0.1)")
    print(f"• SHA-256 del .whl correcto: {sha}")

    llaves = {
        "OMNIKERNEL_VAULT_KEY": secrets.token_hex(32),
        "OMNIKERNEL_MCP_TOKEN": "ok_mcp_" + secrets.token_urlsafe(32),
        "OMNIKERNEL_MEMORIA_KEY": secrets.token_hex(32),
    }
    boveda = cifrar_boveda(whl, llaves["OMNIKERNEL_VAULT_KEY"])
    tmp = "/tmp/boveda_prueba.json"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(boveda, fh)
    if conector.descifrar_boveda_a_bytes(tmp, llaves["OMNIKERNEL_VAULT_KEY"]) != whl:
        raise SystemExit("La bóveda nueva no se pudo abrir con la llave nueva. No se cambió nada.")
    os.unlink(tmp)
    print("• Bóveda nueva cifrada y verificada con la función de descifrado del conector")

    texto_llaves = "\n".join(f"{k}={v}" for k, v in llaves.items())
    if os.path.isdir("/content/drive/MyDrive"):
        os.makedirs(DIR_DRIVE, exist_ok=True)
        ruta_llaves = os.path.join(DIR_DRIVE, "LLAVES_OMNIKERNEL.txt")
        with open(ruta_llaves, "w", encoding="utf-8") as fh:
            fh.write(texto_llaves + "\n")
        print(f"• Llaves guardadas en tu Drive: {ruta_llaves}")
    print("\nTUS LLAVES NUEVAS (guárdalas; GitHub no las vuelve a mostrar):\n" + texto_llaves + "\n")

    if input(f"¿Subir la bóveda nueva a {REPO} (rama {info['default_branch']}) y reemplazar los Secrets? [s/N] ").strip().lower() != "s":
        raise SystemExit("Cancelado: no se subió nada. Tus llaves quedaron arriba por si las quieres usar.")

    rama = info["default_branch"]
    st, meta = api(token, "GET", f"/repos/{REPO}/contents/{RUTA_BOVEDA}?ref={rama}")
    cuerpo = {"message": "Bóveda del .whl cifrada con llave nueva", "branch": rama,
              "content": base64.b64encode((json.dumps(boveda, indent=2, ensure_ascii=False) + "\n").encode()).decode()}
    if st == 200 and meta:
        cuerpo["sha"] = meta["sha"]
    st, _ = api(token, "PUT", f"/repos/{REPO}/contents/{RUTA_BOVEDA}", cuerpo)
    if st not in (200, 201):
        raise SystemExit(f"No se pudo subir la bóveda (GitHub respondió {st}). El token necesita Contents: Read and write.")
    print(f"• Bóveda nueva subida a {rama}")

    faltan = []
    for nombre, valor in llaves.items():
        st = poner_secret(token, nombre, valor)
        print(f"• Secret {nombre}: " + ("reemplazado" if st in (201, 204) else f"no se pudo (GitHub respondió {st})"))
        if st not in (201, 204):
            faltan.append(nombre)
    if faltan:
        print("\nEL TOKEN NO TIENE PERMISO PARA LOS SECRETS. Hazlo a mano en GitHub:\n"
              f"  github.com/{REPO} → Settings → Secrets and variables → Actions → (lápiz en cada uno) → Update secret")
        for n in faltan:
            print(f"  {n} = {llaves[n]}")
        print("O dale al token el permiso «Secrets: Read and write» y vuelve a correr este script.")
        return

    st, _ = api(token, "POST", f"/repos/{REPO}/actions/workflows/caja_cerrada_claude.yml/dispatches",
                {"ref": rama, "inputs": {"minutos_activa": "45", "modo_ejecucion": "servir_con_tunel_claude"}})
    if st == 204:
        print(f"\n• Workflow encendido: github.com/{REPO}/actions (abre la corrida y luego el paso 4)")
    else:
        print(f"\n• Enciende el workflow a mano: github.com/{REPO}/actions → Caja Cerrada MCP… → Run workflow")
    print("\nCuando el paso 4 muestre https://….trycloudflare.com/mcp:\n"
          "  • Página de sesión: cambia /mcp por /sesion y entra con OMNIKERNEL_MCP_TOKEN.\n"
          "  • Claude: actualiza el conector con la URL /mcp y autoriza con OMNIKERNEL_MCP_TOKEN.\n"
          "  • Koyeb o Render: usa estas mismas tres llaves y tu token de GitHub en OMNIKERNEL_GITHUB_TOKEN.")


if __name__ == "__main__":
    principal()
