"""Build tiny synthetic logs for the tests, so no real flight logs need to be committed."""

from __future__ import annotations

import struct
from datetime import datetime, timezone
from pathlib import Path

from pymavlink.dialects.v20 import ardupilotmega as mavlink

GPS_EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)
LEAP_SECONDS = 18


def _fmt(msg_type: int, name: str, fmt: str, columns: str) -> bytes:
    length = 3 + struct.calcsize("<" + _struct_fmt(fmt))
    return b"\xa3\x95\x80" + struct.pack(
        "<BB4s16s64s", msg_type, length, name.encode(), fmt.encode(), columns.encode()
    )


def _struct_fmt(fmt: str) -> str:
    table = {"Q": "Q", "B": "B", "I": "I", "H": "H", "L": "i", "e": "i", "f": "f", "Z": "64s", "N": "16s", "n": "4s"}
    return "".join(table[c] for c in fmt)


def write_dataflash(path: Path, start: datetime, points: list[tuple[float, float]], banner: str) -> None:
    """Write a minimal ArduPilot .bin with FMT, MSG and GPS messages, one GPS fix per second."""
    out = bytearray()
    out += _fmt(128, "FMT", "BBnNZ", "Type,Length,Name,Format,Columns")
    gps_fmt = "QBIHBHLLe"
    out += _fmt(130, "GPS", gps_fmt, "TimeUS,Status,GMS,GWk,NSats,HDop,Lat,Lng,Alt")
    out += _fmt(131, "MSG", "QZ", "TimeUS,Message")

    out += b"\xa3\x95" + bytes([131]) + struct.pack("<Q64s", 1_000_000, banner.encode())
    gps_seconds = (start - GPS_EPOCH).total_seconds() + LEAP_SECONDS
    week, tow = divmod(gps_seconds, 7 * 86400)
    for i, (lat, lon) in enumerate(points):
        time_us = 2_000_000 + i * 1_000_000
        gms = int((tow + i) * 1000)
        out += b"\xa3\x95" + bytes([130]) + struct.pack(
            "<" + _struct_fmt(gps_fmt), time_us, 3, gms, int(week), 12, 80, int(lat * 1e7), int(lon * 1e7), 10000
        )
    path.write_bytes(bytes(out))


def write_tlog(path: Path, start: datetime, points: list[tuple[float, float]]) -> None:
    """Write a minimal .tlog: a HEARTBEAT then one GPS_RAW_INT per second."""
    mav = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    t0 = int(start.timestamp() * 1e6)
    out = bytearray()

    def add(msg, t_us: int) -> None:
        out.extend(struct.pack(">Q", t_us))
        out.extend(msg.pack(mav))

    add(mavlink.MAVLink_heartbeat_message(2, 3, 0, 0, 0, 3), t0)
    for i, (lat, lon) in enumerate(points):
        msg = mavlink.MAVLink_gps_raw_int_message(i * 1_000_000, 3, int(lat * 1e7), int(lon * 1e7), 0, 100, 100, 0, 0, 12)
        add(msg, t0 + i * 1_000_000)
    path.write_bytes(bytes(out))
