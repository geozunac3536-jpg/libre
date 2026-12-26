# -*- coding: utf-8 -*-
"""
Cadena de deducción tal como está escrita en tus .xlsx: desde una celda, sus fórmulas y las celdas de las que
dependen, hacia atrás, hasta llegar a valores escritos sin fórmula. Se muestra literal (valor guardado,
fórmula y rótulo de la fila). Una celda con fórmula y sin valor guardado muestra su valor evaluado en Base-10
(lector_xlsx); no se agrega ningún paso que el libro no tenga.

La respuesta se pagina (MAX_CARACTERES) en lugar de recortarse: si la cadena sigue, se indica desde qué celda
pedir la continuación.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from .lector_xlsx import PATRON_REF, col_a_numero

MAX_CARACTERES = 1500
MAX_CELDAS = 60
PATRON_REF_FORMULA = re.compile(
    r"(?:(?:'([^']+)'|([A-Za-z0-9_.]+))!)?(?<![A-Za-z0-9_])\$?([A-Z]{1,3})\$?([0-9]{1,7})(?![0-9(A-Za-z_])"
    r"(?::\$?([A-Z]{1,3})\$?([0-9]{1,7}))?"
)


def referencias(formula: str, hoja_actual: str) -> List[Tuple[str, str]]:
    """(hoja, celda) a las que apunta una fórmula. Un rango A1:B3 se toma por sus dos extremos."""
    salida: List[Tuple[str, str]] = []
    sin_textos = re.sub(r'"[^"]*"', '""', formula or "")
    for m in PATRON_REF_FORMULA.finditer(sin_textos):
        hoja = m.group(1) or m.group(2) or hoja_actual
        for col, fila in ((m.group(3), m.group(4)), (m.group(5), m.group(6))):
            if col and fila and (hoja, col + fila) not in salida:
                salida.append((hoja, col + fila))
    return salida


def rotulo(celdas: Dict[str, Tuple[str, Optional[str]]], ref: str) -> str:
    """Textos de la misma fila, a la izquierda de la celda (sin fórmulas ni números): el nombre que le da el libro."""
    m = PATRON_REF.match(ref)
    if not m:
        return ""
    fila, col = int(m.group(2)), col_a_numero(m.group(1))
    partes = []
    for r, (valor, formula) in celdas.items():
        mm = PATRON_REF.match(r)
        if mm and int(mm.group(2)) == fila and col_a_numero(mm.group(1)) < col and not formula and valor:
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", valor):
                partes.append((col_a_numero(mm.group(1)), valor))
    return " · ".join(v for _, v in sorted(partes))


def cadena(libro: Dict[str, Dict[str, Tuple[str, Optional[str]]]], hoja: str, ref: str) -> Dict[str, Any]:
    """Recorrido en anchura desde (hoja, ref). Devuelve líneas, celdas recorridas y la siguiente pendiente."""
    pendientes: List[Tuple[str, str]] = [(hoja, ref)]
    vistas: List[Tuple[str, str]] = []
    lineas: List[str] = []
    largo = 0
    while pendientes and len(vistas) < MAX_CELDAS:
        h, r = pendientes[0]
        if (h, r) in vistas:
            pendientes.pop(0)
            continue
        celdas = libro.get(h)
        if celdas is None:
            linea = f"{h}!{r} → hoja no encontrada en este libro"
        else:
            valor, formula = celdas.get(r, ("", None))
            if valor != "":
                mostrado = valor
            elif hasattr(celdas, "mostrado"):
                mostrado = celdas.mostrado(r)
            else:
                mostrado = "(sin valor guardado en el archivo)"
            linea = f"{h}!{r} = {mostrado}"
            if formula:
                linea += f"  ⟨{formula}⟩"
            et = rotulo(celdas, r)
            if et:
                linea += f"  — {et}"
        if lineas and largo + len(linea) + 1 > MAX_CARACTERES:
            break
        pendientes.pop(0)
        vistas.append((h, r))
        lineas.append(linea)
        largo += len(linea) + 1
        if celdas is not None:
            _, formula = celdas.get(r, ("", None))
            for dep in referencias(formula or "", h):
                if dep not in vistas and dep not in pendientes:
                    pendientes.append(dep)
    resto = [p for p in pendientes if p not in vistas]
    return {"lineas": lineas, "celdas": len(vistas),
            "continua_desde": f"'{resto[0][0]}'!{resto[0][1]}" if resto else None, "pendientes": len(resto)}
