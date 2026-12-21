from datetime import datetime, timedelta, timezone
from pathlib import Path

from aircraft_log_manager.filters import LogFilter, Rule, field_for
from aircraft_log_manager.grouping import group_flights
from aircraft_log_manager.models import LogInfo, LogType

T0 = datetime(2024, 6, 1, 12, 0, tzinfo=timezone.utc)
HOME = (47.3977, 8.5456)


def log(name, log_type=LogType.DATAFLASH, start=T0, minutes=10, aircraft="A", vehicle="ArduCopter", pos=HOME, **kw):
    info = LogInfo(
        path=Path("/logs") / name,
        log_type=log_type,
        start_time=start,
        end_time=start + timedelta(minutes=minutes) if start else None,
        vehicle=vehicle,
        aircraft_id=aircraft,
        latitude=pos[0] if pos else None,
        longitude=pos[1] if pos else None,
        **kw,
    )
    info.track = [pos] if pos else []
    return info


def test_number_rules_and_params():
    high = log("a.bin", max_alt_m=120, params={"ARMING_CHECK": 0.0})
    low = log("b.bin", max_alt_m=40, params={"ARMING_CHECK": 1.0})
    f = LogFilter(rules=[Rule("max_alt", ">", "100")])
    assert [f.matches(l) for l in (high, low)] == [True, False]
    f = LogFilter(rules=[Rule("param:arming_check", "=", "0")])
    assert [f.matches(l) for l in (high, low)] == [True, False]
    # a rule with no usable value is ignored rather than hiding everything
    f = LogFilter(rules=[Rule("max_alt", ">", "")])
    assert f.matches(low) and not f.is_active()


def test_param_float32_rounding():
    l = log("a.bin", params={"WPNAV_SPEED": 0.1 + 1e-9})
    assert LogFilter(rules=[Rule("param:WPNAV_SPEED", "=", "0.1")]).matches(l)


def test_missing_values():
    l = log("a.bin")
    assert LogFilter(rules=[Rule("min_voltage", "is missing")]).matches(l)
    assert not LogFilter(rules=[Rule("min_voltage", "<", "14")]).matches(l)
    assert not LogFilter(rules=[Rule("param:FOO", "is set")]).matches(l)


def test_match_any_and_text_rules():
    l = log("a.bin", modes=["LOITER", "RTL"])
    rules = [Rule("modes", "contains", "auto"), Rule("modes", "contains", "rtl")]
    assert not LogFilter(rules=rules).matches(l)
    assert LogFilter(rules=rules, match_any=True).matches(l)


def test_quick_filters():
    a = log("one.bin", aircraft="X")
    b = log("two.tlog", log_type=LogType.TLOG, aircraft="Y")
    assert [LogFilter(types={"tlog"}).matches(l) for l in (a, b)] == [False, True]
    assert [LogFilter(aircraft={"X"}).matches(l) for l in (a, b)] == [True, False]
    names = {"Y": "Big Hex"}
    assert [LogFilter(text="big hex").matches(l, names) for l in (a, b)] == [False, True]


def test_date_rule():
    l = log("a.bin", start=datetime(2024, 6, 1, 12, tzinfo=timezone.utc))
    day = l.start_time.astimezone().date().isoformat()
    assert LogFilter(rules=[Rule("date", "on or after", day)]).matches(l)
    assert not LogFilter(rules=[Rule("date", "on or after", "2099-01-01")]).matches(l)


def test_field_for():
    assert field_for("param:") is None
    assert field_for("param:rtl_alt").label == "RTL_ALT"


def test_group_bin_and_tlog_of_same_flight():
    bin_a = log("a.bin", aircraft="A")
    tlog_a = log("a.tlog", LogType.TLOG, start=T0 + timedelta(minutes=1), minutes=8, aircraft="A")
    other_aircraft = log("b.tlog", LogType.TLOG, aircraft="B")
    later = log("c.bin", start=T0 + timedelta(hours=2), aircraft="A")
    tlog_no_id = log("d.tlog", LogType.TLOG, start=T0 + timedelta(hours=2, minutes=1), aircraft=None)
    far_away = log("e.tlog", LogType.TLOG, start=T0 + timedelta(hours=2), aircraft=None, pos=(48.5, 9.5))
    no_time = log("f.bin", start=None)
    logs = [bin_a, tlog_a, other_aircraft, later, tlog_no_id, far_away, no_time]
    group_flights(logs)
    assert bin_a.flight_group == tlog_a.flight_group
    assert bin_a.flight_types == "bin+tlog"
    assert other_aircraft.flight_group not in (None, bin_a.flight_group)
    assert other_aircraft.flight_types == "tlog"
    # a tlog without an aircraft ID still joins a log of the same vehicle type at the same time and place
    assert later.flight_group == tlog_no_id.flight_group != bin_a.flight_group
    assert far_away.flight_group != later.flight_group
    assert no_time.flight_group is None
    assert len({l.flight_group for l in logs if l.flight_group}) == 4
