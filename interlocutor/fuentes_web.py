# -*- coding: utf-8 -*-
"""
Consulta de una URL pública con la biblioteca estándar (urllib + html.parser), sin dependencias externas.

Lo que se descarga es FUENTE EXTERNA: se cita con su URL y su huella SHA-256 y no entra a la memoria primaria
salvo que se pida expresamente. Protecciones: solo http/https; se rechazan direcciones privadas, locales o
reservadas (también tras cada redirección); tope de tamaño y de tiempo.
"""

from html.parser import HTMLParser
import ipaddress
import socket
import urllib.parse
import urllib.request
from typing import Dict, List

TOPE_BYTES = 5_000_000
TOPE_BYTES_ZIP = 60_000_000  # solo cuando se pide un archivo dentro de un .zip publicado (p. ej. Zenodo)
TIEMPO_LIMITE_S = 20
AGENTE = "InterlocutorOmnikernel/1.1 (+https://github.com/geozunac3536-jpg/libre)"
TIPOS_XLSX = ("spreadsheetml", "ms-excel")


def validar_url(url: str) -> None:
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Solo se admiten URL http:// o https:// con nombre de servidor.")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"No se pudo resolver {p.hostname}.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"Dirección no pública rechazada: {p.hostname}.")


class _RedireccionVigilada(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        validar_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _ExtractorTexto(HTMLParser):
    """Texto visible de una página: un renglón por bloque; omite script, style, nav, header y footer."""
    OMITIR = {"script", "style", "noscript", "nav", "header", "footer", "svg", "template"}
    BLOQUES = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "pre", "td", "th"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.renglones: List[str] = []
        self._actual: List[str] = []
        self._omitiendo = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.OMITIR:
            self._omitiendo += 1
        elif tag in self.BLOQUES:
            self._cortar()
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self._actual.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if tag in self.OMITIR and self._omitiendo:
            self._omitiendo -= 1
        elif tag in self.BLOQUES:
            self._cortar()

    def handle_data(self, data):
        if not self._omitiendo:
            self._actual.append(data)

    def _cortar(self):
        t = " ".join("".join(self._actual).split())
        if t and t.strip("# "):
            self.renglones.append(t)
        self._actual = []

    def texto(self) -> str:
        self._cortar()
        return "\n".join(self.renglones)


def obtener_url(url: str, miembro: str = "") -> Dict[str, object]:
    """{'url_final', 'tipo' ('xlsx'|'texto'), 'contenido' (bytes; texto en UTF-8), 'bytes_descargados', 'content_type'}.
    Con `miembro`, la URL debe ser un .zip y se devuelve ese archivo de adentro, byte por byte."""
    validar_url(url)
    tope = TOPE_BYTES_ZIP if miembro else TOPE_BYTES
    abridor = urllib.request.build_opener(_RedireccionVigilada())
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with abridor.open(req, timeout=TIEMPO_LIMITE_S * (6 if miembro else 1)) as r:
        crudo = r.read(tope + 1)
        ctype = (r.headers.get("Content-Type") or "").lower()
        final = r.geturl()
        juego = r.headers.get_content_charset() or "utf-8"
    if len(crudo) > tope:
        raise ValueError(f"La fuente excede {tope} bytes.")
    if miembro:
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(crudo)) as z:
            nombres = z.namelist()
            if miembro not in nombres:
                raise ValueError(f"El .zip no contiene «{miembro}».")
            interno = z.read(miembro)
        tipo = "xlsx" if miembro.lower().endswith(".xlsx") else "texto"
        return {"url_final": f"{final}#{miembro}", "tipo": tipo, "bytes_descargados": len(crudo), "content_type": ctype,
                "contenido": interno if tipo == "xlsx" else interno.decode("utf-8", errors="replace").encode("utf-8")}
    es_xlsx = any(t in ctype for t in TIPOS_XLSX) or urllib.parse.urlparse(final).path.lower().endswith(".xlsx")
    if es_xlsx:
        return {"url_final": final, "tipo": "xlsx", "contenido": crudo, "bytes_descargados": len(crudo), "content_type": ctype}
    texto = crudo.decode(juego, errors="replace")
    if "html" in ctype or texto.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        ex = _ExtractorTexto()
        ex.feed(texto)
        texto = ex.texto()
    return {"url_final": final, "tipo": "texto", "contenido": texto.encode("utf-8"),
            "bytes_descargados": len(crudo), "content_type": ctype}
