"""MAVLink telemetry logs (.tlog) recorded by Mission Planner, QGroundControl, etc."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from pymavlink import mavutil

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import downsample, parse_vehicle_banner, valid_latlon

_MAV_TYPES = {
    1: "Plane",
    2: "Copter",
    3: "Copter",
    4: "Copter",
    10: "Rover",
    11: "Boat",
    12: "Sub",
    13: "Copter",
    14: "Copter",
    15: "Copter",
    19: "VTOL",
    20: "VTOL",
    21: "VTOL",
    22: "VTOL",
}
_MAV_AUTOPILOT = {3: "ArduPilot", 12: "PX4"}


def parse_tlog(path: Path, info: LogInfo) -> None:
    conn = mavutil.mavlink_connection(str(path), dialect="ardupilotmega", robust_parsing=True)
    points: list[tuple[float, float]] = []
    first_ts = last_ts = None
    try:
        while True:
            m = conn.recv_match(type=["GPS_RAW_INT", "HEARTBEAT", "STATUSTEXT"])
            if m is None:
                break
            mtype = m.get_type()
            if mtype == "GPS_RAW_INT":
                if m.fix_type < 3:
                    continue
                lat, lon = m.lat / 1e7, m.lon / 1e7
                if not valid_latlon(lat, lon):
                    continue
                points.append((lat, lon))
                # A .tlog stores the ground station's wall-clock time with every packet.
                if first_ts is None:
                    first_ts = m._timestamp
                last_ts = m._timestamp
            elif mtype == "HEARTBEAT" and info.vehicle is None:
                # Ignore heartbeats from the ground station itself (type 6 = GCS).
                if m.type != 6 and m.autopilot in _MAV_AUTOPILOT:
                    autopilot = _MAV_AUTOPILOT[m.autopilot]
                    frame = _MAV_TYPES.get(m.type, "")
                    info.vehicle = f"Ardu{frame}" if autopilot == "ArduPilot" and frame else autopilot
            elif mtype == "STATUSTEXT" and info.firmware is None:
                vehicle, fw = parse_vehicle_banner(str(m.text))
                if vehicle:
                    info.vehicle, info.firmware = vehicle, fw
    finally:
        conn.close()

    if points:
        info.latitude, info.longitude = points[0]
        info.track = downsample(points)
    if first_ts is not None:
        info.start_time = datetime.fromtimestamp(first_ts, tz=timezone.utc)
        info.end_time = datetime.fromtimestamp(last_ts, tz=timezone.utc)
