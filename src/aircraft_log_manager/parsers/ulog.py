"""PX4 ULog (.ulg) logs, read with pyulog."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from pyulog import ULog

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import downsample, valid_latlon

# Newer PX4 versions log "sensor_gps", older ones "vehicle_gps_position". The fused
# "vehicle_global_position" is the fallback (it has no UTC time).
_GPS_TOPICS = ["sensor_gps", "vehicle_gps_position", "vehicle_global_position"]


def parse_ulog(path: Path, info: LogInfo) -> None:
    ulog = ULog(str(path), message_name_filter_list=_GPS_TOPICS, disable_str_exceptions=True)

    info.vehicle = "PX4"
    sys_name = ulog.msg_info_dict.get("sys_name")
    if sys_name:
        info.vehicle = str(sys_name)
    ver = ulog.msg_info_dict.get("ver_sw_release")
    if isinstance(ver, int) and ver:
        # Encoded as 0xAABBCCTT: major, minor, patch, type
        info.firmware = f"v{(ver >> 24) & 0xFF}.{(ver >> 16) & 0xFF}.{(ver >> 8) & 0xFF}"

    gps = next((d for name in _GPS_TOPICS for d in ulog.data_list if d.name == name), None)
    if gps is None:
        return
    data = gps.data
    if "latitude_deg" in data:  # PX4 >= 1.14 stores degrees as doubles
        lats, lons = data["latitude_deg"], data["longitude_deg"]
    elif data["lat"].dtype.kind in "iu":  # older logs store degrees * 1e7 as integers
        lats, lons = data["lat"] / 1e7, data["lon"] / 1e7
    else:
        lats, lons = data["lat"], data["lon"]
    fixes = data.get("fix_type")
    utc = data.get("time_utc_usec")
    stamps = data["timestamp"]  # microseconds since boot

    points: list[tuple[float, float]] = []
    first_idx = last_idx = None
    for i in range(len(stamps)):
        if fixes is not None and fixes[i] < 3:
            continue
        lat, lon = float(lats[i]), float(lons[i])
        if not valid_latlon(lat, lon):
            continue
        points.append((lat, lon))
        if first_idx is None:
            first_idx = i
        last_idx = i

    if points:
        info.latitude, info.longitude = points[0]
        info.track = downsample(points)
    if first_idx is not None and utc is not None and utc[first_idx] > 0:
        start = datetime.fromtimestamp(utc[first_idx] / 1e6, tz=timezone.utc)
        info.start_time = start
        info.end_time = start + timedelta(microseconds=int(stamps[last_idx] - stamps[first_idx]))
