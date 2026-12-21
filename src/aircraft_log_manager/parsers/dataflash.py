"""ArduPilot DataFlash (.bin) logs, read with pymavlink's DFReader."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from pymavlink import DFReader

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import downsample, parse_vehicle_banner, valid_latlon


def parse_dataflash(path: Path, info: LogInfo) -> None:
    if path.suffix.lower() == ".log":
        reader = DFReader.DFReader_text(str(path), zero_time_base=False)
    else:
        reader = DFReader.DFReader_binary(str(path), zero_time_base=False)

    points: list[tuple[float, float]] = []
    first_ts = last_ts = None
    try:
        while True:
            m = reader.recv_match(type=["GPS", "MSG", "VER"])
            if m is None:
                break
            mtype = m.get_type()
            if mtype == "GPS":
                if getattr(m, "Status", 0) < 3:  # 3 = 3D fix
                    continue
                lat, lon = float(m.Lat), float(m.Lng)
                if not valid_latlon(lat, lon):
                    continue
                points.append((lat, lon))
                # Once GPS time is seen DFReader's clock is UTC (unix seconds).
                if first_ts is None:
                    first_ts = m._timestamp
                last_ts = m._timestamp
            elif mtype == "MSG" and info.vehicle is None:
                vehicle, fw = parse_vehicle_banner(str(m.Message))
                if vehicle:
                    info.vehicle, info.firmware = vehicle, fw
    finally:
        close = getattr(reader, "close", None)
        if close:
            close()

    if points:
        info.latitude, info.longitude = points[0]
        info.track = downsample(points)
    if first_ts is not None:
        info.start_time = datetime.fromtimestamp(first_ts, tz=timezone.utc)
        info.end_time = datetime.fromtimestamp(last_ts, tz=timezone.utc)
