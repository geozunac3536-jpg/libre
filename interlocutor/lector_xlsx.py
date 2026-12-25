# -*- coding: utf-8 -*-
"""
Lector .xlsx con la biblioteca estándar de Python (zipfile + xml), sin dependencias externas.

Lee cada celda tal como está guardada en el archivo: el texto del valor (los números con las cifras que
escribió Excel, los textos completos aunque tengan 80 o 120 decimales) y, si la tiene, su fórmula.
No recalcula fórmulas: el valor es el último que guardó la hoja de cálculo, y así se declara en cada cita.
"""

import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Dict, List, Optional, Tuple

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
PATRON_REF = re.compile(r"^([A-Z]+)(\d+)$")


def _texto_si(si: ET.Element) -> str:
    """Texto de un <si> o <is>: <t> simple o rich text <r><t>, concatenado sin alterar."""
    return "".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t"))


def col_a_numero(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n


def leer_xlsx(datos: bytes) -> Dict[str, Dict[str, Tuple[str, Optional[str]]]]:
    """{hoja: {referencia: (valor_tal_como_esta, formula_o_None)}} en el orden de hojas del libro."""
    zf = zipfile.ZipFile(io.BytesIO(datos))
    nombres = set(zf.namelist())

    compartidas: List[str] = []
    if "xl/sharedStrings.xml" in nombres:
        raiz = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        compartidas = [_texto_si(si) for si in raiz.findall("m:si", NS)]

    rels = {}
    if "xl/_rels/workbook.xml.rels" in nombres:
        for rel in ET.fromstring(zf.read("xl/_rels/workbook.xml.rels")).findall("pr:Relationship", NS):
            destino = rel.get("Target", "")
            ruta = destino.lstrip("/") if destino.startswith("/") else posixpath.normpath(posixpath.join("xl", destino))
            rels[rel.get("Id")] = ruta

    libro: Dict[str, Dict[str, Tuple[str, Optional[str]]]] = {}
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    for hoja in wb.findall("m:sheets/m:sheet", NS):
        nombre = hoja.get("name", "")
        ruta = rels.get(hoja.get(f"{{{NS['r']}}}id"), "")
        if ruta not in nombres:
            continue
        celdas: Dict[str, Tuple[str, Optional[str]]] = {}
        for c in ET.fromstring(zf.read(ruta)).iter(f"{{{NS['m']}}}c"):
            ref = c.get("r", "")
            tipo = c.get("t", "n")
            f_el = c.find("m:f", NS)
            formula = ("=" + f_el.text) if (f_el is not None and f_el.text) else None
            v_el = c.find("m:v", NS)
            v = v_el.text if v_el is not None else None
            if tipo == "s" and v is not None:
                valor = compartidas[int(v)]
            elif tipo == "inlineStr":
                is_el = c.find("m:is", NS)
                valor = _texto_si(is_el) if is_el is not None else ""
            elif tipo == "b" and v is not None:
                valor = "VERDADERO" if v == "1" else "FALSO"
            else:
                valor = v if v is not None else ""
            if valor == "" and formula is None:
                continue
            celdas[ref] = (valor, formula)
        libro[nombre] = celdas
    return libro


def filas_como_texto(libro: Dict[str, Dict[str, Tuple[str, Optional[str]]]]) -> List[Tuple[str, int, str]]:
    """(hoja, fila, texto) por cada fila con contenido: «A5 = valor | B5 = valor ⟨=fórmula⟩ | …»."""
    salida: List[Tuple[str, int, str]] = []
    for hoja, celdas in libro.items():
        por_fila: Dict[int, List[Tuple[int, str, str, Optional[str]]]] = {}
        for ref, (valor, formula) in celdas.items():
            m = PATRON_REF.match(ref)
            if not m:
                continue
            por_fila.setdefault(int(m.group(2)), []).append((col_a_numero(m.group(1)), ref, valor, formula))
        for fila in sorted(por_fila):
            partes = []
            for _, ref, valor, formula in sorted(por_fila[fila]):
                mostrado = valor if valor != "" else "(sin valor guardado en el archivo)"
                partes.append(f"{ref} = {mostrado}" + (f" ⟨{formula}⟩" if formula else ""))
            salida.append((hoja, fila, " | ".join(partes)))
    return salida
