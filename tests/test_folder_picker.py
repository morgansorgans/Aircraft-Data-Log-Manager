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


def test_can_select_several_folders(app, tmp_path):
    for name in ("flight_a", "flight_b", "flight_c"):
        (tmp_path / name).mkdir()
    (tmp_path / "not_a_folder.bin").write_bytes(b"")

    dialog = make_folder_dialog(None, "Pick", str(tmp_path))
    view = dialog.findChild(QtWidgets.QListView, "listView")
    assert view.selectionMode() == QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection

    dialog.show()
    model = view.model()
    deadline = time.monotonic() + 10
    while model.rowCount(view.rootIndex()) < 3 and time.monotonic() < deadline:  # listing loads async
        app.processEvents()
        time.sleep(0.01)
    root = view.rootIndex()
    wanted = {"flight_a", "flight_c"}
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
    assert {os.path.basename(p) for p in accepted} == wanted
