"""Helpers shared by the parsers."""

from __future__ import annotations

import math
import re

MAX_TRACK_POINTS = 500

_VEHICLE_RE = re.compile(
    r"\b(ArduCopter|ArduPlane|ArduRover|ArduSub|AntennaTracker|Blimp|ArduHeli)\b\s*(V?\d+\.\d+(?:\.\d+)?\S*)?",
    re.IGNORECASE,
)


def downsample(points: list[tuple[float, float]], limit: int = MAX_TRACK_POINTS) -> list[tuple[float, float]]:
    if len(points) <= limit:
        return points
    step = len(points) / limit
    out = [points[int(i * step)] for i in range(limit)]
    out[-1] = points[-1]
    return out


def parse_vehicle_banner(text: str) -> tuple[str | None, str | None]:
    """Pull ('ArduCopter', 'V4.5.1') out of a firmware banner such as 'ArduCopter V4.5.1 (abc123)'."""
    m = _VEHICLE_RE.search(text)
    if not m:
        return None, None
    return m.group(1), m.group(2)


def valid_latlon(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(min(1.0, math.sqrt(h)))


# Below this ground speed the vehicle counts as stationary, so GPS jitter while parked
# does not add to the distance flown.
MOVING_SPEED_MS = 1.0


class FlightStats:
    """Collects GPS fixes, battery samples and flight modes while a parser reads a log,
    then writes the summary into a ``LogInfo``."""

    def __init__(self) -> None:
        self.points: list[tuple[float, float]] = []
        self.first_ts: float | None = None
        self.last_ts: float | None = None
        self._home_alt: float | None = None
        self._max_alt: float | None = None
        self._max_speed: float | None = None
        self._distance = 0.0
        self._max_home = 0.0
        self._last_moving: tuple[float, float] | None = None
        self._min_v: float | None = None
        self._max_a: float | None = None
        self._mah: float | None = None
        self.modes: list[str] = []

    def add_fix(
        self, lat: float, lon: float, ts: float | None = None, alt_m: float | None = None, speed_ms: float | None = None
    ) -> bool:
        """Add one good GPS fix. Returns False (and ignores it) if the position is invalid."""
        if not valid_latlon(lat, lon):
            return False
        pt = (lat, lon)
        if self.points:
            self._max_home = max(self._max_home, haversine_m(self.points[0], pt))
        self.points.append(pt)
        if ts is not None:
            if self.first_ts is None:
                self.first_ts = ts
            self.last_ts = ts
        if alt_m is not None and math.isfinite(alt_m):
            if self._home_alt is None:
                self._home_alt = alt_m
            rel = alt_m - self._home_alt
            self._max_alt = rel if self._max_alt is None else max(self._max_alt, rel)
        moving = True
        if speed_ms is not None and math.isfinite(speed_ms):
            self._max_speed = speed_ms if self._max_speed is None else max(self._max_speed, speed_ms)
            moving = speed_ms >= MOVING_SPEED_MS
        if moving:
            if self._last_moving is not None:
                self._distance += haversine_m(self._last_moving, pt)
            self._last_moving = pt
        else:
            self._last_moving = None
        return True

    def add_battery(self, volts: float | None = None, amps: float | None = None, mah: float | None = None) -> None:
        # Readings at or below zero mean "no sensor" on most autopilots.
        if volts is not None and math.isfinite(volts) and volts > 0.5:
            self._min_v = volts if self._min_v is None else min(self._min_v, volts)
        if amps is not None and math.isfinite(amps) and amps >= 0:
            self._max_a = amps if self._max_a is None else max(self._max_a, amps)
        if mah is not None and math.isfinite(mah) and mah >= 0:
            self._mah = mah if self._mah is None else max(self._mah, mah)

    def add_mode(self, mode: str | None) -> None:
        if mode and mode not in self.modes:
            self.modes.append(mode)

    def apply(self, info) -> None:
        if self.points:
            info.latitude, info.longitude = self.points[0]
            info.track = downsample(self.points)
            info.distance_m = self._distance
            info.max_home_dist_m = self._max_home
        info.max_alt_m = self._max_alt
        info.max_speed_ms = self._max_speed
        info.min_voltage_v = self._min_v
        info.max_current_a = self._max_a
        info.used_mah = self._mah
        info.modes = list(self.modes)


# ArduPilot announces the flight controller's unique ID at boot and whenever a ground
# station connects, e.g. "CubeOrange 003F0028 3039510B 31383930". It is in both the
# .bin (MSG) and the .tlog (STATUSTEXT), so it ties both files to the same aircraft.
_BOARD_UID_RE = re.compile(r"^\s*(\S+)\s+([0-9A-Fa-f]{8}\s+[0-9A-Fa-f]{8}\s+[0-9A-Fa-f]{8})\s*$")


def parse_board_uid(text: str) -> tuple[str, str] | None:
    """Return ('CubeOrange', '003F0028 3039510B 31383930') for a board-ID message, else None."""
    m = _BOARD_UID_RE.match(text)
    if not m:
        return None
    return m.group(1), " ".join(m.group(2).upper().split())
