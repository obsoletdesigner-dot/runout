"""Pestaña del creador BIN/CUE: toma las pistas ya cargadas en la pestaña
Pistas (en su mismo orden), deja ajustar pausa y flag DCP por pista, y
exporta el máster. El catálogo/álbum/intérprete/compositor se muestran de
solo lectura: se editan en la pestaña Pistas, la única fuente de verdad.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QTableView, QVBoxLayout,
                               QWidget)

from ..core.bincue import rules
from ..core.bincue import sources as sources_module
from ..core.bincue.legal import DISCLAIMER
from ..core.bincue.model import BinCueProject, DEFAULT_PAUSE_FRAMES
from ..core.bincue.writer import WriteResult, write_master
from ..core.redbook import BYTES_PER_FRAME, FRAMES_PER_SEC, frame_to_mmssff
from ..i18n import N_, tr
from . import theme


class Col:
    TRACK, TITLE, PERFORMER, ISRC, DURATION, PAUSE, DCP = range(7)
    HEADERS = ["#", N_("Title"), N_("Performer"), "ISRC", N_("Duration"), N_("Pause (s)"), "DCP"]


class BinCueTrackTableModel(QAbstractTableModel):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: list = []
        self._pauses: dict[str, int] = {}      # ruta -> frames de pausa pedidos
        self._flags: dict[str, frozenset] = {}
        self._audio: dict[str, object] = {}    # ruta -> sources.SourceAudio, o la excepción

    def set_entries(self, entries: list) -> None:
        self.beginResetModel()
        self.entries = entries
        for i, e in enumerate(entries):
            if e.path not in self._pauses:
                self._pauses[e.path] = 0 if i == 0 else DEFAULT_PAUSE_FRAMES
            self._flags.setdefault(e.path, frozenset())
            try:
                self._audio[e.path] = sources_module.open_source(e.path)
            except Exception as exc:   # cualquier fallo se muestra en la fila, no rompe el panel
                self._audio[e.path] = exc
        self.endResetModel()
        self.changed.emit()

    def build_project(self) -> BinCueProject:
        pauses = {i: self._pauses[e.path] for i, e in enumerate(self.entries)}
        flags = {i: self._flags[e.path] for i, e in enumerate(self.entries)}
        return BinCueProject.from_entries(self.entries, pauses, flags)

    # --- Qt ----------------------------------------------------------------------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(Col.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(Col.HEADERS[section])
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == Col.PAUSE:
            f |= Qt.ItemIsEditable
        if index.column() == Col.DCP:
            f |= Qt.ItemIsUserCheckable
        return f

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        e = self.entries[index.row()]
        col = index.column()
        audio = self._audio.get(e.path)
        if role in (Qt.DisplayRole, Qt.EditRole):
            if col == Col.TRACK:
                return index.row() + 1
            if col == Col.TITLE:
                return e.pending.title or os.path.basename(e.path)
            if col == Col.PERFORMER:
                return e.pending.get("artist") or e.pending.get("album_artist")
            if col == Col.ISRC:
                return e.pending.isrc
            if col == Col.DURATION:
                if isinstance(audio, Exception) or audio is None:
                    return "–"
                return frame_to_mmssff(audio.data_length // BYTES_PER_FRAME)
            if col == Col.PAUSE:
                return "%.1f" % (self._pauses.get(e.path, 0) / FRAMES_PER_SEC)
            return None
        if role == Qt.CheckStateRole and col == Col.DCP:
            return Qt.Checked if "DCP" in self._flags.get(e.path, ()) else Qt.Unchecked
        if role == Qt.ToolTipRole and col == Col.DURATION and isinstance(audio, Exception):
            return str(audio)
        if role == Qt.TextAlignmentRole and col in (Col.TRACK, Col.DURATION, Col.PAUSE, Col.DCP):
            return Qt.AlignCenter
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid():
            return False
        e = self.entries[index.row()]
        col = index.column()
        if role == Qt.EditRole and col == Col.PAUSE:
            try:
                seconds = float(str(value).replace(",", "."))
            except ValueError:
                return False
            self._pauses[e.path] = max(0, round(seconds * FRAMES_PER_SEC))
        elif role == Qt.CheckStateRole and col == Col.DCP:
            current = set(self._flags.get(e.path, ()))
            current.add("DCP") if value == Qt.Checked else current.discard("DCP")
            self._flags[e.path] = frozenset(current)
        else:
            return False
        self.dataChanged.emit(index, index)
        self.changed.emit()
        return True


class BinCueExportWorker(QObject):
    progress = Signal(int, int)      # bytes hechos, bytes totales
    finished = Signal(object)        # WriteResult

    def __init__(self, project, dest_dir: str, project_name: str, confirmed_overburn: bool):
        super().__init__()
        self.project = project
        self.dest_dir = dest_dir
        self.project_name = project_name
        self.confirmed_overburn = confirmed_overburn

    @Slot()
    def run(self):
        result = write_master(self.project, self.dest_dir, self.project_name,
                              confirmed_overburn=self.confirmed_overburn,
                              on_progress=self.progress.emit)
        self.finished.emit(result)


class BinCuePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread: QThread | None = None
        self._worker: BinCueExportWorker | None = None
        self._dest_dir = ""

        self.disc_label = QLabel("")
        self.disc_label.setObjectName("muted")
        self.disc_label.setWordWrap(True)

        self.status_label = QLabel(tr("Load tracks in the Tracks tab first."))
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)

        self.model = BinCueTrackTableModel(self)
        self.model.changed.connect(self._refresh_validation)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableView.DoubleClicked | QTableView.EditKeyPressed)
        self.table.verticalHeader().setVisible(False)
        h = self.table.horizontalHeader()
        h.setStretchLastSection(False)
        for col, width in ((Col.TRACK, 36), (Col.ISRC, 120), (Col.DURATION, 90),
                           (Col.PAUSE, 80), (Col.DCP, 48)):
            h.setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, width)
        h.setSectionResizeMode(Col.TITLE, QHeaderView.Stretch)
        h.setSectionResizeMode(Col.PERFORMER, QHeaderView.Stretch)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("Project name"))
        self.name_edit.textChanged.connect(self._update_create_enabled)
        self.dest_label = QLabel(tr("No destination chosen."))
        self.dest_label.setObjectName("muted")
        dest_btn = QPushButton(tr("Choose destination"))
        dest_btn.clicked.connect(self._choose_destination)

        self.create_btn = QPushButton(tr("Create master"))
        self.create_btn.setObjectName("primary")
        self.create_btn.setEnabled(False)
        self.create_btn.clicked.connect(self._create_master)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(180)

        form = QHBoxLayout()
        form.addWidget(self.name_edit)
        form.addWidget(dest_btn)
        form.addWidget(self.dest_label, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.progress)
        bottom.addWidget(self.create_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(self.disc_label)
        layout.addWidget(self.status_label)
        layout.addWidget(self.table, 1)
        layout.addLayout(form)
        layout.addLayout(bottom)

    def is_exporting(self) -> bool:
        return self._thread is not None

    # --- datos ---------------------------------------------------------------
    def set_entries(self, entries: list) -> None:
        self.model.set_entries(entries)
        self._refresh_validation()

    def _refresh_validation(self) -> None:
        project = self.model.build_project()
        self._update_disc_label(project)
        if not self.model.entries:
            self.status_label.setText(tr("Load tracks in the Tracks tab first."))
            self.status_label.setStyleSheet("color: %s;" % theme.current().muted)
        else:
            errors = rules.validate_project(project)
            if errors:
                self.status_label.setText("✘ " + "\n✘ ".join(errors))
                self.status_label.setStyleSheet("color: %s;" % theme.current().red)
            else:
                self.status_label.setText(tr("Ready to export (%d tracks).") % len(project.tracks))
                self.status_label.setStyleSheet("color: %s;" % theme.current().green)
        self._update_create_enabled()

    def _update_disc_label(self, project: BinCueProject) -> None:
        if not self.model.entries:
            self.disc_label.setText("")
            return
        bits = [project.album_title or tr("(no common album title)"),
               project.performer or tr("(no common performer)")]
        if project.catalog:
            bits.append("CATALOG %s" % project.catalog)
        self.disc_label.setText(" · ".join(bits))

    def _update_create_enabled(self, *args) -> None:
        self.create_btn.setEnabled(bool(self.model.entries) and bool(self._dest_dir)
                                   and bool(self.name_edit.text().strip())
                                   and self._thread is None)

    # --- destino ---------------------------------------------------------------
    def _choose_destination(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Choose destination"))
        if folder:
            self._dest_dir = folder
            self.dest_label.setText(folder)
            self._update_create_enabled()

    # --- exportar ---------------------------------------------------------------
    def _create_master(self) -> None:
        project = self.model.build_project()
        errors = rules.validate_project(project)
        if errors:
            QMessageBox.warning(self, tr("Create master"), "\n".join(errors))
            return
        if QMessageBox.warning(self, tr("Create master"), tr(DISCLAIMER),
                               QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Ok:
            return
        self._start_export(project, confirmed_overburn=False)

    def _start_export(self, project: BinCueProject, confirmed_overburn: bool) -> None:
        dest = os.path.join(self._dest_dir, self.name_edit.text().strip())
        self.create_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self._worker = BinCueExportWorker(project, dest, self.name_edit.text().strip(),
                                          confirmed_overburn)
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.finished.connect(self._thread.quit)
        self._thread.start()

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)

    def _on_finished(self, result: WriteResult) -> None:
        self._thread = None
        self._worker = None
        self.progress.setVisible(False)
        self._update_create_enabled()
        if result.needs_overburn_confirm:
            if QMessageBox.warning(self, tr("Create master"), "\n".join(result.warnings),
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                self._start_export(self.model.build_project(), confirmed_overburn=True)
            return
        if not result.ok:
            QMessageBox.warning(self, tr("Create master"), result.message)
            return
        pdf_warning = self._render_pdf(result)
        msg = tr("Master created and verified: %s") % result.cue_path
        if result.cdtext_path:
            msg += "\n" + tr("CD-Text included: %s") % result.cdtext_path
        if result.warnings:
            msg += "\n\n" + "\n".join(result.warnings)
        if pdf_warning:
            msg += "\n\n" + pdf_warning
        QMessageBox.information(self, tr("Create master"), msg)

    def _render_pdf(self, result: WriteResult) -> str:
        try:
            from .pq_sheet_pdf import render_pdf
            render_pdf(result.project, result)
        except Exception as exc:
            return tr("Could not create the PDF PQ sheet (the .bin/.cue/.txt are fine): %s") % exc
        return ""
