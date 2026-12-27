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


def _windows_attrs(path, attrs):
    import ctypes

    assert ctypes.windll.kernel32.SetFileAttributesW(str(path), attrs)


def test_lists_every_kind_of_subfolder(app, tmp_path):
    """morgan saw only one subfolder in a folder that has many (Windows, under OneDrive)."""
    expected = set()
    for i in range(150):
        (tmp_path / f"flight {i:03d}").mkdir()
        expected.add(f"flight {i:03d}")
    for name in ("2026.12.01 field", "logs.bin", "Ünïcode flüge", "x" * 80):
        (tmp_path / name).mkdir()
        expected.add(name)
    if os.name == "nt":
        import subprocess

        for name, attrs in (("readonly", 0x1), ("system", 0x4), ("readonly+system", 0x5)):
            (tmp_path / name).mkdir()
            _windows_attrs(tmp_path / name, attrs)
            expected.add(name)
        # A folder with a custom look, as Explorer and OneDrive make them.
        custom = tmp_path / "custom icon"
        custom.mkdir()
        (custom / "desktop.ini").write_text("[.ShellClassInfo]\nIconResource=C:\\Windows\\System32\\shell32.dll,4\n")
        _windows_attrs(custom / "desktop.ini", 0x6)
        _windows_attrs(custom, 0x1)
        expected.add("custom icon")
        (tmp_path / "junction target").mkdir()
        expected.add("junction target")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(tmp_path / "junction"), str(tmp_path / "junction target")],
                       check=True, capture_output=True)
        expected.add("junction")

    dialog = make_folder_dialog(None, "Pick", str(tmp_path))
    view = dialog.findChild(QtWidgets.QListView, "listView")
    dialog.show()
    deadline = time.monotonic() + 20
    while len(_names(view)) < len(expected) and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)
    shown = set(_names(view))
    dialog.close()
    print("filter:", dialog.filter(), "shown:", len(shown), "expected:", len(expected))
    assert not expected - shown, f"missing: {sorted(expected - shown)}"


def test_sidebar_has_onedrive_and_documents(app, tmp_path, monkeypatch):
    from PySide6.QtCore import QStandardPaths

    from aircraft_log_manager.ui.folder_picker import sidebar_places

    onedrive = tmp_path / "OneDrive"
    onedrive.mkdir()
    monkeypatch.setenv("OneDrive", str(onedrive))
    dialog = make_folder_dialog(None, "Pick", str(tmp_path))
    sidebar = [u.toLocalFile() for u in dialog.sidebarUrls()]
    assert os.path.normcase(str(onedrive)) in [os.path.normcase(os.path.normpath(p)) for p in sidebar if p]
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    if os.path.isdir(docs):
        assert any(os.path.samefile(p, docs) for p in sidebar_places())
    dialog.close()


def test_opens_documents_when_no_folder_remembered(app):
    from aircraft_log_manager.ui.folder_picker import default_start_folder

    dialog = make_folder_dialog(None, "Pick", "")
    assert os.path.samefile(dialog.directory().absolutePath(), default_start_folder())
    dialog.close()


def test_skips_the_local_documents_folder_when_onedrive_has_the_real_one(app, tmp_path, monkeypatch):
    from aircraft_log_manager.ui import folder_picker

    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    real = tmp_path / "OneDrive" / "Documents"
    real.mkdir(parents=True)
    monkeypatch.setattr(folder_picker.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(folder_picker, "default_start_folder", lambda: str(real))
    dialog = make_folder_dialog(None, "Pick", str(home / "Documents"))
    assert os.path.samefile(dialog.directory().absolutePath(), real)
    dialog.close()


def test_add_with_nothing_selected_does_not_add_the_open_folder(app, log_dir):
    dialog, view = _open(app, log_dir)
    accepted = _pick(app, dialog, view, set())
    assert accepted == []
    assert dialog.isVisible()
    dialog.close()


def _bytes_read():
    """Bytes this process has read from files so far."""
    if os.name != "nt":
        with open("/proc/self/io") as fh:
            return int(fh.readline().split()[1])
    import ctypes

    counters = (ctypes.c_uint64 * 6)()  # IO_COUNTERS; the fourth is ReadTransferCount
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    assert kernel32.GetProcessIoCounters(ctypes.c_void_p(kernel32.GetCurrentProcess()), counters)
    return counters[3]


def _bytes_read_by_browsing(app, folder, dialog, count):
    view = dialog.findChild(QtWidgets.QListView, "listView")
    before = _bytes_read()
    dialog.show()
    deadline = time.monotonic() + 20
    while len(_names(view)) < count and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert len(_names(view)) == count
    dialog.close()
    return _bytes_read() - before


def test_browsing_does_not_read_files(app, tmp_path):
    """Reading a file makes OneDrive download it, so only folders the user adds may be read."""
    for i in range(100):
        for ext in ("bin", "tlog", "ulg"):
            (tmp_path / f"{i}.{ext}").write_bytes(os.urandom(20_000))
    ours = _bytes_read_by_browsing(app, tmp_path, make_folder_dialog(None, "Pick", str(tmp_path)), 300)

    # Qt's own dialog reads 16 KB of each file. If it stops doing that, this test no longer proves anything.
    plain = QtWidgets.QFileDialog(None, "Pick", str(tmp_path))
    plain.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
    qts = _bytes_read_by_browsing(app, tmp_path, plain, 300)
    print("bytes read: ours", ours, "Qt's", qts)
    assert qts > 3_000_000
    assert ours < 500_000


def test_shows_type_from_the_name(app, log_dir):
    dialog, _ = _open(app, log_dir)
    model = dialog.findChild(QtWidgets.QFileSystemModel)
    types = {name: model.type(model.index(str(log_dir / name))) for name in ("flight_a", "gcs.tlog", "00000001.BIN")}
    assert types == {"flight_a": "File folder", "gcs.tlog": "TLOG file", "00000001.BIN": "BIN file"}
    dialog.close()
