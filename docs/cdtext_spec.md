================================================================================
REFERENCIA TÉCNICA: CD-TEXT (bloque binario para discos máster BIN/CUE)
Uso recomendado: Referencia para implementar un generador de paquetes CD-TEXT
en el creador BIN/CUE de runout. A diferencia de docs/bin_cue_spec.md, este
documento no es un texto suministrado por el usuario: es un resumen técnico
que yo (el asistente) compilé a partir de documentación pública, citando la
fuente de cada dato, antes de implementar nada. Donde una fuente no cubre
algo, se dice explícitamente en vez de adivinar.
================================================================================

## 0. Qué es y por qué es viable (a diferencia de DDP)

CD-TEXT es una extensión del Red Book (CD-Audio) estandarizada dentro de
MMC-3 (Multi-Media Commands Set 3 R01, SCSI/ATAPI, 1996), respaldada por
Sony. A diferencia de "DDP" (que es el nombre comercial registrado de un
producto de Doug Carson & Associates), "CD-TEXT" no es una marca de nadie:
es el nombre genérico de una característica del estándar del CD. Está
implementado libremente, desde hace más de veinte años, en herramientas
open source ampliamente usadas para masterización (cdrdao, libburn/
libburnia, libcdio, cdrkit/wodim, libmirage) sin que ninguna reclame una
licencia de patente para generar los paquetes.

Hay patentes de la era de introducción de CD-TEXT (p. ej. EP0890951,
EP0939406, sobre aparatos lectores que decodifican CD-TEXT), pero son de
~1997-1998; una patente europea dura 20 años desde su solicitud, así que ya
expiraron (~2017-2018). Además describen el lado *lector* (un reproductor
que detecta un disco CD-TEXT y vuelve a pedir la TOC), no la generación de
los paquetes al masterizar, que es lo único que runout haría.

Conclusión: a diferencia de DDP, no hay aquí ningún obstáculo legal
identificado para implementar un generador de paquetes CD-TEXT.

## 1. El paquete ("pack") de 18 bytes

Fuente: libburn `libburn/cdtext.c` y `libburn/crc.c` (citando a su vez MMC-3
Annex J y ECMA-130 §22.3.6), tags 1.4.6 del repositorio libburnia/libburn.

```
offset  tamaño  contenido
0       1       tipo de paquete (0x80-0x8F, ver tabla §2)
1       1       número de pista: 0 = información de álbum; 1-99 = pista N
                 (excepto en el paquete 0x8F, donde este byte es un índice
                 de registro 0/1/2, no una pista real — ver §4)
2       1       contador de secuencia, correlativo DENTRO de cada bloque de
                 idioma (empieza en 0 en cada bloque; no es global al disco)
3       1       bits de bloque y posición de carácter:
                 bit 7    = 1 si el texto es de doble byte (p. ej. japonés);
                            0 para texto de un byte (nuestro caso, siempre)
                 bits 4-6 = número de bloque de idioma (0-7)
                 bits 0-3 = posición de carácter: cuántos caracteres del
                            campo de texto EN CURSO ya se escribieron en el
                            paquete anterior (o 15 si el campo actual
                            empezó ya entrado el paquete anterior)
4-15    12      datos (payload)
16-17   2       CRC de los 16 bytes anteriores (bytes 0-15), big-endian,
                 con los bits invertidos — ver §3
```

Ejemplo citado en la documentación de libburn para un paquete TOC (0x88):
`88 00 23 00 | 01 0e 00 3f 02 12 00 00 00 00 00 00 | 12 00`.

## 2. Tipos de paquete

Fuente: libburn `doc/cdtext.txt` (lectura directa, tag 1.2.2) y confirmado
por el código de `cdtext.c`.

| Código | Nombre                | Nivel          | Notas |
|--------|-----------------------|----------------|-------|
| 0x80   | Title                 | álbum o pista  | |
| 0x81   | Performer             | álbum o pista  | |
| 0x82   | Songwriter            | álbum o pista  | |
| 0x83   | Composer              | álbum o pista  | |
| 0x84   | Arranger              | álbum o pista  | |
| 0x85   | Message               | álbum o pista  | |
| 0x86   | Disc Identification   | solo álbum     | catálogo, ASCII |
| 0x87   | Genre                 | solo álbum     | 2 bytes binarios (índice de género, big-endian) + texto terminado en NUL |
| 0x88   | TOC information        | solo álbum     | binario |
| 0x89   | Second TOC             | solo álbum     | binario; la propia doc de libburn la describe como "aún bastante confusa" |
| 0x8A-0x8C | reservado          | —              | no se generan |
| 0x8D   | Closed Information     | solo álbum     | ISO-8859-1, no se genera (opcional, interno de la herramienta de masterización) |
| 0x8E   | UPC/EAN (álbum) / ISRC (pista) | álbum o pista | mismo código para ambos, distinguidos por el byte de pista |
| 0x8F   | Size Information        | 3 paquetes fijos | ver §4 |

runout solo necesita generar 0x80 (título), 0x81 (performer), 0x82
(songwriter, si existe), 0x8E (UPC/EAN a nivel álbum e ISRC a nivel pista)
y 0x8F (obligatorio, resumen). 0x86/0x87/0x88/0x89/0x8D quedan fuera del
alcance: no hay datos de catálogo-de-disco-type/género/TOC-binario-redundante
que aporten algo sobre lo que ya da el propio `.cue`, y el 0x88/0x89 son
redundantes con los INDEX que ya calculamos.

## 3. CRC

Fuente: código leído directamente en `libburn/crc.c` y en el punto de uso
real `burn_finalize_text_pack()` de `libburn/cdtext.c` (tag 1.4.6), que cita
en un comentario el texto de MMC-3 Annex J: *"CRC Field consists of 2 bytes.
[...] The polynomial is X16 + X12 + X5 + 1. All bits shall be inverted."*

Algoritmo exacto (equivalente confirmado entre su versión bit a bit y su
versión con tabla, ambas en el mismo archivo):

1. CRC-16 con polinomio `0x1021` (x¹⁶+x¹²+x⁵+1), registro inicial `0x0000`,
   MSB-primero, **sin** reflexión de bits de entrada ni de salida, **sin**
   XOR final dentro del propio cálculo (esto es el núcleo "CRC-16/XMODEM").
2. Se calcula sobre los bytes 0-15 del paquete (cabecera + payload,
   exactamente lo que precede al propio CRC).
3. El resultado de 16 bits se invierte por completo (`residuo XOR 0xFFFF`)
   — esta inversión la hace quien escribe el paquete, no el cálculo del CRC
   en sí.
4. Se guarda big-endian: byte 16 = mitad alta, byte 17 = mitad baja.

```python
def pack_crc(pack16: bytes) -> bytes:
    """pack16 son los 16 primeros bytes del paquete (cabecera+payload)."""
    crc = 0
    for byte in pack16:
        crc ^= byte << 8
        for _ in range(8):
            crc <<= 1
            if crc & 0x10000:
                crc ^= 0x11021
            crc &= 0xFFFF
    residue = crc ^ 0xFFFF
    return bytes([(residue >> 8) & 0xFF, residue & 0xFF])
```

Verificado de forma cruzada con tres fuentes independientes (comentario de
licencia/spec en libburn citando MMC-3 Annex J, código de verificación de
cdrkit/wodim que también usa la inversión para comparar, y la descripción
del crate `iso9660-forensic` que lo llama explícitamente "CRC-16/XMODEM con
el resultado invertido").

## 4. El registro "Size Information" (0x8F)

Fuente: código leído directamente en `burn_create_bl_size_packs()` de
`libburn/cdtext.c` (tag 1.4.6) y el paso de relleno posterior en
`burn_cdtext_from_session()` del mismo archivo.

Son siempre exactamente 3 paquetes de tipo 0x8F, con el byte de "pista" en
0, 1 y 2 respectivamente (no son pistas reales, son los tres registros de
este bloque). Juntos sus 36 bytes de payload forman:

```
Paquete 0x8F, "pista" 0 (payload, 12 bytes):
  byte 0   código de carácter (0x00 = ISO-8859-1, 0x01 = ASCII de 7 bits,
            0x80 = MS-JIS) — runout siempre escribe 0x00, ya que el resto
            del .cue ya exige Latin-1 (ver docs/bin_cue_spec.md §6.2)
  byte 1   primera pista del disco
  byte 2   última pista del disco
  byte 3   protección de copia (0x00 = ninguna, 0x03 = activa) — runout
            siempre escribe 0x00
  bytes 4-11   número de paquetes ya escritos de cada tipo 0x80-0x87
               (byte 4 = cuántos 0x80, byte 5 = cuántos 0x81, ...)

Paquete 0x8F, "pista" 1 (payload, 12 bytes):
  bytes 0-6   número de paquetes ya escritos de cada tipo 0x88-0x8E
  byte 7     siempre 3 (son 3 paquetes de tipo 0x8F)
  bytes 8-11  última secuencia usada en los bloques de idioma 0-3,
               como (última_secuencia - 1), o 0 si el bloque no se usó

Paquete 0x8F, "pista" 2 (payload, 12 bytes):
  bytes 0-3   última secuencia usada en los bloques de idioma 4-7,
               mismo criterio que arriba
  bytes 4-11  código de idioma de cada bloque 0-7 (byte 4 = bloque 0, ...)
```

Cada uno de los 3 paquetes lleva su propio CRC (sobre sus 16 bytes, §3),
calculado **después** de rellenar los contadores de secuencia.

**Caso de runout (un solo idioma, un solo bloque):** runout solo genera el
bloque de idioma 0 (español o el idioma del álbum, pero el *código* de
idioma almacenado siempre es el del texto realmente escrito — ver más
abajo). Los bloques 1-7 se dejan enteramente a cero (ni secuencia ni
idioma), que es exactamente lo que produce libburn cuando esos bloques no
se usan, según el código fuente. No hace falta ningún caso especial: es la
ruta normal del código con `hiseq[1..7] == 0`.

**Código de idioma.** La tabla de códigos de idioma de CD-TEXT no es MMC-3
en sí, sino una referencia a EBU Tech 3258 (Anexo 1, parte 5) — confirmado
en el enum de `libcdio/include/cdio/cdtext.h`, que lista (entre otros)
`0x08 = alemán`, `0x09 = inglés`, `0x0A = español`. runout escribirá
`0x09` (inglés) por ser el valor más ampliamente reconocido por software de
grabación real, independientemente de que el propio texto esté en español
— igual que ya hacemos con el resto del `.cue` (ISO-8859-1 fijo, con
independencia del idioma del contenido). Esto es una decisión de
implementación, no algo que la fuente imponga; si en el futuro se quiere
usar `0x0A` (español) cuando el álbum esté en español, es un cambio de una
constante, no de estructura.

## 5. Varios paquetes para un mismo campo de texto, y "pista 0" vs "pista N"

Fuente: libburn `doc/cdtext.txt`.

- El byte 1 (número de pista) es 0 para el texto a nivel álbum y 1..N para
  el texto de cada pista, en los tipos 0x80-0x85 y 0x8E.
- Si un texto (p. ej. un título largo) no cabe en los 12 bytes de un
  paquete, continúa en el siguiente paquete del mismo tipo: los bytes
  sobrantes de un paquete ya se usan para el texto del **siguiente** campo
  si no sobra nada del actual — es decir, los campos se empaquetan de
  forma continua, sin desperdiciar bytes, y el nibble de "posición de
  carácter" (bits 0-3 del byte 3) es lo que permite a un lector saber dónde
  empieza cada campo dentro del flujo de bytes.
- Los textos de los tipos 0x80-0x85 y 0x8E terminan en un byte NUL (`0x00`).
- Atajo opcional que NO usaremos: si el texto de una pista es idéntico al
  de la pista anterior, se puede sustituir por un único byte TAB (`0x09`)
  en vez de repetirlo. runout siempre escribe el texto completo en cada
  pista (más simple, y más robusto frente a lectores que no implementen
  el atajo).
- El contador de secuencia (byte 2) es correlativo dentro del bloque de
  idioma, empezando en 0; no es un identificador global del disco.

## 6. Cómo se referencia desde el `.cue`

Fuente: manual de GNU `ccd2cue` (comando `CDTEXTFILE`) y ejemplos de cue
sheets de uso extendido (Totalsonic, cuesheet de cdrwin). El propio
contenido de libburn no documenta esta parte (es específica de la
convención `.cue`/CDRWIN, no de MMC-3), así que se cita por separado.

- Directiva de nivel global (no dentro de una pista): `CDTEXTFILE
  "nombre.cdt"`. Solo puede aparecer una vez por `.cue`.
- Extensión convencional: `.cdt`.
- Contenido del archivo `.cdt`: los paquetes de 18 bytes concatenados sin
  ninguna cabecera ni contenedor adicional — es literalmente el flujo de
  bytes que se grabaría en el lead-in del disco.
- Si el grabador o el software no soporta CD-TEXT, la directiva se ignora
  (no es un error) — así lo describe la guía de Totalsonic.
- Convención de runout: colocar la línea `CDTEXTFILE` justo después de las
  líneas `REM` y antes de `CATALOG`, coherente con el resto de directivas
  globales que ya emite `cue.py`.

## 7. Qué deja fuera este documento (y por qué no hace falta)

- **Bloques de idioma múltiples (1-7).** No hay ningún requisito del
  usuario de álbumes multi-idioma; un único bloque (0) es la ruta normal
  del propio código fuente citado cuando solo se usa un idioma.
- **Texto de doble byte (japonés/MS-JIS).** El resto de la app ya exige
  Latin-1 en el `.cue` (ver `docs/bin_cue_spec.md` §6.2); CD-TEXT de un
  solo byte es coherente con esa misma restricción, no una limitación
  nueva.
- **0x88/0x89 (TOC binario dentro de CD-TEXT).** Son una redundancia del
  propio TOC del disco (ya cubierto por los `INDEX` del `.cue`); varias
  implementaciones (p. ej. la propia libburn) los describen como opcionales
  y, en el caso de 0x89, mal documentados incluso en la fuente primaria.
- **Verificación de interoperabilidad real.** Igual que con el propio
  BIN/CUE (ver el plan original), no hay forma de probar esto contra un
  grabador real ni contra ImgBurn/Nero dentro de este entorno. Comprobar
  manualmente que el `.cdt` generado se acepta en, al menos, una
  herramienta real queda pendiente como seguimiento manual del usuario.

## Fuentes citadas

- libburn (`libburnia/libburn`, tag `1.4.6`): `libburn/cdtext.c`,
  `libburn/crc.c`, `doc/cdtext.txt` (tag `1.2.2`) — lectura directa del
  código fuente y su documentación.
- GNU libcdio: `include/cdio/cdtext.h` (tabla de códigos de idioma).
- cdrkit/wodim: `wodim/cdtext.c` (verificación cruzada del uso del CRC
  invertido).
- GNU ccd2cue, manual de usuario: comando `CDTEXTFILE`.
- Wikipedia, "CD-Text": contexto histórico (MMC-3, 1996, respaldo de Sony).
- EPO (Oficina Europea de Patentes), resúmenes públicos de EP0890951 y
  EP0939406: confirmación de que las patentes de esa época cubren el lado
  lector/reproductor, no la generación de paquetes, y ya expiraron.
