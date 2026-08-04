#!/usr/bin/env python3
"""
Genera el catalogo de fotos que se sube a la KB de laburen.com.

Lee inventario.csv, arma las URLs por concatenacion (base fija + path del
archivo) y escribe un PDF + un .md por marca, con una seccion por modelo:
titulo = nombre del modelo, abajo todas las URLs de ese auto.

Nunca se extrae ni se tipea una URL a mano. Si manana se agregan 50 fotos,
se corre estandarizar.py y despues este script.

Uso:
    python3 generar_catalogo.py              # genera .md + .pdf por marca
    python3 generar_catalogo.py --verificar  # curl -I sobre todas las URLs
"""

import csv
import html
import os
import re
import subprocess
import sys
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

AQUI = os.path.dirname(os.path.abspath(__file__))
INVENTARIO = os.path.join(AQUI, "inventario.csv")
SALIDA = os.path.join(AQUI, "catalogos")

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
        sys.exit("no encuentro %s — corre estandarizar.py --aplicar primero" % INVENTARIO)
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


def render_md(marca, modelos):
    L = ["# Catálogo de fotos %s" % MARCAS.get(marca, marca.capitalize()), ""]
    L.append(re.sub(r"</?(b|code)>", "", INTRO))
    L.append("")
    for modelo in sorted(modelos):
        fotos = modelos[modelo]
        L.append("## %s" % modelo)
        L.append("")
        L.append("Fotos disponibles de %s: %d." % (modelo, len(fotos)))
        L.append("")
        for r in fotos:
            L.append("- **%s** — %s" % (etiqueta(r["vista"], r["detalle"]), url_de(r["nombre_nuevo"])))
        L.append("")
        L.append("Fin de las fotos de %s." % modelo)
        L.append("")
    for modelo in SIN_FOTOS.get(marca, []):
        L.append("## %s" % modelo)
        L.append("")
        L.append("No hay fotos disponibles de %s. No ofrecer ni prometer fotos de este "
                 "modelo: ofrecer las del modelo más parecido o invitar al local." % modelo)
        L.append("")
    return "\n".join(L)


def render_html(marca, modelos):
    e = html.escape
    P = ["""<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>Catálogo de fotos %s</title><style>
@page { margin: 18mm 16mm; }
body { font: 11pt/1.5 -apple-system, "Helvetica Neue", Arial, sans-serif; color: #111; }
h1 { font-size: 19pt; margin: 0 0 4mm; }
h2 { font-size: 14pt; margin: 0 0 1mm; padding-top: 3mm;
     border-top: 2px solid #111; page-break-after: avoid; }
.intro { background: #f4f4f5; border-left: 3px solid #777; padding: 3mm 4mm;
         margin-bottom: 7mm; font-size: 9.5pt; }
section { margin-bottom: 7mm; page-break-inside: avoid; }
.cuenta { font-size: 9pt; color: #555; margin: 0 0 2.5mm; }
.foto { margin-bottom: 2.2mm; }
.lbl { font-weight: 600; font-size: 9.5pt; }
.url { font-family: "SF Mono", Menlo, monospace; font-size: 8pt;
       color: #14418b; word-break: break-all; }
.fin { font-size: 8.5pt; color: #666; font-style: italic; margin-top: 2mm; }
.aviso { border-top: 2px solid #111; padding-top: 3mm; }
.aviso p { background: #fff4f4; border-left: 3px solid #c22; padding: 3mm 4mm; font-size: 9.5pt; }
</style></head><body>
<h1>Catálogo de fotos %s</h1>
<div class="intro">%s</div>""" % (e(MARCAS.get(marca, marca)), e(MARCAS.get(marca, marca)), INTRO)]

    for modelo in sorted(modelos):
        fotos = modelos[modelo]
        P.append("<section><h2>%s</h2>" % e(modelo))
        P.append('<p class="cuenta">Fotos disponibles de %s: %d.</p>' % (e(modelo), len(fotos)))
        for r in fotos:
            u = url_de(r["nombre_nuevo"])
            P.append('<div class="foto"><span class="lbl">%s</span><br>'
                     '<span class="url">%s</span></div>'
                     % (e(etiqueta(r["vista"], r["detalle"])), e(u)))
        P.append('<p class="fin">Fin de las fotos de %s.</p></section>' % e(modelo))

    for modelo in SIN_FOTOS.get(marca, []):
        P.append('<section class="aviso"><h2>%s</h2><p>No hay fotos disponibles de %s. '
                 'No ofrecer ni prometer fotos de este modelo: ofrecer las del modelo '
                 'más parecido o invitar al local.</p></section>' % (e(modelo), e(modelo)))

    P.append("</body></html>")
    return "\n".join(P)


def a_pdf(ruta_html, ruta_pdf):
    chrome = next((c for c in CHROME if os.path.exists(c)), None)
    if not chrome:
        print("    ! no encontre Chrome ni Brave: queda solo el .md y el .html")
        return False
    r = subprocess.run([chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        "--print-to-pdf=%s" % ruta_pdf, "file://%s" % ruta_html],
                       capture_output=True)
    if not os.path.exists(ruta_pdf):
        print("    ! Chrome no genero el PDF: %s" % r.stderr.decode()[:300])
        return False
    return True


# ---------------------------------------------------------------- modos

def generar():
    por_marca, filas = leer_inventario()
    os.makedirs(SALIDA, exist_ok=True)
    print("Base de URLs (%s):\n  %s\n" % (URL_STYLE, url_de("<archivo>")))

    for marca in MARCAS:
        modelos = por_marca.get(marca)
        if not modelos:
            print("  %s: sin fotos, se saltea" % marca)
            continue
        nombre = "catalogo-fotos-%s" % marca
        md = os.path.join(SALIDA, nombre + ".md")
        ht = os.path.join(SALIDA, nombre + ".html")
        pdf = os.path.join(SALIDA, nombre + ".pdf")

        with open(md, "w", encoding="utf-8") as fh:
            fh.write(render_md(marca, modelos))
        with open(ht, "w", encoding="utf-8") as fh:
            fh.write(render_html(marca, modelos))

        urls = sum(len(v) for v in modelos.values())
        ok = a_pdf(ht, pdf)
        print("  %-8s %d modelos, %d URLs -> %s%s"
              % (marca, len(modelos), urls, nombre, ".pdf + .md" if ok else ".md"))
        for modelo in sorted(modelos):
            print("             %-32s %d" % (modelo, len(modelos[modelo])))
        for modelo in SIN_FOTOS.get(marca, []):
            print("             %-32s 0  (avisado en el catalogo)" % modelo)

    fisicos = len({r["nombre_nuevo"] for r in filas})
    entradas = sum(len(v) for m in por_marca.values() for v in m.values())
    print("\n  %d archivos fisicos -> %d entradas de catalogo "
          "(la diferencia son las fotos compartidas entre versiones de la X3)"
          % (fisicos, entradas))
    print("  salida: %s" % SALIDA)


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
