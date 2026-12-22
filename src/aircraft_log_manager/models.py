"""Plain data types shared by the parsers, rename logic and UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path


class LogType(str, Enum):
    DATAFLASH = "bin"  # ArduPilot onboard DataFlash log (.bin / .log)
    TLOG = "tlog"  # MAVLink telemetry log recorded by a ground station
    ULOG = "ulg"  # PX4 ULog
    UNKNOWN = "unknown"


@dataclass
class LogInfo:
    """Summary of one log file. Fields are None when the log does not contain them."""

    path: Path
    log_type: LogType
    size_bytes: int = 0
    start_time: datetime | None = None  # UTC, from GPS time when available, with any correction applied
    end_time: datetime | None = None
    time_offset_s: float = 0.0  # correction included in start_time and end_time (see timefix.py)
    gps_offset_s: float | None = None  # GPS time minus the recorded time, for logs stamped by another clock
    vehicle: str | None = None  # e.g. "ArduCopter", "ArduPlane", "PX4"
    firmware: str | None = None  # e.g. "V4.5.1"
    latitude: float | None = None  # first good GPS fix
    longitude: float | None = None
    track: list[tuple[float, float]] = field(default_factory=list)  # downsampled lat/lon
    error: str | None = None
    board: str | None = None  # flight controller, e.g. "CubeOrange"
    aircraft_id: str | None = None  # flight controller's unique hardware ID, when the log has it
    flight_group: int | None = None  # logs of the same flight share a number (see grouping.py)
    flight_types: str = ""  # file types recorded for this log's flight, e.g. "bin+tlog"
    overlap_group: int | None = None  # logs whose times overlap share a number; None if nothing overlaps
    overlap_start: datetime | None = None  # when the first log of the overlap group starts
    overlap_logs: int = 0  # number of logs in the overlap group, including this one
    overlap_flights: int = 0  # number of different flights among them

    # Flight statistics, worked out from GPS and battery data.
    max_alt_m: float | None = None  # highest point above the first GPS fix
    max_speed_ms: float | None = None  # GPS ground speed
    distance_m: float | None = None  # distance travelled while moving
    max_home_dist_m: float | None = None  # furthest point from the first GPS fix
    min_voltage_v: float | None = None
    max_current_a: float | None = None
    used_mah: float | None = None
    modes: list[str] = field(default_factory=list)  # flight modes in the order first used
    params: dict[str, float] = field(default_factory=dict)  # parameter values at the start of the log

    @property
    def recorded_start(self) -> datetime | None:
        """The start time as written in the file, without any correction."""
        return self.start_time and self.start_time - timedelta(seconds=self.time_offset_s)

    @property
    def recorded_end(self) -> datetime | None:
        return self.end_time and self.end_time - timedelta(seconds=self.time_offset_s)

    @property
    def has_gps_clock(self) -> bool:
        """Whether the log's own times come from GPS. A .tlog uses the ground station's clock instead."""
        return self.log_type in (LogType.DATAFLASH, LogType.ULOG)

    def set_time_offset(self, seconds: float) -> None:
        """Correct the times to *seconds* after the recorded ones, replacing any earlier correction."""
        shift = timedelta(seconds=seconds - self.time_offset_s)
        start = self.start_time and self.start_time + shift
        end = self.end_time and self.end_time + shift
        self.start_time, self.end_time, self.time_offset_s = start, end, seconds

    @property
    def duration_s(self) -> float | None:
        if self.start_time and self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return None

    @property
    def aircraft_key(self) -> str:
        """Identifies the aircraft: its flight controller ID, or the vehicle type if the log has no ID."""
        if self.aircraft_id:
            return self.aircraft_id
        return f"{self.vehicle or 'Unknown'} (no ID)"

    @property
    def has_position(self) -> bool:
        return self.latitude is not None and self.longitude is not None
