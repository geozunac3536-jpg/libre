# -*- coding: utf-8 -*-
"""
Lector .xlsx con la biblioteca estándar de Python (zipfile + xml), sin dependencias externas.

Lee cada celda tal como está guardada en el archivo: el texto del valor (los números con las cifras que
escribió Excel, los textos completos aunque tengan 80 o 120 decimales) y, si la tiene, su fórmula.
El valor guardado (<v>) se conserva intacto. Solo cuando una celda tiene fórmula (<f>) y ningún valor guardado,
el evaluador perezoso la calcula en Base-10 (decimal.Decimal, ROUND_HALF_EVEN, con caché y detección de ciclos)
y lo declara en `origen_valor` como «evaluado_base10_desde_formula». Las fórmulas con AVERAGE, MEDIAN, STDEV,
VAR, RAND o PI no se evalúan: quedan marcadas «veto_formula_no_determinista».
"""

from decimal import Context, Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_EVEN
import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Optional, Tuple

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
PATRON_REF = re.compile(r"^([A-Z]+)(\d+)$")
DIGITOS_EVALUACION = 160
DIGITOS_GUARDA = 20
PATRON_NO_DETERMINISTA = re.compile(r"(?<![A-Za-z0-9_.])(AVERAGE\w*|MEDIAN|STDEV\w*|VAR\w*|RAND\w*|PI)\s*\(", re.IGNORECASE)
PATRON_NUMERO = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
ORIGEN_GUARDADO = "valor_guardado"
ORIGEN_EVALUADO = "evaluado_base10_desde_formula"
ORIGEN_VETO = "veto_formula_no_determinista"


def _texto_si(si: ET.Element) -> str:
    """Texto de un <si> o <is>: <t> simple o rich text <r><t>, concatenado sin alterar."""
    return "".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t"))


def col_a_numero(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n


class ErrorFormula(Exception):
    """Fórmula que no se puede evaluar en Base-10 (ciclo, función no soportada, división entre cero…)."""


class HojaXlsx(dict):
    """Celdas de una hoja: {ref: (valor, fórmula)}. Una fórmula sin valor guardado se evalúa al leerla."""

    def __init__(self, nombre: str, libro: "LibroXlsx") -> None:
        super().__init__()
        self.nombre = nombre
        self.libro = libro

    def __getitem__(self, ref: str) -> Tuple[str, Optional[str]]:
        valor, formula = dict.__getitem__(self, ref)
        if valor == "" and formula:
            valor = self.libro.texto_evaluado(self.nombre, ref)
        return (valor, formula)

    def get(self, ref: str, defecto: Any = None) -> Any:
        return self[ref] if dict.__contains__(self, ref) else defecto

    def items(self):  # type: ignore[override]
        return [(r, self[r]) for r in dict.keys(self)]

    def values(self):  # type: ignore[override]
        return [self[r] for r in dict.keys(self)]

    def crudo(self, ref: str) -> Tuple[str, Optional[str]]:
        return dict.__getitem__(self, ref)

    def origen_valor(self, ref: str) -> Optional[str]:
        return self.libro.origen_valor(self.nombre, ref)

    def mostrado(self, ref: str) -> str:
        """Texto para citar la celda: su valor, o por qué no lo tiene."""
        if not dict.__contains__(self, ref):
            return "(celda vacía)"
        valor, formula = self[ref]
        if valor != "":
            return valor
        if not formula:
            return "(sin valor guardado en el archivo)"
        origen = self.origen_valor(ref) or ""
        if origen == ORIGEN_EVALUADO:
            return "(fórmula evaluada en Base-10: resultado vacío)"
        if origen == ORIGEN_VETO:
            return "(veto_formula_no_determinista: no se evalúa)"
        return "(no evaluable en Base-10: " + origen.replace("no_evaluable: ", "") + ")"


class LibroXlsx(dict):
    """{hoja: HojaXlsx} con el evaluador perezoso Base-10 y su caché."""

    def __init__(self) -> None:
        super().__init__()
        self.cache: Dict[Tuple[str, str], Any] = {}
        self.origenes: Dict[Tuple[str, str], str] = {}
        self.pila: List[Tuple[str, str]] = []
        self.contexto = Context(prec=DIGITOS_EVALUACION + DIGITOS_GUARDA, rounding=ROUND_HALF_EVEN)
        self.salida = Context(prec=DIGITOS_EVALUACION, rounding=ROUND_HALF_EVEN)

    def hoja(self, nombre: str) -> Optional[HojaXlsx]:
        if nombre in self:
            return dict.__getitem__(self, nombre)
        bajo = nombre.lower()
        for h in self:
            if h.lower() == bajo:
                return dict.__getitem__(self, h)
        return None

    def origen_valor(self, hoja: str, ref: str) -> Optional[str]:
        h = self.hoja(hoja)
        if h is None or not dict.__contains__(h, ref):
            return None
        valor, formula = h.crudo(ref)
        if valor != "" or not formula:
            return ORIGEN_GUARDADO
        self.texto_evaluado(hoja, ref)
        return self.origenes.get((h.nombre, ref))

    def texto_evaluado(self, hoja: str, ref: str) -> str:
        try:
            v = self.valor(hoja, ref)
        except ErrorFormula:
            return ""
        return _a_texto(v, self.salida)

    def valor(self, hoja: str, ref: str) -> Any:
        """Valor de la celda: None (vacía), Decimal, bool o str. Evalúa la fórmula si no hay valor guardado."""
        h = self.hoja(hoja)
        if h is None:
            raise ErrorFormula(f"hoja no encontrada: {hoja}")
        ref = ref.replace("$", "").upper()
        if not dict.__contains__(h, ref):
            return None
        clave = (h.nombre, ref)
        if clave in self.cache:
            v = self.cache[clave]
            if isinstance(v, ErrorFormula):
                raise v
            return v
        valor, formula = h.crudo(ref)
        if valor != "" or not formula:
            return _de_texto(valor)
        if PATRON_NO_DETERMINISTA.search(formula):
            self.origenes[clave] = ORIGEN_VETO
            self.cache[clave] = ErrorFormula(ORIGEN_VETO)
            raise self.cache[clave]
        if clave in self.pila:
            raise ErrorFormula("ciclo: " + " → ".join(f"{a}!{b}" for a, b in self.pila + [clave]))
        self.pila.append(clave)
        try:
            v = _Evaluador(self, h.nombre, formula[1:] if formula.startswith("=") else formula).evaluar()
            self.cache[clave] = v
            self.origenes[clave] = ORIGEN_EVALUADO
            return v
        except ErrorFormula as e:
            if "ciclo" not in str(e):
                self.cache[clave] = e
            self.origenes.setdefault(clave, "no_evaluable: " + str(e))
            raise
        finally:
            self.pila.pop()


def _de_texto(valor: str) -> Any:
    if valor == "":
        return None
    if valor in ("VERDADERO", "TRUE"):
        return True
    if valor in ("FALSO", "FALSE"):
        return False
    if PATRON_NUMERO.fullmatch(valor.strip()):
        return Decimal(valor.strip())
    return valor


def _a_texto(v: Any, ctx: Context) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "VERDADERO" if v else "FALSO"
    if isinstance(v, Decimal):
        r = ctx.plus(v)
        if r == r.to_integral_value():
            return str(r.quantize(Decimal(1)))
        t = format(r, "f")
        return t.rstrip("0").rstrip(".") if "." in t else t
    return str(v)


PATRON_TOKEN = re.compile(r"""
    (?P<esp>\s+)
  | (?P<cad>"(?:[^"]|"")*")
  | (?P<ref>(?:(?:'(?:[^']|'')+'|[A-Za-z0-9_.]+)!)?\$?[A-Z]{1,3}\$?[0-9]{1,7}(?::\$?[A-Z]{1,3}\$?[0-9]{1,7})?)(?![A-Za-z0-9_(])
  | (?P<fun>[A-Za-z][A-Za-z0-9_.]*)\s*\(
  | (?P<num>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<bool>TRUE|FALSE|VERDADERO|FALSO)(?![A-Za-z0-9_])
  | (?P<op><=|>=|<>|[-+*/^&=<>(),;%])
""", re.VERBOSE)
FUNCIONES = frozenset({"SQRT", "LN", "EXP", "ABS", "MIN", "MAX", "SUM", "COUNT", "COUNTA", "INT", "FLOOR", "ROUND",
                       "IF", "AND", "OR", "MOD", "LOG10", "COUNTIF", "COUNTIFS", "INDEX", "MATCH", "NOT", "LEN", "TEXT"})


class _Rango:
    def __init__(self, celdas: List[List[Tuple[str, str]]]) -> None:
        self.celdas = celdas


class _Evaluador:
    """Análisis descendente recursivo: comparación < & < suma < producto < potencia < signo < primario."""

    def __init__(self, libro: LibroXlsx, hoja: str, texto: str) -> None:
        self.libro, self.hoja, self.ctx = libro, hoja, libro.contexto
        self.toks: List[Tuple[str, str]] = []
        pos = 0
        while pos < len(texto):
            m = PATRON_TOKEN.match(texto, pos)
            if not m:
                raise ErrorFormula(f"símbolo no reconocido en «{texto[pos:pos + 12]}»")
            pos = m.end()
            if m.lastgroup != "esp":
                self.toks.append((m.lastgroup, m.group(m.lastgroup)))
        self.i = 0

    def evaluar(self) -> Any:
        v = self._comparacion()
        if self.i != len(self.toks):
            raise ErrorFormula("fórmula con símbolos sobrantes")
        return self._escalar(v)

    # ---------------- lectura de tokens
    def _ver(self) -> Optional[Tuple[str, str]]:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def _es(self, *ops: str) -> bool:
        t = self._ver()
        return t is not None and t[0] == "op" and t[1] in ops

    def _tomar(self) -> Tuple[str, str]:
        t = self._ver()
        if t is None:
            raise ErrorFormula("fórmula incompleta")
        self.i += 1
        return t

    def _esperar(self, op: str) -> None:
        t = self._tomar()
        if t != ("op", op):
            raise ErrorFormula(f"se esperaba «{op}»")

    # ---------------- conversiones
    def _escalar(self, v: Any) -> Any:
        if isinstance(v, _Rango):
            if len(v.celdas) == 1 and len(v.celdas[0]) == 1:
                h, r = v.celdas[0][0]
                return self.libro.valor(h, r)
            raise ErrorFormula("rango donde se esperaba un valor")
        return v

    def _num(self, v: Any) -> Decimal:
        v = self._escalar(v)
        if v is None:
            return Decimal(0)
        if isinstance(v, bool):
            return Decimal(1) if v else Decimal(0)
        if isinstance(v, Decimal):
            return v
        if isinstance(v, str) and PATRON_NUMERO.fullmatch(v.strip()):
            return Decimal(v.strip())
        raise ErrorFormula(f"texto donde se esperaba número: «{v}»")

    def _logico(self, v: Any) -> bool:
        v = self._escalar(v)
        if isinstance(v, bool):
            return v
        return self._num(v) != 0

    def _plano(self, args: List[Any]) -> List[Any]:
        """Valores de los argumentos; un rango aporta solo sus celdas no vacías."""
        out: List[Any] = []
        for a in args:
            if isinstance(a, _Rango):
                for fila in a.celdas:
                    for h, r in fila:
                        v = self.libro.valor(h, r)
                        if v is not None:
                            out.append(v)
            else:
                out.append(("arg", a))
        return out

    def _numeros(self, args: List[Any]) -> List[Decimal]:
        out: List[Decimal] = []
        for v in self._plano(args):
            if isinstance(v, tuple):
                out.append(self._num(v[1]))
            elif isinstance(v, Decimal):
                out.append(v)
        return out

    # ---------------- gramática
    def _comparacion(self) -> Any:
        a = self._concatenacion()
        while self._es("=", "<>", "<", ">", "<=", ">="):
            op = self._tomar()[1]
            b = self._concatenacion()
            x, y = self._escalar(a), self._escalar(b)
            if isinstance(x, str) or isinstance(y, str):
                x, y = ("" if x is None else str(x)).lower(), ("" if y is None else str(y)).lower()
            else:
                x, y = self._num(x), self._num(y)
            a = {"=": x == y, "<>": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]
        return a

    def _concatenacion(self) -> Any:
        a = self._suma()
        while self._es("&"):
            self._tomar()
            b = self._suma()
            a = _a_texto(self._escalar(a), self.libro.salida) + _a_texto(self._escalar(b), self.libro.salida)
        return a

    def _suma(self) -> Any:
        a = self._producto()
        while self._es("+", "-"):
            op = self._tomar()[1]
            b = self._producto()
            a = self.ctx.add(self._num(a), self._num(b)) if op == "+" else self.ctx.subtract(self._num(a), self._num(b))
        return a

    def _producto(self) -> Any:
        a = self._potencia()
        while self._es("*", "/"):
            op = self._tomar()[1]
            b = self._potencia()
            if op == "*":
                a = self.ctx.multiply(self._num(a), self._num(b))
            else:
                den = self._num(b)
                if den == 0:
                    raise ErrorFormula("división entre cero")
                a = self.ctx.divide(self._num(a), den)
        return a

    def _potencia(self) -> Any:
        a = self._signo()
        while self._es("^"):
            self._tomar()
            b = self._signo()
            base, exp = self._num(a), self._num(b)
            try:
                if exp == exp.to_integral_value() and abs(exp) <= 100000:
                    a = self.ctx.power(base, int(exp))
                else:
                    a = self.ctx.power(base, exp)
            except (InvalidOperation, ZeroDivisionError):
                raise ErrorFormula("potencia no definida")
        return a

    def _signo(self) -> Any:
        if self._es("-"):
            self._tomar()
            return self.ctx.minus(self._num(self._signo()))
        if self._es("+"):
            self._tomar()
            return self._num(self._signo())
        v = self._primario()
        if self._es("%"):
            self._tomar()
            v = self.ctx.divide(self._num(v), Decimal(100))
        return v

    def _primario(self) -> Any:
        tipo, texto = self._tomar()
        if tipo == "num":
            return Decimal(texto)
        if tipo == "cad":
            return texto[1:-1].replace('""', '"')
        if tipo == "bool":
            return texto in ("TRUE", "VERDADERO")
        if tipo == "ref":
            return self._rango(texto)
        if tipo == "fun":
            return self._funcion(texto.upper())
        if (tipo, texto) == ("op", "("):
            v = self._comparacion()
            self._esperar(")")
            return v
        raise ErrorFormula(f"símbolo inesperado «{texto}»")

    def _rango(self, texto: str) -> _Rango:
        hoja = self.hoja
        if "!" in texto:
            hoja, texto = texto.rsplit("!", 1)
            if hoja.startswith("'"):
                hoja = hoja[1:-1].replace("''", "'")
        partes = texto.replace("$", "").split(":")
        m1 = PATRON_REF.match(partes[0])
        m2 = PATRON_REF.match(partes[-1])
        if not m1 or not m2:
            raise ErrorFormula(f"referencia no válida «{texto}»")
        c1, c2 = sorted((col_a_numero(m1.group(1)), col_a_numero(m2.group(1))))
        f1, f2 = sorted((int(m1.group(2)), int(m2.group(2))))
        if (c2 - c1 + 1) * (f2 - f1 + 1) > 100000:
            raise ErrorFormula("rango demasiado grande")
        if self.libro.hoja(hoja) is None:
            raise ErrorFormula(f"hoja no encontrada: {hoja}")
        return _Rango([[(hoja, numero_a_col(c) + str(f)) for c in range(c1, c2 + 1)] for f in range(f1, f2 + 1)])

    def _argumentos(self) -> List[Any]:
        args: List[Any] = []
        if self._es(")"):
            self._tomar()
            return args
        while True:
            args.append(self._comparacion())
            if self._es(",", ";"):
                self._tomar()
                continue
            self._esperar(")")
            return args

    def _saltar_argumento(self) -> None:
        nivel = 0
        while True:
            t = self._ver()
            if t is None:
                raise ErrorFormula("fórmula incompleta")
            if t[0] == "fun" or t == ("op", "("):
                nivel += 1
            elif t == ("op", ")"):
                if nivel == 0:
                    return
                nivel -= 1
            elif t[0] == "op" and t[1] in (",", ";") and nivel == 0:
                return
            self.i += 1

    def _funcion(self, nombre: str) -> Any:
        if nombre not in FUNCIONES:
            raise ErrorFormula(f"función no soportada: {nombre}")
        if nombre == "IF":
            cond = self._logico(self._comparacion())
            sigue = self._es(",", ";")
            si_v: Any = True
            si_f: Any = False
            if sigue:
                self._tomar()
                if cond:
                    si_v = self._comparacion()
                else:
                    self._saltar_argumento()
                if self._es(",", ";"):
                    self._tomar()
                    if cond:
                        self._saltar_argumento()
                    else:
                        si_f = self._comparacion()
            self._esperar(")")
            return self._escalar(si_v if cond else si_f)
        args = self._argumentos()
        c = self.ctx
        if nombre in ("SUM", "MIN", "MAX", "COUNT"):
            nums = self._numeros(args)
            if nombre == "COUNT":
                return Decimal(len(nums))
            if nombre == "SUM":
                total = Decimal(0)
                for n in nums:
                    total = c.add(total, n)
                return total
            if not nums:
                return Decimal(0)
            return min(nums) if nombre == "MIN" else max(nums)
        if nombre == "COUNTA":
            return Decimal(sum(1 for v in self._plano(args) if not (isinstance(v, tuple) and v[1] in (None, ""))))
        if nombre in ("AND", "OR"):
            vals = [self._logico(v[1]) if isinstance(v, tuple) else self._logico(v) for v in self._plano(args)]
            return all(vals) if nombre == "AND" else any(vals)
        if nombre == "NOT":
            return not self._logico(args[0])
        if nombre == "COUNTIF":
            return self._countif(args)
        if nombre == "COUNTIFS":
            return self._countifs(args)
        if nombre == "LEN":
            v = self._escalar(args[0]) if args else None
            return Decimal(len(_a_texto(v, self.libro.salida)))
        if nombre == "TEXT":
            return self._text(args)
        if nombre == "MATCH":
            return self._match(args)
        if nombre == "INDEX":
            rango = args[0]
            if len(args) > 1 and isinstance(args[1], _Rango):
                raise ErrorFormula("INDEX con rango en la fila")
            if not isinstance(rango, _Rango):
                raise ErrorFormula("INDEX requiere un rango")
            fila = int(self._num(args[1])) if len(args) > 1 else 1
            col = int(self._num(args[2])) if len(args) > 2 else 1
            if len(rango.celdas) == 1 and len(args) == 2:
                fila, col = 1, fila
            try:
                h, r = rango.celdas[fila - 1][col - 1]
            except IndexError:
                raise ErrorFormula("INDEX fuera del rango")
            return self.libro.valor(h, r)
        x = self._num(args[0]) if args else Decimal(0)
        try:
            if nombre == "SQRT":
                if x < 0:
                    raise ErrorFormula("SQRT de un negativo")
                return c.sqrt(x)
            if nombre == "LN":
                if x <= 0:
                    raise ErrorFormula("LN de un no positivo")
                return c.ln(x)
            if nombre == "LOG10":
                if x <= 0:
                    raise ErrorFormula("LOG10 de un no positivo")
                return c.log10(x)
            if nombre == "EXP":
                return c.exp(x)
            if nombre == "ABS":
                return abs(x)
            if nombre == "INT":
                return x.to_integral_value(rounding=ROUND_FLOOR)
            if nombre == "MOD":
                d = self._num(args[1])
                if d == 0:
                    raise ErrorFormula("MOD entre cero")
                return c.subtract(x, c.multiply(d, c.divide(x, d).to_integral_value(rounding=ROUND_FLOOR)))
            if nombre == "FLOOR":
                paso = self._num(args[1]) if len(args) > 1 else Decimal(1)
                if paso == 0:
                    return Decimal(0)
                return c.multiply(c.divide(x, paso).to_integral_value(rounding=ROUND_FLOOR), paso)
            if nombre == "ROUND":
                n = int(self._num(args[1])) if len(args) > 1 else 0
                return x.quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_EVEN, context=c)
        except InvalidOperation:
            raise ErrorFormula(f"{nombre} no definida para ese valor")
        raise ErrorFormula(f"función no soportada: {nombre}")

    def _criterio(self, crit: Any) -> Tuple[str, Any]:
        """Criterio de COUNTIF/COUNTIFS: «valor» exacto o «<=valor», «>=», «<>», «=», «<», «>»."""
        op, objetivo = "=", crit
        if isinstance(crit, str):
            m = re.match(r"^(<=|>=|<>|=|<|>)(.*)$", crit)
            if m:
                op, objetivo = m.group(1), m.group(2)
            if isinstance(objetivo, str) and PATRON_NUMERO.fullmatch(objetivo.strip()):
                objetivo = _de_texto(objetivo)
        return op, objetivo

    def _cumple(self, v: Any, op: str, objetivo: Any) -> bool:
        if isinstance(objetivo, Decimal):
            if isinstance(v, bool) or not isinstance(v, Decimal):
                return op == "<>"
            a, b = v, objetivo
        else:
            a, b = ("" if v is None else _a_texto(v, self.libro.salida)).lower(), _a_texto(objetivo, self.libro.salida).lower()
        return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]

    def _countif(self, args: List[Any]) -> Decimal:
        if len(args) < 2 or not isinstance(args[0], _Rango):
            raise ErrorFormula("COUNTIF requiere rango y criterio")
        return self._countifs(args[:2])

    def _countifs(self, args: List[Any]) -> Decimal:
        if len(args) < 2 or len(args) % 2 or not all(isinstance(args[i], _Rango) for i in range(0, len(args), 2)):
            raise ErrorFormula("COUNTIFS requiere pares (rango, criterio)")
        rangos = [[c for fila in args[i].celdas for c in fila] for i in range(0, len(args), 2)]
        if len({len(r) for r in rangos}) != 1:
            raise ErrorFormula("COUNTIFS con rangos de distinto tamaño")
        criterios = [self._criterio(self._escalar(args[i])) for i in range(1, len(args), 2)]
        n = 0
        for j in range(len(rangos[0])):
            if all(self._cumple(self.libro.valor(*rangos[k][j]), op, obj) for k, (op, obj) in enumerate(criterios)):
                n += 1
        return Decimal(n)

    def _match(self, args: List[Any]) -> Decimal:
        """MATCH(valor, rango, 0): posición (desde 1) de la coincidencia exacta; solo tipo 0."""
        if len(args) < 2 or not isinstance(args[1], _Rango):
            raise ErrorFormula("MATCH requiere valor y rango")
        if len(args) > 2 and self._num(args[2]) != 0:
            raise ErrorFormula("MATCH solo con coincidencia exacta (tipo 0)")
        buscado = self._escalar(args[0])
        celdas = [c for fila in args[1].celdas for c in fila]
        for i, (h, r) in enumerate(celdas, start=1):
            if self._cumple(self.libro.valor(h, r), "=", buscado if not isinstance(buscado, bool) else _a_texto(buscado, self.libro.salida)):
                return Decimal(i)
        raise ErrorFormula("MATCH sin coincidencia")

    def _text(self, args: List[Any]) -> str:
        """TEXT(x, "0"), TEXT(x, "0.000…"): x con esas cifras decimales (ROUND_HALF_EVEN)."""
        if len(args) < 2:
            raise ErrorFormula("TEXT requiere valor y formato")
        formato = self._escalar(args[1])
        if not isinstance(formato, str) or not re.fullmatch(r"0(?:\.0+)?", formato):
            raise ErrorFormula(f"formato de TEXT no soportado: «{formato}»")
        d = len(formato) - 2 if "." in formato else 0
        x = self._num(args[0])
        return format(x.quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_EVEN, context=self.ctx), "f")


def numero_a_col(n: int) -> str:
    out = ""
    while n > 0:
        n, resto = divmod(n - 1, 26)
        out = chr(65 + resto) + out
    return out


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

    libro = LibroXlsx()
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    for hoja in wb.findall("m:sheets/m:sheet", NS):
        nombre = hoja.get("name", "")
        ruta = rels.get(hoja.get(f"{{{NS['r']}}}id"), "")
        if ruta not in nombres:
            continue
        celdas = HojaXlsx(nombre, libro)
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
            dict.__setitem__(celdas, ref, (valor, formula))
        dict.__setitem__(libro, nombre, celdas)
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
                if valor != "":
                    mostrado = valor
                elif isinstance(celdas, HojaXlsx):
                    mostrado = celdas.mostrado(ref)
                else:
                    mostrado = "(sin valor guardado en el archivo)"
                partes.append(f"{ref} = {mostrado}" + (f" ⟨{formula}⟩" if formula else ""))
            salida.append((hoja, fila, " | ".join(partes)))
    return salida
