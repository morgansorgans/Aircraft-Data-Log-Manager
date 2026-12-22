"""Correct log times that are off by a time zone or a wrong clock.

A .bin and .ulg take their time from GPS, which is UTC. A .tlog is stamped with the ground
station's clock, so it is off whenever that computer's clock or time zone was wrong.

A correction is the number of seconds added to the *recorded* time to get the right one. It
is kept by the app and never written into the log file. No UI code here, so it can be unit
tested.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from aircraft_log_manager.models import LogInfo

# Smaller differences are link delay and ordinary clock drift, not a wrong clock.
CLOCK_TOLERANCE_S = 2.0

# Every UTC offset in use, in minutes.
UTC_OFFSETS_MIN = sorted(
    [h * 60 for h in range(-12, 15)] + [-570, -210, -150, 210, 270, 330, 345, 390, 525, 570, 630, 765]
)

# Windows can't convert times before 1970 to local time.
_EARLIEST = datetime(1970, 1, 2, tzinfo=timezone.utc)

NO_TIME = "no time in log"
NO_GPS_TIME = "no GPS time to compare with"
FROM_GPS = "already uses GPS time"
CLOCK_OK = "clock agrees with GPS"
OUT_OF_RANGE = "date out of range"


def format_offset(seconds: float) -> str:
    """'+2:00:00', '-1 day 0:30:00', or '' for no correction."""
    total = round(abs(seconds))
    if total == 0:
        return ""
    days, rest = divmod(total, 86400)
    text = f"{rest // 3600}:{rest // 60 % 60:02d}:{rest % 60:02d}"
    if days:
        text = f"{days} day{'s' if days != 1 else ''} {text}"
    return ("-" if seconds < 0 else "+") + text


def format_utc_offset(minutes: int) -> str:
    return f"UTC{'-' if minutes < 0 else '+'}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def correction_key(log: LogInfo) -> str | None:
    """Identifies a log's contents, so its correction survives renaming, moving and copying."""
    if log.recorded_start is None:
        return None
    return f"{log.log_type.value}:{log.size_bytes}:{round(log.recorded_start.timestamp() * 1000)}"


def clock_is_wrong(log: LogInfo) -> bool:
    """True when GPS time inside the log shows that its current start time is off."""
    return log.gps_offset_s is not None and abs(log.gps_offset_s - log.time_offset_s) >= CLOCK_TOLERANCE_S


# --- ways to work out a correction ----------------------------------------------------
# Each takes a log that has a time and returns (correction or None to leave it alone, note).
Method = Callable[[LogInfo], "tuple[float | None, str]"]


def from_gps(log: LogInfo) -> tuple[float | None, str]:
    """Use the difference between the log's clock and the GPS time recorded inside it."""
    if log.has_gps_clock:
        return None, FROM_GPS
    if log.gps_offset_s is None:
        return None, NO_GPS_TIME
    if abs(log.gps_offset_s) < CLOCK_TOLERANCE_S:
        return 0.0, CLOCK_OK
    return float(round(log.gps_offset_s)), ""


def from_utc_offset(minutes: int) -> Method:
    """The recorded time is really local time in a zone that is *minutes* ahead of UTC."""
    return lambda log: (-minutes * 60.0, "")


def from_this_pc_zone(log: LogInfo) -> tuple[float | None, str]:
    """The recorded time is really this PC's local time, daylight saving included."""
    recorded = log.recorded_start
    try:
        actual = recorded.replace(tzinfo=None).astimezone(timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None, OUT_OF_RANGE
    return (actual - recorded).total_seconds(), ""


def shift_by(seconds: float) -> Method:
    return lambda log: (float(seconds), "")


def start_at(first: LogInfo, start: datetime) -> Method:
    """Move *first* to begin at *start*, and shift the other logs by the same amount."""
    recorded = first.recorded_start.replace(microsecond=0)
    return shift_by((start - recorded).total_seconds())


@dataclass
class TimeFix:
    log: LogInfo
    offset_s: float | None  # None: leave the log as it is
    note: str = ""

    @property
    def new_start(self) -> datetime | None:
        if self.offset_s is None:
            return self.log.start_time
        return self.log.recorded_start + timedelta(seconds=self.offset_s)

    @property
    def will_change(self) -> bool:
        return self.offset_s is not None and self.offset_s != self.log.time_offset_s


def plan_fixes(logs: Sequence[LogInfo], method: Method, skip_gps_clocks: bool = False) -> list[TimeFix]:
    """Work out every log's correction without changing anything."""
    plan = []
    for log in logs:
        if log.start_time is None or log.end_time is None:
            plan.append(TimeFix(log, None, NO_TIME))
            continue
        if skip_gps_clocks and log.has_gps_clock:
            plan.append(TimeFix(log, None, FROM_GPS))
            continue
        offset, note = method(log)
        fix = TimeFix(log, offset, note)
        try:
            if offset is not None:
                log.recorded_end + timedelta(seconds=offset)
                if offset and fix.new_start < _EARLIEST:
                    raise OverflowError
        except OverflowError:
            fix = TimeFix(log, None, OUT_OF_RANGE)
        plan.append(fix)
    return plan


def apply_fixes(plan: Sequence[TimeFix], saved: dict[str, float]) -> int:
    """Apply the planned corrections and record them in *saved*. Returns how many logs changed."""
    changed = 0
    for fix in plan:
        if not fix.will_change:
            continue
        fix.log.set_time_offset(fix.offset_s)
        key = correction_key(fix.log)
        if fix.offset_s:
            saved[key] = fix.offset_s
        else:
            saved.pop(key, None)
        changed += 1
    return changed


def restore_fix(log: LogInfo, saved: dict[str, float]) -> None:
    """Give a freshly read log the correction it was given earlier."""
    offset = saved.get(correction_key(log) or "")
    if offset and log.end_time is not None:
        try:
            log.set_time_offset(offset)
        except OverflowError:
            pass
