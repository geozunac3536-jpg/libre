# -*- coding: utf-8 -*-
"""Pruebas deterministas del Interlocutor Omnikernel:  python3 -m unittest interlocutor.pruebas_interlocutor -v

Requieren `the_omnikernel` (bóveda con OMNIKERNEL_VAULT_KEY o paquete instalado). Sin azar ni muestreo:
cada caso es una entrada fija con su salida exacta esperada.
"""
from decimal import Decimal, getcontext
import os
import unittest

from interlocutor.interlocutor_omnikernel import (
    InterlocutorOmnikernel, cargar_omnikernel, partir_en_fragmentos, raiz, terminos,
)

MOD, META = cargar_omnikernel()

CORPUS = (
    "# Ruta de carga\n"
    "El camión sale de Orizaba con 18 toneladas el 2026-12-21.\n"
    "La ruta pasa por Puebla y termina en Ramos Arizpe.\n"
    "\n"
    "# Mantenimiento\n"
    "El aceite del motor se cambia cada 20,000 kilómetros.\n"
)


def nuevo() -> InterlocutorOmnikernel:
    it = InterlocutorOmnikernel(MOD)
    it.agregar_texto(CORPUS, "corpus_prueba.md")
    return it


class PruebasTexto(unittest.TestCase):
    def test_raiz_y_terminos(self):
        self.assertEqual(raiz("apago"), raiz("apagar"))
        self.assertEqual([r for r, _ in terminos("¿Qué es la bóveda cifrada?")], ["boved", "cifr"])
        self.assertEqual(terminos("de que el la"), [])

    def test_fragmentos_no_cortan_listas_ni_decimales(self):
        f = partir_en_fragmentos("1. Primer paso. Segundo paso con 1.5 litros.", "x")
        self.assertEqual([x["texto"] for x in f], ["1. Primer paso.", "Segundo paso con 1.5 litros."])


class PruebasCalculo(unittest.TestCase):
    def test_phi0_cumple_su_identidad_a_80_decimales(self):
        r = nuevo().responder("phi0", decimales=80)["cuerpo_certificado"]
        self.assertEqual(r["decision"], "RESPUESTA_DEMOSTRADA")
        getcontext().prec = 200
        phi = Decimal(r["respuesta"]["phi0"])
        self.assertLess(abs(phi * phi - phi - 1), Decimal("1e-79"))
        self.assertEqual(len(r["respuesta"]["phi0"].split(".")[1]), 80)

    def test_A_estrella_y_corredor(self):
        r = nuevo().responder("A*(Z=26)")["cuerpo_certificado"]["respuesta"]
        self.assertEqual(r["corredor"], [52, 68])
        self.assertTrue(52 <= r["A_estrella"] <= 68)
        self.assertEqual(nuevo().responder("A*(Z=1)")["cuerpo_certificado"]["respuesta"]["A_estrella"], 1)

    def test_fuera_de_rango_guarda_silencio(self):
        r = nuevo().responder("A*(Z=401)")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "SILENCIO")
        self.assertIsNone(r["respuesta"])

    def test_cada_calculo_responde(self):
        it = nuevo()
        for q in ("constantes", "h(LI=0.5)", "H(LI=0.5)", "fragilidad(LI=0.5)", "pliegue z=1.5",
                  "radial x=2", "lbcu Q=0.5 Sigma=0.8 tau=1", "poligono N=360"):
            with self.subTest(q=q):
                self.assertEqual(it.responder(q, decimales=30)["cuerpo_certificado"]["decision"], "RESPUESTA_DEMOSTRADA")


class PruebasConsulta(unittest.TestCase):
    def test_respuesta_demostrada_es_literal_y_citada(self):
        r = nuevo().responder("¿Cada cuántos kilómetros se cambia el aceite del motor?")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "RESPUESTA_DEMOSTRADA")
        self.assertEqual(r["respuesta"], "El aceite del motor se cambia cada 20,000 kilómetros.")
        self.assertEqual(r["cita"], "corpus_prueba.md · fragmento 5")
        self.assertEqual(r["veredicto"]["datos_fantasma"], [])

    def test_seccion_completa_cuando_coincide_un_titulo(self):
        r = nuevo().responder("Ruta de carga")["cuerpo_certificado"]
        for linea in r["respuesta"].split("\n"):
            self.assertIn(linea, CORPUS)
        self.assertIn("Ramos Arizpe", r["respuesta"])

    def test_reserva_expresa(self):
        r = nuevo().responder("¿Por dónde pasa la ruta del tráiler nocturno?")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "EXTRAPOLADO_CON_RESERVA_EXPRESA")
        self.assertEqual(r["reserva_expresa"]["terminos_no_hallados"], ["tráiler", "nocturno"])

    def test_pide_solo_lo_que_falta(self):
        r = nuevo().responder("¿Cuánto cuesta el peaje de Puebla en euros?")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "PUENTE_PEDIR_FALTANTE")
        self.assertEqual(r["solicitar_unicamente"], ["cuesta", "peaje", "euros"])
        self.assertIsNone(r["respuesta"])

    def test_silencio_sin_respaldo(self):
        r = nuevo().responder("¿Quién ganó el mundial?")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "SILENCIO")
        self.assertIsNone(r["respuesta"])

    def test_invariante_distinto_al_del_corpus_guarda_silencio(self):
        r = nuevo().responder("¿Sale el camión con 18 toneladas el 2026-12-25?")["cuerpo_certificado"]
        self.assertEqual(r["reglas"]["Q"], "0/1")
        # Q = 0 anula phi_norm = Q·Sigma·tau_C: la compuerta de la librería guarda silencio aunque los demás términos estén.
        self.assertEqual(r["decision"], "SILENCIO")
        self.assertIsNone(r["respuesta"])

    def test_texto_fuente_propio(self):
        r = nuevo().responder("¿Qué color tiene la caja?", texto_fuente="La caja es azul. El sello es rojo.")["cuerpo_certificado"]
        self.assertEqual(r["respuesta"], "La caja es azul.")
        self.assertEqual(r["cita"], "texto_fuente · fragmento 1")


class PruebasSello(unittest.TestCase):
    def test_misma_pregunta_misma_hoja_y_merkle_encadenado(self):
        a, b = nuevo(), nuevo()
        h1 = a.responder("phi0")["hoja_merkle_sha256"]
        self.assertEqual(h1, b.responder("phi0")["hoja_merkle_sha256"])
        t2 = a.responder("¿Quién ganó el mundial?")
        self.assertEqual(t2["turno"], 2)
        self.assertEqual(t2["raiz_merkle_conversacion"], MOD.SelloForense.raiz_merkle([h1, t2["hoja_merkle_sha256"]]))


if __name__ == "__main__":
    unittest.main()
