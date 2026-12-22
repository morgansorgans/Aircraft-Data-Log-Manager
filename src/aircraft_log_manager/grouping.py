"""Group logs that recorded the same flight, such as the onboard .bin and the ground
station's .tlog, so they can be viewed, checked and filtered together. Separately, group
logs of any aircraft whose times overlap."""

from __future__ import annotations

from collections.abc import Sequence

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import haversine_m

# A .tlog uses the ground station's clock and starts/stops when the GCS connects, so the
# time ranges only need to overlap within this margin.
TIME_SLACK_S = 120
# ...and the two tracks must pass within this distance of each other.
MAX_APART_M = 2000


def _same_aircraft(a: LogInfo, b: LogInfo) -> bool:
    if a.aircraft_id and b.aircraft_id:
        return a.aircraft_id == b.aircraft_id
    if a.vehicle and b.vehicle and a.vehicle != b.vehicle:
        # "ArduCopter" from a heartbeat still matches "ArduCopter" from the banner,
        # but a plane and a copter are never the same flight.
        return False
    return True


def _near(a: LogInfo, b: LogInfo) -> bool:
    if not (a.has_position and b.has_position):
        return True  # nothing to compare, rely on time and aircraft
    track = a.track or [(a.latitude, a.longitude)]
    start = (b.latitude, b.longitude)
    return any(haversine_m(p, start) <= MAX_APART_M for p in track)


def same_flight(a: LogInfo, b: LogInfo) -> bool:
    if not (a.start_time and a.end_time and b.start_time and b.end_time):
        return False
    overlap = min(a.end_time, b.end_time).timestamp() - max(a.start_time, b.start_time).timestamp()
    if overlap < -TIME_SLACK_S:
        return False
    return _same_aircraft(a, b) and (_near(a, b) or _near(b, a))


def group_flights(logs: Sequence[LogInfo]) -> None:
    """Set ``flight_group`` on every log: logs of the same flight share a number, numbered
    1, 2, ... in order of start time. Logs without a time get None."""
    timed = sorted((l for l in logs if l.start_time and l.end_time and not l.error), key=lambda l: l.start_time)
    parent = list(range(len(timed)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(timed):
        for j in range(i + 1, len(timed)):
            b = timed[j]
            # Sorted by start, so once b starts after a ends (plus slack) no later log can overlap a.
            if b.start_time.timestamp() - a.end_time.timestamp() > TIME_SLACK_S:
                break
            if same_flight(a, b):
                parent[find(j)] = find(i)

    for log in logs:
        log.flight_group = None
        log.flight_types = log.log_type.value
    numbers: dict[int, int] = {}
    members: dict[int, list[LogInfo]] = {}
    for i, log in enumerate(timed):
        root = find(i)
        if root not in numbers:
            numbers[root] = len(numbers) + 1
        log.flight_group = numbers[root]
        members.setdefault(root, []).append(log)
    for group in members.values():
        types = "+".join(sorted({l.log_type.value for l in group}))
        for log in group:
            log.flight_types = types


def group_overlaps(logs: Sequence[LogInfo]) -> None:
    """Group logs whose times overlap, whatever aircraft they are from, numbered 1, 2, ... by time.

    Overlaps chain: if A overlaps B and B overlaps C, all three are one group. A log that
    overlaps nothing gets no number. Run ``group_flights`` first, as the number of flights in
    each group comes from it.
    """
    for log in logs:
        log.overlap_group = log.overlap_start = None
        log.overlap_logs = log.overlap_flights = 0

    clusters: list[list[LogInfo]] = []
    latest_end = None
    for log in sorted((l for l in logs if l.start_time and l.end_time and not l.error), key=lambda l: l.start_time):
        if latest_end is not None and log.start_time < latest_end:
            clusters[-1].append(log)
            latest_end = max(latest_end, log.end_time)
        else:
            clusters.append([log])
            latest_end = log.end_time

    number = 0
    for cluster in clusters:
        if len(cluster) > 1:
            number += 1
        flights = len({l.flight_group for l in cluster})
        for log in cluster:
            log.overlap_group = number if len(cluster) > 1 else None
            log.overlap_start = cluster[0].start_time
            log.overlap_logs = len(cluster)
            log.overlap_flights = flights
