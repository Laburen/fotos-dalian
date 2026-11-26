# Fotos Dalian — carpeta estandarizada

Una sola carpeta plana con todas las fotos de los autos, nombres uniformes y sin duplicados.
Generada por `scripts/estandarizar.py` desde las carpetas crudas, que **no se tocan** y quedan como origen.

Esta carpeta es la que va al repo público de GitHub para que las URLs de las imágenes sean
deterministas y no se caigan como las de la KB de laburen.com.

## Convención de nombres

```
<marca>_<modelo>_<vista>_<detalle>.<ext>
```

Cuatro campos fijos separados por `_`. Todo minúscula, solo `a-z 0-9 . - _`.

| Campo | Valores |
|---|---|
| `marca` | `jetour` · `kyc` · `geely` (el Icon y la Riddara son **geely**, no marcas propias) |
| `modelo` | un solo campo, palabras internas con `-`: `x70plus`, `dashing-1.5tplus`, `x3-cabinasimple`, `v7-furgon`, `ex5`, `icon`, `riddara` |
| `vista` | `exterior` · `interior` · `detalle` · `sd` (sin dato) |
| `detalle` | descriptor con `-`: `frente-wide`, `palanca-cambios`, `pantalla-camara-reversa` |

**`campo[1]` es siempre el modelo.** Ese es el punto de tener campos fijos: el script del catálogo
parsea por posición sin ambigüedad, y a simple vista se ve si un archivo está mal nombrado.

Los valores de modelo están atados a la lista literal de `lead_model` de los prompts
(`Prompts/Dalian/Agente de Ventas/multimarcaV1.MD:583-600`). Si cambia esa lista, hay que
actualizar `datos/modelos.json`.

Las **stopwords son por marca**: `cabina` es ruido en un KYC X3 (la carpeta ya dice qué versión
es) pero es el detalle real en una foto del Geely Icon. Ver `stopwords_por_marca` en
`datos/modelos.json`.

## Fotos compartidas entre versiones

La X3 Cabina Simple, la Cabina Doble y la Box Refrigerado son **la misma camioneta con carrozado
distinto**, así que las fotos de cabina e interior pertenecen a varias versiones a la vez.

Esas van con el token de familia `kyc_x3_*` (sin sufijo de versión) y en `datos/inventario.csv` llevan
**todos** los modelos a los que corresponden, separados por `;`. Son un archivo físico único que
el catálogo lista bajo cada modelo. Los `kyc_x3-cabinasimple_*`, `kyc_x3-cabinadoble_*` y
`kyc_x3-boxrefrigerado_*` sí son específicos de una versión.

## Qué hay acá

| | |
|---|---|
| `catalogo-fotos-dalian-DD_MM_AAAA.pdf` | El catálogo que se sube a la KB. Hay uno solo: al generar uno nuevo se borra el anterior. |
| `fotos/` | 103 archivos, una sola carpeta plana. Es lo que se sube al repo. |
| `datos/` | `inventario.csv` (105 filas: nombre nuevo · marca · modelos · vista · detalle · origen · copias descartadas · md5 · dimensiones) y `modelos.json` (tabla de mapeo: carpeta→modelo, tokens de jetour, familias, vistas, stopwords). |
| `scripts/` | `estandarizar.py` (solo stdlib) y `generar_catalogo.py` (lee el inventario → arma las URLs de jsDelivr → el PDF). |
| `origen/` | Carpetas crudas tal como llegan. **Fuera de git** (`.gitignore`): al repo público solo va `fotos/`. |
| `POR-REVISAR/` | 2 archivos que hay que nombrar a mano (ver abajo). |

`datos/inventario.csv` es la fuente del catálogo PDF y lo que hace todo esto auditable: la columna
`copias_descartadas` dice exactamente qué duplicado se descartó por cada archivo.

## Los 2 de POR-REVISAR

```
WhatsApp Image 2025-04-03 at 12.25.51 (3).jpeg
WhatsApp Image 2025-04-03 at 12.25.51 (4).jpeg
```

Son los únicos dos archivos de los 98 sin ningún dato aprovechable: nombre genérico, y la carpeta
que los contenía (`fotos kyc mamut x3 INTERIOR`) no es un modelo sino un cajón de sastre. **El
script nunca adivina**, así que quedaron afuera.

Para incorporarlos: renombralos a mano siguiendo la convención y movelos a `fotos/`. Ejemplo, si
son del interior de la cabina de la X3 y aplican a las tres versiones:

```
kyc_x3_interior_tablero.jpg
```

## Cómo agregar fotos nuevas

Este es el flujo del día a día. **No pisa nada de lo ya publicado**: el script descarta por md5 lo
que ya está en el inventario y apendea solo las filas nuevas, así que el diff de git muestra
exactamente qué se agregó.

1. Meté la carpeta cruda en `origen/`. Una carpeta por modelo.
2. Agregala a `carpetas` en `datos/modelos.json` con su marca, token y los modelos literales de
   `lead_model`. Si el token es nuevo, sumá sus palabras a `stopwords_por_marca`.
3. `python3 scripts/estandarizar.py --incorporar` → dry-run. **Leé la tabla de renombres**: si un nombre de
   origen miente, corregilo en `origen/` y volvé a correr. El script nunca adivina, copia lo que
   dice el archivo.
4. `python3 scripts/estandarizar.py --incorporar --aplicar`.
5. `git add fotos/ datos/ && git commit && git push` — hasta acá las URLs todavía dan 404.
6. `python3 scripts/generar_catalogo.py` y después `--verificar`.
7. Subí a la KB de laburen.com el PDF de la raíz, `catalogo-fotos-dalian-<DD_MM_AAAA>.pdf`,
   borrando el anterior.
   El script lo imprime al final, con la ruta completa.

El paso 5 va **antes** del 6 a propósito: `--verificar` hace un `curl` real contra cada URL, y eso
solo puede pasar si los archivos ya están pusheados.

### El catálogo va fechado

Cada corrida escribe `catalogo-fotos-dalian-DD_MM_AAAA.pdf` en la raíz con la fecha del día y
borra el anterior: en la raíz hay un solo catálogo, el que tiene que estar en la KB. Los viejos
quedan en el historial de git. La fecha va **también impresa abajo del título**, adentro del documento:
el PDF se sube a la KB a mano y el nombre del archivo puede no sobrevivir a la subida, así que sin
eso no habría forma de saber qué versión quedó cargada.

Si generás dos veces el mismo día se pisa el archivo de ese día, que es lo que querés.

**Dale unos minutos entre el push y el `--verificar`.** jsDelivr re-arma su caché del repo después
de cada push y en esa ventana puede devolver 404 en archivos que existen y ya estaban publicados.
Si `--verificar` marca fallas, volvé a correrlo antes de salir a buscar el problema.

El script es idempotente (correrlo dos veces no duplica nada) y aborta antes de escribir si falla
cualquier validación: colisiones de nombre contra lo ya publicado, caracteres fuera de
`[a-z0-9._-]`, extensión doble, o un archivo sin 4 campos.

### Reconstruir todo desde cero

`python3 scripts/estandarizar.py` (sin `--incorporar`) es el modo original: lee `../fotos dalian/` y
**reescribe** `fotos/` e `datos/inventario.csv` enteros. Esa carpeta hoy no existe, así que el modo está
muerto salvo que se restaure. Para el uso normal es `--incorporar`.

## Estado

- **113 archivos en origen → 103 en `fotos/` + 2 en `POR-REVISAR/` + 8 duplicados exactos descartados.**
- Los bytes de cada imagen quedan intactos (copiar + renombrar, sin conversión ni resize).
- 16 de los 17 modelos de `lead_model` tienen fotos.

Fotos por modelo (los compartidos de la X3 cuentan en cada versión):

| Modelo | Fotos |
|---|---|
| KYC X3 Box Refrigerado Dual | 16 |
| Jetour X70 Plus | 12 |
| Geely Icon | 10 |
| Geely EX5 | 9 |
| KYC X3 Cabina Simple Dual | 9 |
| Jetour T2 i-DM | 8 |
| Jetour X70FL | 7 |
| KYC V7 Furgon | 7 |
| KYC X3 Cabina Doble | 7 |
| Geely Riddara | 5 |
| Jetour T1 | 4 |
| Jetour Dashing 1.5T / 1.5T+ / 1.6 | 3 / 3 / 3 |
| Jetour T2 / X50 | 3 / 3 |
| **Jetour T1 i-DM** | **0 — sin ninguna foto** |

`Jetour T1 i-DM` está en la lista de `lead_model` pero no tiene fotos. Se cubre desde el **catálogo**,
no desde el prompt: `scripts/generar_catalogo.py` le escribe su propia sección con el aviso de que no hay
fotos y de que no las ofrezca (ver `SIN_FOTOS` en el script y `sin_fotos` en `datos/modelos.json`). Como
`<guia_enviar_fotos>` obliga al agente a buscar en la KB antes de mandar nada, se encuentra con el
aviso en vez de con URLs. Si algún día aparecen fotos del T1 i-DM, sacalo de las dos listas.

### Pendientes conocidos

- **12 archivos con vista `sd`**: el modelo es correcto (es lo que define qué fotos manda el
  agente), solo falta la etiqueta interior/exterior, que únicamente afecta el texto descriptivo
  del PDF. Vienen de nombres como `BOX REFRIGERADO(1).jpeg`, que no dicen la vista.
- **`geely_ex5_exterior_blanco-1..4`**: cuatro variantes del EX5 blanco con dimensiones distintas
  (960x1280, 1140x1600, 1080x1350) que no son duplicados exactos. Se conservaron las cuatro; si
  son la misma toma, borrá las que sobren y corré el catálogo de nuevo.
- **Archivos pesados** (se dejaron como están): `kyc_x3_interior_1.jpg` 6016x4016 / 9.7 MB,
  `kyc_x3-boxrefrigerado_interior_1.jpg` 4996x2670 / 6.7 MB, y los 2 PNG de Geely de 2.4 y 2.0 MB.
