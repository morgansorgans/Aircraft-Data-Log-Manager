"""PX4 ULog (.ulg) logs, read with pyulog."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from pyulog import ULog

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import FlightStats

# Newer PX4 versions log "sensor_gps", older ones "vehicle_gps_position". The fused
# "vehicle_global_position" is the fallback (it has no UTC time).
_GPS_TOPICS = ["sensor_gps", "vehicle_gps_position", "vehicle_global_position"]
_TOPICS = [*_GPS_TOPICS, "battery_status", "vehicle_status"]

# vehicle_status.nav_state, named as QGroundControl shows them.
_NAV_STATES = {
    0: "MANUAL",
    1: "ALTITUDE",
    2: "POSITION",
    3: "MISSION",
    4: "HOLD",
    5: "RETURN",
    10: "ACRO",
    12: "DESCEND",
    13: "TERMINATION",
    14: "OFFBOARD",
    15: "STABILIZED",
    17: "TAKEOFF",
    18: "LAND",
    19: "FOLLOW",
    20: "PRECISION LAND",
    21: "ORBIT",
    22: "VTOL TAKEOFF",
}


def parse_ulog(path: Path, info: LogInfo) -> None:
    ulog = ULog(str(path), message_name_filter_list=_TOPICS, disable_str_exceptions=True)

    meta = ulog.msg_info_dict
    info.vehicle = str(meta.get("sys_name") or "PX4")
    ver = meta.get("ver_sw_release")
    if isinstance(ver, int) and ver:
        # Encoded as 0xAABBCCTT: major, minor, patch, type
        info.firmware = f"v{(ver >> 24) & 0xFF}.{(ver >> 16) & 0xFF}.{(ver >> 8) & 0xFF}"
    if meta.get("ver_hw"):
        info.board = str(meta["ver_hw"])
    if meta.get("sys_uuid"):
        info.aircraft_id = str(meta["sys_uuid"])
    info.params = {str(k): float(v) for k, v in ulog.initial_parameters.items()}

    topics = {}
    for d in ulog.data_list:
        if d.multi_id == 0:
            topics.setdefault(d.name, d)

    stats = FlightStats()
    status = topics.get("vehicle_status")
    if status is not None and "nav_state" in status.data:
        for state in status.data["nav_state"]:
            stats.add_mode(_NAV_STATES.get(int(state), f"NAV_STATE {int(state)}"))

    battery = topics.get("battery_status")
    if battery is not None:
        b = battery.data
        volts, amps, mah = b.get("voltage_v"), b.get("current_a"), b.get("discharged_mah")
        for i in range(len(b["timestamp"])):
            stats.add_battery(
                None if volts is None else float(volts[i]),
                None if amps is None else float(amps[i]),
                None if mah is None else float(mah[i]),
            )

    gps = next((topics[name] for name in _GPS_TOPICS if name in topics), None)
    if gps is not None:
        _read_gps(gps.data, stats, info)
    stats.apply(info)


def _read_gps(data, stats: FlightStats, info: LogInfo) -> None:
    if "latitude_deg" in data:  # PX4 >= 1.14 stores degrees as doubles
        lats, lons = data["latitude_deg"], data["longitude_deg"]
    elif data["lat"].dtype.kind in "iu":  # older logs store degrees * 1e7 as integers
        lats, lons = data["lat"] / 1e7, data["lon"] / 1e7
    else:
        lats, lons = data["lat"], data["lon"]
    if "altitude_msl_m" in data:
        alts = data["altitude_msl_m"]
    elif "alt" in data:
        alts = data["alt"] / 1000 if data["alt"].dtype.kind in "iu" else data["alt"]
    else:
        alts = None
    speeds = data.get("vel_m_s")
    fixes = data.get("fix_type")
    utc = data.get("time_utc_usec")
    stamps = data["timestamp"]  # microseconds since boot

    first_idx = last_idx = None
    for i in range(len(stamps)):
        if fixes is not None and fixes[i] < 3:
            continue
        ok = stats.add_fix(
            float(lats[i]),
            float(lons[i]),
            alt_m=None if alts is None else float(alts[i]),
            speed_ms=None if speeds is None else float(speeds[i]),
        )
        if ok:
            if first_idx is None:
                first_idx = i
            last_idx = i

    if first_idx is not None and utc is not None and utc[first_idx] > 0:
        start = datetime.fromtimestamp(utc[first_idx] / 1e6, tz=timezone.utc)
        info.start_time = start
        info.end_time = start + timedelta(microseconds=int(stamps[last_idx] - stamps[first_idx]))
