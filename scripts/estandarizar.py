#!/usr/bin/env python3
"""
Estandariza la carpeta de fotos de Dalian: una sola carpeta plana, nombres uniformes,
sin duplicados. No modifica los bytes de ninguna imagen y no toca la carpeta origen.

Convencion de salida:  <marca>_<modelo>_<vista>_<detalle>.<ext>
                       (4 campos fijos: campo[1] SIEMPRE es el modelo)

Dos modos:

  rebuild      reconstruye fotos/ + inventario.csv desde cero leyendo ../fotos dalian.
               Es el modo original. Pisa el inventario entero.

  incorporar   lee SOLO origen/, descarta lo que ya esta en el inventario (por md5)
               y APENDEA las filas nuevas. No toca ni un byte de lo ya publicado.
               Es el modo para el dia a dia: carpeta nueva -> origen/ -> incorporar.

Uso:
    python3 scripts/estandarizar.py                          # dry-run del rebuild
    python3 scripts/estandarizar.py --aplicar
    python3 scripts/estandarizar.py --incorporar             # dry-run de lo nuevo
    python3 scripts/estandarizar.py --incorporar --aplicar
"""

import csv
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import unicodedata
from collections import defaultdict

# Los scripts viven en scripts/ y los datos en datos/: todo se resuelve desde la raiz.
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATOS = os.path.join(RAIZ, "datos")
# rebuild: la carpeta cruda original, fuera del repo.
# incorporar: origen/, dentro del repo pero en .gitignore. Cada subcarpeta tiene
# que estar mapeada en modelos.json["carpetas"], si no sus archivos no se tocan.
ORIGEN_REBUILD = os.path.join(os.path.dirname(RAIZ), "fotos dalian")
ORIGEN_NUEVAS = os.path.join(RAIZ, "origen")
DESTINO_FOTOS = os.path.join(RAIZ, "fotos")
DESTINO_REVISAR = os.path.join(RAIZ, "POR-REVISAR")
INVENTARIO = os.path.join(DATOS, "inventario.csv")

EXT_VALIDAS = {"jpg", "jpeg", "png"}
RE_LIMPIO = re.compile(r"^[a-z0-9._-]+$")


# ---------------------------------------------------------------- utilidades

def cargar_config():
    with open(os.path.join(DATOS, "modelos.json"), encoding="utf-8") as fh:
        return json.load(fh)


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for bloque in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def dimensiones(path):
    """Ancho x alto leyendo el header. Evita depender de sips o PIL."""
    try:
        with open(path, "rb") as fh:
            cab = fh.read(32)
            if cab[:8] == b"\x89PNG\r\n\x1a\n":
                w, h = struct.unpack(">II", cab[16:24])
                return w, h
            if cab[:2] == b"\xff\xd8":
                fh.seek(2)
                while True:
                    b = fh.read(1)
                    if not b:
                        break
                    if b != b"\xff":
                        continue
                    marcador = fh.read(1)
                    while marcador == b"\xff":
                        marcador = fh.read(1)
                    if marcador in (b"\xc0", b"\xc1", b"\xc2", b"\xc3",
                                    b"\xc5", b"\xc6", b"\xc7", b"\xc9",
                                    b"\xca", b"\xcb", b"\xcd", b"\xce", b"\xcf"):
                        fh.read(3)
                        h, w = struct.unpack(">HH", fh.read(4))
                        return w, h
                    largo = fh.read(2)
                    if len(largo) < 2:
                        break
                    fh.seek(struct.unpack(">H", largo)[0] - 2, os.SEEK_CUR)
    except (OSError, struct.error):
        pass
    return 0, 0


def sin_acentos(texto):
    """panoramico <- panoramico. RE_LIMPIO rechaza cualquier cosa fuera de a-z0-9._-,
    asi que un acento en el origen abortaria la corrida entera."""
    return "".join(c for c in unicodedata.normalize("NFD", texto)
                   if not unicodedata.combining(c))


def normalizar(nombre, reglas):
    """Minuscula + sin acentos + correcciones de texto. Devuelve (base, extension)."""
    n = sin_acentos(nombre.lower())
    for viejo, nuevo in reglas:
        n = n.replace(viejo, nuevo)
    # ultima extension valida gana: arregla .jpeg.jpeg y .jpg(1).jpg
    partes = n.split(".")
    ext = partes[-1] if partes[-1] in EXT_VALIDAS else ""
    base = ".".join(partes[:-1]) if ext else n
    # las extensiones intermedias repetidas se van
    while True:
        p = base.split(".")
        if len(p) > 1 and p[-1] in EXT_VALIDAS:
            base = ".".join(p[:-1])
        else:
            break
    return base, ext


def palabras(base, prefijo=""):
    """
    Trocea el nombre en palabras descriptivas.

    `prefijo` es la parte marca+modelo ya identificada: se saca ANTES de trocear.
    Sin esto los pedazos del modelo se filtran al detalle (1.5t -> "5t",
    T2i-DM -> "t2i", "dm"), porque el split parte tambien en "." y "-".
    """
    if prefijo and base.startswith(prefijo):
        base = base[len(prefijo):]
    base = re.sub(r"\.(jpe?g|png)", "", base)  # extensiones intermedias sueltas
    salida = []
    for p in re.split(r"[\s_\-()\[\].]+", base):
        p = p.strip()
        if not p or p.isdigit():
            continue
        if re.fullmatch(r"[\d.:]+", p):  # timestamps 12.25.51, fechas 2025-04-03
            continue
        salida.append(p)
    return salida


def detectar_vista(base, tabla):
    if "interior" in base:
        return "interior"
    if "exterior" in base:
        return "exterior"
    for vista, tokens in tabla.items():
        for t in tokens:
            if t in base:
                return vista
    return "sd"


def resolver_modelo(carpeta, base, cfg):
    """
    Devuelve (token, modelos, motivo, prefijo_a_descartar).
    token None = no hay datos para decidir el modelo -> POR-REVISAR.
    """
    reglas = cfg["carpetas"].get(carpeta)
    if reglas is None:
        return None, None, "carpeta no mapeada", ""

    origen = reglas.get("modelo_desde")

    if origen == "filename":  # jetour: el nombre es confiable
        marca = reglas["marca"]
        # mas largo primero: si no, dashing_1.5t se come a dashing_1.5tplus
        for tok in sorted(cfg["jetour_tokens"], key=lambda t: -len(t["match"])):
            prefijo = "%s_%s_" % (marca, tok["match"])
            if base.startswith(prefijo):
                return tok["token"], tok["modelos"], "token del filename", prefijo
        return None, None, "filename sin token de modelo conocido", ""

    if origen == "filename_override":  # carpeta que no es un modelo
        for regla in cfg["filename_override"]:
            if regla["contiene"] in base:
                return regla["token"], regla["modelos"], "override por filename", ""
        return None, None, "carpeta sin modelo y filename sin pistas", ""

    return reglas["token"], reglas["modelos"], "nombre de carpeta", ""


def token_de_familia(marca, modelos, cfg):
    """Si los modelos abarcan mas de una version de la misma familia, usa el token comun."""
    for fam in cfg.get("familias", {}).get(marca, []):
        if len(modelos) > 1 and set(modelos) <= set(fam["miembros"]):
            return fam["token"]
    return None


# ---------------------------------------------------------------- pipeline

def relevar(cfg, origen):
    registros = []
    for carpeta in sorted(os.listdir(origen)):
        ruta_carpeta = os.path.join(origen, carpeta)
        if not os.path.isdir(ruta_carpeta):
            continue
        for archivo in sorted(os.listdir(ruta_carpeta)):
            if archivo.startswith("."):
                continue
            ruta = os.path.join(ruta_carpeta, archivo)
            base, ext = normalizar(archivo, cfg["normalizacion"])
            if not ext:
                print("  ! extension no reconocida, se saltea: %s" % ruta)
                continue
            token, modelos, motivo, prefijo = resolver_modelo(carpeta, base, cfg)
            marca = cfg["carpetas"].get(carpeta, {}).get("marca", "")
            w, h = dimensiones(ruta)
            registros.append({
                "carpeta": carpeta,
                "archivo": archivo,
                "rel": os.path.join(carpeta, archivo),
                "ruta": ruta,
                "base": base,
                "ext": ext,
                "marca": marca,
                "token": token,
                "modelos": modelos or [],
                "motivo": motivo,
                "vista": detectar_vista(base, cfg["vistas"]),
                "palabras": palabras(base, prefijo),
                "md5": md5(ruta),
                "bytes": os.path.getsize(ruta),
                "w": w,
                "h": h,
            })
    return registros


def fusionar_duplicados(registros, cfg):
    """Un archivo fisico por md5. Los modelos de todas las copias se unen."""
    grupos = defaultdict(list)
    for r in registros:
        grupos[r["md5"]].append(r)

    unicos, cruzados = [], []
    for md5sum, grupo in grupos.items():
        modelos = sorted({m for r in grupo for m in r["modelos"]})
        # representante: el que mas informacion aporta
        grupo.sort(key=lambda r: (
            r["token"] is None,
            r["vista"] == "sd",
            not r["palabras"],
            -r["bytes"],
            r["rel"],
        ))
        rep = dict(grupo[0])
        rep["copias"] = [r["rel"] for r in grupo]

        etiquetas = {tuple(sorted(r["modelos"])) for r in grupo if r["modelos"]}
        if len(etiquetas) > 1:
            fam = token_de_familia(rep["marca"], modelos, cfg)
            if fam:
                rep["token"] = fam
                rep["nota"] = "compartida entre versiones de la misma familia"
            else:
                rep["nota"] = "CONFLICTO: mismo archivo etiquetado en modelos sin familia comun"
            cruzados.append((modelos, rep["copias"]))
        else:
            rep["nota"] = ""
        if len(grupo) > 1 and not rep["nota"]:
            rep["nota"] = "%d copias identicas en origen" % len(grupo)

        rep["modelos"] = modelos
        unicos.append(rep)

    unicos.sort(key=lambda r: (r["marca"], r["token"] or "zzz", r["vista"], r["rel"]))
    return unicos, cruzados


def nombrar(unicos, cfg, ocupados=None):
    """
    `ocupados` = cuerpos de nombre (sin extension) que ya existen en fotos/.
    En rebuild va vacio. En incorporar lleva los 88 que ya estan publicados, para
    que la numeracion siga donde quedo en vez de pisar un archivo que ya tiene
    su URL circulando en la KB.
    """
    stop_global = set(cfg["stopwords"])
    por_marca = cfg.get("stopwords_por_marca", {})
    ocupados = set(ocupados or ())
    revisar = [r for r in unicos if not r["token"]]
    buenos = [r for r in unicos if r["token"]]

    # Solo se descartan las palabras que YA son el campo <vista>. Las demas
    # (trasero, frente, diagonal, volante...) son el detalle real y se conservan:
    # sin ellas "x70fl_exterior_trasero" y "x70fl_exterior_frente_diagonal"
    # quedarian como exterior_1 y exterior_2, o sea sin descripcion.
    literales_vista = set(cfg["vistas"].keys()) | {"detalle"}
    for r in buenos:
        # las stopwords del modelo son por marca: "cabina" es ruido en un KYC X3
        # (la carpeta ya dice que version es) pero es el detalle real en un Geely Icon.
        stop = stop_global | set(por_marca.get(r["marca"], []))
        toks = [p for p in r["palabras"] if p not in stop and p not in literales_vista]
        r["detalle"] = "-".join(toks)

    # colisiones: si varios comparten (token, vista, detalle) se numeran todos
    grupos = defaultdict(list)
    for r in buenos:
        grupos[(r["marca"], r["token"], r["vista"], r["detalle"])].append(r)

    for (marca, token, vista, detalle), grupo in grupos.items():
        grupo.sort(key=lambda r: r["rel"])
        # un solo archivo con detalle propio no lleva sufijo; el resto se numera.
        # Si el nombre ya esta ocupado se sigue numerando hasta encontrar uno libre.
        libre = [detalle] if (len(grupo) == 1 and detalle) else []
        n = 0
        for r in grupo:
            while True:
                if libre:
                    sufijo = libre.pop()
                else:
                    n += 1
                    sufijo = "%s-%d" % (detalle, n) if detalle else str(n)
                cuerpo = "%s_%s_%s_%s" % (marca, token, vista, sufijo)
                if cuerpo not in ocupados:
                    break
            ocupados.add(cuerpo)
            r["nuevo"] = "%s.%s" % (cuerpo, r["ext"])

    return buenos, revisar


def validar(buenos, revisar, previos=None):
    errores = []
    # red de seguridad: nombrar() ya esquiva los ocupados, esto lo verifica igual
    vistos = {n.rpartition(".")[0]: "(ya publicado)" for n in (previos or ())}
    for r in buenos:
        n = r["nuevo"]
        if not RE_LIMPIO.match(n):
            errores.append("caracteres invalidos: %s" % n)
        # ojo: el token del modelo puede tener punto (dashing-1.5t), asi que no
        # sirve contar puntos. Se valida la ultima extension y que no haya otra
        # extension escondida en el cuerpo (el caso .jpg.jpg / .jpg(1).jpg).
        cuerpo, _, ext = n.rpartition(".")
        if ext not in EXT_VALIDAS:
            errores.append("extension invalida: %s" % n)
        if re.search(r"\.(jpe?g|png)$", cuerpo):
            errores.append("extension doble: %s" % n)
        if len(cuerpo.split("_")) != 4:
            errores.append("no tiene 4 campos: %s" % n)
        if cuerpo in vistos:
            errores.append("colision: %s  (%s vs %s)" % (n, vistos[cuerpo], r["rel"]))
        vistos[cuerpo] = r["rel"]
    return errores


# ---------------------------------------------------------------- salida

def informe(registros, unicos, buenos, revisar, cruzados, cfg, ya_estaban=()):
    print("=" * 78)
    print("RELEVAMIENTO")
    print("=" * 78)
    print("  archivos en origen : %d" % len(registros))
    print("  unicos por md5     : %d" % len(unicos))
    print("  duplicados exactos : %d descartados"
          % (len(registros) - len(unicos) - len(ya_estaban)))
    if ya_estaban:
        print("  ya en el inventario: %d salteados (mismo md5)" % len(ya_estaban))
        for r in ya_estaban:
            print("      %s" % r["rel"])
    print("  a fotos/           : %d" % len(buenos))
    print("  a POR-REVISAR/     : %d" % len(revisar))

    print("\n" + "=" * 78)
    print("FOTOS COMPARTIDAS ENTRE MODELOS (%d)" % len(cruzados))
    print("=" * 78)
    if not cruzados:
        print("  ninguna")
    for modelos, copias in cruzados:
        print("  %s" % " + ".join(modelos))
        for c in copias:
            print("      %s" % c)

    print("\n" + "=" * 78)
    print("RENOMBRES")
    print("=" * 78)
    marca_actual = None
    for r in buenos:
        if r["token"] != marca_actual:
            marca_actual = r["token"]
            print("\n  --- %s ---" % " / ".join(r["modelos"]))
        print("  %-58s -> %s" % (r["rel"], r["nuevo"]))
        if r["nota"]:
            print("  %-58s    (%s)" % ("", r["nota"]))

    if revisar:
        print("\n" + "=" * 78)
        print("POR REVISAR: sin datos para determinar el modelo (%d)" % len(revisar))
        print("=" * 78)
        for r in revisar:
            print("  %s" % r["rel"])
            print("      motivo: %s" % r["motivo"])

    print("\n" + "=" * 78)
    print("FOTOS POR MODELO")
    print("=" * 78)
    cuenta = defaultdict(int)
    for r in buenos:
        for m in r["modelos"]:
            cuenta[m] += 1
    for m in sorted(cuenta):
        print("  %-32s %d" % (m, cuenta[m]))
    for m in cfg.get("sin_fotos", []):
        print("  %-32s 0   <-- en lead_model pero SIN FOTOS" % m)

    sd = [r for r in buenos if r["vista"] == "sd"]
    if sd:
        print("\n  %d archivos quedaron con vista 'sd' (sin dato): el modelo es correcto," % len(sd))
        print("  solo falta la etiqueta interior/exterior, que unicamente afecta el texto del PDF.")


CABECERA = ["nombre_nuevo", "marca", "modelos", "vista", "detalle",
            "origen", "copias_descartadas", "md5", "ancho", "alto", "bytes", "nota"]


def leer_inventario_previo():
    """md5 y nombres ya publicados. Es lo que hace que incorporar sea idempotente:
    volver a correrlo sobre la misma carpeta no duplica nada."""
    if not os.path.exists(INVENTARIO):
        sys.exit("no encuentro %s: no hay nada que incorporar, corre el rebuild" % INVENTARIO)
    with open(INVENTARIO, encoding="utf-8") as fh:
        filas = list(csv.DictReader(fh))
    return {
        "md5": {f["md5"] for f in filas if f["md5"]},
        "nombres": {f["nombre_nuevo"] for f in filas if f["nombre_nuevo"]},
        "filas": len(filas),
    }


def escribir_inventario(buenos, revisar, apendear=False):
    # apendear deja las filas viejas intactas byte a byte: el diff de git muestra
    # exactamente que se agrego y nada mas.
    with open(INVENTARIO, "a" if apendear else "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if not apendear:
            w.writerow(CABECERA)
        for r in buenos:
            w.writerow([r["nuevo"], r["marca"], ";".join(r["modelos"]), r["vista"],
                        r.get("detalle", ""), r["rel"],
                        ";".join(c for c in r["copias"] if c != r["rel"]),
                        r["md5"], r["w"], r["h"], r["bytes"], r["nota"]])
        for r in revisar:
            w.writerow(["", r["marca"], "", "", "", r["rel"], "",
                        r["md5"], r["w"], r["h"], r["bytes"],
                        "POR-REVISAR: " + r["motivo"]])


def aplicar(buenos, revisar):
    for d in (DESTINO_FOTOS, DESTINO_REVISAR):
        os.makedirs(d, exist_ok=True)
    for r in buenos:
        shutil.copy2(r["ruta"], os.path.join(DESTINO_FOTOS, r["nuevo"]))
    for r in revisar:
        shutil.copy2(r["ruta"], os.path.join(DESTINO_REVISAR, r["archivo"]))
    print("\n  copiados %d a fotos/ y %d a POR-REVISAR/" % (len(buenos), len(revisar)))


def main():
    aplicar_cambios = "--aplicar" in sys.argv
    incorporar = "--incorporar" in sys.argv
    cfg = cargar_config()

    origen = ORIGEN_NUEVAS if incorporar else ORIGEN_REBUILD
    if not os.path.isdir(origen):
        sys.exit("no encuentro la carpeta origen: %s" % origen)

    previo = leer_inventario_previo() if incorporar else {"md5": set(), "nombres": set()}
    if incorporar:
        print("INCORPORAR desde %s" % origen)
        print("  inventario actual: %d fotos publicadas\n" % len(previo["nombres"]))

    registros = relevar(cfg, origen)
    unicos, cruzados = fusionar_duplicados(registros, cfg)

    ya_estaban = [r for r in unicos if r["md5"] in previo["md5"]]
    unicos = [r for r in unicos if r["md5"] not in previo["md5"]]

    ocupados = {n.rpartition(".")[0] for n in previo["nombres"]}
    buenos, revisar = nombrar(unicos, cfg, ocupados)

    errores = validar(buenos, revisar, previo["nombres"])
    informe(registros, unicos, buenos, revisar, cruzados, cfg, ya_estaban)

    if errores:
        print("\n" + "!" * 78)
        print("VALIDACION FALLIDA - no se escribe nada")
        for e in errores:
            print("  - %s" % e)
        sys.exit(1)

    if len(buenos) + len(revisar) != len(unicos):
        sys.exit("\ncuadre roto: %d + %d != %d" % (len(buenos), len(revisar), len(unicos)))

    print("\n  validacion OK: 4 campos, sin colisiones, sin caracteres raros, cuadre exacto")

    if not buenos and not revisar:
        print("\n  nada nuevo que incorporar.")
        return

    if aplicar_cambios:
        aplicar(buenos, revisar)
        escribir_inventario(buenos, revisar, apendear=incorporar)
        print("  inventario: %s%s" % (INVENTARIO, " (+%d filas)" % len(buenos + revisar)
                                      if incorporar else ""))
    else:
        print("\n  DRY-RUN: no se escribio nada. Corre con --aplicar para hacerlo.")


if __name__ == "__main__":
    main()
