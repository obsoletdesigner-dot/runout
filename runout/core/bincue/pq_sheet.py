"""Hoja PQ en texto plano: informe legible para la planta de prensado.
Ver docs/bin_cue_spec.md, sección 5. La versión .pdf es cosa de la UI (no de
core/, que se mantiene sin Qt); ver runout/ui/pq_sheet_pdf.py.
"""
from __future__ import annotations

import datetime as _dt

from ... import APP_NAME, __version__
from ...i18n import tr
from .legal import DISCLAIMER
from ..redbook import frame_to_mmssff


def render_pq_sheet(project, bin_md5: str, cue_md5: str, padding_log: dict,
                    overburn: str, cdtext_packs: int = 0) -> str:
    lines = [
        "%s %s — PQ Sheet" % (APP_NAME, __version__),
        tr("Generated: %s") % _dt.datetime.now().isoformat(timespec="seconds"),
        "",
        "MD5 (.bin): %s" % bin_md5,
        "MD5 (.cue): %s" % cue_md5,
        tr("CD-Text: %d packs") % cdtext_packs if cdtext_packs
            else tr("CD-Text: not included"),
        "",
    ]
    if project.catalog:
        lines.append("CATALOG: %s" % project.catalog)
    if project.album_title:
        lines.append(tr("Album: %s") % project.album_title)
    if project.performer:
        lines.append(tr("Performer: %s") % project.performer)
    if project.songwriter:
        lines.append(tr("Songwriter: %s") % project.songwriter)
    lines.append("")
    header = ["#", tr("Title"), "ISRC", "INDEX 00", "INDEX 01", tr("Duration"),
              tr("Sectors"), tr("Padding (bytes)")]
    lines.append(" | ".join(header))
    for t in project.tracks:
        idx00 = frame_to_mmssff(t.start_frame) if t.pause_frames else "-"
        audible_frames = t.end_frame - t.index01_frame   # sectores de audio, sin la pausa
        row = [str(t.number), t.title or "-", t.isrc or "-", idx00,
              frame_to_mmssff(t.index01_frame), frame_to_mmssff(t.length_frames),
              str(audible_frames), str(padding_log.get(t.number, 0))]
        lines.append(" | ".join(row))
    lines.append("")
    if project.tracks:
        total_frames = project.tracks[-1].end_frame
        lines.append(tr("Total duration: %s") % frame_to_mmssff(total_frames))
    if overburn == "warn":
        lines.append(tr("WARNING: this disc exceeds 79:59:74 (overburn)."))
    lines.append("")
    lines.append(tr(DISCLAIMER))
    return "\n".join(lines) + "\n"
