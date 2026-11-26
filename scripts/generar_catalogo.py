#!/usr/bin/env python3
"""
Genera el catalogo de fotos que se sube a la KB de laburen.com.

Lee inventario.csv, arma las URLs por concatenacion (base fija + path del
archivo) y escribe catalogo-fotos-dalian-DD_MM_AAAA.pdf en la raiz del repo,
borrando el anterior. Una seccion por marca y adentro una por modelo: titulo =
nombre del modelo, abajo todas las URLs de ese auto.

La fecha va en el nombre y tambien impresa abajo del titulo. Sin eso no hay forma
de saber que version es la que esta cargada en la KB: el PDF se sube a mano y el
nombre del archivo puede no sobrevivir a la subida.

Nunca se extrae ni se tipea una URL a mano. Si manana se agregan 50 fotos,
se corre scripts/estandarizar.py y despues este script.

Uso:
    python3 scripts/generar_catalogo.py              # genera el PDF
    python3 scripts/generar_catalogo.py --verificar  # curl -I sobre todas las URLs
"""

import csv
import datetime
import glob
import html
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict, OrderedDict

# ---------------------------------------------------------------- CONFIG
# Lo unico que hay que editar si cambia el repo o el estilo de URL.

GITHUB_USER = "Laburen"
REPO = "fotos-dalian"
BRANCH = "main"
SUBDIR = "fotos"
URL_STYLE = "jsdelivr"  # "raw" | "jsdelivr" | "pages"

# jsdelivr vs raw: los dos sirven el mismo archivo del mismo repo. jsdelivr es
# un CDN y no tiene rate limit, pero cachea unas 12 h: si alguna vez se
# REEMPLAZA una foto conservando el nombre, la vieja puede seguir sirviendose un
# rato. Agregar fotos nuevas no tiene ese problema. Para reemplazar una foto ya
# publicada, subila con otro nombre.

# ------------------------------------------------------------------------

# Los scripts viven en scripts/ y los datos en datos/: todo se resuelve desde la raiz.
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATOS = os.path.join(RAIZ, "datos")
INVENTARIO = os.path.join(DATOS, "inventario.csv")
HOY = datetime.date.today()
FECHA_TEXTO = HOY.strftime("%d/%m/%Y")     # 14/09/2026, para imprimir adentro
# Un solo catalogo en la raiz, con la fecha en el nombre: asi se ve de un vistazo
# que version tiene que estar cargada en la KB. Al generar uno nuevo se borra el
# anterior.
PREFIJO_PDF = "catalogo-fotos-dalian-"
PDF = os.path.join(RAIZ, "%s%s.pdf" % (PREFIJO_PDF, HOY.strftime("%d_%m_%Y")))

MARCAS = OrderedDict([
    ("jetour", "Jetour"),
    ("kyc", "KYC Mamut"),
    ("geely", "Geely"),
])

# Modelos que estan en la lista de lead_model pero no tienen ninguna foto.
# Van avisados en el catalogo para que el agente no ofrezca lo que no existe.
SIN_FOTOS = {"jetour": ["Jetour T1 i-DM"]}

CHROME = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")

# A4 con margenes de 11mm deja 188mm utiles. En monospace de 7.5pt cada char
# ocupa ~1.59mm, o sea que entran ~118. Se avisa a partir de 112 para tener aire.
MAX_CHARS_URL = 112


def base_url():
    if URL_STYLE == "raw":
        return "https://raw.githubusercontent.com/%s/%s/%s/" % (GITHUB_USER, REPO, BRANCH)
    if URL_STYLE == "jsdelivr":
        # sin @version: resuelve a la rama por defecto del repo
        return "https://cdn.jsdelivr.net/gh/%s/%s/" % (GITHUB_USER, REPO)
    if URL_STYLE == "pages":
        return "https://%s.github.io/%s/" % (GITHUB_USER.lower(), REPO)
    sys.exit("URL_STYLE desconocido: %s" % URL_STYLE)


def url_de(nombre):
    return base_url() + ("%s/%s" % (SUBDIR, nombre) if SUBDIR else nombre)


def etiqueta(vista, detalle):
    """Descripcion legible de la foto, derivada del nombre del archivo."""
    vistas = {"exterior": "Exterior", "interior": "Interior",
              "detalle": "Detalle", "sd": "Foto"}
    cabeza = vistas.get(vista, vista.capitalize())
    if not detalle:
        return cabeza
    # el sufijo numerico de desambiguacion no aporta nada al lector
    limpio = re.sub(r"-\d+$", "", detalle).replace("-", " ")
    return "%s · %s" % (cabeza, limpio) if limpio else cabeza


def leer_inventario():
    if not os.path.exists(INVENTARIO):
        sys.exit("no encuentro %s — corre scripts/estandarizar.py --aplicar primero" % INVENTARIO)
    with open(INVENTARIO, encoding="utf-8") as fh:
        filas = [r for r in csv.DictReader(fh) if r["nombre_nuevo"]]
    if not filas:
        sys.exit("el inventario no tiene filas con nombre_nuevo")

    # un modelo puede recibir la misma foto fisica si es compartida entre versiones
    por_marca = defaultdict(lambda: defaultdict(list))
    for r in filas:
        for modelo in r["modelos"].split(";"):
            modelo = modelo.strip()
            if modelo:
                por_marca[r["marca"]][modelo].append(r)

    for modelos in por_marca.values():
        for fotos in modelos.values():
            fotos.sort(key=lambda r: (r["vista"] != "exterior",
                                      r["vista"] != "interior",
                                      r["nombre_nuevo"]))
    return por_marca, filas


# ---------------------------------------------------------------- render

INTRO = (
    "Este documento lista las URLs de las fotos de cada modelo. Para enviar una foto al "
    "cliente hay que copiar la URL <b>exacta</b> y pasarla a <code>send_files</code>. "
    "Las URLs no se arman a mano ni se deducen a partir del nombre de otro archivo: "
    "si un modelo no aparece en este documento, no hay fotos de ese modelo."
)


def render_html(por_marca):
    e = html.escape
    P = ["""<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>Catálogo de fotos Dalian</title><style>
@page { margin: 14mm 11mm; }
body { font: 11pt/1.5 -apple-system, "Helvetica Neue", Arial, sans-serif; color: #111; }
h1 { font-size: 20pt; margin: 0 0 1.5mm; }
.fecha { font-size: 9pt; color: #666; margin: 0 0 4mm; }
/* separador de marca: arranca pagina nueva, asi cada marca es un bloque claro */
h2 { font-size: 16pt; margin: 0 0 5mm; padding: 2.5mm 4mm; color: #fff;
     background: #111; page-break-before: always; page-break-after: avoid; }
h2.primera { page-break-before: avoid; }
h3 { font-size: 13pt; margin: 0 0 1mm; padding-top: 3mm;
     border-top: 1.5px solid #111; page-break-after: avoid; }
.intro { background: #f4f4f5; border-left: 3px solid #777; padding: 3mm 4mm;
         margin-bottom: 6mm; font-size: 9.5pt; }
section { margin-bottom: 6mm; }
.cuenta { font-size: 9pt; color: #555; margin: 0 0 2.5mm; }
.foto { margin-bottom: 2.2mm; page-break-inside: avoid; }
.lbl { font-weight: 600; font-size: 9.5pt; }
/* nowrap es lo que importa: una URL partida en dos lineas la extrae mal el
   parser de la KB y send_files recibe una URL rota. A 7.5pt la mas larga
   (106 chars) ocupa ~168mm de los 188mm utiles, asi que entra con aire. */
.url { font-family: "SF Mono", Menlo, monospace; font-size: 7.5pt;
       color: #14418b; white-space: nowrap; }
.fin { font-size: 8.5pt; color: #666; font-style: italic; margin-top: 2mm; }
.aviso h3 { border-top: 1.5px solid #c22; }
.aviso p { background: #fff4f4; border-left: 3px solid #c22; padding: 3mm 4mm; font-size: 9.5pt; }
</style></head><body>
<h1>Catálogo de fotos Dalian</h1>
<p class="fecha">Generado el %s.</p>
<div class="intro">%s</div>""" % (FECHA_TEXTO, INTRO)]

    primera = True
    for marca in MARCAS:
        modelos = por_marca.get(marca)
        if not modelos and marca not in SIN_FOTOS:
            continue
        P.append('<h2%s>%s</h2>' % (' class="primera"' if primera else "", e(MARCAS[marca])))
        primera = False

        for modelo in sorted(modelos or {}):
            fotos = modelos[modelo]
            P.append("<section><h3>%s</h3>" % e(modelo))
            P.append('<p class="cuenta">Fotos disponibles de %s: %d.</p>'
                     % (e(modelo), len(fotos)))
            for r in fotos:
                u = url_de(r["nombre_nuevo"])
                P.append('<div class="foto"><span class="lbl">%s</span><br>'
                         '<span class="url">%s</span></div>'
                         % (e(etiqueta(r["vista"], r["detalle"])), e(u)))
            P.append('<p class="fin">Fin de las fotos de %s.</p></section>' % e(modelo))

        for modelo in SIN_FOTOS.get(marca, []):
            P.append('<section class="aviso"><h3>%s</h3><p>No hay fotos disponibles de %s. '
                     'No ofrecer ni prometer fotos de este modelo: ofrecer las del modelo '
                     'más parecido o invitar al local.</p></section>' % (e(modelo), e(modelo)))

    P.append("</body></html>")
    return "\n".join(P)


def a_pdf(html_texto, ruta_pdf):
    """
    El HTML es solo el paso intermedio para que Chrome imprima: vive en un temporal
    y se borra. El PDF tambien se imprime ahi y recien al final reemplaza al de la
    raiz, asi una corrida que falla no deja un catalogo a medias.
    """
    chrome = next((c for c in CHROME if os.path.exists(c)), None)
    if not chrome:
        sys.exit("no encontre Chrome ni Brave para imprimir el PDF")
    with tempfile.TemporaryDirectory() as tmp:
        ht, pdf = os.path.join(tmp, "catalogo.html"), os.path.join(tmp, "catalogo.pdf")
        with open(ht, "w", encoding="utf-8") as fh:
            fh.write(html_texto)
        r = subprocess.run([chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                            "--print-to-pdf=%s" % pdf, "file://%s" % ht], capture_output=True)
        if not os.path.exists(pdf):
            sys.exit("Chrome no genero el PDF: %s" % r.stderr.decode()[:300])
        for viejo in glob.glob(os.path.join(os.path.dirname(ruta_pdf), PREFIJO_PDF + "*.pdf")):
            os.remove(viejo)
        os.replace(pdf, ruta_pdf)


# ---------------------------------------------------------------- modos

def generar():
    por_marca, filas = leer_inventario()
    print("Base de URLs (%s):\n  %s\n" % (URL_STYLE, url_de("<archivo>")))

    # Un nombre de archivo largo hace que la URL no entre en el ancho de pagina
    # y se parta en dos lineas; una URL partida la extrae mal el parser de la KB.
    largas = sorted((url_de(r["nombre_nuevo"]) for r in filas
                     if len(url_de(r["nombre_nuevo"])) > MAX_CHARS_URL), key=len, reverse=True)
    if largas:
        print("  ! %d URLs pasan los %d chars y podrian cortarse en el PDF:"
              % (len(largas), MAX_CHARS_URL))
        for u in largas:
            print("      %d  %s" % (len(u), u))
        print("    Acorta el nombre del archivo y volve a correr estandarizar.py.\n")

    a_pdf(render_html(por_marca), PDF)

    for marca in MARCAS:
        modelos = por_marca.get(marca) or {}
        print("  %s" % MARCAS[marca])
        for modelo in sorted(modelos):
            print("      %-32s %d" % (modelo, len(modelos[modelo])))
        for modelo in SIN_FOTOS.get(marca, []):
            print("      %-32s 0  (avisado en el catalogo)" % modelo)

    fisicos = len({r["nombre_nuevo"] for r in filas})
    entradas = sum(len(v) for m in por_marca.values() for v in m.values())
    print("\n  %d archivos fisicos -> %d entradas de catalogo "
          "(la diferencia son las fotos compartidas entre versiones de la X3)"
          % (fisicos, entradas))
    print("\n  A la KB va: %s" % PDF)


def verificar():
    _, filas = leer_inventario()
    urls = sorted({url_de(r["nombre_nuevo"]) for r in filas})
    print("Verificando %d URLs contra %s\n" % (len(urls), base_url()))
    fallas = []
    for i, u in enumerate(urls, 1):
        r = subprocess.run(["curl", "-sIL", "-o", "/dev/null",
                            "-w", "%{http_code} %{content_type}", u],
                           capture_output=True, text=True)
        code, _, ctype = r.stdout.partition(" ")
        bien = code == "200" and ctype.startswith("image/")
        if not bien:
            fallas.append((u, code, ctype.strip() or "?"))
        print("\r  %d/%d  %s" % (i, len(urls), "OK" if bien else "FALLA"), end="", flush=True)
    print("\n")
    if fallas:
        print("  %d de %d FALLARON:" % (len(fallas), len(urls)))
        for u, code, ctype in fallas:
            print("    HTTP %s  %s  %s" % (code, ctype, u))
        print("\n  Si dan 404: el repo esta privado o todavia no se pusheo.")
        print("  raw.githubusercontent.com solo sirve archivos de repos PUBLICOS.")
        sys.exit(1)
    print("  %d/%d en HTTP 200 con content-type de imagen." % (len(urls), len(urls)))


if __name__ == "__main__":
    verificar() if "--verificar" in sys.argv else generar()
