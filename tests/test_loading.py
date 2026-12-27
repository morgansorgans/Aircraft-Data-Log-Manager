import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtCore import QSettings, Signal  # noqa: E402

from aircraft_log_manager.models import LogInfo, LogType  # noqa: E402
from aircraft_log_manager.ui import main_window  # noqa: E402

SRC = Path(__file__).resolve().parent.parent / "src"


@pytest.fixture
def logs(tmp_path):
    folder = tmp_path / "logs"
    folder.mkdir()
    for i in range(40):
        (folder / f"{i:02d}.bin").write_bytes(b"x")
    return folder


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    monkeypatch.setattr(main_window, "MapView", _NoMap)
    monkeypatch.setattr(main_window, "cache_file", lambda: tmp_path / "cache" / "logs.db")
    w = main_window.MainWindow()
    w.read = []
    w.gate = threading.Event()  # reading a log blocks until this is set, like a slow download

    def parse(path):
        w.read.append(path)
        w.gate.wait(20)
        return LogInfo(path=path, log_type=LogType.DATAFLASH, vehicle="ArduCopter")

    monkeypatch.setattr(main_window, "parse_log", parse)
    yield w
    w.gate.set()
    w.close()
    w.pool.waitForDone(5000)
    w.deleteLater()
    app.processEvents()


class _NoMap(QtWidgets.QWidget):
    log_clicked = Signal(str)

    def __init__(self, _key):
        super().__init__()

    def set_logs(self, _logs):
        pass


def _until(condition):
    deadline = time.monotonic() + 15
    while not condition() and time.monotonic() < deadline:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    assert condition()


def test_loads_every_log_once(window, logs):
    window.gate.set()
    window.load_paths([logs])
    window.load_paths([logs])  # added again while the first search is still running
    _until(lambda: window._loading is None)
    assert len(window.model.logs) == 40
    assert window.stop_button.isHidden()
    window.load_paths([logs])
    _until(lambda: window._loading is None)
    assert len(window.model.logs) == 40
    assert "No new log files" in window.statusBar().currentMessage()


@pytest.mark.parametrize("how", ["stop_loading", "close"])
def test_stopping_reads_no_more_logs(window, logs, how):
    window.load_paths([logs])
    _until(lambda: window.read)
    assert not window.stop_button.isHidden()
    getattr(window, how)()
    window.gate.set()
    assert window.pool.waitForDone(5000)
    QtWidgets.QApplication.processEvents()
    assert len(window.read) <= window.pool.maxThreadCount()
    assert window.model.logs == []
    assert window.stop_button.isHidden()


def test_can_load_again_after_stopping(window, logs):
    window.load_paths([logs])
    _until(lambda: window.read)
    window.stop_loading()
    window.gate.set()
    window.load_paths([logs])
    _until(lambda: window._loading is None)
    assert len(window.model.logs) == 40


def test_says_how_many_logs_are_downloaded(window, logs, monkeypatch):
    monkeypatch.setattr(main_window, "is_online_only", lambda path: path.name < "03")
    window.load_paths([logs])
    _until(lambda: "3 are online-only" in window.statusBar().currentMessage())


def test_logs_loaded_before_are_not_read_or_downloaded_again(window, logs, monkeypatch):
    window.gate.set()
    window.load_paths([logs])
    _until(lambda: window._loading is None)
    assert len(window.read) == 40
    window.clear()
    for i in range(20):
        (logs / f"{i:02d}.bin").rename(logs / f"renamed {i:02d}.bin")
    (logs / "new.bin").write_bytes(b"x")
    monkeypatch.setattr(main_window, "is_online_only", lambda path: True)
    messages = []
    window.statusBar().messageChanged.connect(messages.append)
    window.load_paths([logs])
    _until(lambda: window._loading is None)
    assert window.read[40:] == [logs / "new.bin"]
    assert {l.path for l in window.model.logs} == set(logs.iterdir())
    assert any("Reading 1 log(s). 1 are online-only" in m for m in messages)
    assert "41 log(s) loaded" in window.statusBar().currentMessage()

    window.clear()
    window.load_paths([logs])  # nothing left to read
    _until(lambda: window._loading is None)
    assert len(window.read) == 41
    assert "41 log(s) loaded" in window.statusBar().currentMessage()

    window.forget_saved_details()
    window.clear()
    window.load_paths([logs])
    _until(lambda: window._loading is None)
    assert len(window.read) == 82


def test_app_exits_while_a_log_is_still_downloading(tmp_path, logs):
    script = tmp_path / "run.py"
    script.write_text(
        f"""
import sys, time
sys.path.insert(0, {str(SRC)!r})
from PySide6.QtCore import QTimer, QSettings
from aircraft_log_manager import app
from aircraft_log_manager.ui import main_window, updates
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, {str(tmp_path / "s")!r})
updates.Updates.check_at_start = lambda self: None
reading = []
main_window.parse_log = lambda path: (reading.append(path), time.sleep(120))
load = main_window.MainWindow.load_paths
def load_then_close(self, paths):
    load(self, paths)
    self.timer = QTimer(self, interval=50)
    self.timer.timeout.connect(lambda: reading and self.close())
    self.timer.start()
main_window.MainWindow.load_paths = load_then_close
raise SystemExit(app.main(["app", {str(logs)!r}]))
""",
        encoding="utf-8",
    )
    done = subprocess.run([sys.executable, str(script)], timeout=60, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
