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
    Además, identificadores exactos (PATRON_IDENT): «B», «E11», «Z1», «R4», «55».
  • Invariantes: lo que extrae `EscudoDocumental.extraer_invariantes` (montos, fechas, expedientes, …).
  • Fragmento elegido: el que comparte más términos con la pregunta; empate → más invariantes de la
    pregunta presentes; empate → el más corto; empate → el primero en el corpus. Si es un título
    markdown, se toma la sección completa que encabeza.
  • Sigma = términos de la pregunta presentes en el fragmento / términos de la pregunta.
  • Q     = invariantes de la pregunta presentes en el fragmento / invariantes de la pregunta (1 si no hay).
  • tau_C = 1 si el fragmento comparte al menos un término; 0 si no comparte ninguno.
  • Con esos tres valores decide `EVetoGate.juzgar`, con sus propias fronteras (Sigma_eq, Q_eq, M_proj < 3).
  • Un cálculo de la librería es un resultado cerrado: Q = Sigma = 1, tau_C = 1.

Fuentes, en este orden de prioridad
-----------------------------------
  1. MEMORIA (fuente primaria): lo que tú le das (.xlsx, .txt/.md, texto, URL guardada), cifrado en
     `interlocutor/memoria.vault.json`. Ver `memoria.py`.
  2. TEXTO DEL TURNO: el `texto_fuente` que mandes con una pregunta (solo vale para esa pregunta).
  3. FUENTE EXTERNA: una `url` que mandes con la pregunta; se cita con URL y SHA-256 y no entra a la memoria
     salvo que la agregues.
  En un .xlsx se puede pedir una celda exacta: `Hoja!E11` (o el prefijo único de la hoja: `03!E11`).

Cuando falta algo (más reglas explícitas)
-----------------------------------------
  • Cálculo pedido con parámetros faltantes ('calcula pliegue', 'h(' sin LI=…): tau_C = −1 → la compuerta
    responde PUENTE_PEDIR_FALTANTE con la lista exacta de parámetros.
  • Pregunta con términos que no aparecen en ninguna fuente: tau_C = −1 → PUENTE_PEDIR_FALTANTE pidiendo un dato
    o una fuente (texto, .xlsx o URL) sobre esos términos.
  • Si la pregunta trae un invariante (fecha, monto, expediente) que la fuente no tiene: Q = 0 → SILENCIO.
  • Una respuesta literal no pasa de MAX_CARACTERES_RESPUESTA: si la sección de un título es más larga, se cita
    solo el fragmento (nunca se corta un texto a la mitad).

Carga de la librería
--------------------
`cargar_omnikernel()` usa la misma función del conector (`asegurar_the_omnikernel`): abre la bóveda
cifrada en RAM con el Secret `OMNIKERNEL_VAULT_KEY`, o usa un paquete ya instalado. El `.whl` en claro
nunca se guarda en este repositorio.
"""

from dataclasses import fields
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from fractions import Fraction
import json
import os
import re
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

DIR_AQUI = os.path.dirname(os.path.abspath(__file__))
DIR_REPO = os.path.dirname(DIR_AQUI)
VERSION_INTERLOCUTOR = "1.4.0"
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
EXTENSIONES_CORPUS = (".txt", ".md", ".xlsx")
MAX_CARACTERES_RESPUESTA = 1500
BITACORA_MAXIMA = 200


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


# Identificadores: letras mayúsculas cortas o claves con dígitos («B», «E11», «Z1», «R4», «55»). Cuentan como
# términos exactos (sin raíz, distinguiendo mayúsculas). Una sola letra al inicio de la pregunta no cuenta
# («A qué hora…»).
PATRON_IDENT = re.compile(r"(?<![\w\-.,/])([A-Za-zÑñ]{1,4}_[A-Za-z0-9]{1,6}|[A-ZÑ]{1,3}\d{0,4}|[A-Za-z]{0,3}\d+[A-Za-z]?\d*)(?![\w\-.,/%])")
# Símbolos griegos (φ, κ, Σ, τ, …): términos exactos aunque vayan pegados a exponentes o subíndices (φ², φ⁻³, Σ_eq).
PATRON_GRIEGO = re.compile(r"[\u0370-\u03FF]")
# Nombre latino de cada letra griega (transliteración, no sinónimo): «phi» y «φ» son el mismo término;
# en minúscula la letra minúscula, con mayúscula inicial la mayúscula («Sigma» → Σ, como en la librería).
LETRAS_GRIEGAS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ",
    "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "omicron": "ο", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
}


def clave_griega(palabra: str) -> Optional[str]:
    letra = LETRAS_GRIEGAS.get(palabra.lower())
    if letra is None:
        return None
    return "#" + (letra.upper() if palabra[:1].isupper() and palabra[1:].islower() else letra)


# Sinónimos de uso general en español (lista fija). Solo palabras comunes: ningún término propio del marco
# se renombra ni se iguala con otro. Cada grupo comparte una clave «~primera palabra».
SINONIMOS = (
    ("apagar", "detener", "parar", "cancelar", "terminar", "cerrar"),
    ("encender", "iniciar", "arrancar", "activar", "prender", "abrir", "lanzar"),
    ("valor", "cifra", "cantidad", "magnitud", "resultado"),
    ("formula", "expresion", "ecuacion"),
    ("calcular", "computar", "obtener", "sacar", "evaluar"),
    ("hoja", "pestana"),
    ("celda", "casilla"),
    ("archivo", "documento", "fichero"),
    ("mostrar", "ver", "ensenar", "desplegar", "listar"),
    ("cambiar", "modificar", "editar", "actualizar"),
    ("borrar", "eliminar", "quitar", "suprimir"),
    ("guardar", "almacenar", "conservar", "respaldar"),
    ("subir", "cargar", "agregar", "anadir", "incorporar"),
    ("llave", "clave", "contrasena", "token"),
    ("error", "fallo", "falla", "problema"),
    ("pagina", "sitio", "web"),
    ("pregunta", "consulta"),
    ("explicar", "describir", "definir"),
)
# Formas que cuentan: la palabra exacta y su plural; en los verbos (terminados en -ar, -er, -ir) también su raíz,
# para que «apago», «apagas» o «apagando» caigan en el mismo grupo. Las raíces de sustantivos no se usan
# (evita que «cifrada» se confunda con «cifra»).
MAPA_SINONIMOS: Dict[str, str] = {}
for _grupo in SINONIMOS:
    for _p in _grupo:
        for _forma in (_p, _p + "s", _p + "es"):
            MAPA_SINONIMOS[_forma] = "~" + _grupo[0]
        if _p.endswith(("ar", "er", "ir")):
            MAPA_SINONIMOS["^" + raiz(_p)] = "~" + _grupo[0]


def terminos(texto: str, es_pregunta: bool = False) -> List[Tuple[str, str]]:
    """Pares (clave, palabra) de contenido, en orden y sin claves repetidas (regla explícita):
    palabras por su raíz y, además, identificadores exactos."""
    vistos: List[Tuple[str, str]] = []
    claves = set()
    for w in PATRON_PALABRA.findall(texto or ""):
        t = sin_acentos(w.lower())
        if t in VACIAS_NORMALIZADAS:
            continue
        r = clave_griega(w) or MAPA_SINONIMOS.get(t) or MAPA_SINONIMOS.get("^" + raiz(t)) or raiz(t)
        if r not in claves:
            claves.add(r)
            vistos.append((r, w))
    for g in PATRON_GRIEGO.findall(texto or ""):
        if "#" + g not in claves:
            claves.add("#" + g)
            vistos.append(("#" + g, g))
    inicio = len(texto or "") - len((texto or "").lstrip(" ¿¡\"'«("))
    for m in PATRON_IDENT.finditer(texto or ""):
        tok = m.group(1)
        if es_pregunta and m.start() == inicio and len(tok) == 1:
            continue
        clave = "#" + tok
        if clave not in claves:
            claves.add(clave)
            vistos.append((clave, tok))
    return vistos


PATRON_FILA = re.compile(r"^([A-Z]+)(\d+)$")


def col_numero(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n


def es_seguimiento(pregunta: str) -> bool:
    """Pregunta de seguimiento: empieza con «y», «e», «ahora» o «con» (después de los signos de apertura)."""
    p = sin_acentos(pregunta.lower()).lstrip(" ¿¡\"'«(")
    return p.startswith(("y ", "e ", "ahora ", "con ")) or p in ("y?", "y")


def partir_en_fragmentos(texto: str, fuente: str, nivel: str = "CORPUS") -> List[Dict[str, Any]]:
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
            frags.append({"fuente": fuente, "n": n, "texto": o, "titulo": es_titulo, "seccion": seccion, "nivel": nivel})
    return frags


def texto_de_seccion(frags: List[Dict[str, Any]], f: Dict[str, Any]) -> str:
    """Si el fragmento es un título, la sección literal que encabeza; si no, el propio fragmento."""
    if not f["titulo"]:
        return f["texto"]
    t = "\n".join(x["texto"] for x in frags if x["fuente"] == f["fuente"] and x["seccion"] == f["n"])
    return t if len(t) <= MAX_CARACTERES_RESPUESTA else f["texto"]


def fragmentos_de_xlsx(datos: bytes, nombre: str, nivel: str) -> List[Dict[str, Any]]:
    from .lector_xlsx import filas_como_texto, leer_xlsx
    frags: List[Dict[str, Any]] = []
    for hoja, fila, texto in filas_como_texto(leer_xlsx(datos)):
        if terminos(texto) or EscudoInvariantes.hay(texto):
            frags.append({"fuente": f"{nombre} · {hoja}!fila {fila}", "n": fila, "texto": texto, "titulo": False,
                          "seccion": None, "nivel": nivel, "hoja": hoja})
    return frags


def normalizar_clave_invariante(item: str) -> str:
    """La misma normalización de EscudoDocumental.normalizar_clave (v1.0.0), para cuando el núcleo cargado
    (v2.0.0) no la expone: minúsculas, sin espacios, «$» ni comas, y «art.»/«artículo» → «articulo»."""
    return re.sub(r"[\s$,]", "", item.lower()).replace("art.", "articulo").replace("artículo", "articulo")


PALABRAS_PETICION_CONSTANTE = frozenset({"calcula", "calcular", "calculame", "valor", "de", "el", "la", "los", "las",
                                         "cuanto", "vale", "valen", "y", "e", "dame", "muestra", "constante", "constantes"})


def pide_constantes(pl: str, nombres_semilla: List[str]) -> bool:
    """La búsqueda suelta de constantes de la semilla solo responde cuando la pregunta pide esas constantes:
    todos sus términos significativos son nombres de constantes, o el nombre va precedido de «calcula»,
    «valor de» o «cuanto vale». Una frase larga o una evaluación de coherencia no se toma como cálculo."""
    if re.match(r"\s*coherencia\s*:", pl):
        return False
    nombres = {n.lower() for n in nombres_semilla}
    piezas = [w for w in re.findall(r"[a-z0-9_]+", pl) if not re.fullmatch(r"\d+", w)]
    significativos = [w for w in piezas if w not in VACIAS_NORMALIZADAS and w not in PALABRAS_PETICION_CONSTANTE]
    if significativos and all(w in nombres for w in significativos) and len(piezas) <= 12:
        return True
    alterna = "|".join(re.escape(n) for n in sorted(nombres, key=len, reverse=True))
    return bool(re.search(r"\b(?:calcul\w*|valor\s+de|cuanto\s+vale[n]?)\s+(?:(?:el|la|los|las)\s+)?(?:" + alterna + r")(?![a-z0-9_])", pl))


class EscudoInvariantes:
    """Puente a EscudoDocumental para decidir si una fila sin palabras (solo cifras) vale como fragmento."""
    escudo: Any = None

    @classmethod
    def hay(cls, texto: str) -> bool:
        return bool(cls.escudo.extraer_invariantes(texto)) if cls.escudo is not None else False


# ---------------------------------------------------------------------------------------------
# Interlocutor
# ---------------------------------------------------------------------------------------------

class InterlocutorOmnikernel:
    def __init__(self, mod_omni: Any, rutas_corpus: Optional[List[str]] = None, memoria: Any = None) -> None:
        self.ok = mod_omni
        EscudoInvariantes.escudo = mod_omni.EscudoDocumental
        self._kernels: Dict[int, Any] = {}
        self.memoria = memoria
        self.rutas_corpus = list(rutas_corpus or [])
        self.fragmentos: List[Dict[str, Any]] = []
        self.fuentes: List[str] = []
        self.libros: List[Tuple[str, str, Dict[str, Any], str]] = []   # (nombre, sha256, libro, nivel) de cada .xlsx
        self.hojas_merkle: List[str] = []
        self.bitacora: List[Dict[str, Any]] = []
        self._nombre_fuente = "texto_fuente"
        self._ultimo: Optional[Dict[str, Any]] = None
        self._formato: Optional[str] = None
        self._contexto: Optional[Dict[str, Any]] = None
        self.reconstruir()

    def reconstruir(self) -> None:
        """Fragmentos = memoria (primaria) + archivos del corpus del repositorio, en ese orden."""
        from .lector_xlsx import leer_xlsx
        self.fragmentos, self.fuentes, self.libros = [], [], []
        if self.memoria is not None:
            for e in self.memoria.entradas:
                datos = self.memoria.contenido(e)
                if e["tipo"] == "xlsx":
                    self.libros.append((e["nombre"], e["sha256"], leer_xlsx(datos), "PRIMARIA_MEMORIA"))
                    nuevos = fragmentos_de_xlsx(datos, e["nombre"], "PRIMARIA_MEMORIA")
                else:
                    nuevos = partir_en_fragmentos(datos.decode("utf-8", errors="replace"), e["nombre"], "PRIMARIA_MEMORIA")
                self.fragmentos.extend(nuevos)
                if nuevos:
                    self.fuentes.append(e["nombre"])
        for ruta in self.rutas_corpus:
            self.agregar_ruta(ruta)

    def agregar_a_memoria(self, nombre: str, tipo: str, contenido: bytes, origen: str) -> Dict[str, Any]:
        if self.memoria is None:
            raise RuntimeError("Este interlocutor no tiene memoria configurada.")
        if tipo == "xlsx":
            from .lector_xlsx import leer_xlsx
            leer_xlsx(contenido)  # valida que el archivo se pueda leer antes de guardarlo
        ficha = self.memoria.agregar(nombre, tipo, contenido, origen)
        self.reconstruir()
        return ficha

    # ---------- corpus
    def agregar_texto(self, texto: str, fuente: str, nivel: str = "CORPUS") -> int:
        nuevos = partir_en_fragmentos(texto, fuente, nivel)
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
            nombre = os.path.relpath(a, DIR_REPO)
            if a.lower().endswith(".xlsx"):
                # .xlsx puesto en el repositorio: fuente primaria pública, con consulta de celdas exactas
                from .lector_xlsx import leer_xlsx
                with open(a, "rb") as fh:
                    datos = fh.read()
                self.libros.append((nombre, self.ok.SelloForense.sha256_bytes(datos), leer_xlsx(datos), "PRIMARIA_REPOSITORIO"))
                nuevos = fragmentos_de_xlsx(datos, nombre, "PRIMARIA_REPOSITORIO")
                self.fragmentos.extend(nuevos)
                if nuevos:
                    self.fuentes.append(nombre)
                total += len(nuevos)
            else:
                with open(a, "r", encoding="utf-8") as fh:
                    total += self.agregar_texto(fh.read(), nombre, "PRIMARIA_REPOSITORIO")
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
    def _compuerta(self, ident: str, Q: Decimal, Sigma: Decimal, tau_c: int, origen: str, candidato: str,
                   faltantes: Optional[List[str]], decimales: int) -> Dict[str, Any]:
        k = self.kernel(decimales)
        return k.eveto.juzgar(ident, Q, Sigma, tau_c, origen, candidato, faltantes).a_dict()

    def _sellar(self, cuerpo: Dict[str, Any]) -> Dict[str, Any]:
        sf = self.ok.SelloForense
        formato = getattr(self, "_formato", None)
        if formato and cuerpo.get("respuesta") is not None:
            from .entregables import codigo_python, entregable
            base = cuerpo.get("operacion") or cuerpo.get("tipo", "resultado")
            if formato == "python":
                codigo = codigo_python(cuerpo["operacion"], cuerpo.get("entrada", {}), cuerpo["decimales"]) \
                    if cuerpo.get("tipo") in ("CALCULO", "COHERENCIA_INTERACTIVA") and cuerpo.get("operacion") else None
                if codigo:
                    aud = self.ok.CanonAST.auditar_codigo(codigo, "reproducir.py")
                    cuerpo["entregable"] = {"formato": "python", "nombre": "reproducir_" + re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").lower() + ".py",
                                            "contenido": codigo,
                                            "auditoria_canon_ast": {"total_riesgos_deriva": aud["total_riesgos_deriva"],
                                                                    "es_limpio_base10": aud["es_limpio_base10"]}}
                else:
                    cuerpo["entregable"] = {"formato": "python", "nota": "Solo los cálculos de la librería y las evaluaciones de coherencia o equilibrio tienen código; pide csv, json o texto."}
            else:
                cuerpo["entregable"] = entregable(formato, cuerpo["respuesta"], base)
        if getattr(self, "_contexto", None):
            cuerpo["contexto"] = self._contexto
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
                                  "Re_TCDS": self.cert(b.re_tcds(), decimales),
                                  "kappa": self.cert(b.kappa(), decimales),
                                  "kappa_dinamica": self.cert(b.kappa_dinamica(), decimales),
                                  "verificar": b.verificar()}}

        # PerfilAcoplamiento: forma, derivada y nivel de acoplamiento en x (LI0 y R de la librería por omisión)
        for clave, metodo, etiqueta in (("forma", "funcion_forma_decimal", "f"),
                                        ("derivada", "derivada_acoplamiento_decimal", "dLI_dx"),
                                        ("nivel", "nivel_acoplamiento_decimal", "LI")):
            m = re.search(r"\b" + clave + r"\b.*?\bx\s*=\s*(" + PATRON_NUM + r")", pl)
            if m:
                return {"operacion": f"PerfilAcoplamiento.{metodo}", "entrada": {"x": m.group(1), "R": "1", "LI0": "li0"},
                        "resultado": {etiqueta: self.cert(getattr(k.perfil, metodo)(num(m.group(1))), decimales)}}
        if re.search(r"\bvelocidad[ _]maxima\b|\bfrecuencia[ _](?:de[ _])?actualizacion\b", pl):
            return {"operacion": "PerfilAcoplamiento.velocidad_maxima_propagacion · frecuencia_actualizacion", "entrada": {},
                    "resultado": {"velocidad_maxima_propagacion": self.cert(k.perfil.velocidad_maxima_propagacion(), decimales),
                                  "frecuencia_actualizacion": self.cert(k.perfil.frecuencia_actualizacion(), decimales)}}

        m = re.search(r"\btanh\b.*?\bx\s*=\s*(" + PATRON_NUM + r")", pl)
        if m:
            return {"operacion": "tanh_decimal", "entrada": {"x": m.group(1)},
                    "resultado": {"tanh": self.cert(self.ok.tanh_decimal(num(m.group(1))), decimales)}}
        m = re.search(r"\bpow\b.*?\bbase\s*=\s*(" + PATRON_NUM + r").*?\bexp\s*=\s*(" + PATRON_NUM + r")", pl)
        if m:
            return {"operacion": "pow_decimal", "entrada": {"base": m.group(1), "exp": m.group(2)},
                    "resultado": {"pow": self.cert(self.ok.pow_decimal(num(m.group(1)), num(m.group(2))), decimales)}}

        # SelectorSSigma.evaluar_malla: «malla (Q, Sigma, exigencia); (…); …»
        if re.search(r"\bmalla\b", pl):
            nodos = re.findall(r"\(\s*(" + PATRON_NUM + r")\s*,\s*(" + PATRON_NUM + r")\s*,\s*(" + PATRON_NUM + r")\s*\)", pl)
            if nodos:
                if len(nodos) > 3600:
                    raise ValueError("La malla admite hasta 3600 nodos.")
                d = k.solver.evaluar_malla("Malla del usuario", [(num(a), num(b), num(c)) for a, b, c in nodos])
                return {"operacion": "SelectorSSigma.evaluar_malla", "entrada": {"nodos": [list(n) for n in nodos]},
                        "resultado": d.a_dict(decimales)}

        if re.search(r"\bautodiagnostico\b", pl):
            return {"operacion": "TheOmnikernel.autodiagnostico_completo", "entrada": {},
                    "resultado": k.autodiagnostico_completo()["cuerpo_certificado"]}

        if re.search(r"\b(semilla|constantes)\b", pl):
            return {"operacion": "SemillaUnidad1.deducir", "entrada": {},
                    "resultado": {n: self.cert(getattr(s, n), decimales) for n in nombres_semilla}}

        pedidas = [n for n in nombres_semilla if re.search(r"(?<![a-z0-9_])" + re.escape(n.lower()) + r"(?![a-z0-9_])", pl)]
        if pedidas and pide_constantes(pl, nombres_semilla):
            return {"operacion": "SemillaUnidad1.deducir", "entrada": {"constantes": pedidas},
                    "resultado": {n: self.cert(getattr(s, n), decimales) for n in pedidas}}

        # Operación reconocida pero sin sus parámetros: solo si se pide calcular o se usa la sintaxis del operador.
        pide = bool(re.search(r"\bcalcul|\bvalor de\b|\bcuanto vale\b", pl))
        requeridos = [
            (r"\bpliegue\b", ["z"], "PerfilAcoplamiento.pliegue_m6_sin_zstar"),
            (r"\bradial\b", ["x"], "PerfilAcoplamiento.reparto_radial_cuadratico"),
            (r"\bfragilidad\b", ["LI"], "LBCU.fragilidad"),
            (r"\bpoligono\b", ["N"], "SelectorSSigma.poligono_discreto_sin_pi"),
            (r"\bcorredor\b|\ba\s*\*", ["Z"], "SelectorSSigma.optimizar_corredor_entero"),
            (r"\bforma\b", ["x"], "PerfilAcoplamiento.funcion_forma_decimal"),
            (r"\bderivada\b", ["x"], "PerfilAcoplamiento.derivada_acoplamiento_decimal"),
            (r"\bnivel\b", ["x"], "PerfilAcoplamiento.nivel_acoplamiento_decimal"),
            (r"\btanh\b", ["x"], "tanh_decimal"),
            (r"\bpow\b", ["base", "exp"], "pow_decimal"),
            (r"\bmalla\b", ["nodos (Q, Sigma, exigencia)"], "SelectorSSigma.evaluar_malla"),
        ]
        for patron, params, op in requeridos:
            if re.search(patron, pl) and (pide or re.search(r"\ba\s*\*\s*\(", pl)):
                return {"faltan": params, "operacion": op}
        if re.search(r"\b[hH]\s*\(", p):
            return {"faltan": ["LI"], "operacion": "LBCU.h_estructural" if re.search(r"\bh\s*\(", p) else "LBCU.H"}
        if re.search(r"\blbcu\b", pl) and pide:
            dados = {k for k in ("q", "sigma") if re.search(r"\b" + k + r"\s*=", pl)}
            return {"faltan": [n for k, n in (("q", "Q"), ("sigma", "Sigma")) if k not in dados], "operacion": "LBCU"}
        return None

    # ---------- celdas exactas de un .xlsx de la memoria
    # ---------- coherencia interactiva
    def motor_coherencia(self) -> Any:
        if getattr(self, "_motor_coherencia", None) is None:
            from .coherencia_interactiva import MotorCoherenciaInteractiva
            self._motor_coherencia = MotorCoherenciaInteractiva(self.ok)
        return self._motor_coherencia

    def _coherencia(self, pregunta: str, texto_origen: str, base: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """«coherencia: <texto>» · «equilibrio x=<numero> [tau=<-1|0|1>]» · «trayectoria coherencia»."""
        m_coh = re.match(r"\s*coherencia\s*:\s*(.*)$", pregunta, re.IGNORECASE | re.DOTALL)
        m_eq = re.match(r"\s*equilibrio\s+x\s*=\s*(" + PATRON_NUM + r"(?:\s*/\s*" + PATRON_NUM + r")?)"
                        r"(?:\s+tau(?:_c)?\s*=\s*([+-]?\d+))?\s*$", pregunta, re.IGNORECASE)
        m_tr = re.match(r"\s*trayectoria\s+(?:de\s+)?coherencia\s*$", pregunta, re.IGNORECASE)
        if not (m_coh or m_eq or m_tr or re.match(r"\s*equilibrio\b", pregunta, re.IGNORECASE)):
            return None
        motor = self.motor_coherencia()
        base = {**base, "tipo": "COHERENCIA_INTERACTIVA", "motor": "the_omnikernel v2 · coherencia" if motor.es_v2
                else "the_omnikernel v1 · MotorCoherenciaInteractiva"}
        sin_dato = {"decision": "PUENTE_PEDIR_FALTANTE", "respuesta": None}
        if m_coh:
            texto = m_coh.group(1).strip()
            n = len(motor.particionar_en_tokens(texto))
            if n < 8:
                return self._sellar({**base, **sin_dato, "operacion": "coherencia.ejecutar_protocolo",
                                     "solicitar_unicamente": [f"texto candidato con al menos 8 tokens (tiene {n})"]})
            acta = motor.ejecutar_protocolo(texto, texto_origen=texto_origen)
            res = motor.resumen(acta)
            return self._sellar({**base, "operacion": "coherencia.ejecutar_protocolo", "decision": acta["veredicto_eveto"],
                                 "entrada": {"texto_candidato": texto, "texto_origen": texto_origen},
                                 "respuesta": res, "tokens": [[t["token"], t["clase"], t["ventana"]] for t in acta["tokens"]]})
        if m_eq:
            crudo = m_eq.group(1).replace(" ", "")
            if "/" in crudo:
                a, b = crudo.split("/")
                if Decimal(b) == 0:
                    return self._sellar({**base, **sin_dato, "operacion": "coherencia.evaluar_equilibrio_intuicion_sesgo",
                                         "solicitar_unicamente": ["x con denominador distinto de cero"]})
                motor._contexto()
                x_val = Decimal(a) / Decimal(b)
            else:
                x_val = Decimal(crudo)
            tau_c = int(m_eq.group(2)) if m_eq.group(2) is not None else 1
            if tau_c not in (-1, 0, 1):
                return self._sellar({**base, **sin_dato, "operacion": "coherencia.evaluar_equilibrio_intuicion_sesgo",
                                     "solicitar_unicamente": ["tau con valor -1, 0 o 1"]})
            eq = motor.evaluar_equilibrio_intuicion_sesgo(x_val, tau_C=tau_c, texto_origen=texto_origen,
                                                          texto_candidato=pregunta)
            return self._sellar({**base, "operacion": "coherencia.evaluar_equilibrio_intuicion_sesgo",
                                 "decision": eq["veredicto_eveto"], "entrada": {"x": crudo, "tau_C": tau_c},
                                 "respuesta": eq})
        if m_tr:
            puntos = [b for b in self.bitacora if b.get("Coherencia_Objetivo") is not None]
            if not puntos:
                return self._sellar({**base, **sin_dato, "operacion": "coherencia.trayectoria",
                                     "solicitar_unicamente": ["al menos una evaluación «coherencia: <texto>» en esta conversación"]})
            tr = motor.trayectoria([b["Coherencia_Objetivo"] for b in puntos], [b["R_H_reduccion_bits"] for b in puntos])
            tr["turnos"] = [b["turno"] for b in puntos]
            return self._sellar({**base, "operacion": "coherencia.trayectoria", "decision": "RESPUESTA_DEMOSTRADA",
                                 "respuesta": tr})
        return self._sellar({**base, **sin_dato, "operacion": "coherencia.evaluar_equilibrio_intuicion_sesgo",
                             "solicitar_unicamente": ["x=<numero> (y opcional tau=<-1|0|1>)"]})

    def _celdas(self, pregunta: str) -> Optional[Dict[str, Any]]:
        refs = re.findall(r"(?:'([^']+)'|([A-Za-z0-9_.\-]+))!\$?([A-Z]{1,3})\$?(\d+)", pregunta)
        if not refs or not self.libros:
            return None
        halladas, faltan = [], []
        for cit, simple, col, fila in refs:
            token, ref = (cit or simple), f"{col}{fila}"
            encontrada = False
            for nombre, sha, libro, nivel in self.libros:
                hojas = [h for h in libro if h == token] or [h for h in libro if h.startswith(token + "_")]
                if len(hojas) == 1:
                    hoja_x = libro[hojas[0]]
                    crudo = hoja_x.crudo(ref) if hasattr(hoja_x, "crudo") and ref in hoja_x else hoja_x.get(ref, ("", None))
                    valor, formula = hoja_x.get(ref, ("", None))
                    fila_c = {"archivo": nombre, "sha256_archivo": sha, "nivel_fuente": nivel, "hoja": hojas[0], "celda": ref,
                              "valor_guardado": crudo[0] if crudo[0] != "" else None, "formula": formula}
                    origen = hoja_x.origen_valor(ref) if hasattr(hoja_x, "origen_valor") and ref in hoja_x else None
                    if origen:
                        fila_c["origen_valor"] = origen
                    if crudo[0] == "" and valor != "":
                        fila_c["valor_evaluado_base10"] = valor
                    halladas.append(fila_c)
                    encontrada = True
            if not encontrada:
                faltan.append(f"{token}!{ref}")
        return {"halladas": halladas, "faltan": faltan}

    # ---------- consulta documental
    def _consulta(self, pregunta: str, frags: List[Dict[str, Any]]) -> Dict[str, Any]:
        tq = terminos(pregunta, es_pregunta=True)
        iq = self.ok.EscudoDocumental.extraer_invariantes(pregunta)
        norm = getattr(self.ok.EscudoDocumental, "normalizar_clave", normalizar_clave_invariante)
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

    def _fuente_url(self, url: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        from .fuentes_web import obtener_url
        r = obtener_url(url)
        datos = r["contenido"]
        sha = self.ok.SelloForense.sha256_bytes(datos)
        frags = (fragmentos_de_xlsx(datos, r["url_final"], "EXTERNA_URL") if r["tipo"] == "xlsx"
                 else partir_en_fragmentos(datos.decode("utf-8", errors="replace"), r["url_final"], "EXTERNA_URL"))
        return frags, {"url": r["url_final"], "sha256_contenido": sha, "bytes_descargados": r["bytes_descargados"],
                       "tipo": r["tipo"], "fragmentos": len(frags)}

    # ---------- turno
    def responder(self, pregunta: str, texto_fuente: Optional[str] = None,
                  decimales: int = DECIMALES_POR_OMISION, url: Optional[str] = None,
                  canal: str = "local", nombre_fuente: Optional[str] = None, modo: str = "consulta") -> Dict[str, Any]:
        """Un turno completo; queda en la bitácora (las últimas BITACORA_MAXIMA) con su canal.
        modo="coherencia" evalúa la pregunta como texto candidato del Protocolo de Coherencia."""
        self._nombre_fuente = nombre_fuente or "texto_fuente"
        from .entregables import separar_formato
        pregunta, self._formato = separar_formato((pregunta or "").strip())
        if (modo or "").strip().lower() == "coherencia" and not re.match(r"\s*(coherencia\s*:|equilibrio\b|trayectoria\s+coherencia\b)", pregunta, re.IGNORECASE):
            pregunta = "coherencia: " + pregunta
        self._contexto = None
        if not texto_fuente and not url and self._ultimo and es_seguimiento(pregunta):
            resuelta, regla = self._resolver_seguimiento(pregunta)
            if resuelta:
                self._contexto = {"pregunta_anterior": self._ultimo["pregunta"], "regla": regla, "pregunta_resuelta": resuelta}
                pregunta = resuelta
        acta = self._responder_nucleo(pregunta, texto_fuente, decimales, url)
        self._formato, self._contexto = None, None
        c = acta["cuerpo_certificado"]
        if c.get("decision") in ("RESPUESTA_DEMOSTRADA", "EXTRAPOLADO_CON_RESERVA_EXPRESA"):
            celdas = [(h["hoja"], h["celda"]) for h in c["respuesta"]] if c.get("tipo") == "CELDA_XLSX" else \
                ([tuple(c["celda_inicial"])] if c.get("tipo") == "DEDUCCION_XLSX" else [])
            self._ultimo = {"pregunta": c.get("pregunta"), "tipo": c.get("tipo"), "celdas": celdas}
        self.bitacora.append({
            "turno": acta["turno"], "canal": canal, "hora": acta["sello_forense"]["timestamp"],
            "pregunta": c.get("pregunta"), "decision": c.get("decision"), "tipo": c.get("tipo"),
            "cita": c.get("cita"), "nivel_fuente": c.get("nivel_fuente"),
            "hoja_merkle_sha256": acta["hoja_merkle_sha256"], "raiz_merkle_conversacion": acta["raiz_merkle_conversacion"],
        })
        if c.get("tipo") == "COHERENCIA_INTERACTIVA" and isinstance(c.get("respuesta"), dict) \
                and "R_H_reduccion_bits" in c["respuesta"]:
            r = c["respuesta"]
            self.bitacora[-1]["Coherencia_Objetivo"] = r.get("Coherencia_Objetivo")
            self.bitacora[-1]["R_H_reduccion_bits"] = r.get("R_H_reduccion_bits")
        del self.bitacora[:-BITACORA_MAXIMA]
        return acta

    # ---------- seguimiento del tema (reglas explícitas)
    def _resolver_seguimiento(self, p: str) -> Tuple[Optional[str], Optional[str]]:
        u = self._ultimo
        asignaciones = re.findall(r"\b([A-Za-z_]{1,8})\s*=\s*([+-]?\d+(?:\.\d+)?)", p)
        if u["tipo"] == "CALCULO" and asignaciones:
            nueva = u["pregunta"]
            for nombre, valor in asignaciones:
                nueva, n = re.subn(r"(\b" + re.escape(nombre) + r"\s*=\s*)[+-]?\d+(?:\.\d+)?", lambda m: m.group(1) + valor,
                                   nueva, count=1, flags=re.IGNORECASE)
                if not n:
                    return None, None
            return nueva, "mismo cálculo de la pregunta anterior con el parámetro nuevo"
        if u["tipo"] in ("CELDA_XLSX", "DEDUCCION_XLSX") and u["celdas"]:
            hoja_prev, ref_prev = u["celdas"][0]
            pl = sin_acentos(p.lower())
            m = re.search(r"\bhoja\s+([A-Za-z0-9_.\-]+)", p, flags=re.IGNORECASE)
            if m:
                return f"{m.group(1)}!{ref_prev}", "misma celda de la pregunta anterior, en otra hoja"
            refs = re.findall(r"(?<![!A-Za-z0-9_'])([A-Z]{1,3}\d{1,7})(?![A-Za-z0-9_])", p)
            if refs:
                return " ".join(f"'{hoja_prev}'!{r}" for r in refs), "misma hoja de la pregunta anterior, otra celda"
            if re.search(r"\b(formula|deduc|cadena|sale|obtiene)", pl):
                return f"cadena de '{hoja_prev}'!{ref_prev}", "deducción de la celda de la pregunta anterior"
            return None, None
        if u["tipo"] == "CONSULTA_DOCUMENTAL" and terminos(p, es_pregunta=True):
            return f"{u['pregunta']} {p}", "términos de la pregunta anterior más los nuevos"
        return None, None

    # ---------- deducción escrita en los .xlsx
    def _deduccion(self, pregunta: str) -> Optional[Dict[str, Any]]:
        from .deduccion import cadena
        pl = sin_acentos(pregunta.lower())
        if not re.search(r"\b(deduc\w*|cadena|de donde sale|como se obtiene)\b", pl) or not self.libros:
            return None
        objetivo = None
        cel = self._celdas(pregunta)
        if cel and cel["halladas"]:
            h = cel["halladas"][0]
            objetivo = (h["archivo"], h["hoja"], h["celda"])
        elif cel and cel["faltan"]:
            return {"faltan": cel["faltan"]}
        else:
            # Regla: la fila con más términos de la pregunta; empate → la de mayor «pureza» (en alguna de sus celdas
            # de texto, la fracción de términos que son de la pregunta: «φ (phi)» = 1/1); empate → la que tiene
            # fórmula; empate → la que define el valor en su propia hoja (sin referencias a otras hojas); empate → la
            # primera que aparece. Se devuelven también las demás filas candidatas para elegir otra.
            limpia = re.sub(r"\b(deduc\w*|cadena|de d[oó]nde sale|c[oó]mo se obtiene)\b", " ", pregunta, flags=re.IGNORECASE)
            tq = terminos(limpia, es_pregunta=True)
            libros = {n: lb for n, _, lb, _ in self.libros}
            candidatos = []
            for idx, f in enumerate(x for x in self.fragmentos if "hoja" in x):
                rf = {r for r, _ in terminos(f["texto"])}
                claves_comunes = {r for r, _ in tq if r in rf}
                comunes = len(claves_comunes)
                if not comunes:
                    continue
                archivo = f["fuente"].split(" · ")[0]
                celdas_fila = libros[archivo][f["hoja"]]
                refs = sorted((r for r in celdas_fila if PATRON_FILA.match(r) and int(PATRON_FILA.match(r).group(2)) == f["n"]),
                              key=lambda r: col_numero(PATRON_FILA.match(r).group(1)))
                con_formula = [r for r in refs if celdas_fila[r][1]]
                local = bool(con_formula) and "!" not in (celdas_fila[con_formula[0]][1] or "")
                pureza = Fraction(0)
                for r in refs:
                    v, fo = celdas_fila[r]
                    if v and not fo:
                        tc = {k for k, _ in terminos(v)}
                        if tc:
                            pureza = max(pureza, Fraction(len(tc & claves_comunes), len(tc)))
                clave = (comunes, pureza, bool(con_formula), local, -idx)
                candidatos.append((clave, (archivo, f["hoja"], (con_formula or refs)[0])))
            if not candidatos:
                return {"faltan": [w for _, w in tq] or ["celda (Hoja!E11) o término de una hoja"]}
            candidatos.sort(key=lambda c: c[0], reverse=True)
            objetivo = candidatos[0][1]
            otras: List[str] = []
            for _, (_, h, r) in candidatos[1:]:
                etiqueta = f"'{h}'!{r}"
                if (h, r) != objetivo[1:] and etiqueta not in otras:
                    otras.append(etiqueta)
                if len(otras) == 5:
                    break
        archivo, hoja, ref = objetivo
        nombre, sha, libro, nivel = next(x for x in self.libros if x[0] == archivo)
        r = cadena(libro, hoja, ref)
        return {"archivo": archivo, "sha256": sha, "nivel": nivel, "hoja": hoja, "ref": ref,
                "otras_candidatas": locals().get("otras", []), **r}

    def _responder_nucleo(self, pregunta: str, texto_fuente: Optional[str], decimales: int,
                          url: Optional[str]) -> Dict[str, Any]:
        decimales = max(10, min(DECIMALES_MAXIMOS, int(decimales)))
        pregunta = (pregunta or "").strip()
        base = {"interlocutor": f"Interlocutor Omnikernel v{VERSION_INTERLOCUTOR}", "pregunta": pregunta, "decimales": decimales}

        if pregunta.lower() in ("ayuda", "help", "?"):
            return self._sellar({**base, "tipo": "AYUDA", "decision": "RESPUESTA_DEMOSTRADA", "respuesta": AYUDA})

        # COHERENCIA_INTERACTIVA: antes de cualquier cálculo o consulta
        if not url:
            coh = self._coherencia(pregunta, texto_fuente or "", base)
            if coh is not None:
                return coh

        # 0) deducción escrita en los .xlsx (cadena de fórmulas)
        if not texto_fuente and not url:
            ded = self._deduccion(pregunta)
            if ded is not None:
                if "faltan" in ded:
                    ver = self._compuerta("DEDUCCION", Decimal(1), Decimal(1), -1, "", "", ded["faltan"], decimales)
                    return self._sellar({**base, "tipo": "DEDUCCION_XLSX", "decision": ver["decision"], "veredicto": ver,
                                         "respuesta": None, "solicitar_unicamente": ded["faltan"]})
                texto = "\n".join(ded["lineas"])
                ver = self._compuerta("DEDUCCION", Decimal(1), Decimal(1), 1, texto, texto, None, decimales)
                cuerpo = {**base, "tipo": "DEDUCCION_XLSX", "decision": ver["decision"], "veredicto": ver,
                          "respuesta": ded["lineas"], "nivel_fuente": ded["nivel"], "celda_inicial": [ded["hoja"], ded["ref"]],
                          "cita": f"{ded['archivo']} · {ded['hoja']}!{ded['ref']}", "sha256_archivo": ded["sha256"],
                          "celdas_recorridas": ded["celdas"],
                          "nota": "Cadena literal del libro: valor (guardado, o evaluado en Base-10 si la celda no guarda valor), "
                                  "fórmula y rótulo de cada celda."}
                if ded.get("otras_candidatas"):
                    cuerpo["otras_filas_candidatas"] = [f"cadena de {x}" for x in ded["otras_candidatas"]]
                if ded["continua_desde"]:
                    cuerpo["continua"] = {"pendientes": ded["pendientes"], "pedir": f"cadena de {ded['continua_desde']}"}
                return self._sellar(cuerpo)

        # 1) celdas exactas de la memoria
        if not texto_fuente and not url:
            cel = self._celdas(pregunta)
            if cel is not None:
                texto = json.dumps(cel["halladas"], ensure_ascii=False, sort_keys=True)
                tau_c = -1 if cel["faltan"] else 1
                ver = self._compuerta("CELDA", Decimal(1), Decimal(1), tau_c, texto, texto, cel["faltan"] or None, decimales)
                niveles = sorted({h["nivel_fuente"] for h in cel["halladas"]})
                cuerpo = {**base, "tipo": "CELDA_XLSX", "nivel_fuente": " + ".join(niveles) or None, "decision": ver["decision"],
                          "veredicto": ver, "respuesta": cel["halladas"] or None,
                          "cita": " · ".join(f"{h['archivo']} · {h['hoja']}!{h['celda']}" for h in cel["halladas"]) or None,
                          "nota": "Valor tal como está guardado en el archivo; si la celda tiene fórmula y ningún valor guardado, "
                                  "se evalúa en Base-10 y lo declara origen_valor."}
                if cel["faltan"]:
                    cuerpo["solicitar_unicamente"] = cel["faltan"]
                return self._sellar(cuerpo)

        # 2) cálculo con la librería
        try:
            calc = None if (texto_fuente or url) else self._calculo(pregunta, decimales)
        except (ValueError, InvalidOperation, ArithmeticError) as exc:
            calc = {"error": f"{type(exc).__name__}: {exc}"}
        if calc is not None:
            if "faltan" in calc:
                ver = self._compuerta("CALCULO", Decimal(1), Decimal(1), -1, "", "", calc["faltan"], decimales)
                return self._sellar({**base, "tipo": "CALCULO", "decision": ver["decision"], "veredicto": ver,
                                     "operacion": calc["operacion"], "respuesta": None, "solicitar_unicamente": calc["faltan"]})
            if "error" in calc:
                ver = self._compuerta("CALCULO", Decimal(1), Decimal(0), 0, "", "", None, decimales)
                return self._sellar({**base, "tipo": "CALCULO", "decision": ver["decision"], "veredicto": ver,
                                     "respuesta": None, "motivo": calc["error"]})
            texto = json.dumps(calc["resultado"], ensure_ascii=False, sort_keys=True)
            ver = self._compuerta("CALCULO", Decimal(1), Decimal(1), 1, texto, texto, None, decimales)
            return self._sellar({**base, "tipo": "CALCULO", "decision": ver["decision"], "veredicto": ver,
                                 "operacion": calc["operacion"], "entrada": calc["entrada"], "respuesta": calc["resultado"]})

        # 3) consulta documental: URL externa, texto del turno o memoria + corpus
        externa = None
        if url:
            try:
                frags, externa = self._fuente_url(url)
            except Exception as exc:  # red, tamaño, dirección rechazada o archivo ilegible
                ver = self._compuerta("URL", Decimal(1), Decimal(0), 0, "", "", None, decimales)
                return self._sellar({**base, "tipo": "CONSULTA_DOCUMENTAL", "nivel_fuente": "EXTERNA_URL", "decision": ver["decision"],
                                     "veredicto": ver, "respuesta": None, "motivo": f"{type(exc).__name__}: {exc}", "url": url})
        elif texto_fuente:
            frags = partir_en_fragmentos(texto_fuente, self._nombre_fuente, "TEXTO_DEL_TURNO")
        else:
            frags = self.fragmentos

        c = self._consulta(pregunta, frags)
        nq, ni = len(c["terminos_pregunta"]), len(c["invariantes_pregunta"])
        sigma = (Decimal(len(c["comunes"])) / Decimal(nq)) if nq else Decimal(0)
        q = (Decimal(len(c["invariantes_ok"])) / Decimal(ni)) if ni else Decimal(1)
        tau_c = 1 if c["comunes"] else (-1 if nq else 0)
        if tau_c == -1:
            sigma = Decimal(1)  # sin respaldo: se retiene y se pide la fuente (no se anula phi_norm)
        faltan = [w for r, w in c["terminos_pregunta"] if (r, w) not in c["comunes"]] + \
                 [x for x in c["invariantes_pregunta"] if x not in c["invariantes_ok"]]
        f = c["fragmento"] if c["comunes"] else None
        origen = c["texto"] if f else ""
        ver = self._compuerta("CONSULTA", q, sigma, tau_c, origen, origen, faltan or None, decimales)
        cuerpo = {**base, "tipo": "CONSULTA_DOCUMENTAL", "decision": ver["decision"], "veredicto": ver,
                  "reglas": {"Sigma": f"{len(c['comunes'])}/{nq}", "Q": f"{len(c['invariantes_ok'])}/{ni}" if ni else "1 (sin invariantes)",
                             "tau_C": tau_c, "terminos_pregunta": [w for _, w in c["terminos_pregunta"]],
                             "terminos_hallados": [w for _, w in c["comunes"]]},
                  "fragmentos_consultados": len(frags)}
        if externa:
            cuerpo["fuente_externa"] = externa
        if ver["decision"] in ("RESPUESTA_DEMOSTRADA", "EXTRAPOLADO_CON_RESERVA_EXPRESA") and f:
            cuerpo["respuesta"] = origen
            cuerpo["nivel_fuente"] = f["nivel"]
            if "hoja" in f:
                cuerpo["cita"] = f["fuente"]
            elif f["titulo"]:
                cuerpo["cita"] = f"{f['fuente']} · sección del fragmento {f['n']}"
            else:
                cuerpo["cita"] = f"{f['fuente']} · fragmento {f['n']}"
            if ver["decision"] == "EXTRAPOLADO_CON_RESERVA_EXPRESA":
                cuerpo["reserva_expresa"] = {"terminos_no_hallados": faltan}
        elif ver["decision"] == "PUENTE_PEDIR_FALTANTE":
            cuerpo["respuesta"] = None
            cuerpo["solicitar_unicamente"] = faltan
            if tau_c == -1:
                cuerpo["como_aportar"] = "Un dato, un texto, un archivo .xlsx/.txt para la memoria o una URL con la fuente."
        else:
            cuerpo["respuesta"] = None
        return self._sellar(cuerpo)


AYUDA = (
    "Pregunta en texto libre: respondo con el fragmento literal de la memoria (fuente primaria) que más términos "
    "comparte, con su cita; si falta algo, pido solo eso; si hay contradicción, guardo silencio. "
    "Celdas exactas de un .xlsx de la memoria: 'Hoja!E11' o '03!E11'. "
    "Cálculos con la librería: 'constantes' · 'phi0 alpha_puro n_top' (cualquier campo de SemillaUnidad1) · "
    "'A*(Z=26)' · 'poligono N=360' · 'h(LI=0.5)' · 'H(LI=0.5)' · 'fragilidad(LI=0.5)' · 'pliegue z=1.5' · "
    "'radial x=2' · 'lbcu Q=0.5 Sigma=0.8 tau=1' (con kappa, kappa_dinamica y verificar) · 'forma x=0.5' · "
    "'derivada x=0.5' · 'nivel x=0.5' · 'velocidad maxima' · 'tanh x=2' · 'pow base=2 exp=0.5' · "
    "'malla (0.38, 0.61, 0.23); (…)' · 'autodiagnostico'. Una operación por pregunta. Decimales: 10 a 600 (por omisión 80). "
    "Fuente externa para una pregunta: parámetro url. Para la memoria: agregar .xlsx, .txt/.md, texto o URL. "
    "Deducción escrita en tus .xlsx: '¿cómo se deduce φ?' o 'cadena de 03!E11'. Seguimiento: '¿y E12?', "
    "'¿y en la hoja 16?', '¿y su fórmula?', '¿y con z=2?'. Entregables: termina con 'como python', 'en csv', "
    "'en json' o 'en texto'. Coherencia interactiva: 'coherencia: <texto de 8 o más tokens>' (o modo=\"coherencia\") · "
    "'equilibrio x=1/3 tau=1' · 'trayectoria coherencia'; también admiten 'como python'."
)


def crear_interlocutor(rutas_corpus: Optional[List[str]] = None, ruta_memoria: Optional[str] = None) -> InterlocutorOmnikernel:
    """Interlocutor con su memoria (fuente primaria) y la carpeta interlocutor/corpus/."""
    from .memoria import MemoriaOmnikernel
    mod, _ = cargar_omnikernel()
    if rutas_corpus is None:
        rutas_corpus = [os.path.join(DIR_AQUI, "corpus")]
    return InterlocutorOmnikernel(mod, rutas_corpus, MemoriaOmnikernel(mod, ruta_memoria))
