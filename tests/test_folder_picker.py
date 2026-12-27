import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QItemSelectionModel  # noqa: E402

from aircraft_log_manager.ui.folder_picker import make_folder_dialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def log_dir(tmp_path):
    for name in ("flight_a", "flight_b", "flight_c"):
        (tmp_path / name).mkdir()
    for name in ("00000001.BIN", "00000002.bin", "gcs.tlog", "px4.ulg", "notes.txt"):
        (tmp_path / name).write_bytes(b"")
    return tmp_path


def _open(app, folder):
    dialog = make_folder_dialog(None, "Pick", str(folder))
    view = dialog.findChild(QtWidgets.QListView, "listView")
    dialog.show()
    deadline = time.monotonic() + 10
    while view.model().rowCount(view.rootIndex()) < 7 and time.monotonic() < deadline:  # listing loads async
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    return dialog, view


def _names(view):
    model, root = view.model(), view.rootIndex()
    return [model.index(row, 0, root).data() for row in range(model.rowCount(root))]


def _pick(app, dialog, view, wanted):
    model, root = view.model(), view.rootIndex()
    for row in range(model.rowCount(root)):
        index = model.index(row, 0, root)
        if index.data() in wanted:
            view.selectionModel().select(
                index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
            )
    app.processEvents()
    accepted = []
    dialog.filesSelected.connect(accepted.extend)
    dialog.accept()  # what the "Add" button does
    app.processEvents()
    return accepted


def test_shows_log_files_as_well_as_folders(app, log_dir):
    dialog, view = _open(app, log_dir)
    assert view.selectionMode() == QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
    assert set(_names(view)) == {"flight_a", "flight_b", "flight_c", "00000001.BIN", "00000002.bin",
                                 "gcs.tlog", "px4.ulg"}
    dialog.close()


def test_can_select_several_folders(app, log_dir):
    dialog, view = _open(app, log_dir)
    accepted = _pick(app, dialog, view, {"flight_a", "flight_c"})
    assert {os.path.basename(p) for p in accepted} == {"flight_a", "flight_c"}


def test_can_select_only_log_files(app, log_dir):
    dialog, view = _open(app, log_dir)
    _pick(app, dialog, view, {"00000001.BIN", "gcs.tlog"})
    assert dialog.result() == QtWidgets.QDialog.DialogCode.Accepted
    assert {os.path.basename(p) for p in dialog.selectedFiles()} == {"00000001.BIN", "gcs.tlog"}


def test_can_mix_folders_and_files(app, log_dir):
    dialog, view = _open(app, log_dir)
    _pick(app, dialog, view, {"px4.ulg", "flight_b"})
    assert dialog.result() == QtWidgets.QDialog.DialogCode.Accepted
    assert {os.path.basename(p) for p in dialog.selectedFiles()} == {"px4.ulg", "flight_b"}
