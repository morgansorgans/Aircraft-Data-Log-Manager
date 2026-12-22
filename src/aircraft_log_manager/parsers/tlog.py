"""MAVLink telemetry logs (.tlog) recorded by Mission Planner, QGroundControl, etc."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from pymavlink import mavutil

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import FlightStats, parse_board_uid, parse_vehicle_banner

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


_TYPES = [
    "GPS_RAW_INT",
    "HEARTBEAT",
    "STATUSTEXT",
    "SYS_STATUS",
    "BATTERY_STATUS",
    "PARAM_VALUE",
    "AUTOPILOT_VERSION",
    "SYSTEM_TIME",
]
_GCS_TYPE = 6
_INVALID_AUTOPILOT = 8
_GCS_SYSTEM_ID = 255
_AUTOPILOT_COMPONENT = 1
_YEAR_2001_US = 1e15  # smaller SYSTEM_TIME values mean the autopilot has no GPS time yet


def parse_tlog(path: Path, info: LogInfo) -> None:
    conn = mavutil.mavlink_connection(str(path), dialect="ardupilotmega", robust_parsing=True)
    stats = FlightStats()
    params: dict[str, float] = {}
    version_uid: str | None = None
    clock_offsets: list[float] = []
    try:
        while True:
            m = conn.recv_match(type=_TYPES)
            if m is None:
                break
            mtype = m.get_type()
            if mtype == "GPS_RAW_INT":
                if m.fix_type < 3:
                    continue
                # A .tlog stores the ground station's wall-clock time with every packet.
                stats.add_fix(
                    m.lat / 1e7,
                    m.lon / 1e7,
                    m._timestamp,
                    m.alt / 1000,
                    None if m.vel == 65535 else m.vel / 100,
                )
            elif mtype == "HEARTBEAT":
                # Ignore heartbeats from the ground station itself.
                if m.type == _GCS_TYPE or m.autopilot == _INVALID_AUTOPILOT:
                    continue
                if info.vehicle is None and m.autopilot in _MAV_AUTOPILOT:
                    autopilot = _MAV_AUTOPILOT[m.autopilot]
                    frame = _MAV_TYPES.get(m.type, "")
                    info.vehicle = f"Ardu{frame}" if autopilot == "ArduPilot" and frame else autopilot
                try:
                    mode = mavutil.mode_string_v10(m).upper()
                except Exception:
                    mode = None
                if mode and not mode.startswith("MODE("):  # "Mode(0x...)" = not a known mode
                    stats.add_mode(mode)
            elif mtype == "SYSTEM_TIME":
                # The autopilot's GPS time shows how far off the ground station's clock is.
                # Ground stations send this message too, with their own clock.
                if (
                    m.get_srcSystem() != _GCS_SYSTEM_ID
                    and m.get_srcComponent() == _AUTOPILOT_COMPONENT
                    and m.time_unix_usec > _YEAR_2001_US
                ):
                    clock_offsets.append(m.time_unix_usec / 1e6 - m._timestamp)
            elif mtype == "SYS_STATUS":
                stats.add_battery(
                    None if m.voltage_battery in (0, 65535) else m.voltage_battery / 1000,
                    None if m.current_battery < 0 else m.current_battery / 100,
                )
            elif mtype == "BATTERY_STATUS":
                if m.id == 0 and m.current_consumed >= 0:
                    stats.add_battery(mah=m.current_consumed)
            elif mtype == "PARAM_VALUE":
                name = _text(m.param_id)
                if name and name not in params:
                    params[name] = float(m.param_value)
            elif mtype == "AUTOPILOT_VERSION" and version_uid is None:
                version_uid = _uid_from_version(m)
            elif mtype == "STATUSTEXT":
                text = _text(m.text)
                if info.firmware is None:
                    vehicle, fw = parse_vehicle_banner(text)
                    if vehicle:
                        info.vehicle, info.firmware = vehicle, fw
                if info.aircraft_id is None:
                    uid = parse_board_uid(text)
                    if uid:
                        info.board, info.aircraft_id = uid
    finally:
        conn.close()

    if info.aircraft_id is None:
        info.aircraft_id = version_uid
    stats.apply(info)
    info.params = params
    if clock_offsets:
        info.gps_offset_s = median(clock_offsets)
    if stats.first_ts is not None:
        info.start_time = datetime.fromtimestamp(stats.first_ts, tz=timezone.utc)
        info.end_time = datetime.fromtimestamp(stats.last_ts, tz=timezone.utc)


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("ascii", "replace")
    return str(value).split("\x00", 1)[0].strip()


def _uid_from_version(m) -> str | None:
    """The 12-byte STM32 unique ID in AUTOPILOT_VERSION, formatted like ArduPilot's boot message."""
    uid2 = bytes(getattr(m, "uid2", b"") or b"")[:12]
    if any(uid2):
        h = uid2.hex().upper()
        return f"{h[0:8]} {h[8:16]} {h[16:24]}"
    if getattr(m, "uid", 0):
        return f"{m.uid:016X}"
    return None
