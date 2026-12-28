"""Grouping the list under headings."""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aircraft_log_manager.grouping import group_flights, group_overlaps
from aircraft_log_manager.headings import GROUPINGS, NONE, Place, make_groups
from aircraft_log_manager.models import LogInfo, LogType

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FIELD = (51.0, 7.0)
CLUB = (52.0, 8.0)


def _log(name, day=None, hour=12, place=None, minutes=10, **kw):
    # Local times, so that the days don't depend on the time zone of the PC running the tests.
    start = datetime(2024, 6, day, hour).astimezone(timezone.utc) if day else None
    lat, lon = place or (None, None)
    kind = LogType.TLOG if name.endswith("tlog") else LogType.DATAFLASH
    return LogInfo(path=Path(name), log_type=kind, start_time=start, latitude=lat, longitude=lon,
                   end_time=start and start + timedelta(minutes=minutes), **kw)


def _logs():
    logs = [
        _log("a.bin", 2, 9, FIELD, vehicle="ArduCopter", max_alt_m=10),
        _log("b.bin", 1, 23, CLUB, vehicle="ArduPlane", max_alt_m=50),
        _log("c.bin", 1, 0, FIELD, vehicle="ArduCopter", max_alt_m=30),
        _log("c.tlog", 1, 0, (51.001, 7.001), vehicle="ArduCopter", max_alt_m=20),
        _log("broken.bin", error="broken"),
    ]
    group_flights(logs)
    group_overlaps(logs)
    return logs


def _names(groups):
    return [(g.label, sorted(l.path.name for l in g.logs)) for g in groups]


def test_group_by_day_uses_local_days_and_puts_undated_logs_last():
    assert _names(make_groups(_logs(), "day")) == [
        ("Saturday, June 1, 2024", ["b.bin", "c.bin", "c.tlog"]),
        ("Sunday, June 2, 2024", ["a.bin"]),
        ("No date", ["broken.bin"]),
    ]


def test_group_by_location_and_named_places():
    assert _names(make_groups(_logs(), "location")) == [
        ("51.0000, 7.0000", ["a.bin", "c.bin", "c.tlog"]),
        ("52.0000, 8.0000", ["b.bin"]),
        ("No location", ["broken.bin"]),
    ]
    places = [Place("Club", 52.003, 8.0), Place("Unused", 0, 0)]
    assert [g.label for g in make_groups(_logs(), "location", places=places)] == [
        "Club", "51.0000, 7.0000", "No location"]


def test_every_grouping_holds_every_log_once():
    logs = _logs()
    for by in set(GROUPINGS) - {NONE}:
        groups = make_groups(logs, by)
        assert sorted(id(l) for g in groups for l in g.logs) == sorted(map(id, logs)), by
        assert len({g.key for g in groups}) == len(groups)
        assert all(g.label for g in groups)
    assert make_groups(logs, NONE) == []


def test_group_by_flight_and_overlap():
    flights = make_groups(_logs(), "flight")
    assert [len(g.logs) for g in flights] == [2, 1, 1, 1]
    assert flights[0].label.startswith("Flight 1 · June 1, 2024, 00:00")
    assert [g.label for g in make_groups(_logs(), "overlap")] == ["Overlap 1 · June 1, 2024, 00:00", "No overlap"]


# --- in the window ----------------------------------------------------------------


@pytest.fixture
def window(tmp_path, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("PySide6.QtWebEngineWidgets")
    from PySide6.QtCore import QEvent, QSettings

    from aircraft_log_manager.ui import main_window

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    monkeypatch.setattr(main_window, "cache_file", lambda: tmp_path / "logs.db")
    w = main_window.MainWindow()
    w.show()
    w.model.add_logs(_logs())
    w._logs_changed()
    yield w
    w.close()
    w.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _rows(w):
    """The list as shown: headings in capitals, logs by name."""
    out = []
    for r in range(w.proxy.rowCount()):
        index = w.proxy.index(r, 0)
        group = w.proxy.group_at(index)
        out.append(group.label.upper() if group else w.proxy.log_at(index).path.name)
    return out


def _click(w, label, checkbox=False):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    index = w.proxy.index(_rows(w).index(label), 0)
    arrow, box, text = w.table.heading_rects(w.table.visualRect(index))
    pos = box.center() if checkbox else QPoint(text.left() + 30, text.center().y())
    QTest.mouseClick(w.table.viewport(), Qt.MouseButton.LeftButton, pos=pos)


JUNE_1, JUNE_2, NO_DATE = "SATURDAY, JUNE 1, 2024", "SUNDAY, JUNE 2, 2024", "NO DATE"


def test_headings_stay_above_their_logs_however_the_list_is_sorted(window):
    from PySide6.QtCore import Qt

    window.set_group_by("day")
    alt, start = window.model.column_index("Max Alt (m)"), window.model.column_index("Start (local)")
    window.table.sortByColumn(alt, Qt.SortOrder.AscendingOrder)
    assert _rows(window) == [JUNE_1, "c.tlog", "c.bin", "b.bin", JUNE_2, "a.bin", NO_DATE, "broken.bin"]
    window.table.sortByColumn(alt, Qt.SortOrder.DescendingOrder)
    assert _rows(window) == [JUNE_1, "b.bin", "c.bin", "c.tlog", JUNE_2, "a.bin", NO_DATE, "broken.bin"]
    window.table.sortByColumn(start, Qt.SortOrder.DescendingOrder)  # newest first, days too
    rows = _rows(window)
    assert rows[:4] == [JUNE_2, "a.bin", JUNE_1, "b.bin"] and rows[-2:] == [NO_DATE, "broken.bin"]
    window.set_group_by(NONE)
    assert len(_rows(window)) == 5


def test_collapsing_keeps_logs_counted_and_other_rows_selected(window):
    window.set_group_by("day")
    window.table.selectRow(_rows(window).index("a.bin"))
    _click(window, JUNE_1)
    assert _rows(window) == [JUNE_1, JUNE_2, "a.bin", NO_DATE, "broken.bin"]
    assert [l.path.name for l in window._selected_logs()] == ["a.bin"]
    assert len(window.proxy.visible_logs()) == 5
    window.model.add_logs([_log("new.bin", 1, 15)])
    window._logs_changed()
    assert "new.bin" not in _rows(window)  # still collapsed
    window._select_from_map("c.bin")  # a click on its track opens the group
    assert "c.bin" in _rows(window)
    assert [l.path.name for l in window._selected_logs()] == ["c.bin"]


def test_collapsing_the_group_of_the_current_log_selects_no_other_log(window):
    window.set_group_by("day")
    window.table.selectRow(_rows(window).index("b.bin"))
    _click(window, JUNE_1)
    assert window._selected_logs() == []
    assert window.details.log.path.name == "b.bin"


def test_heading_checkbox_ticks_only_the_logs_that_pass_the_filter(window):
    from PySide6.QtCore import Qt

    window.proxy.log_filter.text = "c."
    window.proxy.refresh()
    window.set_group_by("day")
    assert _rows(window)[0] == JUNE_1 and JUNE_2 not in _rows(window)
    _click(window, JUNE_1, checkbox=True)
    assert sorted(l.path.name for l in window.model.checked_logs()) == ["c.bin", "c.tlog"]
    window.proxy.log_filter.text = ""
    window.proxy.refresh()
    june_1 = window.model.groups[0]
    assert window.proxy.check_state(june_1) == Qt.CheckState.PartiallyChecked


def test_arrow_keys_and_select_all_skip_headings(window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window.set_group_by("day")
    rows = _rows(window)
    window.table.selectRow(rows.index("b.bin"))
    QTest.keyClick(window.table, Qt.Key.Key_Down)
    assert [l.path.name for l in window._selected_logs()] == ["a.bin"]
    QTest.keyClick(window.table, Qt.Key.Key_Home, Qt.KeyboardModifier.ControlModifier)
    assert window.details.log is None or window.details.log.path.name in ("a.bin", "c.bin", "c.tlog")
    window.table.selectAll()
    assert len(window._selected_logs()) == 5


def test_grouping_and_location_names_are_remembered(window, monkeypatch):
    from aircraft_log_manager.ui import main_window

    window.set_group_by("location")
    monkeypatch.setattr(main_window.QInputDialog, "getText", lambda *a: ("Home field", True))
    window.name_location(window.model.groups[0])
    assert _rows(window)[0] == "HOME FIELD"
    other = main_window.MainWindow()
    assert other.model.group_by == "location" and other.group_box.currentText() == "Location"
    assert other.model.places == [Place("Home field", 51.0, 7.0)]
    other.deleteLater()
    monkeypatch.setattr(main_window.QInputDialog, "getText", lambda *a: ("", True))
    window.name_location(window.model.groups[0])
    assert _rows(window)[0] == "51.0000, 7.0000"


def test_logs_added_while_loading_go_under_their_heading(window):
    window.set_group_by("day")
    loading = window._loading = main_loading(window)
    window._pending = window._total = 2
    window._on_parsed(loading, _log("late.bin", 2, 15))
    assert window._regroup_timer.isActive()
    window._regroup()
    rows = _rows(window)
    assert rows.index(JUNE_2) < rows.index("late.bin") < rows.index(NO_DATE)
    window.stop_loading()


def main_loading(window):
    from aircraft_log_manager.ui.main_window import _Loading

    return _Loading()
