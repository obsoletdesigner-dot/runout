================================================================================
ESPECIFICACIÓN TÉCNICA, LEGAL Y DE SEGURIDAD: MÓDULO MÁSTER BIN/CUE (runout)
Uso recomendado: Referencia normativa para implementar el Creador y el Lector
Estricto de imágenes máster BIN/CUE en runout. Cualquier código que toque este
módulo debe cumplir estrictamente todas las reglas descritas a continuación.
================================================================================

# 1. Principio rector inviolable (integridad de audio)

**Prohibición absoluta de modificación de ondas**: runout NUNCA debe alterar,
procesar, normalizar, aplicar dithering, cambiar la frecuencia de muestreo
(resampling) ni pasar por punto flotante (float32/float64) las muestras de
audio originales.

**Copia bit a bit (bit-exact)**: la construcción del archivo `.bin` debe
realizarse extrayendo únicamente el payload PCM crudo (por ejemplo, el chunk
`data` de un archivo WAV) y concatenándolo byte a byte sin alteración alguna.

**Bloqueo estricto de formatos incompatibles**: el estándar CD-Audio (Red
Book) exige exclusivamente PCM sin comprimir, 16-bit, 44.100 Hz, 2 canales
(estéreo), orden de bytes little-endian. Si el usuario intenta cargar
archivos a 24-bit, 32-bit float, mono o frecuencias distintas de 44.1 kHz, el
sistema debe rechazar el archivo con un error descriptivo indicando que debe
renderizar previamente el máster a 16-bit / 44.1 kHz fuera de la aplicación
para preservar la integridad de la onda. (Si se admite AIFF PCM 16-bit/44.1
kHz big-endian, únicamente se permite la inversión de endianness sin pérdida
de 2 bytes por muestra.)

# 2. Marco legal y propiedad intelectual

Para proteger el proyecto runout y a su autor frente a reclamaciones de
terceros y responsabilidad civil en planta de prensado:

**Protección de marca registrada (DDP™)**
- DDP y Disc Description Protocol son marcas registradas de Doug Carson &
  Associates, Inc. (DCA).
- El creador de imágenes de runout exportará exclusivamente en formato
  abierto BIN/CUE + MD5 + Hoja PQ. Nunca debe etiquetarse en la UI,
  documentación o metadatos como "Creador oficial de DDP" ni afirmar
  certificación por DCA.
- Si en el lector de DDP existente se menciona el formato, debe mantenerse el
  aviso de que DDP es una marca registrada de Doug Carson & Associates y esta
  es una implementación independiente no afiliada ni certificada por DCA.

**Implementación limpia (clean-room) de estándares abiertos**
- Toda la lógica se basa exclusivamente en estándares públicos de
  interoperabilidad: IEC 60908 (Red Book), ISO 3901 (ISRC) y GS1 (UPC/EAN).
  No se debe incluir código propietario ni documentación confidencial de
  terceros.

**Cláusula obligatoria de exención de responsabilidad (UI y Hoja PQ)**

Antes de ejecutar cualquier exportación de máster físico, la interfaz debe
mostrar un aviso de confirmación explícito (y estamparlo en la Hoja PQ
generada):

> AVISO DE RESPONSABILIDAD: runout genera una imagen máster BIN/CUE conforme
> a los parámetros técnicos y metadatos introducidos por el usuario,
> garantizando la integridad bit a bit de las muestras de audio
> proporcionadas. No obstante, la auditoría acústica completa, la
> verificación de pausas, códigos ISRC/UPC y la aprobación final del máster
> antes de su replicación o duplicación industrial son responsabilidad
> exclusiva del usuario o ingeniero de mastering.

# 3. Matemáticas y validaciones obligatorias del Red Book (IEC 60908)

Antes de escribir un solo byte en disco, el motor de exportación debe
validar todas estas reglas y abortar con error claro si alguna falla.

## A. Geometría de sectores y tiempos (MM:SS:FF)

- Frecuencia de tramas (frames): exactamente 75 frames por segundo
  (1 frame = 1/75 s).
- Muestras por frame: 44100 / 75 = 588 muestras estéreo de 16 bits.
- Tamaño exacto de 1 sector (frame): 588 muestras × 2 canales × 2 bytes =
  **2352 bytes**.
- Conversión tiempo → sectores: `total_frames = ((MM * 60) + SS) * 75 + FF`
  (donde `0 <= FF <= 74`).
- Desplazamiento en bytes en el `.bin`: `byte_offset = total_frames * 2352`.

## B. Alineación de audio y relleno (padding)

- El tamaño total en bytes de cada pista (y del `.bin` final) debe ser
  múltiplo exacto de 2352 bytes.
- Si el payload PCM de una pista tiene un resto `R = byte_length % 2352`
  distinto de 0:
  - Nunca truncar muestras.
  - Añadir exactamente `2352 - R` bytes nulos (`0x00`, silencio digital
    absoluto) al final de esa pista antes de concatenar la siguiente.
  - Registrar en el log de exportación y en la Hoja PQ cuántos bytes de
    relleno (`0x00`) se añadieron, para auditar la alineación.

## C. Límites estructurales del disco

- Número de pistas: mínimo 1, máximo 99.
- Duración mínima de pista: ninguna pista puede durar menos de 4 segundos
  (300 frames / 705 600 bytes).
- Duración máxima del disco:
  - Si supera 79:59:74 (360 000 frames): advertencia bloqueante confirmable
    (overburn: muchas plantas industriales rechazan másters de más de 80
    minutos).
  - Si supera 99:59:74: bloqueo duro (imposible representar en el formato de
    subcanales PQ MM:SS:FF).
- Pre-gap inicial obligatorio (pista 1): todo CD-Audio requiere una pausa
  inicial de al menos 2 segundos (150 frames). En formato `.cue` canónico,
  esto es implícito al iniciar la pista 1 con `INDEX 01 00:00:00` (salvo que
  exista una pista oculta en el pre-gap, en cuyo caso se usa
  `INDEX 00 00:00:00` e `INDEX 01 MM:SS:FF` con `MM:SS:FF >= 00:02:00`).

## D. Validación de metadatos comerciales

**UPC / EAN (CATALOG)**
- Debe ser numérico de 13 dígitos (si el usuario introduce un UPC-A de 12
  dígitos, anteponer un 0 a la izquierda para convertirlo a EAN-13).
- Validar el dígito de control módulo 10 de GS1 (el 13.º dígito). Rechazar si
  la suma de verificación no coincide.

**ISRC por pista**
- Debe cumplir estrictamente el patrón ISO 3901 de 12 caracteres
  alfanuméricos sin guiones: `^[A-Z]{2}[A-Z0-9]{3}\d{2}\d{5}$`
  (país [2] + registrante [3] + año [2] + designación [5]). Convertir a
  mayúsculas y eliminar guiones antes de validar.

**Codificación CD-Text (TITLE, PERFORMER, SONGWRITER)**
- El estándar Red Book CD-Text exige ISO-8859-1 (Latin-1).
- El creador debe validar que todos los caracteres de texto puedan
  codificarse en ISO-8859-1. Si existen caracteres fuera de ese rango (p.ej.
  emojis, cirílico, kanji), bloquear o advertir al usuario antes de exportar
  para evitar caracteres corruptos en reproductores físicos.

# 4. Especificación del formato .cue canónico (cero ambigüedades)

Para eliminar incompatibilidades entre DAWs, software de grabación y plantas
de duplicación, el creador de runout generará únicamente esta estructura
canónica:

- **Archivo `.bin` único y monolítico**: todas las pistas y pausas físicas
  se escriben secuencialmente en un solo archivo `.bin`.
- **Ruta relativa simple**: la directiva `FILE` contendrá solo el nombre del
  archivo sin rutas absolutas ni relativas de carpetas
  (`FILE "album_master.bin" BINARY`).
- **Pausas físicas explícitas (prohibido PREGAP)**: nunca usar las
  directivas virtuales `PREGAP` ni `POSTGAP`. Si hay silencio entre pistas
  (por ejemplo, 2 segundos de pausa antes de la pista 2), ese silencio
  (150 × 2352 bytes de `0x00`) se escribe físicamente en el `.bin` y se marca
  con `INDEX 00` (inicio de pausa) seguido de `INDEX 01` (inicio audible de
  la pista).
- **Sanitización de texto y saltos de línea**:
  - Todos los valores de texto van entre comillas dobles (`"..."`).
  - Cualquier comilla doble interna introducida por el usuario se sustituye
    por comilla simple (`'`).
  - Saltos de línea estrictos en formato CRLF (`\r\n`), según la
    especificación original CDRWIN/Windows.
- **Firma criptográfica incrustada**: incluir siempre
  `REM GENERATOR "runout"` y `REM BIN_MD5 "<hash_hex_32>"` en la cabecera.

## Plantilla canónica de referencia (master.cue)

```
REM GENERATOR "runout"
REM BIN_MD5 "9e107d9d372bb6826bd81d3542a419d6"
CATALOG 8412345678905
PERFORMER "Nombre del Artista"
TITLE "Titulo del Album"
SONGWRITER "Compositor Principal"
FILE "master.bin" BINARY
  TRACK 01 AUDIO
    TITLE "Primera Cancion"
    PERFORMER "Nombre del Artista"
    ISRC ES1232600001
    FLAGS DCP
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "Segunda Cancion"
    PERFORMER "Nombre del Artista"
    ISRC ES1232600002
    INDEX 00 03:45:12
    INDEX 01 03:47:12
```

Nota sobre `FLAGS`: incluir `FLAGS DCP` solo si el usuario activa la
protección anticopia digital; `PRE` para pre-énfasis; `4CH` para
cuadrafónico. Omitir la línea `FLAGS` si no hay flags activos.

# 5. Artefactos de salida del creador

Al exportar un proyecto, runout creará una carpeta dedicada con cuatro
archivos:

- `<nombre_proyecto>.bin`: flujo binario PCM 16-bit/44.1 kHz estéreo
  little-endian (múltiplo exacto de 2352 bytes).
- `<nombre_proyecto>.cue`: archivo descriptivo canónico codificado en
  ISO-8859-1, con saltos CRLF y `REM BIN_MD5`.
- `CHECKSUM.MD5`: archivo estándar compatible con `md5sum -c`, en formato:

  ```
  9e107d9d372bb6826bd81d3542a419d6 *nombre_proyecto.bin
  4b227777d4dd1fc61c6f884f48641d02 *nombre_proyecto.cue
  ```

- `<nombre_proyecto>_PQ_Sheet.txt` (y/o `.pdf`): hoja de inspección humana
  para la fábrica, con:
  - Fecha/hora de generación y versión de runout.
  - Hashes MD5 de `.bin` y `.cue`.
  - Código CATALOG (UPC/EAN), título y artista del álbum.
  - Tabla detallada de pistas: número, título, ISRC, INDEX 00 (pausa),
    INDEX 01 (inicio), duración (MM:SS:FF), tamaño en sectores y bytes de
    padding añadidos.
  - Duración total del disco y la cláusula legal de exención de
    responsabilidad (sección 2).

# 6. Arquitectura del lector estricto y protocolos de seguridad

El lector de BIN/CUE (y el verificador round-trip post-exportación) debe
actuar como un auditor de seguridad con una arquitectura fail-fast en cuatro
fases secuenciales.

## Fase 1: seguridad de sistema de archivos (anti-path-traversal)

Un `.cue` malicioso podría contener `FILE "../../../../ruta/sensible" BINARY`.

**Regla obligatoria**: el parser del `.cue` debe validar que el archivo
referenciado en `FILE` sea únicamente un nombre de archivo base (basename)
ubicado en el mismo directorio que el `.cue`. Si contiene separadores de ruta
(`/`, `\`), referencias relativas (`..`) o rutas absolutas, el lector debe
abortar inmediatamente lanzando una alerta de seguridad.

## Fase 2: validación estructural previa (sin cargar audio)

- Leer el `.cue` (detectando BOM UTF-8, UTF-8 sin BOM o haciendo fallback
  seguro a ISO-8859-1 / Windows-1252).
- Verificar que el archivo `.bin` existe y que `file_size > 0` y
  `file_size % 2352 == 0`. Si el resto no es cero, abortar indicando archivo
  truncado o corrupto.
- Validar que todos los `INDEX` estén en orden cronológico estrictamente
  creciente y no superen la duración total en frames del `.bin`
  (`file_size / 2352`).

## Fase 3: verificación MD5 activa y obligatoria (streaming)

Antes de decodificar formas de onda o habilitar la reproducción, buscar el
hash esperado en este orden:

1. Directiva `REM BIN_MD5` dentro del `.cue`.
2. Entrada correspondiente al `.bin` dentro de `CHECKSUM.MD5` o
   `<nombre>.md5` en la misma carpeta.
3. Calcular el MD5 real del `.bin` mediante lectura en flujo (streaming en
   bloques de 1 MB, para evitar saturación de RAM).

**Política de decisión obligatoria**:

- Hash presente y **coincide**: marcar estado VERIFICADO (MD5 OK) y habilitar
  visualización/auditoría.
- Hash presente y **no coincide**: bloqueo duro (hard stop). Prohibido
  renderizar ondas o reproducir audio. Mostrar error crítico con el hash
  esperado frente al hash real calculado.
- Archivo externo sin hash MD5: detener la carga con un diálogo bloqueante
  advirtiendo que el paquete no está firmado criptográficamente y exigir
  confirmación explícita del usuario para abrirlo en "modo sin verificar"
  (nunca permitir exportar ni re-firmar sin advertencia).

## Fase 4: auto-verificación round-trip en el creador

Cada vez que el módulo creador termine de escribir los archivos en disco,
invocará automáticamente al lector estricto sobre el `.cue` recién generado.

Solo cuando el lector confirme MD5 OK, alineación de sectores correcta y
continuidad PQ sin errores, la interfaz mostrará al usuario que la
exportación ha finalizado con éxito.
