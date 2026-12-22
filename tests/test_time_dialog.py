import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QSettings  # noqa: E402

from aircraft_log_manager.models import LogInfo, LogType  # noqa: E402
from aircraft_log_manager.ui.time_dialog import TimeDialog, load_corrections  # noqa: E402

T0 = datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(autouse=True)
def settings(app, tmp_path):
    """Keep the test's corrections out of the real app settings."""
    app.setOrganizationName("AircraftLogManagerTest")
    app.setApplicationName("test")
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))


def make_logs():
    def log(name, log_type, start, **kw):
        return LogInfo(path=Path(name), log_type=log_type, start_time=start, end_time=start + timedelta(minutes=5), **kw)

    return [
        log("a.bin", LogType.DATAFLASH, T0),
        log("a.tlog", LogType.TLOG, T0 + timedelta(hours=2), gps_offset_s=-7200.2),
        log("b.tlog", LogType.TLOG, T0 + timedelta(hours=3)),
    ]


def test_offers_gps_time_first_and_saves_the_correction(app):
    logs = make_logs()
    dialog = TimeDialog(logs, {})
    assert dialog.gps.isChecked()
    assert dialog.summary.text() == "1 of 3 log(s) will be corrected."
    dialog._apply()
    assert dialog.changed == 1
    assert [l.time_offset_s for l in logs] == [0, -7200, 0]
    assert list(load_corrections().values()) == [-7200]


def test_shift_leaves_gps_clocks_alone_unless_asked(app):
    logs = make_logs()
    dialog = TimeDialog(logs, {})
    dialog.shift.setChecked(True)
    assert not dialog.apply_btn.isEnabled()  # no shift entered yet
    dialog.hours.setValue(1)
    dialog.minutes.setValue(30)
    dialog.direction.setCurrentIndex(1)
    assert [f.offset_s for f in dialog._plan()] == [None, -5400, -5400]
    dialog.skip_gps.setChecked(False)
    assert [f.offset_s for f in dialog._plan()] == [-5400] * 3


def test_set_first_start(app):
    logs = make_logs()
    dialog = TimeDialog(logs, {})
    dialog.start.setChecked(True)
    assert not dialog.apply_btn.isEnabled()  # starts at the first .tlog's own time
    dialog.start_edit.setDateTime(dialog.start_edit.dateTime().addSecs(-3600))
    assert [f.offset_s for f in dialog._plan()] == [None, -3600, -3600]


def test_remove_corrections_includes_gps_logs(app):
    logs = make_logs()
    logs[0].set_time_offset(60)
    dialog = TimeDialog(logs, {})
    dialog.reset.setChecked(True)
    dialog._apply()
    assert logs[0].start_time == T0
