"""El Creador: construye la imagen máster BIN/CUE de un BinCueProject.

Escribe primero en archivos .tmp hermanos, y los va renombrando a su nombre
final en un orden fijo con el .cue el último (el .cue es la marca de
"exportación completa": todo lector, incluido el nuestro, lo busca primero).
Al final se vuelve a leer con el lector estricto (reader.read_strict) como
autocomprobación sin sesgo de confirmación: una lectura nueva desde disco,
no una comparación con lo que ya se tiene en memoria. Ver docs/bin_cue_spec.md.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Callable

from ...i18n import tr
from . import cdtext as cdtext_module
from . import cue as cue_module
from . import pq_sheet
from . import rules
from . import sources as sources_module
from .errors import BinCueError
from .model import layout_tracks
from .reader import read_strict
from ..redbook import BYTES_PER_FRAME


@dataclass
class WriteResult:
    ok: bool
    bin_path: str = ""
    cue_path: str = ""
    checksum_path: str = ""
    pq_sheet_path: str = ""
    message: str = ""
    warnings: list = field(default_factory=list)
    needs_overburn_confirm: bool = False
    padding_log: dict = field(default_factory=dict)   # número de pista -> bytes de padding
    bin_md5: str = ""
    cue_md5: str = ""
    overburn: str = "ok"
    project: object = None   # el BinCueProject ya con start/index01/end calculados (layout_tracks)
    cdtext_path: str = ""   # vacío si no había nada que codificar o no cupo en un bloque
    cdtext_packs: int = 0


def _padded_length(raw_length: int) -> int:
    remainder = raw_length % BYTES_PER_FRAME
    return raw_length if remainder == 0 else raw_length + (BYTES_PER_FRAME - remainder)


def _cleanup(paths: list) -> None:
    for p in paths:
        try:
            if p and os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def write_master(project, dest_dir: str, project_name: str, *, confirmed_overburn: bool = False,
                 on_progress: Callable[[int, int], None] | None = None) -> WriteResult:
    on_progress = on_progress or (lambda done, total: None)

    if not project_name or os.path.basename(project_name) != project_name:
        return WriteResult(ok=False, message=tr("Invalid project name."))

    errors = rules.validate_project(project)
    if errors:
        return WriteResult(ok=False, message="; ".join(errors))

    audio = {}
    for t in project.tracks:
        try:
            audio[t.number] = sources_module.open_source(t.source_path)
        except sources_module.SourceFormatError as exc:
            return WriteResult(ok=False, message=str(exc))

    lengths_frames = {n: _padded_length(a.data_length) // BYTES_PER_FRAME for n, a in audio.items()}
    layout_tracks(project.tracks, lengths_frames)

    length_errors = rules.validate_lengths(project.tracks)
    if length_errors:
        return WriteResult(ok=False, message="; ".join(length_errors))

    total_frames = project.tracks[-1].end_frame if project.tracks else 0
    status = rules.overburn_status(total_frames)
    if status == "block":
        return WriteResult(ok=False, message=tr(
            "The disc is too long (%s): it cannot be represented as MM:SS:FF.")
            % _frames_text(total_frames))
    if status == "warn" and not confirmed_overburn:
        return WriteResult(ok=False, needs_overburn_confirm=True, warnings=[tr(
            "The disc exceeds 79:59:74 (overburn): many plants reject masters over 80 "
            "minutes. Continue anyway?")])

    if os.path.isdir(dest_dir) and os.listdir(dest_dir):
        return WriteResult(ok=False, message=tr("%s is not empty.") % dest_dir)
    os.makedirs(dest_dir, exist_ok=True)

    bin_name, cue_name = project_name + ".bin", project_name + ".cue"
    pq_name = project_name + "_PQ_Sheet.txt"
    cdt_name = project_name + ".cdt"
    bin_tmp = os.path.join(dest_dir, bin_name + ".tmp")
    cue_tmp = os.path.join(dest_dir, cue_name + ".tmp")
    checksum_tmp = os.path.join(dest_dir, "CHECKSUM.MD5.tmp")
    pq_tmp = os.path.join(dest_dir, pq_name + ".tmp")
    cdt_tmp = os.path.join(dest_dir, cdt_name + ".tmp")
    final_bin = os.path.join(dest_dir, bin_name)
    final_cue = os.path.join(dest_dir, cue_name)
    final_checksum = os.path.join(dest_dir, "CHECKSUM.MD5")
    final_pq = os.path.join(dest_dir, pq_name)
    final_cdt = os.path.join(dest_dir, cdt_name)

    total_bytes = sum(t.pause_frames * BYTES_PER_FRAME + lengths_frames[t.number] * BYTES_PER_FRAME
                      for t in project.tracks)
    padding_log: dict = {}
    cdtext_result = cdtext_module.build_cdtext(project)
    cdtext_warnings = [cdtext_result.warning] if cdtext_result.warning else []
    cdtext_pack_count = len(cdtext_result.packs) // 18 if cdtext_result.packs else 0

    try:
        bin_md5 = _write_bin(bin_tmp, project.tracks, audio, padding_log, on_progress, total_bytes)
        cdt_md5 = ""
        if cdtext_result.packs is not None:
            with open(cdt_tmp, "wb") as f:
                f.write(cdtext_result.packs)
            cdt_md5 = hashlib.md5(cdtext_result.packs).hexdigest()
        cue_text = cue_module.serialize_cue(project, bin_name, bin_md5,
                                            cdt_name if cdtext_result.packs is not None else "")
        with open(cue_tmp, "wb") as f:
            f.write(cue_text.encode("latin-1"))
        cue_md5 = hashlib.md5(cue_text.encode("latin-1")).hexdigest()
        checksum_lines = "%s *%s\r\n%s *%s\r\n" % (bin_md5, bin_name, cue_md5, cue_name)
        if cdt_md5:
            checksum_lines += "%s *%s\r\n" % (cdt_md5, cdt_name)
        with open(checksum_tmp, "wb") as f:
            f.write(checksum_lines.encode("ascii"))
        pq_text = pq_sheet.render_pq_sheet(project, bin_md5, cue_md5, padding_log, status,
                                           cdtext_packs=cdtext_pack_count)
        with open(pq_tmp, "w", encoding="utf-8") as f:
            f.write(pq_text)
    except OSError as exc:
        _cleanup([bin_tmp, cue_tmp, checksum_tmp, pq_tmp, cdt_tmp])
        return WriteResult(ok=False, message=str(exc))

    os.replace(bin_tmp, final_bin)
    os.replace(checksum_tmp, final_checksum)
    os.replace(pq_tmp, final_pq)
    if cdtext_result.packs is not None:
        os.replace(cdt_tmp, final_cdt)
    os.replace(cue_tmp, final_cue)

    try:
        read_strict(final_cue, allow_unverified=False)
    except BinCueError as exc:
        _cleanup([final_bin, final_cue, final_checksum, final_pq, final_cdt])
        return WriteResult(ok=False, message=tr("Internal error: the export did not pass its "
                                                 "own round-trip check (%s).") % exc)

    warn = ([tr("The disc exceeds 79:59:74 (overburn).")] if status == "warn" else []) + cdtext_warnings
    return WriteResult(ok=True, bin_path=final_bin, cue_path=final_cue,
                      checksum_path=final_checksum, pq_sheet_path=final_pq,
                      padding_log=padding_log, warnings=warn,
                      bin_md5=bin_md5, cue_md5=cue_md5, overburn=status, project=project,
                      cdtext_path=final_cdt if cdtext_result.packs is not None else "",
                      cdtext_packs=cdtext_pack_count)


def _frames_text(frames: int) -> str:
    from ..redbook import frame_to_mmssff
    return frame_to_mmssff(frames)


def _write_bin(bin_tmp: str, tracks: list, audio: dict, padding_log: dict,
              on_progress: Callable[[int, int], None], total_bytes: int) -> str:
    md5 = hashlib.md5()
    done = 0
    with open(bin_tmp, "wb") as out:
        for t in tracks:
            pause_bytes = t.pause_frames * BYTES_PER_FRAME
            remaining = pause_bytes
            while remaining > 0:
                block = b"\x00" * min(remaining, 1024 * 1024)
                out.write(block)
                md5.update(block)
                remaining -= len(block)
                done += len(block)
                on_progress(done, total_bytes)
            a = audio[t.number]
            written = 0
            for block in a.stream():
                out.write(block)
                md5.update(block)
                written += len(block)
                done += len(block)
                on_progress(done, total_bytes)
            pad = BYTES_PER_FRAME - (written % BYTES_PER_FRAME) if written % BYTES_PER_FRAME else 0
            padding_log[t.number] = pad
            if pad:
                block = b"\x00" * pad
                out.write(block)
                md5.update(block)
                done += pad
                on_progress(done, total_bytes)
        out.flush()
        os.fsync(out.fileno())
    return md5.hexdigest()
