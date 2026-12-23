# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
"""Lee el PDF de la lista oficial del sorteo de Navidad (SM_LISTAOFICIAL.A<año>.S<nº>.pdf).

La lista da euros por BILLETE (10 décimos); aquí todo sale en céntimos por DÉCIMO.
Si las cuentas no cuadran con el programa de premios se rechaza entera: nunca se devuelve una lista a medias."""
import io
import logging
import re

DECIMOS_BILLETE = 10
PRECIO_DECIMO_CENT = 2000      # los importes de la lista son para décimos de 20 €
# Programa de premios de Navidad por serie, reintegros incluidos
TOTAL_PREMIOS = 15304
TOTAL_EUROS = 14_000_000
MAX_PAGINAS = 6

CONCEPTOS = {".": "pedrea", "t": "terminación", "c": "centena", "a": "aproximación"}
GRANDES = {4_000_000: "Gordo", 1_250_000: "segundo premio", 500_000: "tercer premio",
           200_000: "cuarto premio", 60_000: "quinto premio"}
MESES = ("ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE").split()

LINEA = re.compile(r"^\s*(\d{5}) *\. *(?:\. *)?([a-z.]) *\.(?: *\.)* *([\d.]+)\s*$", re.M)
GRANDE = re.compile(r"^\s*(\d{5})\s*\n\s*([\d.]+)\s*\n\s*(?:DE )?EUROS", re.M)
FECHA = re.compile(r"CELEBRADO EN .*? EL D[IÍ]A\s+(\d{1,2}) DE ([A-Z]+) DE (\d{4})")
REINTEGRO = re.compile(r"reintegro de 200 euros.*?terminen en (\d)\b", re.S)


class ListaNoValida(ValueError):
    """El mensaje se enseña tal cual al usuario."""


def texto_de_pdf(datos):
    """Texto del PDF. El oficial va cifrado con contraseña vacía (RC4): pypdf lo abre sin nada más."""
    from pypdf import PdfReader
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)      # si no, llena el registro de avisos de fuentes
    if not datos.startswith(b"%PDF"):
        raise ListaNoValida("Ese archivo no es un PDF.")
    try:
        paginas = PdfReader(io.BytesIO(datos)).pages
        n = len(paginas)
        texto = "\n".join(p.extract_text() for p in paginas) if n <= MAX_PAGINAS else ""
    except Exception as e:      # pypdf lanza de todo con un PDF roto
        raise ListaNoValida("Ese PDF no se puede leer.") from e
    if n > MAX_PAGINAS:
        raise ListaNoValida("Ese PDF tiene demasiadas páginas para ser la lista oficial.")
    return texto


def leer_lista(texto):
    """{fecha: 'AAAA-MM-DD', gordo, reintegro: '6', premios: {numero: [(concepto, cent_por_decimo), ...]}}"""
    if "SORTEO EXTRAORDINARIO DE NAVIDAD" not in texto:
        raise ListaNoValida("Ese PDF no es la lista oficial del sorteo de Navidad.")
    f = FECHA.search(texto)
    r = REINTEGRO.search(texto)
    if not f or f[2] not in MESES or not r:
        raise ListaNoValida("No se encuentra la fecha o el reintegro en el PDF.")

    def euros(t):
        return int(t.replace(".", ""))

    lineas = [(n, GRANDES.get(euros(e), "premio"), euros(e)) for n, e in GRANDE.findall(texto)]
    gordo = [n for n, concepto, _ in lineas if concepto == "Gordo"]
    lineas += [(n, CONCEPTOS.get(c, "premio"), euros(e)) for n, c, e in LINEA.findall(texto)]
    reintegro = r[1]
    # 10.000 números acaban en la cifra del reintegro, menos el Gordo
    total = sum(e for *_, e in lineas) + 9999 * 200
    if (len(gordo) != 1 or gordo[0][-1] != reintegro or len(set(lineas)) != len(lineas)
            or len(lineas) + 9999 != TOTAL_PREMIOS or total != TOTAL_EUROS):
        raise ListaNoValida("La lista del PDF no cuadra con el total oficial de premios, así que no se usa. "
                            "Comprueba los números a mano.")
    premios = {}
    for n, concepto, e in lineas:
        premios.setdefault(n, []).append((concepto, e * 100 // DECIMOS_BILLETE))
    return {"fecha": f"{f[3]}-{MESES.index(f[2]) + 1:02d}-{int(f[1]):02d}", "gordo": gordo[0],
            "reintegro": reintegro, "premios": premios}


def premio_de(lista, numero):
    """[(concepto, cent_por_decimo), ...] de un número de 5 cifras, con el reintegro. [] = sin premio."""
    res = [tuple(x) for x in lista["premios"].get(numero, [])]
    if numero[-1] == lista["reintegro"] and numero != lista["gordo"]:
        res.append(("reintegro", 2000))
    return res
