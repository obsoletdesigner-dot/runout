"""Validaciones del Red Book (IEC 60908) y de los metadatos comerciales (GS1, ISO 3901)
antes de escribir un solo byte. Reutiliza los validadores que ya existen en la app:
no se reimplementa ni el ISRC ni el dígito de control GTIN."""
from __future__ import annotations

from ...i18n import tr
from ..isrc import isrc_problem
from ..redbook import MAX_TRACKS, MIN_TRACK_FRAMES, OVERBURN_BLOCK_FRAMES, OVERBURN_WARN_FRAMES
from ..validators import gtin_ok


def catalog_to_ean13(digits: str) -> str:
    """UPC-A (12 dígitos) -> EAN-13 (antepone un '0'). Un EAN-13 ya se devuelve igual."""
    return digits.zfill(13) if len(digits) == 12 else digits


def latin1_problem(label: str, text: str) -> str | None:
    """Mismo idioma que validators.problem() para el chequeo de ASCII, pero en Latin-1
    (CD-Text/Red Book no admite UTF-8)."""
    try:
        text.encode("latin-1")
    except UnicodeEncodeError as exc:
        bad = text[exc.start:exc.end]
        return tr("%s contains characters that cannot be written as CD-Text (Latin-1): %r") \
            % (label, bad)
    return None


def overburn_status(total_frames: int) -> str:
    if total_frames > OVERBURN_BLOCK_FRAMES:
        return "block"
    if total_frames > OVERBURN_WARN_FRAMES:
        return "warn"
    return "ok"


def validate_project(project) -> list[str]:
    """Todas las violaciones encontradas, para poder mostrarlas de una vez."""
    errors: list[str] = []
    n = len(project.tracks)
    if n == 0:
        errors.append(tr("There are no tracks to build a master from."))
        return errors
    if n > MAX_TRACKS:
        errors.append(tr("A disc can have at most %d tracks (it has %d).") % (MAX_TRACKS, n))

    if project.catalog:
        catalog = catalog_to_ean13(project.catalog)
        if not gtin_ok(catalog):
            errors.append(tr("CATALOG (%s) is not a valid UPC/EAN: the check digit is wrong.")
                          % project.catalog)

    for label, text in ((tr("Album title"), project.album_title),
                        (tr("Album performer"), project.performer),
                        (tr("Songwriter"), project.songwriter)):
        problem = latin1_problem(label, text)
        if problem:
            errors.append(problem)

    for t in project.tracks:
        if t.isrc:
            problem = isrc_problem(t.isrc)
            if problem:
                errors.append(tr("Track %d: invalid ISRC (%s): %s") % (t.number, t.isrc, problem))
        for label, text in ((tr("title"), t.title), (tr("performer"), t.performer),
                            (tr("songwriter"), t.songwriter)):
            problem = latin1_problem(tr("Track %d %s") % (t.number, label), text)
            if problem:
                errors.append(problem)

    return errors


def validate_lengths(tracks: list) -> list[str]:
    """Longitudes de pista, una vez conocidas (tras sources.open_source + layout_tracks).

    Se mide la parte audible (de INDEX 01 al final), sin contar la pausa de
    la propia pista."""
    errors = []
    for t in tracks:
        audible = t.end_frame - t.index01_frame
        if audible < MIN_TRACK_FRAMES:
            errors.append(tr("Track %d is too short (%.1f s, minimum 4 s).")
                          % (t.number, audible / 75.0))
    return errors
