# -*- coding: utf-8 -*-
"""Interlocutor en terminal.

  python3 -m interlocutor                                   conversación
  python3 -m interlocutor --pregunta "A*(Z=26)"              una pregunta
  python3 -m interlocutor --agregar Compendio.xlsx           agrega a la memoria (.xlsx, .txt, .md) y la guarda cifrada
  python3 -m interlocutor --agregar-url https://…            agrega a la memoria el contenido de una URL
  python3 -m interlocutor --memoria                          lista la memoria
  python3 -m interlocutor --quitar ID                        quita una entrada de la memoria
  python3 -m interlocutor --pregunta "…" --url https://…     responde con esa URL como fuente externa (no la guarda)

La memoria se guarda en interlocutor/memoria.vault.json cifrada con OMNIKERNEL_MEMORIA_KEY (u OMNIKERNEL_VAULT_KEY).
"""
import argparse
import json
import os
import sys

from .interlocutor_omnikernel import crear_interlocutor


def mostrar(acta: dict, completo: bool) -> None:
    if completo:
        print(json.dumps(acta, indent=2, ensure_ascii=False))
        return
    c = acta["cuerpo_certificado"]
    print(f"[{c['decision']}] turno {acta['turno']} · hoja {acta['hoja_merkle_sha256']}")
    if c.get("respuesta") is not None:
        r = c["respuesta"]
        print(json.dumps(r, indent=2, ensure_ascii=False) if isinstance(r, (dict, list)) else r)
    if c.get("cita"):
        print(f"  fuente ({c.get('nivel_fuente', 'CORPUS')}): {c['cita']}")
    if c.get("fuente_externa"):
        print(f"  URL: {c['fuente_externa']['url']} · SHA-256 {c['fuente_externa']['sha256_contenido']}")
    if c.get("reserva_expresa"):
        print(f"  reserva expresa · no hallado: {', '.join(c['reserva_expresa']['terminos_no_hallados'])}")
    if c.get("solicitar_unicamente"):
        print(f"  falta: {', '.join(c['solicitar_unicamente'])}" + (f" · {c['como_aportar']}" if c.get("como_aportar") else ""))
    if c.get("motivo"):
        print(f"  motivo: {c['motivo']}")
    print(f"  raíz Merkle de la conversación: {acta['raiz_merkle_conversacion']}")


def guardar_si_hay_cambios(it) -> None:
    if it.memoria.cambios_sin_guardar:
        try:
            print("Memoria guardada:", json.dumps(it.memoria.guardar(), ensure_ascii=False))
        except PermissionError as exc:
            print(f"Memoria solo en RAM: {exc}", file=sys.stderr)


def main() -> None:
    p = argparse.ArgumentParser(description="Interlocutor Omnikernel (determinista, solo the_omnikernel)")
    p.add_argument("--corpus", action="append", help="Archivo .txt/.md o carpeta adicional de solo lectura (se puede repetir).")
    p.add_argument("--memoria-ruta", default=None, help="Ruta de la bóveda de memoria (por omisión interlocutor/memoria.vault.json).")
    p.add_argument("--agregar", action="append", default=[], help="Archivo .xlsx, .txt o .md para la memoria (se puede repetir).")
    p.add_argument("--agregar-url", action="append", default=[], help="URL cuyo contenido se agrega a la memoria.")
    p.add_argument("--quitar", action="append", default=[], help="ID de una entrada de la memoria.")
    p.add_argument("--memoria", action="store_true", help="Lista la memoria.")
    p.add_argument("--decimales", type=int, default=80)
    p.add_argument("--pregunta", type=str, default="")
    p.add_argument("--url", type=str, default="", help="Fuente externa para la pregunta (no se guarda).")
    p.add_argument("--json", action="store_true", help="Muestra el acta sellada completa.")
    p.add_argument("--modo", choices=["consulta", "coherencia"], default="consulta",
                   help="coherencia: cada pregunta se evalúa como texto candidato del Protocolo de Coherencia.")
    a = p.parse_args()

    it = crear_interlocutor(a.corpus, a.memoria_ruta)
    for ruta in a.agregar:
        tipo = "xlsx" if ruta.lower().endswith(".xlsx") else "texto"
        with open(ruta, "rb") as fh:
            print("Agregado:", json.dumps(it.agregar_a_memoria(os.path.basename(ruta), tipo, fh.read(), "archivo"), ensure_ascii=False))
    for u in a.agregar_url:
        from .fuentes_web import obtener_url
        r = obtener_url(u)
        print("Agregado:", json.dumps(it.agregar_a_memoria(r["url_final"], r["tipo"] if r["tipo"] == "xlsx" else "url", r["contenido"], u), ensure_ascii=False))
    for ident in a.quitar:
        print(f"Quitado {ident}:", it.memoria.quitar(ident))
        it.reconstruir()
    guardar_si_hay_cambios(it)
    if a.memoria:
        print(json.dumps(it.memoria.listar(), indent=2, ensure_ascii=False))
    if a.pregunta:
        mostrar(it.responder(a.pregunta, decimales=a.decimales, url=a.url or None, modo=a.modo), a.json)
        return
    if a.agregar or a.agregar_url or a.quitar or a.memoria:
        return
    print(f"Memoria: {len(it.memoria.entradas)} entradas · {len(it.fragmentos)} fragmentos. Escribe 'ayuda' o 'salir'.")
    for linea in sys.stdin if not sys.stdin.isatty() else iter(lambda: input("› "), None):
        linea = linea.strip()
        if linea.lower() in ("salir", "exit", "quit"):
            break
        if linea:
            mostrar(it.responder(linea, decimales=a.decimales, modo=a.modo), a.json)


if __name__ == "__main__":
    main()
