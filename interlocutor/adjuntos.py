# -*- coding: utf-8 -*-
"""
Conversión de adjuntos del chat a texto citable, con la biblioteca estándar, sin alterar valores.

  .txt .md .pdf (texto ya extraído en el navegador) → tal cual
  .html .htm → texto visible (mismo extractor que las URL)
  .csv       → una línea por fila: «fila N: encabezado = valor | …»
  .json      → una línea por valor: «ruta.a.la.clave = valor», números con las cifras tal como vienen
  .py        → tal cual; además se audita con CanonAST de the_omnikernel
"""

import csv
import io
import json
import os
from typing import Any, Dict, List, Optional, Tuple

EXTENSIONES = (".txt", ".md", ".pdf", ".html", ".htm", ".csv", ".json", ".py")
TOPE_CARACTERES = 2_000_000


def _json_a_lineas(valor: Any, ruta: str, salida: List[str]) -> None:
    if isinstance(valor, dict):
        for k, v in valor.items():
            _json_a_lineas(v, f"{ruta}.{k}" if ruta else str(k), salida)
    elif isinstance(valor, list):
        for i, v in enumerate(valor):
            _json_a_lineas(v, f"{ruta}[{i}]", salida)
    else:
        texto = "null" if valor is None else ("true" if valor is True else "false" if valor is False else str(valor))
        salida.append(f"{ruta or '(raíz)'} = {texto}")


def convertir(nombre: str, texto: str, mod_omni: Any = None) -> Tuple[str, Optional[Dict[str, Any]]]:
    """(texto citable, auditoría CanonAST si es .py)."""
    ext = os.path.splitext(nombre.lower())[1]
    if ext not in EXTENSIONES:
        raise ValueError(f"Tipo de adjunto no admitido: {ext or nombre}. Admitidos: {', '.join(EXTENSIONES)}")
    if len(texto) > TOPE_CARACTERES:
        raise ValueError("El adjunto excede 2,000,000 de caracteres.")
    if ext in (".html", ".htm"):
        from .fuentes_web import _ExtractorTexto
        ex = _ExtractorTexto()
        ex.feed(texto)
        return ex.texto(), None
    if ext == ".csv":
        filas = list(csv.reader(io.StringIO(texto)))
        if not filas:
            return "", None
        enc = filas[0]
        lineas: List[str] = []  # el encabezado va dentro de cada fila, no como línea propia
        for n, fila in enumerate(filas[1:], start=2):
            pares = [f"{enc[i] if i < len(enc) and enc[i] else f'col{i + 1}'} = {v}" for i, v in enumerate(fila) if v != ""]
            if pares:
                lineas.append(f"fila {n}: " + " | ".join(pares))
        return "\n".join(lineas), None
    if ext == ".json":
        datos = json.loads(texto, parse_float=lambda s: s, parse_int=lambda s: s)
        lineas: List[str] = []
        _json_a_lineas(datos, "", lineas)
        return "\n".join(lineas), None
    if ext == ".py":
        auditoria = mod_omni.CanonAST.auditar_codigo(texto, nombre) if mod_omni is not None else None
        return texto, auditoria
    return texto, None
