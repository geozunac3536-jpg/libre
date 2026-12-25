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

    def test_sin_respaldo_pide_la_fuente(self):
        r = nuevo().responder("¿Quién ganó el mundial?")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "PUENTE_PEDIR_FALTANTE")
        self.assertEqual(r["solicitar_unicamente"], ["ganó", "mundial"])
        self.assertIsNone(r["respuesta"])

    def test_sin_terminos_guarda_silencio(self):
        self.assertEqual(nuevo().responder("¿de qué?")["cuerpo_certificado"]["decision"], "SILENCIO")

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
        t2 = a.responder("¿de qué?")
        self.assertEqual(t2["turno"], 2)
        self.assertEqual(t2["raiz_merkle_conversacion"], MOD.SelloForense.raiz_merkle([h1, t2["hoja_merkle_sha256"]]))


def xlsx_minimo() -> bytes:
    """Un .xlsx de 1 hoja escrito con zipfile (sin dependencias): A1 texto, B1 número, B2 fórmula sin valor."""
    import io
    import zipfile
    m = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    archivos = {
        "[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        "xl/workbook.xml": f'<workbook xmlns="{m}" xmlns:r="{r}"><sheets><sheet name="03_Invariantes" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                      '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="x"/></Relationships>',
        "xl/sharedStrings.xml": f'<sst xmlns="{m}"><si><t>fricción universal phi</t></si>'
                                f'<si><t>1.61803398874989484820458683436563811772030917980576286213544862270526046281890245</t></si></sst>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{m}"><sheetData>'
                                    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                                    '<row r="2"><c r="A2" t="inlineStr"><is><t>raíz de cinco</t></is></c><c r="B2"><f>SQRT(5)</f></c></row>'
                                    '</sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in archivos.items():
            z.writestr(k, v)
    return buf.getvalue()


class PruebasMemoria(unittest.TestCase):
    def setUp(self):
        import tempfile
        from interlocutor.memoria import MemoriaOmnikernel
        self.dir = tempfile.mkdtemp()
        self.ruta = os.path.join(self.dir, "memoria.vault.json")
        self.llave_previa = os.environ.get("OMNIKERNEL_MEMORIA_KEY")
        os.environ["OMNIKERNEL_MEMORIA_KEY"] = "llave-de-prueba-determinista"
        self.it = InterlocutorOmnikernel(MOD, [], MemoriaOmnikernel(MOD, self.ruta))
        self.ficha = self.it.agregar_a_memoria("compendio.xlsx", "xlsx", xlsx_minimo(), "archivo")

    def tearDown(self):
        if self.llave_previa is None:
            os.environ.pop("OMNIKERNEL_MEMORIA_KEY", None)
        else:
            os.environ["OMNIKERNEL_MEMORIA_KEY"] = self.llave_previa

    def test_celda_exacta_con_todas_sus_cifras(self):
        r = self.it.responder("03!B1")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "RESPUESTA_DEMOSTRADA")
        self.assertEqual(r["respuesta"][0]["valor_guardado"],
                         "1.61803398874989484820458683436563811772030917980576286213544862270526046281890245")
        r2 = self.it.responder("03_Invariantes!B2")["cuerpo_certificado"]["respuesta"][0]
        self.assertEqual((r2["valor_guardado"], r2["formula"]), (None, "=SQRT(5)"))

    def test_hoja_inexistente_pide_esa_referencia(self):
        r = self.it.responder("99!A1")["cuerpo_certificado"]
        self.assertEqual(r["decision"], "PUENTE_PEDIR_FALTANTE")
        self.assertEqual(r["solicitar_unicamente"], ["99!A1"])

    def test_fila_del_xlsx_como_fuente_primaria(self):
        r = self.it.responder("¿Qué es la fricción universal?")["cuerpo_certificado"]
        self.assertEqual(r["nivel_fuente"], "PRIMARIA_MEMORIA")
        self.assertEqual(r["cita"], "compendio.xlsx · 03_Invariantes!fila 1")
        self.assertIn("1.61803398874989484820458683436563811772030917980576286213544862270526046281890245", r["respuesta"])

    def test_boveda_determinista_y_llave_incorrecta(self):
        from interlocutor.memoria import MemoriaOmnikernel
        a = self.it.memoria.guardar()
        b1 = open(self.ruta, "rb").read()
        self.it.memoria.guardar()
        self.assertEqual(b1, open(self.ruta, "rb").read())
        self.assertEqual(MemoriaOmnikernel(MOD, self.ruta).raiz_merkle(), a["raiz_merkle_memoria"])
        os.environ["OMNIKERNEL_MEMORIA_KEY"] = "otra-llave"
        ajena = MemoriaOmnikernel(MOD, self.ruta)
        self.assertEqual((ajena.estado_carga, ajena.entradas), ("boveda_presente_llave_incorrecta", []))
        with self.assertRaises(PermissionError):  # nunca sobrescribe una memoria que no pudo abrir
            ajena.guardar()
        self.assertEqual(b1, open(self.ruta, "rb").read())

    def test_misma_fuente_no_se_duplica(self):
        self.assertTrue(self.it.agregar_a_memoria("copia.xlsx", "xlsx", xlsx_minimo(), "archivo")["ya_estaba"])
        self.assertEqual(len(self.it.memoria.entradas), 1)


class PruebasFaltantesYWeb(unittest.TestCase):
    def test_calculo_sin_parametro_pide_solo_ese_parametro(self):
        for q, falta in (("calcula el pliegue", ["z"]), ("h(", ["LI"]), ("A*(Z=)", ["Z"]), ("calcula lbcu Q=0.5", ["Sigma"])):
            with self.subTest(q=q):
                r = nuevo().responder(q)["cuerpo_certificado"]
                self.assertEqual(r["decision"], "PUENTE_PEDIR_FALTANTE")
                self.assertEqual(r["solicitar_unicamente"], falta)

    def test_rechaza_direcciones_no_publicas(self):
        from interlocutor.fuentes_web import validar_url
        for u in ("http://127.0.0.1/", "http://localhost:8765/mcp", "file:///etc/passwd", "http://10.0.0.1/"):
            with self.subTest(u=u), self.assertRaises(ValueError):
                validar_url(u)

    def test_url_externa_citada_con_huella(self):
        import http.server
        import threading
        from unittest import mock
        import interlocutor.fuentes_web as fw
        html = "<html><body><nav>menú</nav><h2>Ruta</h2><p>El tráiler cruza Puebla de noche.</p></body></html>".encode()

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(fw, "validar_url", lambda u: None):  # el servidor de prueba es local
                r = nuevo().responder("¿Por dónde cruza el tráiler?", url=f"http://127.0.0.1:{srv.server_port}/r")["cuerpo_certificado"]
        finally:
            srv.shutdown()
        self.assertEqual(r["nivel_fuente"], "EXTERNA_URL")
        self.assertEqual(r["respuesta"], "El tráiler cruza Puebla de noche.")
        self.assertEqual(r["fuente_externa"]["sha256_contenido"],
                         MOD.SelloForense.sha256_bytes("## Ruta\nEl tráiler cruza Puebla de noche.".encode()))


if __name__ == "__main__":
    unittest.main()
