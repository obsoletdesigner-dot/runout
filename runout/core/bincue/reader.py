"""Lector estricto de BIN/CUE: actúa como un auditor de seguridad en fases que
abortan rápido. Ver docs/bin_cue_spec.md, sección 6.

El creador (writer.py) llama a `read_strict` sobre su propia salida, recién
escrita, con `allow_unverified=False` (el valor por defecto, nunca
parametrizado desde la UI) como autocomprobación: así, un hash que falta solo
puede significar un fallo interno del propio creador, nunca un «modo sin
verificar» silencioso. Ese modo solo es alcanzable al abrir un .cue ajeno.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

from ...i18n import tr
from . import cue as cue_module
from .errors import (BinCueChecksumMismatch, BinCueError, BinCuePathError, BinCueStructureError,
                     BinCueUnverified)
from ..formats.base import COPY_BLOCK
from ..redbook import BYTES_PER_FRAME

__all__ = ["BinCueDisc", "read_strict", "BinCueError", "BinCuePathError", "BinCueStructureError",
          "BinCueChecksumMismatch", "BinCueUnverified"]


@dataclass
class BinCueDisc:
    cue: object                 # cue.CueSheet
    bin_path: str
    verified: bool = False
    warnings: list = field(default_factory=list)


def _read_cue_text(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _stream_md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            block = f.read(COPY_BLOCK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _find_checksum_hash(cue_path: str, bin_filename: str) -> str | None:
    folder = os.path.dirname(os.path.abspath(cue_path))
    stem = os.path.splitext(os.path.basename(cue_path))[0]
    for name in ("CHECKSUM.MD5", stem + ".md5"):
        candidate = os.path.join(folder, name)
        if not os.path.isfile(candidate):
            continue
        with open(candidate, encoding="ascii", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[-1].lstrip("*") == bin_filename:
                    return parts[0]
    return None


def _check_index_order(tracks: list, total_frames: int) -> None:
    """Fases 2 y 4: todos los INDEX en orden cronológico estrictamente
    creciente y dentro del .bin — lo que ya garantiza que las pistas no se
    pisan ni dejan huecos, al ser todas del mismo FILE."""
    last = -1
    for t in tracks:
        landmarks = ([t.index00_frame] if t.index00_frame is not None else []) + [t.index01_frame]
        for frame in landmarks:
            if frame <= last:
                raise BinCueStructureError(
                    tr("Track %d has an INDEX that is not strictly increasing.") % t.number)
            if frame > total_frames:
                raise BinCueStructureError(
                    tr("Track %d has an INDEX beyond the end of the .bin.") % t.number)
            last = frame


def read_strict(cue_path: str, *, allow_unverified: bool = False) -> BinCueDisc:
    # Fase 1: el .cue en sí + la seguridad de la directiva FILE (dentro de parse_cue,
    # vía cue.safe_bin_filename, antes de que aquí se toque el sistema de archivos).
    text = _read_cue_text(cue_path)
    sheet = cue_module.parse_cue(text)
    if not sheet.bin_filename:
        raise BinCueStructureError(tr("The .cue has no FILE directive."))
    bin_path = os.path.join(os.path.dirname(os.path.abspath(cue_path)), sheet.bin_filename)

    # Fase 2: validación estructural, sin leer audio.
    if not os.path.isfile(bin_path):
        raise BinCueStructureError(tr("The .bin referenced by the .cue does not exist: %s") % bin_path)
    size = os.path.getsize(bin_path)
    if size == 0 or size % BYTES_PER_FRAME != 0:
        raise BinCueStructureError(
            tr("%s is not a valid CD image: its size is not a multiple of %d bytes.")
            % (bin_path, BYTES_PER_FRAME))
    total_frames = size // BYTES_PER_FRAME
    _check_index_order(sheet.tracks, total_frames)

    # Fase 3: verificación MD5, obligatoria antes de dar nada por válido.
    expected = sheet.bin_md5 or _find_checksum_hash(cue_path, sheet.bin_filename)
    verified = False
    if expected:
        actual = _stream_md5(bin_path)
        if actual.lower() != expected.lower():
            raise BinCueChecksumMismatch(expected, actual)
        verified = True
    elif not allow_unverified:
        raise BinCueUnverified(tr("No MD5 checksum found for %s.") % bin_path)

    return BinCueDisc(cue=sheet, bin_path=bin_path, verified=verified)
