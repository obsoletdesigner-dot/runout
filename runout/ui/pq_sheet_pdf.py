"""Hoja PQ en PDF: lo mismo que core/bincue/pq_sheet.py (el .txt) pero
renderizado con Qt (QTextDocument + QPdfWriter), así que no añade ninguna
dependencia nueva (PySide6 ya es obligatoria). Vive aquí, en ui/, y no en
core/, para que core/ se mantenga sin Qt y comprobable sin pantalla; por lo
mismo, un fallo aquí nunca debe deshacer una exportación ya verificada
(ver BinCuePanel._render_pdf, que solo añade un aviso si esto falla).
"""
from __future__ import annotations

import html
import os

from PySide6.QtGui import QPageSize, QPdfWriter, QTextDocument

from ..core.bincue.legal import DISCLAIMER
from ..core.redbook import frame_to_mmssff
from ..i18n import tr


def render_pdf(project, result) -> str:
    """Escribe el PDF junto a los demás archivos del máster. Devuelve su ruta."""
    pdf_path = os.path.splitext(result.pq_sheet_path)[0] + ".pdf"
    doc = QTextDocument()
    doc.setHtml(_build_html(project, result))
    writer = QPdfWriter(pdf_path)
    writer.setPageSize(QPageSize(QPageSize.A4))
    doc.print_(writer)
    return pdf_path


def _build_html(project, result) -> str:
    rows = []
    for t in project.tracks:
        idx00 = frame_to_mmssff(t.start_frame) if t.pause_frames else "–"
        audible_frames = t.end_frame - t.index01_frame   # sectores de audio, sin la pausa
        rows.append(
            "<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td>%d</td><td>%d</td></tr>"
            % (t.number, html.escape(t.title or "–"), html.escape(t.isrc or "–"), idx00,
              frame_to_mmssff(t.index01_frame), frame_to_mmssff(t.length_frames), audible_frames,
              result.padding_log.get(t.number, 0)))
    disc_bits = [b for b in (project.performer,
                             ("CATALOG " + project.catalog) if project.catalog else "") if b]
    cdtext_line = (tr("CD-Text: %d packs") % result.cdtext_packs if result.cdtext_path
                  else tr("CD-Text: not included"))
    return """
    <style>td, th { white-space: nowrap; }</style>
    <h2>%s &mdash; PQ Sheet</h2>
    <p>MD5 (.bin): %s<br>MD5 (.cue): %s<br>%s</p>
    <p>%s</p>
    <table border="1" cellspacing="0" cellpadding="4">
    <tr><th>#</th><th>%s</th><th>ISRC</th><th>INDEX 00</th><th>INDEX 01</th><th>%s</th>
    <th>%s</th><th>%s</th></tr>
    %s
    </table>
    <p>%s</p>
    """ % (html.escape(project.album_title or ""), result.bin_md5, result.cue_md5,
          html.escape(cdtext_line), html.escape(" · ".join(disc_bits)), tr("Title"),
          tr("Duration"), tr("Sectors"), tr("Padding (bytes)"), "".join(rows),
          html.escape(tr(DISCLAIMER)))
