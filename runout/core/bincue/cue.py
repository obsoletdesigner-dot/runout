"""Gramática del .cue canónico: un solo sitio que sabe qué es una línea válida,
usado tanto para escribir (serialize_cue) como para leer (parse_cue), para que
lo que escribe el creador y lo que acepta el lector estricto no puedan divergir.
Ver docs/bin_cue_spec.md, sección 4.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from ...i18n import tr
from .errors import BinCuePathError
from .rules import catalog_to_ean13
from ..redbook import frame_to_mmssff, mmssff_to_frame


def _q(text: str) -> str:
    """Entre comillas dobles; una comilla doble interna se sustituye por simple."""
    return '"%s"' % text.replace('"', "'")


def safe_bin_filename(token: str) -> str:
    """Nombre de archivo base, sin separadores de ruta ni rutas absolutas.

    Se comprueba a mano (no con os.path) porque el separador válido depende
    del sistema de quien generó el .cue, no del que lo está leyendo: un
    "C:\\windows\\..." o un "../../etc/passwd" deben rechazarse en cualquier
    plataforma donde se ejecute runout.
    """
    bad = (not token or "/" in token or "\\" in token or ".." in token or token in (".",)
          or os.path.isabs(token) or (len(token) >= 2 and token[1] == ":"))
    if bad:
        raise BinCuePathError(tr("Unsafe FILE reference in the .cue: %r") % token)
    return token


@dataclass
class CueTrack:
    number: int
    title: str = ""
    performer: str = ""
    isrc: str = ""
    flags: frozenset = field(default_factory=frozenset)
    index00_frame: int | None = None
    index01_frame: int = 0


@dataclass
class CueSheet:
    bin_filename: str = ""
    bin_md5: str = ""
    cdtext_filename: str = ""
    catalog: str = ""
    performer: str = ""
    title: str = ""
    songwriter: str = ""
    tracks: list = field(default_factory=list)


def serialize_cue(project, bin_filename: str, bin_md5: str, cdtext_filename: str = "") -> str:
    lines = []
    if cdtext_filename:
        lines.append("CDTEXTFILE %s" % _q(cdtext_filename))
    lines += [
        'REM GENERATOR "runout"',
        'REM BIN_MD5 "%s"' % bin_md5,
    ]
    if project.catalog:
        lines.append("CATALOG %s" % catalog_to_ean13(project.catalog))
    if project.performer:
        lines.append("PERFORMER %s" % _q(project.performer))
    if project.album_title:
        lines.append("TITLE %s" % _q(project.album_title))
    if project.songwriter:
        lines.append("SONGWRITER %s" % _q(project.songwriter))
    lines.append("FILE %s BINARY" % _q(bin_filename))
    for t in project.tracks:
        lines.append("  TRACK %02d AUDIO" % t.number)
        if t.title:
            lines.append('    TITLE %s' % _q(t.title))
        if t.performer:
            lines.append('    PERFORMER %s' % _q(t.performer))
        if t.isrc:
            lines.append("    ISRC %s" % t.isrc)
        if t.flags:
            lines.append("    FLAGS %s" % " ".join(sorted(t.flags)))
        if t.pause_frames > 0:
            lines.append("    INDEX 00 %s" % frame_to_mmssff(t.start_frame))
        lines.append("    INDEX 01 %s" % frame_to_mmssff(t.index01_frame))
    return "\r\n".join(lines) + "\r\n"


def _split(line: str) -> list[str]:
    """Separa en tokens respetando las comillas dobles."""
    tokens: list[str] = []
    i, n = 0, len(line)
    while i < n:
        while i < n and line[i] in " \t":
            i += 1
        if i >= n:
            break
        if line[i] == '"':
            j = line.find('"', i + 1)
            if j == -1:
                j = n
            tokens.append(line[i + 1:j])
            i = j + 1
        else:
            j = i
            while j < n and line[j] not in " \t":
                j += 1
            tokens.append(line[i:j])
            i = j
    return tokens


def _parse_mmssff(token: str) -> int:
    parts = token.split(":")
    if len(parts) != 3:
        raise ValueError("Invalid MM:SS:FF: %r" % token)
    mm, ss, ff = (int(p) for p in parts)
    return mmssff_to_frame(mm, ss, ff)


def parse_cue(text: str) -> CueSheet:
    """Parseo estructural tolerante: lo único que se exige estricto es la
    seguridad del nombre de archivo (safe_bin_filename), llamado aquí mismo
    antes de que el lector estricto toque el sistema de archivos."""
    sheet = CueSheet()
    track: CueTrack | None = None
    for raw_line in text.splitlines():
        tokens = _split(raw_line.strip())
        if not tokens:
            continue
        kw = tokens[0].upper()
        rest = tokens[1:]
        if kw == "REM" and rest and rest[0].upper() == "BIN_MD5" and len(rest) > 1:
            sheet.bin_md5 = rest[1]
        elif kw == "CATALOG" and rest:
            sheet.catalog = rest[0]
        elif kw == "FILE" and rest:
            sheet.bin_filename = safe_bin_filename(rest[0])
        elif kw == "CDTEXTFILE" and rest:
            sheet.cdtext_filename = safe_bin_filename(rest[0])
        elif kw == "TRACK" and rest:
            if track is not None:
                sheet.tracks.append(track)
            track = CueTrack(number=int(rest[0]))
        elif kw == "TITLE" and rest:
            if track is not None:
                track.title = rest[0]
            else:
                sheet.title = rest[0]
        elif kw == "PERFORMER" and rest:
            if track is not None:
                track.performer = rest[0]
            else:
                sheet.performer = rest[0]
        elif kw == "SONGWRITER" and rest:
            sheet.songwriter = rest[0]
        elif kw == "ISRC" and rest and track is not None:
            track.isrc = rest[0]
        elif kw == "FLAGS" and track is not None:
            track.flags = frozenset(rest)
        elif kw == "INDEX" and len(rest) >= 2 and track is not None:
            frame = _parse_mmssff(rest[1])
            if rest[0] == "00":
                track.index00_frame = frame
            elif rest[0] == "01":
                track.index01_frame = frame
    if track is not None:
        sheet.tracks.append(track)
    return sheet
