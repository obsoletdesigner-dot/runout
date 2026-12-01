"""Pestaña de lectura de DDP: ver las pistas de un disco y extraerlas como WAV."""
from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QTableView, QVBoxLayout, QWidget)

from ..core.ddp import DdpImage, read_ddp_image
from ..core.ddp.extract import extract_track_wav, suggested_filename
from ..core.ddp.model import frame_to_mmssff
from ..core.ddp.reader import DdpError
from ..i18n import N_, tr, tr_n


class Col:
    TRACK, TITLE, ISRC, START, DURATION, PAUSE = range(6)
    HEADERS = ["#", N_("Title"), "ISRC", N_("Start"), N_("Duration"), N_("Pause")]


class DdpTrackTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.image: DdpImage | None = None

    def set_image(self, image: DdpImage | None) -> None:
        self.beginResetModel()
        self.image = image
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid() or self.image is None:
            return 0
        return len(self.image.tracks)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(Col.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(Col.HEADERS[section])
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role != Qt.DisplayRole or self.image is None:
            return None
        t = self.image.tracks[index.row()]
        col = index.column()
        if col == Col.TRACK:
            return t.number
        if col == Col.TITLE:
            return t.title or "–"
        if col == Col.ISRC:
            return t.isrc or "–"
        if col == Col.START:
            return frame_to_mmssff(t.start_frame)
        if col == Col.DURATION:
            return frame_to_mmssff(t.length_frames)
        if col == Col.PAUSE:
            return frame_to_mmssff(t.pause_frames) if t.pause_frames else "–"
        return None

    def flags(self, index):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable


class DdpExtractWorker(QObject):
    progress = Signal(int, int)             # hechos, total
    track_done = Signal(int, bool, str)      # número de pista, ok, mensaje
    finished = Signal()

    def __init__(self, image: DdpImage, dest_dir: str):
        super().__init__()
        self.image = image
        self.dest_dir = dest_dir
        self._cancel = False

    def cancel(self):
        self._cancel = True

    @Slot()
    def run(self):
        tracks = self.image.tracks
        for done, track in enumerate(tracks, start=1):
            if self._cancel:
                break
            dest = os.path.join(self.dest_dir, suggested_filename(track))
            try:
                extract_track_wav(self.image, track, dest)
                self.track_done.emit(track.number, True, dest)
            except Exception as exc:
                self.track_done.emit(track.number, False, str(exc))
            self.progress.emit(done, len(tracks))
        self.finished.emit()


class DdpPanel(QWidget):
    imported = Signal(list)   # rutas de los WAV creados, listas para cargar en la pestaña Pistas

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image: DdpImage | None = None
        self._thread: QThread | None = None
        self._worker: DdpExtractWorker | None = None

        self.path_label = QLabel(tr("No DDP folder open."))
        self.path_label.setObjectName("muted")

        top = QHBoxLayout()
        top.addWidget(self.path_label, 1)

        self.trademark_note = QLabel(tr(
            "DDP is a registered trademark of Doug Carson & Associates (DCA). This is an "
            "independent implementation, not affiliated with or certified by DCA."))
        self.trademark_note.setObjectName("muted")
        self.trademark_note.setWordWrap(True)

        self.info_label = QLabel("")
        self.info_label.setObjectName("muted")

        self.model = DdpTrackTableModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionMode(QTableView.NoSelection)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        h = self.table.horizontalHeader()
        h.setStretchLastSection(False)
        for col, width in ((Col.TRACK, 44), (Col.ISRC, 130), (Col.START, 90),
                           (Col.DURATION, 90), (Col.PAUSE, 80)):
            h.setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, width)
        h.setSectionResizeMode(Col.TITLE, QHeaderView.Stretch)

        self.extract_btn = QPushButton(tr("Import tracks"))
        self.extract_btn.setToolTip(tr("Creates a WAV per track (with its title, ISRC and album "
                                       "already set) and loads them in the Tracks tab to add more "
                                       "metadata before saving."))
        self.extract_btn.setObjectName("primary")
        self.extract_btn.setEnabled(False)
        self.extract_btn.clicked.connect(self.extract_dialog)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(180)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.progress)
        bottom.addWidget(self.extract_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.trademark_note)
        layout.addWidget(self.info_label)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)

    def is_extracting(self) -> bool:
        return self._thread is not None

    # --- abrir ---------------------------------------------------------------
    def open_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Open DDP folder"))
        if folder:
            self.open_folder(folder)

    def open_folder(self, folder: str) -> None:
        try:
            image = read_ddp_image(folder)
        except DdpError as exc:
            QMessageBox.warning(self, tr("Open DDP folder"), str(exc))
            return
        self.image = image
        self.model.set_image(image)
        self.path_label.setText(image.path)
        self.path_label.setObjectName("")
        self.path_label.style().unpolish(self.path_label)
        self.path_label.style().polish(self.path_label)
        bits = []
        if image.album_title:
            title = image.album_title
            if image.performer:
                title += " — " + image.performer
            bits.append(title)
        if image.ddp_version:
            bits.append(image.ddp_version)
        if image.tool:
            bits.append(tr("created with %s") % image.tool)
        bits.append(tr_n("%d track", "%d tracks", len(image.tracks)) % len(image.tracks))
        self.info_label.setText(" · ".join(bits))
        self.extract_btn.setEnabled(bool(image.tracks) and self._thread is None)
        if image.warnings:
            QMessageBox.warning(self, tr("Open DDP folder"), "\n".join(image.warnings))

    # --- importar ---------------------------------------------------------------
    def extract_dialog(self) -> None:
        if self.image is None:
            return
        dest = QFileDialog.getExistingDirectory(self, tr("Import tracks"))
        if not dest:
            return
        self.extract_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, len(self.image.tracks))
        self._bad: list[str] = []
        self._good: list[str] = []
        self._worker = DdpExtractWorker(self.image, dest)
        self._thread = QThread(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.track_done.connect(self._on_track_done)
        self._worker.progress.connect(lambda done, total: self.progress.setValue(done))
        self._worker.finished.connect(self._on_extract_finished)
        self._worker.finished.connect(self._thread.quit)
        self._thread.start()

    def _on_track_done(self, number: int, ok: bool, message: str) -> None:
        if ok:
            self._good.append(message)       # `message` es la ruta del WAV creado
        else:
            self._bad.append(tr("Track %d: %s") % (number, message))

    def _on_extract_finished(self) -> None:
        self._thread = None
        self._worker = None
        self.progress.setVisible(False)
        self.extract_btn.setEnabled(bool(self.image and self.image.tracks))
        if self._bad:
            QMessageBox.warning(self, tr("Import tracks"), "\n".join(self._bad))
        if self._good:
            self.imported.emit(self._good)
