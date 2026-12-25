# -*- coding: utf-8 -*-
"""Conversación en terminal:  python3 -m interlocutor  [--corpus RUTA ...] [--decimales 80] [--pregunta "..."] [--json]"""
import argparse
import json
import sys

from .interlocutor_omnikernel import AYUDA, crear_interlocutor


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
        print(f"  fuente: {c['cita']}")
    if c.get("reserva_expresa"):
        print(f"  reserva expresa · no hallado: {', '.join(c['reserva_expresa']['terminos_no_hallados'])}")
    if c.get("solicitar_unicamente"):
        print(f"  falta: {', '.join(c['solicitar_unicamente'])}")
    if c.get("motivo"):
        print(f"  motivo: {c['motivo']}")
    print(f"  raíz Merkle de la conversación: {acta['raiz_merkle_conversacion']}")


def main() -> None:
    p = argparse.ArgumentParser(description="Interlocutor Omnikernel (determinista, solo the_omnikernel)")
    p.add_argument("--corpus", action="append", help="Archivo .txt/.md o carpeta (se puede repetir).")
    p.add_argument("--decimales", type=int, default=80)
    p.add_argument("--pregunta", type=str, default="")
    p.add_argument("--json", action="store_true", help="Muestra el acta sellada completa.")
    a = p.parse_args()
    it = crear_interlocutor(a.corpus)
    if a.pregunta:
        mostrar(it.responder(a.pregunta, decimales=a.decimales), a.json)
        return
    print(f"Corpus: {len(it.fragmentos)} fragmentos de {len(it.fuentes)} fuentes. Escribe 'ayuda' o 'salir'.")
    for linea in sys.stdin if not sys.stdin.isatty() else iter(lambda: input("› "), None):
        linea = linea.strip()
        if linea.lower() in ("salir", "exit", "quit"):
            break
        if linea:
            mostrar(it.responder(linea, decimales=a.decimales), a.json)


if __name__ == "__main__":
    main()
