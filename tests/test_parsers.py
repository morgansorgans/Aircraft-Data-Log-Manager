from datetime import datetime, timezone

import pytest

from aircraft_log_manager.models import LogType
from aircraft_log_manager.parsers import parse_log
from logfactory import write_dataflash, write_tlog, write_ulog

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


ALTS = [100, 110, 130, 150, 140, 120, 110, 105, 101, 100]
SPEEDS = [0, 5, 8, 12, 8, 5, 3, 2, 0.5, 0]
VOLTS = [16.8 - i * 0.1 for i in range(10)]
UID = "CubeOrange 003F0028 3039510B 31383930"


def _check_stats(info, uid="003F0028 3039510B 31383930"):
    assert info.error is None
    assert info.max_alt_m == pytest.approx(50, abs=0.01)
    assert info.max_speed_ms == pytest.approx(12, abs=0.01)
    assert info.min_voltage_v == pytest.approx(VOLTS[-1], abs=0.01)
    # points 1..7 are moving (>= 1 m/s), so 6 hops of ~13.4 m count toward the distance
    assert info.distance_m == pytest.approx(6 * 13.43, rel=0.01)
    assert info.max_home_dist_m == pytest.approx(9 * 13.43, rel=0.01)
    assert info.aircraft_id == uid


def test_dataflash_stats_params_modes(tmp_path):
    path = tmp_path / "stats.bin"
    write_dataflash(
        path, START, POINTS, "ArduCopter V4.5.1 (12345678)",
        alts=ALTS, speeds=SPEEDS, params={"ARMING_CHECK": 1, "WPNAV_SPEED": 500}, board_uid=UID,
        modes=[(0, 0), (3, 5), (8, 6)], volts=VOLTS,
    )
    info = parse_log(path)
    _check_stats(info)
    assert info.board == "CubeOrange"
    assert info.params == {"ARMING_CHECK": 1, "WPNAV_SPEED": 500}
    assert info.modes == ["STABILIZE", "LOITER", "RTL"]
    assert info.used_mah == pytest.approx(900)


def test_tlog_stats_params_modes(tmp_path):
    path = tmp_path / "stats.tlog"
    write_tlog(
        path, START, POINTS,
        alts=ALTS, speeds=SPEEDS, params={"ARMING_CHECK": 1, "WPNAV_SPEED": 500}, board_uid=UID,
        modes=[(3, 5), (8, 6)], volts=VOLTS,
    )
    info = parse_log(path)
    _check_stats(info)
    assert info.params == {"ARMING_CHECK": 1, "WPNAV_SPEED": 500}
    assert info.modes == ["STABILIZE", "LOITER", "RTL"]
    assert info.max_current_a == pytest.approx(10 + 9)


def test_ulog(tmp_path):
    path = tmp_path / "flight.ulg"
    write_ulog(
        path, START, POINTS,
        alts=ALTS, speeds=SPEEDS, params={"MPC_XY_VEL_MAX": 12.5, "COM_ARM_WO_GPS": 0},
        uuid="000600000000383435335111000c0031", nav_states=[2, 2, 3, 3, 3, 5, 5, 18, 18, 18], volts=VOLTS,
    )
    info = parse_log(path)
    _check_stats(info, uid="000600000000383435335111000c0031")
    assert info.vehicle == "PX4"
    assert info.firmware == "v1.14.3"
    assert info.start_time == START
    assert info.duration_s == pytest.approx(9)
    assert info.params == {"MPC_XY_VEL_MAX": 12.5, "COM_ARM_WO_GPS": 0}
    assert info.modes == ["POSITION", "MISSION", "RETURN", "LAND"]
    assert info.used_mah == pytest.approx(450)
