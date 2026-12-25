# -*- coding: utf-8 -*-
"""
Entregables del interlocutor: código Python que reproduce un cálculo con the_omnikernel, o el resultado en
CSV, JSON o texto. Todo sale de plantillas fijas armadas con la operación y los parámetros ya reconocidos:
no se redacta nada nuevo. El código generado se audita con CanonAST antes de entregarse.

Se pide al final de la pregunta: «… como python», «… en csv», «… en json», «… en texto».
"""

import csv
import io
import json
import re
from typing import Any, Dict, Optional, Tuple

PATRON_FORMATO = re.compile(r"\s*(?:,|\s)\s*(?:como|en|formato)\s+(python|py|codigo|código|csv|json|texto|txt)\s*[?.!]*\s*$", re.IGNORECASE)
EXTENSION = {"python": "py", "csv": "csv", "json": "json", "texto": "txt"}


def separar_formato(pregunta: str) -> Tuple[str, Optional[str]]:
    """(pregunta sin el pedido de formato, formato normalizado o None)."""
    m = PATRON_FORMATO.search(pregunta or "")
    if not m:
        return pregunta, None
    f = m.group(1).lower()
    f = {"py": "python", "codigo": "python", "código": "python", "txt": "texto"}.get(f, f)
    return pregunta[: m.start()].rstrip(), f


def _d(v: str) -> str:
    return f'Decimal("{v}")'


def codigo_python(operacion: str, entrada: Dict[str, Any], decimales: int) -> Optional[str]:
    """Script mínimo que reproduce la operación con the_omnikernel; None si la operación no tiene plantilla."""
    cab = [
        "# Reproduce el cálculo con the_omnikernel 1.0.0 (pip install the_omnikernel-1.0.0-py3-none-any.whl)",
        "from decimal import Decimal",
        "from the_omnikernel import TheOmnikernel, LBCU, certificar_decimales, tanh_decimal, pow_decimal",
        "",
        f"D = {int(decimales)}",
        "ok = TheOmnikernel(decimales=D)",
        "",
    ]
    e = entrada
    if operacion == "SemillaUnidad1.deducir":
        nombres = e.get("constantes")
        lista = repr(nombres) if nombres else "[f for f in ok.semilla.__dataclass_fields__]"
        cuerpo = [f"for nombre in {lista}:", "    print(nombre, '=', certificar_decimales(getattr(ok.semilla, nombre), D))"]
    elif operacion == "SelectorSSigma.optimizar_corredor_entero":
        cuerpo = [f"r = ok.solver.optimizar_corredor_entero(z_max={int(e['Z'])})",
                  "print('A_estrella =', r['vector_A_optimo'][-1])",
                  "print('pares_enteros_evaluados =', r['pares_enteros_evaluados'])",
                  "print('residuo_modular_medio =', r['residuo_modular_medio'])"]
    elif operacion == "SelectorSSigma.poligono_discreto_sin_pi":
        cuerpo = [f"for k, v in ok.solver.poligono_discreto_sin_pi({int(e['N'])}).a_dict(D).items():", "    print(k, '=', v)"]
    elif operacion in ("LBCU.fragilidad", "LBCU.h_estructural", "LBCU.H"):
        metodo = operacion.split(".")[1]
        cuerpo = [f"print('{metodo} =', certificar_decimales(ok.lbcu.{metodo}({_d(e['LI'])}), D))"]
    elif operacion in ("PerfilAcoplamiento.pliegue_m6_sin_zstar", "PerfilAcoplamiento.reparto_radial_cuadratico"):
        metodo, arg = operacion.split(".")[1], ("z" if "pliegue" in operacion else "x")
        cuerpo = [f"for k, v in ok.perfil.{metodo}({_d(e[arg])}).items():", "    print(k, '=', certificar_decimales(v, D))"]
    elif operacion.startswith("PerfilAcoplamiento.") and operacion.split(".")[1] in (
            "funcion_forma_decimal", "derivada_acoplamiento_decimal", "nivel_acoplamiento_decimal"):
        metodo = operacion.split(".")[1]
        cuerpo = [f"print('{metodo} =', certificar_decimales(ok.perfil.{metodo}({_d(e['x'])}), D))"]
    elif operacion.startswith("PerfilAcoplamiento.velocidad_maxima_propagacion"):
        cuerpo = ["print('velocidad_maxima_propagacion =', certificar_decimales(ok.perfil.velocidad_maxima_propagacion(), D))",
                  "print('frecuencia_actualizacion =', certificar_decimales(ok.perfil.frecuencia_actualizacion(), D))"]
    elif operacion == "LBCU":
        cuerpo = [f"b = LBCU({_d(e['Q'])}, {_d(e['Sigma'])}, {_d(e['tauC'])})",
                  "print('phi_norm =', certificar_decimales(b.phi_norm, D))",
                  "print('estado =', b.clasificar_cero())",
                  "print('Re_TCDS =', certificar_decimales(b.re_tcds(), D))",
                  "print('kappa =', certificar_decimales(b.kappa(), D))",
                  "print('kappa_dinamica =', certificar_decimales(b.kappa_dinamica(), D))",
                  "print('verificar =', b.verificar())"]
    elif operacion == "tanh_decimal":
        cuerpo = [f"print('tanh =', certificar_decimales(tanh_decimal({_d(e['x'])}), D))"]
    elif operacion == "pow_decimal":
        cuerpo = [f"print('pow =', certificar_decimales(pow_decimal({_d(e['base'])}, {_d(e['exp'])}), D))"]
    elif operacion == "SelectorSSigma.evaluar_malla":
        nodos = ", ".join(f"({_d(a)}, {_d(b)}, {_d(c)})" for a, b, c in e["nodos"])
        cuerpo = [f"d = ok.solver.evaluar_malla('Malla del usuario', [{nodos}])",
                  "for k, v in d.a_dict(D).items():", "    print(k, '=', v)"]
    elif operacion == "TheOmnikernel.autodiagnostico_completo":
        cuerpo = ["import json", "print(json.dumps(ok.autodiagnostico_completo(), indent=2, ensure_ascii=False))"]
    else:
        return None
    return "\n".join(cab + cuerpo) + "\n"


def entregable(formato: str, respuesta: Any, base_nombre: str) -> Dict[str, str]:
    """CSV, JSON o texto con los valores tal como están en la respuesta (sin redondear ni recortar)."""
    nombre = re.sub(r"[^A-Za-z0-9_.-]+", "_", base_nombre).strip("_")[:60] or "resultado"
    if formato == "json":
        contenido = json.dumps(respuesta, ensure_ascii=False, indent=2) + "\n"
    elif formato == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        if isinstance(respuesta, dict):
            w.writerow(["clave", "valor"])
            for k, v in respuesta.items():
                w.writerow([k, json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v])
        elif isinstance(respuesta, list) and respuesta and all(isinstance(x, dict) for x in respuesta):
            columnas = list(respuesta[0].keys())
            w.writerow(columnas)
            for x in respuesta:
                w.writerow([x.get(c) for c in columnas])
        elif isinstance(respuesta, list):
            w.writerow(["valor"])
            for x in respuesta:
                w.writerow([x])
        else:
            w.writerow(["valor"])
            w.writerow([respuesta])
        contenido = buf.getvalue()
    else:
        if isinstance(respuesta, dict):
            contenido = "\n".join(f"{k} = {v}" for k, v in respuesta.items()) + "\n"
        elif isinstance(respuesta, list):
            contenido = "\n".join(str(x) for x in respuesta) + "\n"
        else:
            contenido = f"{respuesta}\n"
    return {"formato": formato, "nombre": f"{nombre}.{EXTENSION[formato]}", "contenido": contenido}
