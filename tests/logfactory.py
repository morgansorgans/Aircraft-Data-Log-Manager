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
    table = {"Q": "Q", "B": "B", "I": "I", "H": "H", "L": "i", "e": "i", "f": "f", "Z": "64s", "N": "16s", "n": "4s", "M": "B"}
    return "".join(table[c] for c in fmt)


def write_dataflash(
    path: Path,
    start: datetime,
    points: list[tuple[float, float]],
    banner: str,
    *,
    alts: list[float] | None = None,
    speeds: list[float] | None = None,
    params: dict[str, float] | None = None,
    board_uid: str | None = None,
    modes: list[tuple[int, int]] | None = None,  # (point index, ArduPilot mode number)
    volts: list[float] | None = None,
) -> None:
    """Write a minimal ArduPilot .bin, one GPS fix (and battery sample) per second."""
    out = bytearray()
    out += _fmt(128, "FMT", "BBnNZ", "Type,Length,Name,Format,Columns")
    gps_fmt = "QBIHBHLLef"
    out += _fmt(130, "GPS", gps_fmt, "TimeUS,Status,GMS,GWk,NSats,HDop,Lat,Lng,Alt,Spd")
    out += _fmt(131, "MSG", "QZ", "TimeUS,Message")
    out += _fmt(132, "PARM", "QNf", "TimeUS,Name,Value")
    out += _fmt(133, "MODE", "QMBB", "TimeUS,Mode,ModeNum,Rsn")
    out += _fmt(134, "BAT", "QBfff", "TimeUS,Inst,Volt,Curr,CurrTot")

    def msg(type_id: int, fmt: str, *values) -> None:
        out.extend(b"\xa3\x95" + bytes([type_id]) + struct.pack("<" + _struct_fmt(fmt), *values))

    for name, value in (params or {}).items():
        msg(132, "QNf", 500_000, name.encode(), value)
    msg(131, "QZ", 1_000_000, banner.encode())
    if board_uid:
        msg(131, "QZ", 1_000_001, board_uid.encode())
    mode_at = dict(modes or [])
    gps_seconds = (start - GPS_EPOCH).total_seconds() + LEAP_SECONDS
    week, tow = divmod(gps_seconds, 7 * 86400)
    for i, (lat, lon) in enumerate(points):
        time_us = 2_000_000 + i * 1_000_000
        if i in mode_at:
            msg(133, "QMBB", time_us - 1, mode_at[i], mode_at[i], 0)
        gms = int((tow + i) * 1000)
        alt = alts[i] if alts else 100
        spd = speeds[i] if speeds else 0
        msg(130, gps_fmt, time_us, 3, gms, int(week), 12, 80, int(lat * 1e7), int(lon * 1e7), int(alt * 100), spd)
        if volts:
            msg(134, "QBfff", time_us + 1, 0, volts[i], 10.0 + i, 100.0 * i)
    path.write_bytes(bytes(out))


def write_tlog(
    path: Path,
    start: datetime,
    points: list[tuple[float, float]],
    *,
    alts: list[float] | None = None,
    speeds: list[float] | None = None,
    params: dict[str, float] | None = None,
    board_uid: str | None = None,
    modes: list[tuple[int, int]] | None = None,  # (point index, ArduPilot custom_mode)
    volts: list[float] | None = None,
    clock_error_s: float | None = None,  # ground station clock minus GPS time; None = no GPS time in the log
) -> None:
    """Write a minimal .tlog: HEARTBEATs, GPS_RAW_INT and SYS_STATUS once per second.

    *start* is the time on the ground station's clock."""
    mav = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    t0 = int(start.timestamp() * 1e6)
    out = bytearray()

    def add(msg, t_us: int) -> None:
        out.extend(struct.pack(">Q", t_us))
        out.extend(msg.pack(mav))

    mode = 0
    mode_at = dict(modes or [])
    add(mavlink.MAVLink_heartbeat_message(2, 3, 1, mode, 0, 3), t0)
    if board_uid:
        add(mavlink.MAVLink_statustext_message(6, board_uid.encode()), t0)
    for n, (name, value) in enumerate((params or {}).items()):
        add(mavlink.MAVLink_param_value_message(name.encode(), value, 9, len(params), n), t0)
    for i, (lat, lon) in enumerate(points):
        t = t0 + i * 1_000_000
        if i in mode_at:
            mode = mode_at[i]
            add(mavlink.MAVLink_heartbeat_message(2, 3, 1, mode, 0, 3), t)
        alt = int((alts[i] if alts else 100) * 1000)
        vel = int((speeds[i] if speeds else 0) * 100)
        msg = mavlink.MAVLink_gps_raw_int_message(i * 1_000_000, 3, int(lat * 1e7), int(lon * 1e7), alt, 100, 100, vel, 0, 12)
        add(msg, t)
        if clock_error_s is not None:
            gcs = mavlink.MAVLink(None, srcSystem=255, srcComponent=190)
            out.extend(struct.pack(">Q", t) + mavlink.MAVLink_system_time_message(t, 0).pack(gcs))
            gps_us = 0 if i == 0 else t - int(clock_error_s * 1e6)  # 0 until the autopilot knows the time
            add(mavlink.MAVLink_system_time_message(gps_us, i * 1000), t)
        if volts:
            add(mavlink.MAVLink_sys_status_message(0, 0, 0, 0, int(volts[i] * 1000), 1000 + i * 100, 50, 0, 0, 0, 0, 0, 0), t)
    path.write_bytes(bytes(out))


ULOG_HEADER = b"ULog\x01\x12\x35\x01"


def write_ulog(
    path: Path,
    start: datetime,
    points: list[tuple[float, float]],
    *,
    alts: list[float],
    speeds: list[float],
    params: dict[str, float],
    uuid: str,
    nav_states: list[int],
    volts: list[float],
) -> None:
    """Write a minimal PX4 .ulg with sensor_gps, battery_status and vehicle_status, one sample a second."""
    out = bytearray(ULOG_HEADER + struct.pack("<Q", 0))

    def message(kind: bytes, payload: bytes) -> None:
        out.extend(struct.pack("<HB", len(payload), kind[0]) + payload)

    def key_value(kind: bytes, key: str, value: bytes) -> None:
        message(kind, bytes([len(key)]) + key.encode() + value)

    message(b"F", b"sensor_gps:uint64_t timestamp;uint64_t time_utc_usec;double latitude_deg;double longitude_deg;"
            b"double altitude_msl_m;float vel_m_s;uint8_t fix_type;")
    message(b"F", b"battery_status:uint64_t timestamp;float voltage_v;float current_a;float discharged_mah;")
    message(b"F", b"vehicle_status:uint64_t timestamp;uint8_t nav_state;")
    key_value(b"I", f"char[{len(uuid)}] sys_uuid", uuid.encode())
    key_value(b"I", "char[3] sys_name", b"PX4")
    key_value(b"I", "uint32_t ver_sw_release", struct.pack("<I", 0x010E0300))
    for name, value in params.items():
        if float(value).is_integer():
            key_value(b"P", f"int32_t {name}", struct.pack("<i", int(value)))
        else:
            key_value(b"P", f"float {name}", struct.pack("<f", value))
    for msg_id, name in enumerate(("sensor_gps", "battery_status", "vehicle_status")):
        message(b"A", struct.pack("<BH", 0, msg_id) + name.encode())
    utc0 = int(start.timestamp() * 1e6)
    for i, (lat, lon) in enumerate(points):
        ts = 10_000_000 + i * 1_000_000
        message(b"D", struct.pack("<HQQdddfB", 0, ts, utc0 + i * 1_000_000, lat, lon, alts[i], speeds[i], 3))
        message(b"D", struct.pack("<HQfff", 1, ts, volts[i], 5.0, 50.0 * i))
        message(b"D", struct.pack("<HQB", 2, ts, nav_states[i]))
    path.write_bytes(bytes(out))
