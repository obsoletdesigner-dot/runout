"""Parseo de bajo nivel de DDPID, DDPMS y PQDESCR.

Estos tres archivos son texto ASCII de ancho fijo (confirmado contra DDPs reales hechos con
HOFA CD-Burn.DDP.Master), no una estructura binaria. En vez de fiarnos de offsets de columna
exactos (que pueden variar algo entre herramientas), se trocea cada registro por tiradas de
dos o más espacios: es más tolerante a pequeñas diferencias de formato entre creadores de DDP.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..isrc import clean_isrc, is_valid_isrc
from .model import FRAMES_PER_SEC

SPLIT_RE = re.compile(r"\s{2,}")
# DDPMS pega un contador delante del nombre sin espacio ("017CDTEXT.BIN", "017PQDESCR"); el
# nombre en sí no siempre tiene extensión (PQDESCR, DDPID, DDPMS no la llevan). Se separa el
# contador numérico del nombre real en vez de exigir un punto.
FILENAME_WITH_COUNTER_RE = re.compile(r"^\d{1,4}([A-Za-z][A-Za-z0-9_.-]{0,60})$")
FILENAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*\.[A-Za-z0-9]{2,4}")


def _extract_filename(tok: str) -> str:
    m = FILENAME_WITH_COUNTER_RE.match(tok)
    if m:
        return m.group(1)
    m = FILENAME_RE.search(tok)
    return m.group(0) if m else ""

DDPID_RECORD_SIZE = 128
PQDESCR_RECORD_SIZE = 64
DDPMS_RECORD_SIZE = 128
CDTEXT_PACK_SIZE = 18

CDTEXT_TITLE = 0x80
CDTEXT_PERFORMER = 0x81


def _tokens(raw: bytes) -> list[str]:
    text = raw.decode("ascii", errors="replace").rstrip("\x00")
    return [t for t in SPLIT_RE.split(text.strip()) if t]


@dataclass
class PqRecord:
    track_code: str     # "00".."99", o especial como "AA" (lead-out)
    index_code: str     # "00", "01", ...
    frame: int           # frame absoluto de CD (1/75 s) desde el inicio del audio
    isrc: str = ""

    @property
    def is_lead_out(self) -> bool:
        return not self.track_code.isdigit()

    @property
    def track_number(self) -> int | None:
        return int(self.track_code) if self.track_code.isdigit() else None


def parse_ddpid(raw: bytes) -> tuple[str, str]:
    """Devuelve (versión, nombre de la herramienta creadora), con lo que se pueda leer."""
    tokens = _tokens(raw)
    version = ""
    tool = ""
    if tokens and tokens[0].upper().startswith("DDP"):
        version = tokens[0]
    for tok in reversed(tokens):
        if any(c.isalpha() for c in tok) and tok.upper() not in ("CD", "DVD"):
            tool = tok.lstrip("0123456789")  # algunas herramientas pegan un número delante sin espacio
            break
    return version, tool


def parse_pqdescr_record(raw: bytes) -> PqRecord | None:
    """Una entrada de 64 bytes. None si no es un registro de pista reconocible."""
    tokens = _tokens(raw)
    if not tokens or not tokens[0].startswith("VVVS") or len(tokens[0]) < 8:
        return None
    code = tokens[0][4:8]
    track_code, index_code = code[:2], code[2:4]
    frame = 0
    isrc = ""
    for tok in tokens[1:]:
        if tok.isdigit() and len(tok) == 8 and not frame:
            mm, ss, ff = int(tok[0:2]), int(tok[2:4]), int(tok[4:6])
            frame = (mm * 60 + ss) * FRAMES_PER_SEC + ff
        elif not isrc:
            candidate = clean_isrc(tok)
            if is_valid_isrc(candidate):
                isrc = candidate
    return PqRecord(track_code=track_code, index_code=index_code, frame=frame, isrc=isrc)


def parse_pqdescr(raw: bytes) -> list[PqRecord]:
    records = []
    for pos in range(0, len(raw) - len(raw) % PQDESCR_RECORD_SIZE, PQDESCR_RECORD_SIZE):
        rec = parse_pqdescr_record(raw[pos:pos + PQDESCR_RECORD_SIZE])
        if rec is not None:
            records.append(rec)
    return records


@dataclass
class DdpmsEntry:
    label: str          # p.ej. "CDTEXT", "PQ DESCR"
    filename: str
    size_or_frames: int = 0


def parse_ddpms(raw: bytes) -> list[DdpmsEntry]:
    """Una entrada por cada 128 bytes. Tolerante: si no encuentra nombre de archivo, se salta."""
    entries = []
    for pos in range(0, len(raw) - len(raw) % DDPMS_RECORD_SIZE, DDPMS_RECORD_SIZE):
        tokens = _tokens(raw[pos:pos + DDPMS_RECORD_SIZE])
        if not tokens or not tokens[0].startswith("VVVM"):
            continue
        filename = ""
        label_parts = []
        number = 0
        for tok in tokens[1:]:
            name = _extract_filename(tok)
            if name:
                filename = name
            elif tok.isdigit():
                number = number or int(tok)
            else:
                label_parts.append(tok)
        if filename:
            entries.append(DdpmsEntry(label=" ".join(label_parts), filename=filename,
                                      size_or_frames=number))
    return entries


def parse_cdtext(raw: bytes) -> dict[int, list[str]]:
    """Paquetes de CD-TEXT (Red Book, 18 bytes cada uno).

    El texto de cada tipo de paquete (título, intérprete...) es UN solo flujo continuo:
    los 12 bytes de datos de todos los paquetes de ese tipo se concatenan en orden y
    luego se separan por bytes nulos. La cadena resultante en la posición 0 es la del
    disco entero; la posición N es la de la pista N. El campo "pista" de cada paquete
    solo sirve de referencia aproximada, no para trocear el texto.

    Devuelve {tipo_de_paquete: [texto_disco, texto_pista_1, texto_pista_2, ...]}.
    """
    streams: dict[int, bytearray] = {}
    for pos in range(0, len(raw) - len(raw) % CDTEXT_PACK_SIZE, CDTEXT_PACK_SIZE):
        pack = raw[pos:pos + CDTEXT_PACK_SIZE]
        ptype = pack[0]
        if ptype not in (CDTEXT_TITLE, CDTEXT_PERFORMER):
            continue
        streams.setdefault(ptype, bytearray()).extend(pack[4:16])
    result = {}
    for ptype, stream in streams.items():
        text = bytes(stream).decode("latin-1")
        result[ptype] = text.split("\x00")
    return result
