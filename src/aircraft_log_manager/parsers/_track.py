"""Helpers shared by the parsers."""

from __future__ import annotations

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
