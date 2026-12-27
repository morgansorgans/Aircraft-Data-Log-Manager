"""Clicks on the real map page (without map tiles, which need the internet) select logs in the list."""

import json
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("PySide6.QtWebEngineWidgets")

from PySide6.QtCore import QEvent, QPoint, QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from aircraft_log_manager.models import LogInfo, LogType  # noqa: E402
from aircraft_log_manager.ui import main_window  # noqa: E402

EAST = [(51.0, 7.0), (51.0, 7.01)]
NORTH = [(51.0, 7.0), (51.01, 7.0)]  # same take-off point as EAST
FAR = [(51.02, 7.02), (51.02, 7.03)]


def _log(name, track):
    lat, lon = track[0]
    return LogInfo(path=Path(name), log_type=LogType.DATAFLASH, latitude=lat, longitude=lon, track=track)


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    monkeypatch.setattr(main_window, "cache_file", lambda: tmp_path / "logs.db")
    w = main_window.MainWindow()
    w.show()
    w.model.add_logs([_log("east.bin", EAST), _log("north.bin", NORTH), _log("far.bin", FAR)])
    w._logs_changed()
    _until(lambda: w.map._ready and not w._map_timer.isActive())
    _until(lambda: _js(w, "entries.length === 3 && bridge !== null"))
    _js(w, "map.setView([51.01, 7.015], 13, {animate: false})")
    yield w
    w.close()
    w.deleteLater()
    # Delete the map page now: processEvents() leaves it until exit, where Qt WebEngine crashes on it.
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _until(condition):
    deadline = time.monotonic() + 20
    while not condition() and time.monotonic() < deadline:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    assert condition()


def _js(w, code):
    out = []
    w.map.page().runJavaScript(code, 0, out.append)
    deadline = time.monotonic() + 20
    while not out and time.monotonic() < deadline:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.005)
    return out[0]


def _click(w, lat, lon, dy=0):
    x, y = json.loads(_js(w, f"(p => JSON.stringify([p.x, p.y]))(map.latLngToContainerPoint([{lat}, {lon}]))"))
    QTest.mouseClick(w.map.focusProxy(), Qt.MouseButton.LeftButton, pos=QPoint(round(x), round(y) + dy))


def _selected(w):
    return [log.path.name for log in w._selected_logs()]


def test_clicking_a_track_selects_its_row_and_keeps_the_view(window):
    view = "JSON.stringify([map.getCenter(), map.getZoom()])"
    before = _js(window, view)
    _click(window, 51.0, 7.005, dy=5)  # a little beside the thin line
    _until(lambda: _selected(window) == ["east.bin"])
    assert window.details.log.path.name == "east.bin"
    assert _js(window, "current") == "east.bin"
    assert _js(window, view) == before


def test_clicking_a_pin_selects_its_row(window):
    _click(window, *FAR[0])
    _until(lambda: _selected(window) == ["far.bin"])


def test_logs_at_the_same_place_can_be_picked_from_the_popup(window):
    _click(window, *EAST[0])
    _until(lambda: len(_selected(window)) == 1)
    first = _selected(window)[0]
    other = {"east.bin": "north.bin", "north.bin": "east.bin"}[first]
    assert _js(window, "document.querySelector('.leaflet-popup a[href=\"#\"][title]').textContent") == other
    _js(window, "document.querySelector('.leaflet-popup a[href=\"#\"][title]').click()")
    _until(lambda: _selected(window) == [other])


def test_clicking_empty_map_keeps_the_selection(window):
    _click(window, 51.0, 7.005)
    _until(lambda: _selected(window) == ["east.bin"])
    _click(window, 51.01, 7.012)
    QTest.qWait(300)
    assert _selected(window) == ["east.bin"]


def test_selecting_a_row_still_zooms_the_map_to_it(window):
    window.table.selectRow(next(r for r, l in enumerate(window.proxy.visible_logs()) if l.path.name == "far.bin"))
    _until(lambda: _js(window, "current") == "far.bin")
    _until(lambda: _js(window, "map.getZoom()") > 13)
