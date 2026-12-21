from datetime import datetime, timezone

import pytest

from aircraft_log_manager.models import LogType
from aircraft_log_manager.parsers import parse_log
from logfactory import write_dataflash, write_tlog

START = datetime(2024, 6, 1, 12, 30, 0, tzinfo=timezone.utc)
POINTS = [(47.397742 + i * 1e-4, 8.545594 + i * 1e-4) for i in range(10)]


def test_tlog(tmp_path):
    path = tmp_path / "flight.tlog"
    write_tlog(path, START, POINTS)
    info = parse_log(path)
    assert info.error is None
    assert info.log_type is LogType.TLOG
    assert info.vehicle == "ArduCopter"
    assert info.latitude == pytest.approx(POINTS[0][0])
    assert info.longitude == pytest.approx(POINTS[0][1])
    assert info.start_time == START
    assert info.duration_s == pytest.approx(9)
    assert len(info.track) == len(POINTS)


def test_dataflash(tmp_path):
    path = tmp_path / "00000042.BIN"
    write_dataflash(path, START, POINTS, "ArduCopter V4.5.1 (12345678)")
    info = parse_log(path)
    assert info.error is None
    assert info.log_type is LogType.DATAFLASH
    assert (info.vehicle, info.firmware) == ("ArduCopter", "V4.5.1")
    assert info.latitude == pytest.approx(POINTS[0][0])
    assert abs((info.start_time - START).total_seconds()) < 1
    assert info.duration_s == pytest.approx(9, abs=0.5)


def test_corrupt_file_reports_error_instead_of_raising(tmp_path):
    path = tmp_path / "broken.ulg"
    path.write_bytes(b"not a ulog")
    info = parse_log(path)
    assert info.error
