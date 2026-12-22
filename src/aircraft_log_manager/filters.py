"""Filtering logs by type, aircraft, flight statistics and parameter values.

Kept free of UI code so it can be unit tested. A ``LogFilter`` holds the quick filters
(search text, file types, aircraft) plus any number of ``Rule``s such as
"Max altitude (m) > 100" or "param:ARMING_CHECK = 0".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from aircraft_log_manager.models import LogInfo

PARAM_PREFIX = "param:"

NUMBER, TEXT, DATE = "number", "text", "date"

OPS: dict[str, list[str]] = {
    NUMBER: [">", "≥", "<", "≤", "=", "≠", "is set", "is missing"],
    TEXT: ["contains", "does not contain", "is", "is not", "is set", "is missing"],
    DATE: ["on", "on or after", "on or before", "is set", "is missing"],
}
NO_VALUE_OPS = {"is set", "is missing"}


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str
    get: Callable[[LogInfo], object]


def _scale(value, factor):
    return None if value is None else value * factor


FIELDS: list[Field] = [
    Field("name", "File name", TEXT, lambda l: l.path.name),
    Field("folder", "Folder", TEXT, lambda l: str(l.path.parent)),
    Field("type", "File type", TEXT, lambda l: l.log_type.value),
    Field("vehicle", "Vehicle", TEXT, lambda l: l.vehicle),
    Field("firmware", "Firmware", TEXT, lambda l: l.firmware),
    Field("board", "Flight controller", TEXT, lambda l: l.board),
    Field("aircraft_id", "Aircraft ID", TEXT, lambda l: l.aircraft_id),
    Field("modes", "Flight modes", TEXT, lambda l: ", ".join(l.modes) or None),
    Field("flight_types", "Flight has files", TEXT, lambda l: l.flight_types or None),
    Field("overlap_logs", "Overlapping logs", NUMBER, lambda l: l.overlap_logs or None),
    Field("overlap_flights", "Overlapping flights", NUMBER, lambda l: l.overlap_flights or None),
    Field("date", "Date (local)", DATE, lambda l: l.start_time.astimezone().date().isoformat() if l.start_time else None),
    Field("duration", "Duration (min)", NUMBER, lambda l: _scale(l.duration_s, 1 / 60)),
    Field("max_alt", "Max altitude (m)", NUMBER, lambda l: l.max_alt_m),
    Field("max_speed", "Max speed (m/s)", NUMBER, lambda l: l.max_speed_ms),
    Field("distance", "Distance (km)", NUMBER, lambda l: _scale(l.distance_m, 1 / 1000)),
    Field("max_home", "Max from home (m)", NUMBER, lambda l: l.max_home_dist_m),
    Field("min_voltage", "Min battery (V)", NUMBER, lambda l: l.min_voltage_v),
    Field("max_current", "Max current (A)", NUMBER, lambda l: l.max_current_a),
    Field("used_mah", "Used (mAh)", NUMBER, lambda l: l.used_mah),
    Field("size", "Size (MB)", NUMBER, lambda l: l.size_bytes / 1_048_576),
]
_BY_KEY = {f.key: f for f in FIELDS}


def field_for(key: str) -> Field | None:
    """Look up a built-in field, or make one for ``param:NAME``."""
    if key.startswith(PARAM_PREFIX):
        name = key[len(PARAM_PREFIX) :].strip().upper()
        if not name:
            return None
        return Field(PARAM_PREFIX + name, name, NUMBER, lambda l, n=name: l.params.get(n))
    return _BY_KEY.get(key)


def parse_number(text: str) -> float | None:
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None


@dataclass
class Rule:
    field_key: str
    op: str
    value: str = ""

    def is_valid(self) -> bool:
        f = field_for(self.field_key)
        if f is None or self.op not in OPS[f.kind]:
            return False
        if self.op in NO_VALUE_OPS:
            return True
        if f.kind == NUMBER:
            return parse_number(self.value) is not None
        return bool(self.value.strip())

    def matches(self, log: LogInfo) -> bool:
        f = field_for(self.field_key)
        actual = f.get(log)
        if self.op == "is set":
            return actual is not None
        if self.op == "is missing":
            return actual is None
        if f.kind == NUMBER:
            want = parse_number(self.value)
            if actual is None:
                return self.op == "≠"
            a = float(actual)
            eps = 1e-6 * max(1.0, abs(want))  # params are float32, so allow rounding
            return {
                ">": a > want,
                "≥": a >= want - eps,
                "<": a < want,
                "≤": a <= want + eps,
                "=": abs(a - want) <= eps,
                "≠": abs(a - want) > eps,
            }[self.op]
        want = self.value.strip().lower()
        if f.kind == DATE:
            if actual is None:
                return False
            return {"on": actual == want, "on or after": actual >= want, "on or before": actual <= want}[self.op]
        text = "" if actual is None else str(actual).lower()
        return {
            "contains": want in text,
            "does not contain": want not in text,
            "is": text == want,
            "is not": text != want,
        }[self.op]


@dataclass
class LogFilter:
    text: str = ""  # matched against file name, folder, vehicle, board, aircraft and modes
    types: set[str] | None = None  # allowed log types ("bin", "tlog", "ulg"); None = all
    aircraft: set[str] | None = None  # allowed LogInfo.aircraft_key values; None = all
    rules: list[Rule] = field(default_factory=list)
    match_any: bool = False  # True: a log passes if any rule matches, else all must
    hide_errors: bool = False

    def active_rules(self) -> list[Rule]:
        return [r for r in self.rules if r.is_valid()]

    def is_active(self) -> bool:
        return bool(
            self.text.strip() or self.types is not None or self.aircraft is not None or self.hide_errors
        ) or bool(self.active_rules())

    def matches(self, log: LogInfo, aircraft_names: dict[str, str] | None = None) -> bool:
        if self.hide_errors and log.error:
            return False
        if self.types is not None and log.log_type.value not in self.types:
            return False
        if self.aircraft is not None and log.aircraft_key not in self.aircraft:
            return False
        words = self.text.lower().split()
        if words:
            name = (aircraft_names or {}).get(log.aircraft_key, "")
            haystack = " ".join(
                str(x)
                for x in (
                    log.path.name,
                    log.path.parent,
                    log.vehicle,
                    log.firmware,
                    log.board,
                    log.aircraft_id,
                    name,
                    " ".join(log.modes),
                )
                if x
            ).lower()
            if not all(w in haystack for w in words):
                return False
        rules = self.active_rules()
        if not rules:
            return True
        results = (r.matches(log) for r in rules)
        return any(results) if self.match_any else all(results)
