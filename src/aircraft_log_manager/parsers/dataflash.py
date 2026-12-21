"""ArduPilot DataFlash (.bin) logs, read with pymavlink's DFReader."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from pymavlink import DFReader

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers._track import FlightStats, parse_board_uid, parse_vehicle_banner

_TYPES = ["GPS", "MSG", "VER", "MODE", "BAT", "CURR", "PARM"]


def parse_dataflash(path: Path, info: LogInfo) -> None:
    if path.suffix.lower() == ".log":
        reader = DFReader.DFReader_text(str(path), zero_time_base=False)
    else:
        reader = DFReader.DFReader_binary(str(path), zero_time_base=False)

    stats = FlightStats()
    params: dict[str, float] = {}
    try:
        while True:
            m = reader.recv_match(type=_TYPES)
            if m is None:
                break
            mtype = m.get_type()
            if mtype == "GPS":
                if getattr(m, "I", 0) != 0:  # second GPS receiver
                    continue
                if getattr(m, "Status", 0) < 3:  # 3 = 3D fix
                    continue
                # Once GPS time is seen DFReader's clock is UTC (unix seconds).
                stats.add_fix(
                    float(m.Lat),
                    float(m.Lng),
                    m._timestamp,
                    _num(getattr(m, "Alt", None)),
                    _num(getattr(m, "Spd", None)),
                )
            elif mtype in ("BAT", "CURR"):
                if getattr(m, "Inst", getattr(m, "Instance", 0)) != 0:
                    continue
                stats.add_battery(
                    _num(getattr(m, "Volt", None)), _num(getattr(m, "Curr", None)), _num(getattr(m, "CurrTot", None))
                )
            elif mtype == "MODE":
                stats.add_mode(_mode_name(reader.flightmode))
            elif mtype == "PARM":
                name = getattr(m, "Name", None)
                if name and name not in params:  # keep the value the log started with
                    params[str(name)] = float(m.Value)
            elif mtype == "MSG":
                text = str(m.Message)
                if info.vehicle is None:
                    vehicle, fw = parse_vehicle_banner(text)
                    if vehicle:
                        info.vehicle, info.firmware = vehicle, fw
                if info.aircraft_id is None:
                    uid = parse_board_uid(text)
                    if uid:
                        info.board, info.aircraft_id = uid
    finally:
        close = getattr(reader, "close", None)
        if close:
            close()

    stats.apply(info)
    info.params = params
    if stats.first_ts is not None:
        info.start_time = datetime.fromtimestamp(stats.first_ts, tz=timezone.utc)
        info.end_time = datetime.fromtimestamp(stats.last_ts, tz=timezone.utc)


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _mode_name(mode) -> str | None:
    if not mode or str(mode).upper() == "UNKNOWN":
        return None
    return str(mode).upper()
