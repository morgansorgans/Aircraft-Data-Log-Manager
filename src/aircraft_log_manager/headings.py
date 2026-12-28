"""Sort logs into the groups that the list shows under headings, such as one per day or location.

Kept free of UI code so it can be unit tested.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import haversine_m

# Logs that start within this distance of each other are at the same location.
SAME_PLACE_M = 1000

NONE = "none"
# Key: (name in the menu, list columns whose sort direction the headings follow).
GROUPINGS: dict[str, tuple[str, tuple[str, ...]]] = {
    NONE: ("None", ()),
    "day": ("Day", ("Start (local)",)),
    "month": ("Month", ("Start (local)",)),
    "location": ("Location", ()),
    "aircraft": ("Aircraft", ("Aircraft",)),
    "flight": ("Flight", ("Flight", "Start (local)")),
    "overlap": ("Overlapping times", ("Overlap", "Start (local)")),
    "vehicle": ("Vehicle type", ("Vehicle",)),
    "type": ("File type", ("Type",)),
    "folder": ("Folder", ("Folder",)),
}


@dataclass(frozen=True)
class Place:
    """A location the user has named."""

    name: str
    latitude: float
    longitude: float


@dataclass
class LogGroup:
    key: object  # stays the same when logs are added, so a collapsed group stays collapsed
    label: str
    logs: list[LogInfo] = field(default_factory=list)
    missing: bool = False  # holds the logs without a value, e.g. "No date"; always listed last
    position: tuple[float, float] | None = None  # for a location
    folder: str = ""  # name for a folder holding these logs, where the label isn't a good one


def _date(t: datetime) -> str:
    return f"{t:%B} {t.day}, {t.year}"


def _by_value(
    logs: Sequence[LogInfo],
    value: Callable[[LogInfo], object],
    label: Callable[[LogInfo], str],
    missing: str,
    folder: Callable[[LogInfo], str] = lambda l: "",
) -> list[LogGroup]:
    """One group per different value, in order of value. *label* and *folder* get the group's first log."""
    groups: dict[object, LogGroup] = {}
    for log in logs:
        key = value(log)
        if key not in groups:
            groups[key] = LogGroup(key, missing if key is None else label(log), missing=key is None,
                                   folder="" if key is None else folder(log))
        groups[key].logs.append(log)
    return sorted(groups.values(), key=lambda g: (True, 0) if g.missing else (False, g.key))


def _by_location(logs: Sequence[LogInfo], places: Sequence[Place]) -> list[LogGroup]:
    named: dict[str, LogGroup] = {}
    unnamed: list[LogGroup] = []
    nowhere = LogGroup(None, "No location", missing=True)
    centers: list[tuple[tuple[float, float], LogGroup]] = []
    for place in places:
        position = (place.latitude, place.longitude)
        # Places with the same name are one group, e.g. both ends of a long airfield.
        group = named.setdefault(place.name, LogGroup(("place", place.name), place.name, position=position))
        centers.append((position, group))
    # The earliest log at a new location marks its center, so the loading order makes no difference.
    for log in sorted(logs, key=lambda l: (l.start_time.timestamp() if l.start_time else 1e300, str(l.path))):
        if not log.has_position:
            nowhere.logs.append(log)
            continue
        here = (log.latitude, log.longitude)
        distance, group = min(((haversine_m(here, c), g) for c, g in centers), key=lambda x: x[0], default=(1e300, None))
        if distance > SAME_PLACE_M:
            label = f"{here[0]:.4f}, {here[1]:.4f}"
            group = LogGroup(("position", label), label, position=here)
            unnamed.append(group)
            centers.append((here, group))
        group.logs.append(log)
    found = sorted((g for g in named.values() if g.logs), key=lambda g: g.label.lower())
    found += sorted(unnamed, key=lambda g: -len(g.logs))
    return found + ([nowhere] if nowhere.logs else [])


def make_groups(
    logs: Sequence[LogInfo],
    by: str,
    aircraft_label: Callable[[LogInfo], str] = lambda l: l.aircraft_key,
    places: Sequence[Place] = (),
) -> list[LogGroup]:
    """Put every log in one group, in the order to list the groups. Empty when *by* is ``NONE``.

    Run ``group_flights`` and ``group_overlaps`` first to group by "flight" or "overlap".
    """

    def start(log: LogInfo) -> datetime | None:
        return log.start_time.astimezone() if log.start_time else None

    if by == "day":
        return _by_value(logs, lambda l: start(l) and start(l).date(), lambda l: f"{start(l):%A}, {_date(start(l))}",
                         "No date", lambda l: f"{start(l):%Y-%m-%d}")
    if by == "month":
        return _by_value(logs, lambda l: start(l) and (start(l).year, start(l).month), lambda l: f"{start(l):%B %Y}",
                         "No date", lambda l: f"{start(l):%Y-%m}")
    if by == "location":
        return _by_location(logs, places)
    if by == "aircraft":
        return _by_value(logs, lambda l: (aircraft_label(l).lower(), l.aircraft_key), aircraft_label, "")
    if by == "flight":
        groups = _by_value(logs, lambda l: l.flight_group, lambda l: "", "No flight time")
        for g in groups:
            if not g.missing:
                first = min(g.logs, key=lambda l: l.start_time)
                g.label = f"Flight {g.key} · {_date(start(first))}, {start(first):%H:%M} · {aircraft_label(first)}"
                # Without the number, which changes as logs are added to the list.
                g.folder = f"{start(first):%Y-%m-%d %H-%M} {aircraft_label(first)}"
        return groups
    if by == "overlap":
        return _by_value(
            logs,
            lambda l: l.overlap_group,
            lambda l: f"Overlap {l.overlap_group} · {_date(l.overlap_start.astimezone())}, "
                      f"{l.overlap_start.astimezone():%H:%M}",
            "No overlap",
            lambda l: f"{l.overlap_start.astimezone():%Y-%m-%d %H-%M} overlap",
        )
    if by == "vehicle":
        return _by_value(logs, lambda l: l.vehicle, lambda l: l.vehicle, "Unknown vehicle")
    if by == "type":
        return _by_value(logs, lambda l: l.log_type.value, lambda l: f".{l.log_type.value}", "",
                         lambda l: l.log_type.value)
    if by == "folder":
        return _by_value(logs, lambda l: str(l.path.parent), lambda l: str(l.path.parent), "",
                         lambda l: l.path.parent.name)
    return []
