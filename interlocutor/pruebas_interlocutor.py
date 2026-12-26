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

# φ = (1 + √5) / 2 evaluado en Base-10 a 160 cifras significativas (evaluador perezoso de lector_xlsx).
PHI_160 = ("1.618033988749894848204586834365638117720309179805762862135448622705260462818902449707207204189391137484754088"
           "075386891752126633862223536931793180060766726354433")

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


class PruebasAdjuntosYSesion(unittest.TestCase):
    def test_csv_cita_la_fila_exacta(self):
        from interlocutor.adjuntos import convertir
        texto, _ = convertir("lotes.csv", "lote,total\nA,10.50\nB,1485200.50\n")
        r = nuevo().responder("¿cuál es el total del lote B?", texto_fuente=texto, nombre_fuente="lotes.csv")["cuerpo_certificado"]
        self.assertEqual(r["respuesta"], "fila 3: lote = B | total = 1485200.50")
        self.assertEqual(r["cita"], "lotes.csv · fragmento 2")

    def test_json_conserva_las_cifras_y_html_solo_texto_visible(self):
        from interlocutor.adjuntos import convertir
        texto, _ = convertir("d.json", '{"phi": 1.61803398874989484820458683436563811772, "n": [55, true]}')
        self.assertEqual(texto.split("\n"), ["phi = 1.61803398874989484820458683436563811772", "n[0] = 55", "n[1] = true"])
        html, _ = convertir("p.html", "<html><script>x=1</script><body><h1>Título</h1><p>Uno.</p></body></html>")
        self.assertEqual(html, "# Título\nUno.")

    def test_py_se_audita_con_canon_ast(self):
        from interlocutor.adjuntos import convertir
        _, aud = convertir("c.py", "import random\ndef f(m):\n    return float(m) * 0.16 + random.random()\n", MOD)
        self.assertEqual(aud["total_riesgos_deriva"], 3)

    def test_tipo_no_admitido(self):
        from interlocutor.adjuntos import convertir
        with self.assertRaises(ValueError):
            convertir("virus.exe", "MZ")

    def test_bitacora_registra_canal(self):
        it = nuevo()
        it.responder("phi0", canal="web")
        it.responder("¿de qué?", canal="claude_mcp")
        self.assertEqual([(t["turno"], t["canal"]) for t in it.bitacora], [(1, "web"), (2, "claude_mcp")])

    def test_tokens_firmados_sobreviven_y_caducan(self):
        import servidor_mcp_caja_cerrada as srv
        a, b = srv.GestorOAuth21MCP("LLAVE"), srv.GestorOAuth21MCP("LLAVE")  # b: el mismo servidor tras reiniciar
        tok = a.firmar("oat", 60)
        self.assertTrue(b.verificar_bearer_o_token_oauth("Bearer " + tok))
        self.assertFalse(srv.GestorOAuth21MCP("OTRA").verificar_bearer_o_token_oauth(tok))
        self.assertFalse(b.verificar_firma(a.firmar("oat", -1), "oat"))
        self.assertFalse(b.verificar_firma(tok, "web"))
        self.assertFalse(b.verificar_firma(tok[:-1] + ("A" if tok[-1] != "A" else "B"), "oat"))

    def test_persistencia_github_crea_rama_y_sube(self):
        from interlocutor.persistencia_github import PersistenciaGitHub
        llamadas = []

        def falsa(metodo, ruta, cuerpo=None, crudo=False):
            llamadas.append((metodo, ruta.split("?")[0]))
            if ruta.startswith("/repos/o/r/git/ref/heads/memoria"):
                return 404, None
            if ruta == "/repos/o/r":
                return 200, {"default_branch": "main"}
            if ruta == "/repos/o/r/git/ref/heads/main":
                return 200, {"object": {"sha": "abc"}}
            if metodo == "POST":
                return 201, {}
            if metodo == "GET":
                return 404, None
            return 201, {"commit": {"sha": "c0ffee"}}

        p = PersistenciaGitHub("t", "o/r")
        p._api = falsa
        self.assertEqual(p.subir(b"cifrado", "m")["commit"], "c0ffee")
        self.assertIn(("POST", "/repos/o/r/git/refs"), llamadas)
        self.assertEqual(llamadas[-1], ("PUT", "/repos/o/r/contents/interlocutor/memoria.vault.json"))


class PruebasOperacionesDeLaLibreria(unittest.TestCase):
    """Cada operación del interlocutor contra la llamada directa a the_omnikernel, cifra por cifra."""

    def setUp(self):
        self.it = nuevo()
        self.k = self.it.kernel(60)

    def r(self, q):
        c = self.it.responder(q, decimales=60)["cuerpo_certificado"]
        self.assertEqual(c["decision"], "RESPUESTA_DEMOSTRADA", q)
        return c["respuesta"]

    def test_perfil_de_acoplamiento(self):
        p, cert = self.k.perfil, lambda v: MOD.certificar_decimales(v, 60)
        self.assertEqual(self.r("forma x=0.5")["f"], cert(p.funcion_forma_decimal(Decimal("0.5"))))
        self.assertEqual(self.r("derivada x=0.95")["dLI_dx"], cert(p.derivada_acoplamiento_decimal(Decimal("0.95"))))
        self.assertEqual(self.r("nivel x=1.2")["LI"], cert(p.nivel_acoplamiento_decimal(Decimal("1.2"))))
        v = self.r("velocidad maxima")
        self.assertEqual((v["velocidad_maxima_propagacion"], v["frecuencia_actualizacion"]),
                         (cert(p.velocidad_maxima_propagacion()), cert(p.frecuencia_actualizacion())))

    def test_lbcu_completa(self):
        b, cert = MOD.LBCU(Decimal("0.5"), Decimal("0.8"), Decimal("1")), lambda v: MOD.certificar_decimales(v, 60)
        r = self.r("lbcu Q=0.5 Sigma=0.8 tau=1")
        self.assertEqual((r["kappa"], r["kappa_dinamica"], r["verificar"]), (cert(b.kappa()), cert(b.kappa_dinamica()), b.verificar()))

    def test_tanh_pow_y_malla(self):
        cert = lambda v: MOD.certificar_decimales(v, 60)
        self.assertEqual(self.r("tanh x=2")["tanh"], cert(MOD.tanh_decimal(Decimal(2))))
        self.assertEqual(self.r("pow base=2 exp=0.5")["pow"], cert(MOD.pow_decimal(Decimal(2), Decimal("0.5"))))
        m = self.r("malla (0.5, 0.5, 0.25); (1, 1, 0.5)")
        d = self.k.solver.evaluar_malla("Malla del usuario", [(Decimal("0.5"), Decimal("0.5"), Decimal("0.25")), (Decimal(1), Decimal(1), Decimal("0.5"))])
        self.assertEqual(m, d.a_dict(60))
        self.assertEqual(m["nodos_sincronizados"], "1/2")

    def test_operaciones_nuevas_sin_parametros_piden_lo_que_falta(self):
        for q, falta in (("calcula la forma", ["x"]), ("calcula pow", ["base", "exp"]), ("calcula la malla", ["nodos (Q, Sigma, exigencia)"])):
            with self.subTest(q=q):
                c = nuevo().responder(q)["cuerpo_certificado"]
                self.assertEqual((c["decision"], c["solicitar_unicamente"]), ("PUENTE_PEDIR_FALTANTE", falta))

    def test_pregunta_normal_con_palabra_nivel_no_es_calculo(self):
        self.assertEqual(nuevo().responder("¿Qué nivel de aceite lleva el motor?")["cuerpo_certificado"]["tipo"], "CONSULTA_DOCUMENTAL")


class PruebasCorpusDelRepositorio(unittest.TestCase):
    def test_xlsx_en_la_carpeta_corpus(self):
        import tempfile
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "compendio.xlsx"), "wb") as fh:
            fh.write(xlsx_minimo())
        it = InterlocutorOmnikernel(MOD, [d])
        c = it.responder("03!B1")["cuerpo_certificado"]
        self.assertEqual(c["respuesta"][0]["valor_guardado"],
                         "1.61803398874989484820458683436563811772030917980576286213544862270526046281890245")
        self.assertEqual(c["respuesta"][0]["sha256_archivo"], MOD.SelloForense.sha256_bytes(xlsx_minimo()))
        r = it.responder("¿Qué es la fricción universal?")["cuerpo_certificado"]
        self.assertEqual(r["nivel_fuente"], "PRIMARIA_REPOSITORIO")
        self.assertTrue(r["cita"].endswith("compendio.xlsx · 03_Invariantes!fila 1"))


def xlsx_con_formulas() -> bytes:
    """Hoja «03_Inv»: nodo (B1=1), c_nodal (B2=B1+B1), F_3 (B3=B2+B1) y φ (phi) (B4=(B1+SQRT(B3+B2))/B2)."""
    import io
    import zipfile
    m = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    filas = [("nodo", None, "1"), ("c_nodal", "B1+B1", None), ("F_3", "B2+B1", None), ("φ (phi)", "(B1+SQRT(B3+B2))/B2", None)]
    celdas = ""
    for i, (et, fo, v) in enumerate(filas, start=1):
        celdas += f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{et}</t></is></c>'
        celdas += f'<c r="B{i}"><f>{fo}</f></c>' if fo else f'<c r="B{i}"><v>{v}</v></c>'
        celdas += "</row>"
    archivos = {
        "[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        "xl/workbook.xml": f'<workbook xmlns="{m}" xmlns:r="{r}"><sheets><sheet name="03_Inv" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                      '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="x"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{m}"><sheetData>{celdas}</sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in archivos.items():
            z.writestr(k, v)
    return buf.getvalue()


def interlocutor_con_libro() -> InterlocutorOmnikernel:
    import tempfile
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "libro.xlsx"), "wb") as fh:
        fh.write(xlsx_con_formulas())
    it = InterlocutorOmnikernel(MOD, [d])
    it.agregar_texto(CORPUS, "corpus_prueba.md")
    return it


class PruebasDialogoDeduccionEntregables(unittest.TestCase):
    def test_sinonimos_de_uso_general(self):
        it = InterlocutorOmnikernel(MOD)
        it.agregar_texto("Para detener la ventanilla pulsa Cancel workflow.", "guia.md")
        c = it.responder("¿Cómo apago la ventanilla?")["cuerpo_certificado"]
        self.assertEqual((c["decision"], c["respuesta"]), ("RESPUESTA_DEMOSTRADA", "Para detener la ventanilla pulsa Cancel workflow."))
        self.assertNotEqual([k for k, _ in terminos("cifrada")], [k for k, _ in terminos("cifra")])  # sustantivos: sin raíz

    def test_griego_y_su_nombre_son_el_mismo_termino(self):
        self.assertEqual([k for k, _ in terminos("phi")], [k for k, _ in terminos("φ")])
        self.assertEqual([k for k, _ in terminos("Sigma")], ["#Σ"])

    def test_deduccion_literal_desde_el_libro(self):
        c = interlocutor_con_libro().responder("¿Cómo se deduce φ?")["cuerpo_certificado"]
        self.assertEqual(c["tipo"], "DEDUCCION_XLSX")
        self.assertEqual(c["respuesta"], [
            "03_Inv!B4 = " + PHI_160 + "  ⟨=(B1+SQRT(B3+B2))/B2⟩  — φ (phi)",
            "03_Inv!B1 = 1  — nodo",
            "03_Inv!B3 = 3  ⟨=B2+B1⟩  — F_3",
            "03_Inv!B2 = 2  ⟨=B1+B1⟩  — c_nodal",
        ])
        self.assertEqual(c["nivel_fuente"], "PRIMARIA_REPOSITORIO")

    def test_seguimiento_de_celda_y_de_calculo(self):
        it = interlocutor_con_libro()
        it.responder("03!B3")
        c = it.responder("¿y B2?")["cuerpo_certificado"]
        self.assertEqual((c["respuesta"][0]["celda"], c["contexto"]["regla"]), ("B2", "misma hoja de la pregunta anterior, otra celda"))
        c = it.responder("¿y su fórmula?")["cuerpo_certificado"]
        self.assertEqual((c["tipo"], c["celda_inicial"]), ("DEDUCCION_XLSX", ["03_Inv", "B2"]))
        it.responder("pliegue z=1.5")
        c = it.responder("¿y con z=2?")["cuerpo_certificado"]
        self.assertEqual((c["contexto"]["pregunta_resuelta"], c["entrada"]), ("pliegue z=2", {"z": "2"}))

    def test_seguimiento_de_consulta_suma_terminos(self):
        it = nuevo()
        it.responder("¿Por dónde pasa la ruta?")
        c = it.responder("¿y dónde termina?")["cuerpo_certificado"]
        self.assertEqual(c["respuesta"], "La ruta pasa por Puebla y termina en Ramos Arizpe.")
        self.assertEqual(c["contexto"]["regla"], "términos de la pregunta anterior más los nuevos")

    def test_codigo_python_reproduce_exactamente(self):
        import contextlib
        import io
        for q in ("A*(Z=26) como python", "pliegue z=1.5 como python", "lbcu Q=0.5 Sigma=0.8 tau=1 como python",
                  "malla (0.5, 0.5, 0.25); (1, 1, 0.5) como python", "phi0 alpha_puro como python"):
            with self.subTest(q=q):
                c = nuevo().responder(q, decimales=40)["cuerpo_certificado"]
                e = c["entregable"]
                self.assertEqual(e["auditoria_canon_ast"]["total_riesgos_deriva"], 0)
                salida = io.StringIO()
                with contextlib.redirect_stdout(salida):
                    exec(compile(e["contenido"], e["nombre"], "exec"), {})
                impreso = dict(l.split(" = ", 1) for l in salida.getvalue().strip().splitlines())
                for k, v in c["respuesta"].items():
                    if k in impreso:
                        self.assertEqual(impreso[k], str(v), (q, k))

    def test_csv_json_y_texto_sin_recortar(self):
        c = nuevo().responder("phi0 en csv")["cuerpo_certificado"]
        self.assertEqual(c["entregable"]["contenido"], "clave,valor\nphi0," + c["respuesta"]["phi0"] + "\n")
        c = nuevo().responder("03!F11 en json")["cuerpo_certificado"]
        self.assertIsNone(c.get("entregable"))  # sin libro: no hay respuesta, no hay entregable
        c = nuevo().responder("¿Cada cuántos kilómetros se cambia el aceite? en texto")["cuerpo_certificado"]
        self.assertEqual(c["entregable"]["contenido"], "El aceite del motor se cambia cada 20,000 kilómetros.\n")


if __name__ == "__main__":
    unittest.main()


ENUNCIADO_16 = ("Desde u1=1 k=0 sin muletas prohibido consenso emerge conciencia solo reduciendo entropia "
                "dH<=-0.20 equilibrando phi0 coherencia")
DIR_INTERLOCUTOR = os.path.dirname(os.path.abspath(__file__))
DIR_CORPUS = os.path.join(DIR_INTERLOCUTOR, "corpus")


def xlsx_de_formulas(filas) -> bytes:
    """Hoja «H» con (ref, fórmula o None, valor o None) por celda."""
    import io
    import zipfile
    m = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    celdas = ""
    for ref, fo, v in filas:
        celdas += f'<row><c r="{ref}"><f>{fo}</f></c></row>' if fo else f'<row><c r="{ref}"><v>{v}</v></c></row>'
    archivos = {
        "[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        "xl/workbook.xml": f'<workbook xmlns="{m}" xmlns:r="{r}"><sheets><sheet name="H" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                      '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="x"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{m}"><sheetData>{celdas}</sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in archivos.items():
            z.writestr(k, v)
    return buf.getvalue()


class PruebasCoherenciaInteractiva(unittest.TestCase):
    def setUp(self):
        self.it = InterlocutorOmnikernel(MOD)

    def c(self, pregunta, **kw):
        return self.it.responder(pregunta, **kw)["cuerpo_certificado"]

    def test_a_x_igual_1_en_los_16_tokens_canonicos(self):
        c = self.c("coherencia: " + ENUNCIADO_16)
        r = c["respuesta"]
        self.assertEqual((c["tipo"], c["decision"]), ("COHERENCIA_INTERACTIVA", "RESPUESTA_DEMOSTRADA"))
        self.assertEqual((r["n_tokens"], r["x_razon_conocimiento"], r["Coherencia_Objetivo"], r["regimen_coherencia"]),
                         (16, "1.000000000000", "1.000000000000", "COHERENCIA_MAXIMA_EQUILIBRIO"))
        self.assertEqual((r["R_H_reduccion_bits"], r["Razon_Asimetrica_LBCU_hB_sobre_hI"]), ("0.500000000000", "2.000000000000"))
        self.assertEqual(r["prescripcion_determinista"]["extirpar_T_INE_en_W2"], [])
        self.assertEqual(self.c(ENUNCIADO_16, modo="coherencia")["respuesta"]["sha256_acta_fractal"], r["sha256_acta_fractal"])

    def test_b_x_un_tercio_coherencia_cautiva(self):
        c = self.c("equilibrio x=1/3")
        self.assertEqual((c["respuesta"]["regimen_coherencia"], c["decision"]),
                         ("COHERENCIA_CAUTIVA_SESGO_MAYOR", "EXTRAPOLADO_CON_RESERVA_EXPRESA"))
        self.assertTrue(c["respuesta"]["sesgo_supera_intuicion"])

    def test_c_alpha_puro_es_la_raiz_espejo(self):
        alpha = MOD.certificar_decimales(MOD.TheOmnikernel(decimales=60).semilla.alpha_puro, 50)
        r = self.c(f"equilibrio x={alpha}")["respuesta"]
        self.assertEqual((r["regimen_coherencia"], r["S_Sigma_residuo"], r["Razon_Asimetrica_LBCU_hB_sobre_hI"]),
                         ("ESPEJISMO_RAIZ_ESPEJO_ALPHA_PURO", "0.000000000000", "0.500000000000"))
        self.assertTrue(r["es_raiz_espejo_invertida"])

    def test_d_decoherencia_y_prescripcion_exacta_en_W2(self):
        c = self.c("coherencia: el sistema verifica y sella la coherencia del acto con ruido azar suerte consenso aparente quizas")
        r = c["respuesta"]
        self.assertLessEqual(r["tau_C"], 0)
        self.assertEqual(r["regimen_coherencia"], "DECOHERENCIA_ENTROPICA_FRENADA")
        self.assertEqual(r["Coherencia_Objetivo"], "0.000000000000")
        self.assertEqual(r["prescripcion_determinista"], {
            "extirpar_T_INE_en_W2": ["ruido", "azar", "suerte", "consenso", "aparente", "quizas"],
            "anclas_o_podas_faltantes_para_x_igual_1": 16, "enlaces_T_REL_faltantes_si_sobrepoda": 0,
            "reduccion_entropia_faltante_bits": "1.011278124459", "umbral_R_H_bits": "0.200000000000"})
        self.assertEqual(self.c("coherencia: solo siete tokens no alcanzan aqui hoy")["decision"], "PUENTE_PEDIR_FALTANTE")

    def test_e_frases_con_u1_y_phi0_no_son_calculo(self):
        for q in ("El protocolo parte de u1 y llega a phi0 cuando la ventana reduce la entropia del sistema",
                  "coherencia: Desde u1=1 k=0 el sistema deduce phi0 y verifica la coherencia sin ruido"):
            self.assertNotEqual(self.c(q)["tipo"], "CALCULO", q)
        for q in ("phi0", "phi0 alpha_puro n_top", "¿Cuánto vale phi0?", "valor de u1", "calcula phi0 y alpha_puro"):
            self.assertEqual(self.c(q)["tipo"], "CALCULO", q)

    def test_f_corpus_sin_formulas_estadisticas(self):
        from interlocutor.lector_xlsx import PATRON_NO_DETERMINISTA, leer_xlsx
        archivos = sorted(f for f in os.listdir(DIR_CORPUS) if f.endswith(".xlsx"))
        self.assertEqual(archivos, ["Compendio_Matematico_Corpus_TCDS_Unificado-v8_2_determinista.xlsx",
                                    "Protocolo_Fractal_Tokens_Coherencia_TCDS.xlsx"])
        con_estadistica = 0
        for f in archivos:
            with open(os.path.join(DIR_CORPUS, f), "rb") as fh:
                libro = leer_xlsx(fh.read())
            if any(fo and PATRON_NO_DETERMINISTA.search(fo) for h in libro.values() for _, fo in (h.crudo(r) for r in dict.keys(h))):
                con_estadistica += 1
        self.assertEqual(con_estadistica, 0)

    def test_g_evaluacion_base10_de_03_E11_y_deduccion_de_phi(self):
        it = InterlocutorOmnikernel(MOD, [DIR_CORPUS])
        h = it.responder("03!E11")["cuerpo_certificado"]["respuesta"][0]
        self.assertEqual((h["valor_guardado"], h["formula"], h["origen_valor"]),
                         (None, "=(E5+SQRT(E7+E6))/E6", "evaluado_base10_desde_formula"))
        self.assertEqual(h["valor_evaluado_base10"], PHI_160)
        ded = it.responder("¿Cómo se deduce φ?")["cuerpo_certificado"]
        self.assertEqual(ded["tipo"], "DEDUCCION_XLSX")
        self.assertFalse(any("(sin valor guardado en el archivo)" in x for x in ded["respuesta"]))
        self.assertTrue(ded["respuesta"][0].startswith("03_Invariantes_y_Kappa_80d!E11 = " + PHI_160))

    def test_g2_evaluador_veta_estadistica_conserva_v_y_detecta_ciclos(self):
        from interlocutor.lector_xlsx import leer_xlsx
        libro = leer_xlsx(xlsx_de_formulas([
            ("A1", None, "2"), ("A2", None, "3"), ("A3", "AVERAGE(A1:A2)", None), ("A4", "A5+1", None),
            ("A5", "A4+1", None), ("A6", "IF(A1>A2,\"mayor\",SQRT(A1)*SQRT(A1)+A2^2-MOD(7,A2))", None),
            ("A7", "SUM(A1:A2)/COUNT(A1:A2)", None), ("A8", "ROUND(5/2,0)+INT(-1.5)+ABS(-1)", None)]))
        h = libro["H"]
        self.assertEqual((h["A1"][0], h.origen_valor("A1")), ("2", "valor_guardado"))
        self.assertEqual((h["A3"][0], h.origen_valor("A3")), ("", "veto_formula_no_determinista"))
        self.assertEqual(h["A4"][0], "")
        self.assertTrue(h.origen_valor("A4").startswith("no_evaluable: ciclo"))
        self.assertEqual((h["A6"][0], h["A7"][0], h["A8"][0]), ("10", "2.5", "1"))

    def test_h_canon_ast_cero_riesgos_en_interlocutor(self):
        for f in sorted(os.listdir(DIR_INTERLOCUTOR)):
            if f.endswith(".py"):
                with open(os.path.join(DIR_INTERLOCUTOR, f), encoding="utf-8") as fh:
                    a = MOD.CanonAST.auditar_codigo(fh.read(), f)
                self.assertEqual((a["total_riesgos_deriva"], a["es_limpio_base10"]), (0, True), f)

    def test_i_trayectoria_y_codigo_python_reproducible(self):
        self.c("coherencia: " + ENUNCIADO_16)
        self.c("coherencia: el sistema verifica y sella la coherencia del acto con ruido azar suerte consenso aparente quizas")
        tr = self.c("trayectoria coherencia")["respuesta"]
        self.assertEqual(tr["n_puntos"], 2)
        e = self.c("equilibrio x=1/3 como python")["entregable"]
        self.assertEqual(e["auditoria_canon_ast"], {"total_riesgos_deriva": 0, "es_limpio_base10": True})
        e = self.c("coherencia: " + ENUNCIADO_16 + " como python")["entregable"]
        self.assertEqual(e["auditoria_canon_ast"]["total_riesgos_deriva"], 0)
        self.assertIn("MotorCoherenciaInteractiva", e["contenido"])

    def test_j_motor_igual_en_v1_y_v2(self):
        from interlocutor.coherencia_interactiva import MotorCoherenciaInteractiva
        m = MotorCoherenciaInteractiva(MOD)
        self.assertEqual(m.es_v2, hasattr(MOD.TheOmnikernel(decimales=20), "coherencia"))
        self.assertEqual(m.ejecutar_protocolo(ENUNCIADO_16)["sha256_acta_fractal"],
                         "99750ebd860efdc1aae5c72e93b86bccfe7849ff06cbc0c3b817c0474cf4314f")

    def test_k_herramienta_mcp_de_coherencia(self):
        import servidor_mcp_caja_cerrada as srv
        nombres = [t["name"] for t in srv.CATALOGO_HERRAMIENTAS_MCP]
        self.assertEqual(len(nombres), 8)
        self.assertIn("omnikernel_coherencia_interactiva", nombres)
        self.assertEqual(srv.WHL_ADMITIDOS[srv.SHA256_WHL_V2], "the_omnikernel-2.0.0-py3-none-any.whl")
        self.assertEqual(srv.WHL_ADMITIDOS[srv.SHA256_WHL_V201], "the_omnikernel-2.0.1-py3-none-any.whl")

    def test_l_libro_protocolo_fractal_coincide_con_el_motor(self):
        from decimal import Decimal
        from interlocutor.coherencia_interactiva import MotorCoherenciaInteractiva
        from interlocutor.lector_xlsx import filas_como_texto, leer_xlsx
        with open(os.path.join(DIR_CORPUS, "Protocolo_Fractal_Tokens_Coherencia_TCDS.xlsx"), "rb") as fh:
            datos = fh.read()
        self.assertEqual(MOD.SelloForense.sha256_bytes(datos), "2981981f549792f829ac7cfd1d7a0dc6e1e178773d265b352c855de7fc901604")
        libro = leer_xlsx(datos)
        filas_como_texto(libro)
        self.assertEqual(sorted(set(libro.origenes.values())), ["evaluado_base10_desde_formula"])
        self.assertEqual(len(libro.origenes), 815)
        h1 = libro["01_Protocolo_Tokens_Coherencia"]
        enunciado = " ".join(h1[f"C{r}"][0] for r in range(59, 75))
        self.assertEqual(enunciado, ENUNCIADO_16)
        acta = MotorCoherenciaInteractiva(MOD).ejecutar_protocolo(enunciado)
        campos = {"D85": "n_tokens", "D86": "frescura", "D87": "H_W1_bits", "D88": "H_W2_bits", "D89": "R_H_reduccion_bits",
                  "D90": "tau_C", "D91": "x_razon_conocimiento", "D92": "Intuicion_I_Sigma_r", "D93": "Sesgo_B_Q_r",
                  "D94": "Relacion_Efectiva_I_sobre_B", "D95": "Valor_Medio_Equilibrio_Unitario", "D96": "Re_TCDS_acople",
                  "D97": "Coherencia_Objetivo", "D98": "M_proj_bajo_3"}
        for ref, campo in campos.items():
            self.assertEqual(MOD.certificar_decimales(Decimal(h1[ref][0]), 12),
                             MOD.certificar_decimales(Decimal(str(acta[campo])), 12), ref)
        h4 = libro["04_Red_Fractal_y_Auditoria"]
        self.assertEqual([h4[f"H{r}"][0] for r in range(6, 38)], ["0"] * 32)  # residuo triádico H1 = H2 = H3
