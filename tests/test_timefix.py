import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aircraft_log_manager.grouping import group_flights, group_overlaps
from aircraft_log_manager.models import LogInfo, LogType
from aircraft_log_manager.parsers import parse_log
from aircraft_log_manager.timefix import (
    FROM_GPS,
    NO_GPS_TIME,
    NO_TIME,
    OUT_OF_RANGE,
    apply_fixes,
    clock_is_wrong,
    format_offset,
    from_gps,
    from_this_pc_zone,
    from_utc_offset,
    plan_fixes,
    restore_fix,
    shift_by,
    start_at,
)
from logfactory import write_dataflash, write_tlog

T0 = datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc)
POINTS = [(47.397742 + i * 1e-4, 8.545594 + i * 1e-4) for i in range(10)]


def log(name, start=T0, minutes=10, log_type=LogType.TLOG, **kw):
    end = start + timedelta(minutes=minutes) if start else None
    return LogInfo(path=Path("/logs") / name, log_type=log_type, start_time=start, end_time=end, **kw)


def fix(logs, method, saved=None, **kw):
    return apply_fixes(plan_fixes(logs, method, **kw), {} if saved is None else saved)


def test_format_offset():
    assert format_offset(0) == ""
    assert format_offset(7200) == "+2:00:00"
    assert format_offset(-19800) == "-5:30:00"
    assert format_offset(-90061) == "-1 day 1:01:01"


def test_match_gps_time_regroups_bin_and_tlog(tmp_path):
    """A ground station clock running 2 h ahead splits a flight; matching GPS time joins it again."""
    write_dataflash(tmp_path / "a.bin", T0, POINTS, "ArduCopter V4.5.1 (12345678)")
    write_tlog(tmp_path / "a.tlog", T0 + timedelta(hours=2), POINTS, clock_error_s=7200)
    logs = [parse_log(tmp_path / "a.bin"), parse_log(tmp_path / "a.tlog")]
    group_flights(logs)
    assert logs[0].flight_group != logs[1].flight_group
    # the ground station's own SYSTEM_TIME and the autopilot's empty one are ignored
    assert logs[1].gps_offset_s == pytest.approx(-7200)
    assert clock_is_wrong(logs[1]) and not clock_is_wrong(logs[0])

    assert fix(logs, from_gps) == 1
    assert logs[1].start_time == T0
    assert not clock_is_wrong(logs[1])
    group_flights(logs)
    assert logs[0].flight_group == logs[1].flight_group


def test_small_clock_drift_is_not_corrected(tmp_path):
    write_tlog(tmp_path / "a.tlog", T0, POINTS, clock_error_s=0.8)
    info = parse_log(tmp_path / "a.tlog")
    assert not clock_is_wrong(info)
    assert fix([info], from_gps) == 0


def test_match_gps_time_needs_gps_time():
    plan = plan_fixes([log("a.tlog"), log("a.bin", log_type=LogType.DATAFLASH), log("b.tlog", start=None)], from_gps)
    assert [(p.offset_s, p.note) for p in plan] == [(None, NO_GPS_TIME), (None, FROM_GPS), (None, NO_TIME)]


def test_utc_offset_and_replacing_a_correction():
    l = log("a.tlog")
    fix([l], from_utc_offset(330))
    assert l.start_time == T0 - timedelta(hours=5, minutes=30)
    fix([l], from_utc_offset(-300))  # replaces the first one rather than adding to it
    assert l.start_time == T0 + timedelta(hours=5)
    assert l.end_time - l.start_time == timedelta(minutes=10)
    assert l.recorded_start == T0
    fix([l], shift_by(0))
    assert (l.start_time, l.time_offset_s) == (T0, 0)


@pytest.mark.skipif(not hasattr(os, "uname"), reason="Windows can't change the time zone of one process")
def test_this_pc_zone_handles_daylight_saving(monkeypatch):
    import time

    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        summer, winter = log("s.tlog"), log("w.tlog", start=datetime(2024, 1, 5, 12, tzinfo=timezone.utc))
        fix([summer, winter], from_this_pc_zone)
        assert (summer.time_offset_s, winter.time_offset_s) == (4 * 3600, 5 * 3600)
    finally:
        monkeypatch.undo()
        time.tzset()


def test_start_at_shifts_the_others_too():
    a, b = log("a.tlog"), log("b.tlog", start=T0 + timedelta(minutes=30))
    wanted = datetime(2025, 3, 1, 9, tzinfo=timezone.utc)
    fix([a, b], start_at(a, wanted))
    assert (a.start_time, b.start_time) == (wanted, wanted + timedelta(minutes=30))


def test_skip_gps_clocks():
    logs = [log("a.bin", log_type=LogType.DATAFLASH), log("a.tlog")]
    assert fix(logs, shift_by(60), skip_gps_clocks=True) == 1
    assert [l.time_offset_s for l in logs] == [0, 60]


def test_out_of_range_dates_are_left_alone():
    l = log("a.tlog")
    for seconds in (-9999 * 86400 * 3, 1e11 * 3):
        assert plan_fixes([l], shift_by(seconds))[0].note == OUT_OF_RANGE


def test_correction_survives_rename_and_reload(tmp_path):
    saved = {}
    path = tmp_path / "a.tlog"
    write_tlog(path, T0, POINTS)
    fix([parse_log(path)], shift_by(-3600), saved)
    path = path.rename(tmp_path / "renamed.tlog")
    again = parse_log(path)
    restore_fix(again, saved)
    assert again.start_time == T0 - timedelta(hours=1)
    fix([again], shift_by(0), saved)
    assert saved == {}


def test_overlap_groups_chain_across_aircraft():
    a = log("a.bin", aircraft_id="A", minutes=20)
    b = log("b.bin", aircraft_id="B", start=T0 + timedelta(minutes=15), minutes=20)
    c = log("c.bin", aircraft_id="C", start=T0 + timedelta(minutes=30))  # overlaps b, not a
    alone = log("d.bin", aircraft_id="A", start=T0 + timedelta(minutes=40))  # starts as c ends
    e = log("e.bin", aircraft_id="A", start=T0 + timedelta(hours=3), minutes=60)
    f = log("e.tlog", aircraft_id="A", start=T0 + timedelta(hours=3, minutes=5), minutes=5)
    no_time = log("g.bin", start=None)
    logs = [f, no_time, alone, c, e, b, a]
    group_flights(logs)
    group_overlaps(logs)
    assert [l.overlap_group for l in (a, b, c, alone, e, f, no_time)] == [1, 1, 1, None, 2, 2, None]
    assert (a.overlap_logs, a.overlap_flights) == (3, 3)
    assert (e.overlap_logs, e.overlap_flights) == (2, 1)  # one flight recorded twice
    assert (alone.overlap_logs, no_time.overlap_logs) == (1, 0)


def test_correcting_times_changes_overlaps():
    a, b = log("a.tlog", aircraft_id="A"), log("b.tlog", aircraft_id="B", start=T0 + timedelta(hours=2))
    group_overlaps([a, b])
    assert a.overlap_group is None
    fix([b], from_utc_offset(120))
    group_overlaps([a, b])
    assert a.overlap_group == b.overlap_group == 1
