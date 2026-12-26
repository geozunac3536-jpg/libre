# -*- coding: utf-8 -*-
"""
Motor de Coherencia Interactiva del Interlocutor Omnikernel.

Protocolo Fractal de partición por tokens (1 token = u1, N >= 8), reducción de entropía
R_H = H(W1) - H(W2) frente al umbral u1/s5, equilibrio Intuición-Sesgo (y^2 - x*y - x = 0),
Coherencia Objetivo y régimen, con su prescripción determinista y sello SHA-256.

Compatibilidad dual:
  - the_omnikernel v2.0.0 (hasattr(kernel, "coherencia")): delega en kernel.coherencia.
  - the_omnikernel v1.0.0: reproduce el mismo protocolo con las primitivas de v1
    (kernel.semilla, kernel.perfil, kernel.lbcu, kernel.eveto, SelloForense).

Aritmética Base-10 (decimal.Decimal, ROUND_HALF_EVEN). Sin azar ni estadística.
"""

from decimal import Decimal, ROUND_HALF_EVEN, getcontext
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

DECIMALES_OBJETIVO = 160

TOKENS_PODA = frozenset({
    "no", "sin", "solo", "exclusivamente", "prohibido", "cero",
    "fijo", "puro", "adimensional", "nunca", "freno", "reduciendo",
})
TOKENS_INERCIA = frozenset({
    "muletas", "consenso", "habitual", "aparente", "quizas", "talvez",
    "aproximadamente", "externos", "ruido", "azar", "suerte",
})
PATRON_ANCLA = re.compile(
    r"(?:[0-9a-fA-F]{40,64}|u1=1|k=0|dH<=-0\.20|phi0|Sigma_eq|Q_eq|alpha_puro|kappa_pura|li0)"
)
TABLA_ACENTOS = str.maketrans("áéíóúÁÉÍÓÚ", "aeiouAEIOU")
TOLERANCIA_HITO = Decimal("0.000000001")


class MotorCoherenciaInteractiva:
    """Protocolo de coherencia sobre un texto candidato, con su prescripción determinista."""

    def __init__(self, mod_omni: Any, decimales_objetivo: int = DECIMALES_OBJETIVO) -> None:
        self.ok = mod_omni
        self.decimales = int(decimales_objetivo)
        self.kernel = mod_omni.TheOmnikernel(decimales=self.decimales)
        self.es_v2 = hasattr(self.kernel, "coherencia")
        self.s = self.kernel.semilla
        self.dh_crudo_umbral = self.s.u1 / self.s.s5

    # ------------------------------------------------------------------ utilidades
    def _contexto(self) -> None:
        if hasattr(self.ok, "configurar_precision"):
            self.ok.configurar_precision(self.decimales, 180, 40)
        if hasattr(self.ok, "CONTEXTO_GLOBAL"):
            self.ok.CONTEXTO_GLOBAL.activar()
        getcontext().rounding = ROUND_HALF_EVEN

    def cert(self, valor: Decimal, d: int = 12) -> str:
        return self.ok.certificar_decimales(valor, d)

    @staticmethod
    def particionar_en_tokens(cadena_utf8: str) -> List[str]:
        return [pieza for pieza in (cadena_utf8 or "").strip().split() if pieza]

    def clasificar_token(self, token: str) -> Tuple[str, int, Decimal, Decimal]:
        if self.es_v2:
            return self.kernel.coherencia.clasificar_token(token)
        u1 = self.s.u1
        limpio = token.strip(".,;:()[]{}\"'").lower().translate(TABLA_ACENTOS)
        if PATRON_ANCLA.search(token) or self.ok.EscudoDocumental.extraer_invariantes(token):
            return ("T_INV", 1, u1, Decimal(0))
        if limpio in TOKENS_PODA:
            return ("T_POD", 2, u1, Decimal(0))
        if limpio in TOKENS_INERCIA:
            return ("T_INE", 4, Decimal(0), u1)
        return ("T_REL", 3, Decimal(0), u1)

    def entropia_shannon_cajones(self, cajones: Sequence[int]) -> Decimal:
        self._contexto()
        if self.es_v2:
            return self.kernel.coherencia.entropia_shannon_cajones(cajones)
        n = len(cajones)
        if n < 2:
            return Decimal(0)
        conteos = [0, 0, 0, 0]
        for c_id in cajones:
            if 1 <= int(c_id) <= 4:
                conteos[int(c_id) - 1] += 1
        entropia = Decimal(0)
        ln2 = self.s.c2.ln()
        for cnt in conteos:
            if cnt > 0:
                p = Decimal(cnt) / Decimal(n)
                entropia -= p * (p.ln() / ln2)
        return entropia

    def _razon_h(self, b_val: Decimal, i_val: Decimal) -> Decimal:
        lbcu = self.kernel.lbcu
        if hasattr(lbcu, "razon_asimetrica_h"):
            return lbcu.razon_asimetrica_h(b_val, i_val)
        hi = lbcu.h_estructural(i_val)
        if hi == Decimal(0):
            return Decimal(0)
        return lbcu.h_estructural(b_val) / hi

    # ------------------------------------------------------------------ equilibrio
    def evaluar_equilibrio_intuicion_sesgo(self, x_val: Any, tau_C: int = 1, texto_origen: str = "",
                                           texto_candidato: str = "") -> Dict[str, Any]:
        self._contexto()
        tau_c = int(tau_C)
        if tau_c not in (-1, 0, 1):
            raise ValueError("tau_C debe pertenecer a {-1, 0, +1}.")
        if self.es_v2:
            return self.kernel.coherencia.evaluar_equilibrio_intuicion_sesgo(
                x_val, tau_C=tau_c, texto_origen=texto_origen, texto_candidato=texto_candidato)
        s = self.s
        xd = x_val if isinstance(x_val, Decimal) else Decimal(str(x_val))
        x_uso = max(s.li0, xd)
        rep = self.kernel.perfil.reparto_radial_cuadratico(x_uso)
        i_val, b_val = rep["Sigma_r"], rep["Q_r"]
        prod_ib = i_val * b_val
        proyector = Decimal(abs(tau_c) + tau_c) / s.c2
        desvio = (abs(i_val - s.sigma_eq) + abs(b_val - s.q_eq)) / s.c2
        coherencia = (s.u1 - desvio) * proyector
        regimen = self._regimen(x_uso, tau_c)
        ver = self.kernel.eveto.juzgar(
            identificador="EQUILIBRIO-INTUICION-SESGO-TCDS", Q=b_val, Sigma=i_val, tau_C=tau_c,
            texto_origen=texto_origen, texto_candidato=texto_candidato)
        return {
            "x_razon_conocimiento": self.cert(x_uso),
            "tau_C": tau_c,
            "Intuicion_I_Sigma_r": self.cert(i_val),
            "Sesgo_B_Q_r": self.cert(b_val),
            "Brecha_Sesgo_menos_Intuicion": self.cert(b_val - i_val),
            "sesgo_supera_intuicion": b_val > i_val,
            "Relacion_Efectiva_I_sobre_B": self.cert(i_val / b_val),
            "Valor_Medio_Equilibrio_Unitario": self.cert((i_val + b_val) / s.c2),
            "Re_TCDS_acople": self.cert(prod_ib / s.alpha_puro),
            "S_Sigma_residuo": self.cert(abs(prod_ib - s.alpha_puro)),
            "Razon_Asimetrica_LBCU_hB_sobre_hI": self.cert(self._razon_h(b_val, i_val)),
            "es_raiz_espejo_invertida": abs(x_uso - s.alpha_puro) <= TOLERANCIA_HITO,
            "Coherencia_Objetivo": self.cert(coherencia),
            "regimen_coherencia": regimen,
            "M_proj_bajo_3": ver.m_proj,
            "veredicto_eveto": ver.decision,
            "nivel_epistemico": ver.nivel_epistemico,
        }

    def _regimen(self, x_uso: Decimal, tau_c: int) -> str:
        s = self.s
        mitad_u = s.u1 / s.c2
        if tau_c == 0:
            return "DECOHERENCIA_NULIDAD_SINCRONICA"
        if tau_c < 0:
            return "DECOHERENCIA_ENTROPICA_FRENADA"
        if abs(x_uso - s.u1) <= TOLERANCIA_HITO:
            return "COHERENCIA_MAXIMA_EQUILIBRIO"
        if x_uso > s.phi2:
            return "SOBREPODA_RIGIDA"
        if x_uso > mitad_u:
            return "DOMINIO_INTUICION_ACTIVO"
        if abs(x_uso - mitad_u) <= TOLERANCIA_HITO:
            return "FRONTERA_FRICCION_MAXIMA_I_IGUAL_B"
        if abs(x_uso - s.alpha_puro) <= TOLERANCIA_HITO:
            return "ESPEJISMO_RAIZ_ESPEJO_ALPHA_PURO"
        if x_uso >= s.alpha_puro:
            return "COHERENCIA_CAUTIVA_SESGO_MAYOR"
        return "DECOHERENCIA_ESTRUCTURAL_SESGO_DOMINANTE"

    # ------------------------------------------------------------------ protocolo completo
    def ejecutar_protocolo(self, texto: str, texto_origen: str = "") -> Dict[str, Any]:
        self._contexto()
        if self.es_v2:
            acta = dict(self.kernel.coherencia.ejecutar_protocolo(texto, texto_origen=texto_origen))
        else:
            acta = self._protocolo_v1(texto, texto_origen)
        acta["prescripcion_determinista"] = self.prescripcion(acta)
        acta["motor_coherencia"] = "the_omnikernel.coherencia (v2)" if self.es_v2 else "MotorCoherenciaInteractiva (v1)"
        return acta

    def _protocolo_v1(self, texto: str, texto_origen: str) -> Dict[str, Any]:
        s = self.s
        tokens = self.particionar_en_tokens(texto)
        n_tot = len(tokens)
        if n_tot < 8:
            raise ValueError("El protocolo de ventana exige al menos N >= 8 tokens validos.")
        mitad = n_tot // 2
        detalle: List[Dict[str, Any]] = []
        cajones: List[int] = []
        n_gob, n_lib = Decimal(0), Decimal(0)
        for idx, tok in enumerate(tokens, start=1):
            clase, cajon, w_gob, w_lib = self.clasificar_token(tok)
            cajones.append(cajon)
            n_gob += w_gob
            n_lib += w_lib
            detalle.append({
                "indice": idx, "ventana": "W1" if idx <= mitad else "W2", "token": tok,
                "longitud_chars": len(tok), "clase": clase, "cajon": cajon,
                "peso_gobernanza": self.cert(w_gob), "peso_caudal_libre": self.cert(w_lib),
            })
        completitud = Decimal(n_tot) / Decimal(n_tot)
        cambios = 1 + sum(1 for i in range(1, n_tot) if cajones[i] != cajones[i - 1])
        frescura = Decimal(cambios) / Decimal(n_tot)
        centro_c = sum((Decimal(c) for c in cajones), Decimal(0)) / Decimal(n_tot)
        dispersion_c = sum(((Decimal(c) - centro_c) ** 2 for c in cajones), Decimal(0)) / Decimal(n_tot)
        h_w1 = self.entropia_shannon_cajones(cajones[:mitad])
        h_w2 = self.entropia_shannon_cajones(cajones[mitad:])
        dh_crudo = h_w2 - h_w1
        r_h = -dh_crudo
        pasa = completitud >= Decimal("0.75") and frescura >= Decimal("0.15") and dispersion_c > Decimal("0.000001")
        if pasa and r_h >= self.dh_crudo_umbral:
            tau_c = 1
        elif r_h == Decimal(0):
            tau_c = 0
        else:
            tau_c = -1
        x_razon = max(s.li0, n_gob / max(s.li0, n_lib))
        eq = self.evaluar_equilibrio_intuicion_sesgo(x_razon, tau_C=tau_c,
                                                     texto_origen=texto_origen or texto, texto_candidato=texto)
        acta: Dict[str, Any] = {
            "n_tokens": n_tot,
            "n_gobernanza_T_INV_T_POD": int(n_gob),
            "n_caudal_libre_T_REL_T_INE": int(n_lib),
            "completitud": self.cert(completitud),
            "frescura": self.cert(frescura),
            "varianza_cajones": self.cert(dispersion_c),
            "H_W1_bits": self.cert(h_w1),
            "H_W2_bits": self.cert(h_w2),
            "Delta_H_crudo_bits": self.cert(dh_crudo),
            "R_H_reduccion_bits": self.cert(r_h),
            **eq,
            "tokens": detalle,
        }
        acta["sha256_acta_fractal"] = self.ok.SelloForense.sha256_canonico(acta)
        return acta

    # ------------------------------------------------------------------ prescripción
    def prescripcion(self, acta: Dict[str, Any]) -> Dict[str, Any]:
        tokens = acta.get("tokens", [])
        n_gob = int(acta.get("n_gobernanza_T_INV_T_POD", 0))
        n_lib = int(acta.get("n_caudal_libre_T_REL_T_INE", 0))
        cajones = [int(t["cajon"]) for t in tokens]
        mitad = len(cajones) // 2
        r_h = self.entropia_shannon_cajones(cajones[:mitad]) - self.entropia_shannon_cajones(cajones[mitad:])
        falta_bits = max(Decimal(0), self.dh_crudo_umbral - r_h)
        return {
            "extirpar_T_INE_en_W2": [t["token"] for t in tokens if t["ventana"] == "W2" and t["clase"] == "T_INE"],
            "anclas_o_podas_faltantes_para_x_igual_1": max(0, int(n_lib - n_gob)),
            "enlaces_T_REL_faltantes_si_sobrepoda": max(0, int(n_gob - n_lib)),
            "reduccion_entropia_faltante_bits": self.cert(falta_bits),
            "umbral_R_H_bits": self.cert(self.dh_crudo_umbral),
        }

    # ------------------------------------------------------------------ resumen para el diálogo
    CAMPOS_RESUMEN = (
        "x_razon_conocimiento", "tau_C", "Intuicion_I_Sigma_r", "Sesgo_B_Q_r", "Relacion_Efectiva_I_sobre_B",
        "Valor_Medio_Equilibrio_Unitario", "Re_TCDS_acople", "S_Sigma_residuo", "Razon_Asimetrica_LBCU_hB_sobre_hI",
        "es_raiz_espejo_invertida", "Coherencia_Objetivo", "regimen_coherencia", "veredicto_eveto", "nivel_epistemico",
    )
    CAMPOS_PROTOCOLO = (
        "n_tokens", "n_gobernanza_T_INV_T_POD", "n_caudal_libre_T_REL_T_INE", "H_W1_bits", "H_W2_bits",
        "Delta_H_crudo_bits", "R_H_reduccion_bits", "sha256_acta_fractal",
    )

    def resumen(self, acta: Dict[str, Any]) -> Dict[str, Any]:
        out = {k: acta[k] for k in self.CAMPOS_PROTOCOLO + self.CAMPOS_RESUMEN if k in acta}
        if "prescripcion_determinista" in acta:
            out["prescripcion_determinista"] = acta["prescripcion_determinista"]
        return out

    # ------------------------------------------------------------------ trayectoria
    def trayectoria(self, coherencias: Sequence[Any], reducciones: Sequence[Any]) -> Dict[str, Any]:
        """MotorVentanaEdge del núcleo sobre la historia de Coherencia_Objetivo y R_H."""
        self._contexto()
        edge = self.kernel.edge
        return {
            "n_puntos": len(coherencias),
            "Coherencia_Objetivo": edge.evaluar_serie("TRAYECTORIA-COHERENCIA", list(coherencias)),
            "R_H_bits": edge.evaluar_serie("TRAYECTORIA-R_H", list(reducciones), umbral_critico=self.dh_crudo_umbral),
        }
