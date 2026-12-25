# -*- coding: utf-8 -*-
"""
INTERLOCUTOR OMNIKERNEL — conversación determinista que opera solo con `the_omnikernel`
======================================================================================

Qué es y qué no es
------------------
No es una red neuronal ni un modelo generativo: `the_omnikernel` no contiene ningún modelo de lenguaje,
así que nada aquí "redacta" texto nuevo. El interlocutor hace solo dos cosas, y las dos son reproducibles:

  1. CÁLCULO: ejecuta las funciones de la librería (semilla desde Decimal(1), LBCU, PerfilAcoplamiento,
     SelectorSSigma) y devuelve el valor tal como lo certifica `certificar_decimales`.
  2. CONSULTA DOCUMENTAL: busca en un corpus de textos el fragmento que contiene más términos de la
     pregunta y lo devuelve LITERAL, con su cita. No resume, no parafrasea, no opina.

Cada respuesta pasa por la compuerta de la propia librería (`EVetoGate.juzgar` + `EscudoDocumental`),
que decide una de sus cuatro salidas: RESPUESTA_DEMOSTRADA, EXTRAPOLADO_CON_RESERVA_EXPRESA,
PUENTE_PEDIR_FALTANTE o SILENCIO. Cada turno queda sellado con `SelloForense` (SHA-256) y encadenado
en una raíz de Merkle.

Neutralidad: el interlocutor no añade juicios propios; su texto fijo se limita a etiquetas y a la lista
de lo que falta. Lo que cita es lo que dice el corpus: si el corpus tiene un sesgo, la cita lo conserva,
con su fuente a la vista para que se pueda revisar.

Reglas explícitas (todas con enteros o Decimal; sin azar, sin estadística)
-------------------------------------------------------------------------
  • Términos de una frase: palabras de 3 o más letras, en minúsculas y sin acentos, quitando la lista
    fija PALABRAS_VACIAS; se comparan por su raíz (se quita una terminación de la lista fija SUFIJOS).
  • Invariantes: lo que extrae `EscudoDocumental.extraer_invariantes` (montos, fechas, expedientes, …).
  • Fragmento elegido: el que comparte más términos con la pregunta; empate → más invariantes de la
    pregunta presentes; empate → el más corto; empate → el primero en el corpus. Si es un título
    markdown, se toma la sección completa que encabeza.
  • Sigma = términos de la pregunta presentes en el fragmento / términos de la pregunta.
  • Q     = invariantes de la pregunta presentes en el fragmento / invariantes de la pregunta (1 si no hay).
  • tau_C = 1 si el fragmento comparte al menos un término; 0 si no comparte ninguno.
  • Con esos tres valores decide `EVetoGate.juzgar`, con sus propias fronteras (Sigma_eq, Q_eq, M_proj < 3).
  • Un cálculo de la librería es un resultado cerrado: Q = Sigma = 1, tau_C = 1.

Carga de la librería
--------------------
`cargar_omnikernel()` usa la misma función del conector (`asegurar_the_omnikernel`): abre la bóveda
cifrada en RAM con el Secret `OMNIKERNEL_VAULT_KEY`, o usa un paquete ya instalado. El `.whl` en claro
nunca se guarda en este repositorio.
"""

from dataclasses import fields
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
import json
import os
import re
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

DIR_AQUI = os.path.dirname(os.path.abspath(__file__))
DIR_REPO = os.path.dirname(DIR_AQUI)
VERSION_INTERLOCUTOR = "1.0.0"
DECIMALES_POR_OMISION = 80
DECIMALES_MAXIMOS = 600
Z_MAXIMO = 400
N_CUERDAS_MAXIMO = 3600

PALABRAS_VACIAS = frozenset("""
que qué cual cuál cuales cuáles quien quién quienes como cómo cuando cuándo donde dónde cuanto cuánto cuanta
cuánta cuantos cuántos porque por para con sin sobre entre desde hasta hacia contra segun según ante bajo tras
los las del una uno unos unas este esta estos estas ese esa esos esas aquel aquella aquellos aquellas eso esto
aquello sus suyo suya mis tus nuestro nuestra nuestros nuestras vuestro vuestra son ser sea era fue han has hay
haber esta está estan están estar soy eres somos sido tiene tienen tener puede pueden poder hace hacen hacer
dice dicen decir dime explica explicame explícame cuentame cuéntame quiero saber favor mas más muy tambien
también pero solo sólo cada todo toda todos todas otro otra otros otras mismo misma algo alguno alguna nada
ningun ningún ninguna and the for with what which who how why when where este estas aqui aquí alli allí ahi ahí
""".split())

PATRON_PALABRA = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}")
PATRON_NUM = r"[+-]?\d+(?:\.\d+)?"
EXTENSIONES_CORPUS = (".txt", ".md")


# ---------------------------------------------------------------------------------------------
# Carga de la librería (exclusivamente the_omnikernel)
# ---------------------------------------------------------------------------------------------

def cargar_omnikernel() -> Tuple[Any, Dict[str, Any]]:
    """Devuelve (módulo the_omnikernel, metadatos de carga) usando la misma vía que el conector MCP."""
    if DIR_REPO not in sys.path:
        sys.path.insert(0, DIR_REPO)
    try:
        import servidor_mcp_caja_cerrada as conector  # misma carpeta raíz del repositorio
        return conector.asegurar_the_omnikernel()
    except ImportError:
        import importlib
        mod = importlib.import_module("the_omnikernel")
        return mod, {"origen_carga": "site_packages_activo", "version": getattr(mod, "__version__", "?")}


# ---------------------------------------------------------------------------------------------
# Texto: términos y fragmentos
# ---------------------------------------------------------------------------------------------

def sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


VACIAS_NORMALIZADAS = frozenset(sin_acentos(x) for x in PALABRAS_VACIAS)


# Raíz de un término: se quita UNA terminación de esta lista fija (la primera que coincide, de la más larga a la
# más corta) si quedan al menos 4 letras. Así «apago» y «apagar» comparten la raíz «apag».
SUFIJOS = ("amientos", "imientos", "aciones", "iciones", "amiento", "imiento", "acion", "icion", "ciones", "mente",
           "iendo", "ando", "ados", "adas", "idos", "idas", "ado", "ada", "ido", "ida", "ar", "er", "ir", "as", "es",
           "os", "an", "en", "a", "e", "o", "s")


def raiz(palabra: str) -> str:
    for suf in SUFIJOS:
        if palabra.endswith(suf) and len(palabra) - len(suf) >= 4:
            return palabra[: -len(suf)]
    return palabra


def terminos(texto: str) -> List[Tuple[str, str]]:
    """Pares (raíz, palabra) de contenido, en orden de aparición y sin raíces repetidas (regla explícita)."""
    vistos: List[Tuple[str, str]] = []
    raices = set()
    for w in PATRON_PALABRA.findall(texto or ""):
        t = sin_acentos(w.lower())
        if t in VACIAS_NORMALIZADAS:
            continue
        r = raiz(t)
        if r not in raices:
            raices.add(r)
            vistos.append((r, w))
    return vistos


def partir_en_fragmentos(texto: str, fuente: str) -> List[Dict[str, Any]]:
    """Líneas y, dentro de ellas, oraciones (no corta decimales como 1.5). Cada fragmento recuerda el título
    markdown (línea que empieza con #) bajo el que está, para poder devolver la sección completa."""
    frags: List[Dict[str, Any]] = []
    seccion: Optional[int] = None
    for linea in (texto or "").split("\n"):
        linea = linea.strip()
        if not linea:
            continue
        es_titulo = linea.startswith("#")
        for oracion in ([linea] if es_titulo else re.split(r"(?<=[^\d\s][.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡\"«(*`#-])", linea)):
            o = oracion.strip()
            if not o or not terminos(o):
                continue
            n = len(frags) + 1
            if es_titulo:
                seccion = n
            frags.append({"fuente": fuente, "n": n, "texto": o, "titulo": es_titulo, "seccion": seccion})
    return frags


def texto_de_seccion(frags: List[Dict[str, Any]], f: Dict[str, Any]) -> str:
    """Si el fragmento es un título, la sección literal que encabeza; si no, el propio fragmento."""
    if not f["titulo"]:
        return f["texto"]
    return "\n".join(x["texto"] for x in frags if x["fuente"] == f["fuente"] and x["seccion"] == f["n"])


# ---------------------------------------------------------------------------------------------
# Interlocutor
# ---------------------------------------------------------------------------------------------

class InterlocutorOmnikernel:
    def __init__(self, mod_omni: Any, rutas_corpus: Optional[List[str]] = None) -> None:
        self.ok = mod_omni
        self._kernels: Dict[int, Any] = {}
        self.fragmentos: List[Dict[str, Any]] = []
        self.fuentes: List[str] = []
        self.hojas_merkle: List[str] = []
        for ruta in (rutas_corpus or []):
            self.agregar_ruta(ruta)

    # ---------- corpus
    def agregar_texto(self, texto: str, fuente: str) -> int:
        nuevos = partir_en_fragmentos(texto, fuente)
        self.fragmentos.extend(nuevos)
        if nuevos and fuente not in self.fuentes:
            self.fuentes.append(fuente)
        return len(nuevos)

    def agregar_ruta(self, ruta: str) -> int:
        total = 0
        archivos: List[str] = []
        if os.path.isdir(ruta):
            for raiz, _, nombres in os.walk(ruta):
                archivos += [os.path.join(raiz, n) for n in nombres if n.lower().endswith(EXTENSIONES_CORPUS)]
        elif os.path.isfile(ruta):
            archivos = [ruta]
        for a in sorted(archivos):
            with open(a, "r", encoding="utf-8") as fh:
                total += self.agregar_texto(fh.read(), os.path.relpath(a, DIR_REPO))
        return total

    # ---------- núcleo de la librería
    def kernel(self, decimales: int) -> Any:
        d = max(10, min(DECIMALES_MAXIMOS, int(decimales)))
        if d not in self._kernels:
            self._kernels[d] = self.ok.TheOmnikernel(decimales=d)
        self.ok.configurar_precision(d, 180, 40)
        return self._kernels[d]

    def cert(self, valor: Any, decimales: int) -> str:
        return self.ok.certificar_decimales(valor, decimales)

    # ---------- compuerta y sello
    def _compuerta(self, ident: str, Q: Decimal, Sigma: Decimal, tau: int, origen: str, candidato: str,
                   faltantes: Optional[List[str]], decimales: int) -> Dict[str, Any]:
        k = self.kernel(decimales)
        return k.eveto.juzgar(ident, Q, Sigma, tau, origen, candidato, faltantes).a_dict()

    def _sellar(self, cuerpo: Dict[str, Any]) -> Dict[str, Any]:
        sf = self.ok.SelloForense
        hoja = sf.sha256_canonico(cuerpo)  # sin marca de tiempo: misma pregunta → misma hoja
        self.hojas_merkle.append(hoja)
        acta = sf.sellar_acta(cuerpo)
        acta["hoja_merkle_sha256"] = hoja
        acta["raiz_merkle_conversacion"] = sf.raiz_merkle(self.hojas_merkle)
        acta["turno"] = len(self.hojas_merkle)
        return acta

    # ---------- cálculo
    def _calculo(self, pregunta: str, decimales: int) -> Optional[Dict[str, Any]]:
        p = pregunta.strip()
        pl = sin_acentos(p.lower())
        k = self.kernel(decimales)
        s = k.semilla
        nombres_semilla = [f.name for f in fields(s)]

        def num(m: str) -> Decimal:
            return Decimal(m)

        m = re.search(r"\ba\s*\*?\s*\(\s*z\s*=\s*(\d+)\s*\)|\bcorredor\b.*?\bz\s*=\s*(\d+)", pl)
        if m:
            z = int(m.group(1) or m.group(2))
            if not 1 <= z <= Z_MAXIMO:
                raise ValueError(f"Z debe estar entre 1 y {Z_MAXIMO}.")
            r = k.solver.optimizar_corredor_entero(z_max=z)
            amax = int((s.phi2 * Decimal(z)).to_integral_value(rounding=ROUND_FLOOR)) if z > 1 else 2
            return {"operacion": "SelectorSSigma.optimizar_corredor_entero", "entrada": {"Z": z},
                    "resultado": {"A_estrella": r["vector_A_optimo"][-1], "corredor": [2 * z if z > 1 else 1, amax],
                                  "pares_enteros_evaluados": r["pares_enteros_evaluados"],
                                  "residuo_modular_medio": r["residuo_modular_medio"]}}

        m = re.search(r"\bpoligono\b.*?\bn\s*=\s*(\d+)", pl)
        if m:
            n = int(m.group(1))
            if not 1 <= n <= N_CUERDAS_MAXIMO:
                raise ValueError(f"N debe estar entre 1 y {N_CUERDAS_MAXIMO}.")
            return {"operacion": "SelectorSSigma.poligono_discreto_sin_pi", "entrada": {"N": n},
                    "resultado": k.solver.poligono_discreto_sin_pi(n).a_dict(decimales)}

        m = re.search(r"\bfragilidad\s*\(\s*li\s*=\s*(" + PATRON_NUM + r")\s*\)", pl)
        if m:
            return {"operacion": "LBCU.fragilidad", "entrada": {"LI": m.group(1)},
                    "resultado": {"fragilidad": self.cert(k.lbcu.fragilidad(num(m.group(1))), decimales)}}

        m = re.search(r"\bh\s*\(\s*(?i:li)\s*=\s*(" + PATRON_NUM + r")\s*\)", p)
        if m:
            return {"operacion": "LBCU.h_estructural", "entrada": {"LI": m.group(1)},
                    "resultado": {"h": self.cert(k.lbcu.h_estructural(num(m.group(1))), decimales)}}

        m = re.search(r"\bH\s*\(\s*(?i:li)\s*=\s*(" + PATRON_NUM + r")\s*\)", p)
        if m:
            return {"operacion": "LBCU.H", "entrada": {"LI": m.group(1), "H_base": "1"},
                    "resultado": {"H": self.cert(k.lbcu.H(num(m.group(1))), decimales)}}

        m = re.search(r"\bpliegue\b.*?\bz\s*=\s*(" + PATRON_NUM + r")", pl)
        if m:
            r = k.perfil.pliegue_m6_sin_zstar(num(m.group(1)))
            return {"operacion": "PerfilAcoplamiento.pliegue_m6_sin_zstar", "entrada": {"z": m.group(1)},
                    "resultado": {kk: self.cert(v, decimales) for kk, v in r.items()}}

        m = re.search(r"\bradial\b.*?\bx\s*=\s*(" + PATRON_NUM + r")", pl)
        if m:
            r = k.perfil.reparto_radial_cuadratico(num(m.group(1)))
            return {"operacion": "PerfilAcoplamiento.reparto_radial_cuadratico", "entrada": {"x": m.group(1)},
                    "resultado": {kk: self.cert(v, decimales) for kk, v in r.items()}}

        m = re.search(r"\blbcu\b.*?\bq\s*=\s*(" + PATRON_NUM + r").*?\bsigma\s*=\s*(" + PATRON_NUM + r")"
                      r"(?:.*?\btau(?:_?c)?\s*=\s*(" + PATRON_NUM + r"))?", pl)
        if m:
            b = self.ok.LBCU(num(m.group(1)), num(m.group(2)), num(m.group(3) or "1"))
            return {"operacion": "LBCU", "entrada": {"Q": m.group(1), "Sigma": m.group(2), "tauC": m.group(3) or "1"},
                    "resultado": {"phi_norm": self.cert(b.phi_norm, decimales), "estado": b.clasificar_cero(),
                                  "Re_TCDS": self.cert(b.re_tcds(), decimales)}}

        if re.search(r"\bautodiagnostico\b", pl):
            return {"operacion": "TheOmnikernel.autodiagnostico_completo", "entrada": {},
                    "resultado": k.autodiagnostico_completo()["cuerpo_certificado"]}

        if re.search(r"\b(semilla|constantes)\b", pl):
            return {"operacion": "SemillaUnidad1.deducir", "entrada": {},
                    "resultado": {n: self.cert(getattr(s, n), decimales) for n in nombres_semilla}}

        pedidas = [n for n in nombres_semilla if re.search(r"(?<![a-z0-9_])" + re.escape(n.lower()) + r"(?![a-z0-9_])", pl)]
        if pedidas:
            return {"operacion": "SemillaUnidad1.deducir", "entrada": {"constantes": pedidas},
                    "resultado": {n: self.cert(getattr(s, n), decimales) for n in pedidas}}
        return None

    # ---------- consulta documental
    def _consulta(self, pregunta: str, texto_fuente: Optional[str]) -> Dict[str, Any]:
        frags = partir_en_fragmentos(texto_fuente, "texto_fuente") if texto_fuente else self.fragmentos
        tq = terminos(pregunta)
        iq = self.ok.EscudoDocumental.extraer_invariantes(pregunta)
        norm = self.ok.EscudoDocumental.normalizar_clave
        mejor = None
        for idx, f in enumerate(frags):
            texto_f = texto_de_seccion(frags, f)
            rf = {r for r, _ in terminos(texto_f)}
            comunes = [(r, w) for r, w in tq if r in rf]
            claves_f = {norm(x) for x in self.ok.EscudoDocumental.extraer_invariantes(texto_f)}
            inv_ok = [x for x in iq if norm(x) in claves_f]
            clave = (len(comunes), len(inv_ok), -len(texto_f), -idx)
            if mejor is None or clave > mejor[0]:
                mejor = (clave, f, texto_f, comunes, inv_ok)
        if mejor is None:
            return {"fragmento": None, "texto": "", "terminos_pregunta": tq, "comunes": [], "invariantes_pregunta": iq, "invariantes_ok": []}
        _, f, texto_f, comunes, inv_ok = mejor
        return {"fragmento": f, "texto": texto_f, "terminos_pregunta": tq, "comunes": comunes,
                "invariantes_pregunta": iq, "invariantes_ok": inv_ok}

    # ---------- turno
    def responder(self, pregunta: str, texto_fuente: Optional[str] = None,
                  decimales: int = DECIMALES_POR_OMISION) -> Dict[str, Any]:
        decimales = max(10, min(DECIMALES_MAXIMOS, int(decimales)))
        pregunta = (pregunta or "").strip()
        base = {"interlocutor": f"Interlocutor Omnikernel v{VERSION_INTERLOCUTOR}", "pregunta": pregunta, "decimales": decimales}

        if pregunta.lower() in ("ayuda", "help", "?"):
            return self._sellar({**base, "tipo": "AYUDA", "decision": "RESPUESTA_DEMOSTRADA", "respuesta": AYUDA})

        try:
            calc = None if texto_fuente else self._calculo(pregunta, decimales)
        except (ValueError, InvalidOperation, ArithmeticError) as exc:
            calc = {"error": f"{type(exc).__name__}: {exc}"}

        if calc is not None:
            if "error" in calc:
                ver = self._compuerta("CALCULO", Decimal(1), Decimal(0), 0, "", "", None, decimales)
                return self._sellar({**base, "tipo": "CALCULO", "decision": ver["decision"], "veredicto": ver,
                                     "respuesta": None, "motivo": calc["error"]})
            texto = json.dumps(calc["resultado"], ensure_ascii=False, sort_keys=True)
            ver = self._compuerta("CALCULO", Decimal(1), Decimal(1), 1, texto, texto, None, decimales)
            return self._sellar({**base, "tipo": "CALCULO", "decision": ver["decision"], "veredicto": ver,
                                 "operacion": calc["operacion"], "entrada": calc["entrada"], "respuesta": calc["resultado"]})

        c = self._consulta(pregunta, texto_fuente)
        nq, ni = len(c["terminos_pregunta"]), len(c["invariantes_pregunta"])
        sigma = (Decimal(len(c["comunes"])) / Decimal(nq)) if nq else Decimal(0)
        q = (Decimal(len(c["invariantes_ok"])) / Decimal(ni)) if ni else Decimal(1)
        tau = 1 if c["comunes"] else 0
        faltan = [w for r, w in c["terminos_pregunta"] if (r, w) not in c["comunes"]] + \
                 [x for x in c["invariantes_pregunta"] if x not in c["invariantes_ok"]]
        f = c["fragmento"]
        origen = c["texto"]
        ver = self._compuerta("CONSULTA", q, sigma, tau, origen, origen, faltan or None, decimales)
        cuerpo = {**base, "tipo": "CONSULTA_DOCUMENTAL", "decision": ver["decision"], "veredicto": ver,
                  "reglas": {"Sigma": f"{len(c['comunes'])}/{nq}", "Q": f"{len(c['invariantes_ok'])}/{ni}" if ni else "1 (sin invariantes)",
                             "tau_C": tau, "terminos_pregunta": [w for _, w in c["terminos_pregunta"]],
                             "terminos_hallados": [w for _, w in c["comunes"]]},
                  "fragmentos_en_corpus": len(self.fragmentos) if not texto_fuente else None}
        if ver["decision"] in ("RESPUESTA_DEMOSTRADA", "EXTRAPOLADO_CON_RESERVA_EXPRESA") and f:
            cuerpo["respuesta"] = origen
            cuerpo["cita"] = f"{f['fuente']} · " + (f"sección del fragmento {f['n']}" if f["titulo"] else f"fragmento {f['n']}")
            if ver["decision"] == "EXTRAPOLADO_CON_RESERVA_EXPRESA":
                cuerpo["reserva_expresa"] = {"terminos_no_hallados": faltan}
        elif ver["decision"] == "PUENTE_PEDIR_FALTANTE":
            cuerpo["respuesta"] = None
            cuerpo["solicitar_unicamente"] = faltan
        else:
            cuerpo["respuesta"] = None
        return self._sellar(cuerpo)


AYUDA = (
    "Pregunta en texto libre: respondo con el fragmento literal del corpus que más términos comparte, con su cita, "
    "o pido solo lo que falta, o guardo silencio. Cálculos con la librería: 'constantes' · 'phi0 alpha_puro n_top' "
    "(cualquier campo de SemillaUnidad1) · 'A*(Z=26)' · 'poligono N=360' · 'h(LI=0.5)' · 'H(LI=0.5)' · "
    "'fragilidad(LI=0.5)' · 'pliegue z=1.5' · 'radial x=2' · 'lbcu Q=0.5 Sigma=0.8 tau=1' · 'autodiagnostico'. "
    "Decimales: 10 a 600 (por omisión 80)."
)


def crear_interlocutor(rutas_corpus: Optional[List[str]] = None) -> InterlocutorOmnikernel:
    mod, _ = cargar_omnikernel()
    if rutas_corpus is None:
        rutas_corpus = [os.path.join(DIR_AQUI, "corpus"), os.path.join(DIR_REPO, "README.md")]
    return InterlocutorOmnikernel(mod, rutas_corpus)
