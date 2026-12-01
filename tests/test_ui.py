"""Ventana principal sin pantalla (Qt offscreen) y con la configuración en un temporal."""
from __future__ import annotations

import os
import shutil
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QMimeData, QPointF, Qt, QSettings, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from runout.ui.main_window import MainWindow  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    # nunca tocar la configuración real del usuario: pytest gestiona y limpia esta carpeta
    settings_dir = str(tmp_path_factory.mktemp("settings"))
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, settings_dir)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, settings_dir)
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
    win = MainWindow()
    yield win
    win._thread = None
    win.deleteLater()


def _copy(tmp_path, name, dest_name):
    dest = tmp_path / dest_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(os.path.join(FIXTURES, name), dest)
    return str(dest)


def test_save_result_goes_to_its_own_track_after_rows_move(window, tmp_path):
    z = _copy(tmp_path, "sample.flac", "z.flac")
    window.model.add_paths([z])
    entry_z = window.model.entries[0]

    # empieza un guardado de z…
    window._job_entries = [entry_z]
    window._export_mode = True
    # …y entra otra pista que se ordena delante, así que z pasa a la fila 1
    a = _copy(tmp_path, "sample.flac", "a.flac")
    window.model.add_paths([a])
    assert window.model.entries[1] is entry_z

    dest = _copy(tmp_path, "sample.flac", "tagged/z.flac")
    window._on_track_done(0, True, "ok", dest, [])

    assert entry_z.path == dest
    entry_a = window.model.entries[0]
    assert entry_a.path == os.path.abspath(a)
    assert entry_a.result_ok is None


def test_drop_is_ignored_while_saving(window, tmp_path):
    a = _copy(tmp_path, "sample.flac", "a.flac")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(a)])
    ev = QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)

    window._thread = object()           # simula un guardado en marcha
    window.dropEvent(ev)
    assert window.model.entries == []

    window._thread = None
    window.dropEvent(ev)
    assert len(window.model.entries) == 1


def test_save_summary_counts_only_this_batch(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)
    a = _copy(tmp_path, "sample.flac", "a.flac")
    b = _copy(tmp_path, "sample.flac", "b.flac")
    window.model.add_paths([a, b])
    first, second = window.model.entries
    first.result_ok = True                 # guardada en un lote anterior

    window._job_entries = [second]
    window._batch_ok = window._batch_bad = 0
    window._export_mode = False
    window._on_track_done(0, True, "ok", second.path, [])
    window._on_save_finished()
    assert window.statusBar().currentMessage().startswith("1 ")


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="los permisos POSIX no impiden leer a root ni funcionan igual en Windows")
def test_unreadable_folder_is_skipped(window, tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    ok = _copy(tmp_path, "sample.flac", "a.flac")
    locked.chmod(0)
    try:
        window.add_paths([str(locked), ok])
    finally:
        locked.chmod(0o755)
    assert [e.path for e in window.model.entries] == [os.path.abspath(ok)]
    assert "locked" in window.log.toPlainText()


def test_last_folder_is_absolute_for_relative_paths(window, tmp_path, monkeypatch):
    _copy(tmp_path, "sample.flac", "a.flac")
    monkeypatch.chdir(tmp_path)
    window.add_paths(["a.flac"])
    assert window.settings.value("last_dir") == str(tmp_path)


def _make_wav(path: str, n_frames: int) -> None:
    import struct
    from runout.core.redbook import BYTES_PER_FRAME
    data = b"\x01\x00\xff\x00" * (n_frames * BYTES_PER_FRAME // 4)
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, 44100, 44100 * 4, 4, 16)
    body = b"WAVE" + fmt + struct.pack("<4sI", b"data", len(data)) + data
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)


def test_bincue_tab_disables_track_actions_and_open_ddp(window):
    window.tabs.setCurrentIndex(2)
    for key in window._track_actions:
        assert not window._actions[key].isEnabled()
    assert not window._actions["open_ddp"].isEnabled()
    window.tabs.setCurrentIndex(0)
    for key in window._track_actions:
        assert window._actions[key].isEnabled()


def test_drop_is_ignored_on_bincue_tab(window, tmp_path):
    a = _copy(tmp_path, "sample.flac", "a.flac")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(a)])
    ev = QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)

    window.tabs.setCurrentIndex(2)
    window.dropEvent(ev)
    assert window.model.entries == []


def test_close_blocked_while_ddp_or_bincue_exporting(window, monkeypatch):
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.Ok)
    monkeypatch.setattr(window.ddp_panel, "is_extracting", lambda: True)
    ev = QCloseEvent()
    window.closeEvent(ev)
    assert not ev.isAccepted()

    monkeypatch.setattr(window.ddp_panel, "is_extracting", lambda: False)
    monkeypatch.setattr(window.bincue_panel, "is_exporting", lambda: True)
    ev2 = QCloseEvent()
    window.closeEvent(ev2)
    assert not ev2.isAccepted()


def test_bincue_export_creates_a_pdf_and_tolerates_pdf_failure(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)

    wav = str(tmp_path / "01.wav")
    _make_wav(wav, 400)
    window.model.add_paths([wav])
    window.tabs.setCurrentIndex(2)

    panel = window.bincue_panel
    project = panel.model.build_project()
    dest_parent = str(tmp_path / "parent")
    os.makedirs(dest_parent)
    panel._dest_dir = dest_parent
    panel.name_edit.setText("album")
    panel._start_export(project, confirmed_overburn=False)

    import time
    deadline = time.time() + 10
    while panel.is_exporting() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    assert not panel.is_exporting()
    out = os.path.join(dest_parent, "album")
    assert os.path.isfile(os.path.join(out, "album_PQ_Sheet.pdf"))

    # ahora se simula que el renderizado del PDF falla: la exportación ya
    # verificada no debe deshacerse por eso
    out2_parent = str(tmp_path / "parent2")
    os.makedirs(out2_parent)
    panel._dest_dir = out2_parent
    import runout.ui.pq_sheet_pdf as pq_sheet_pdf
    monkeypatch.setattr(pq_sheet_pdf, "render_pdf",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no pdf")))
    panel._start_export(panel.model.build_project(), confirmed_overburn=False)
    deadline = time.time() + 10
    while panel.is_exporting() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    out2 = os.path.join(out2_parent, "album")
    assert os.path.isfile(os.path.join(out2, "album.bin"))
    assert os.path.isfile(os.path.join(out2, "album.cue"))
    assert not os.path.isfile(os.path.join(out2, "album_PQ_Sheet.pdf"))


def test_unexpected_errors_go_to_the_log(window, monkeypatch):
    from PySide6.QtCore import QTimer
    from runout.ui.errors import install_excepthook
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)   # se restaura al acabar
    install_excepthook(window)

    def broken_slot():
        raise RuntimeError("boom")
    QTimer.singleShot(0, broken_slot)                         # error dentro de un slot de Qt
    QApplication.processEvents()

    log = window.log.toPlainText()
    assert "RuntimeError: boom" in log and "broken_slot" in log
    assert not window.log_dock.isHidden()
