"""Plain data types shared by the parsers, rename logic and UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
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
    start_time: datetime | None = None  # UTC, from GPS time when available
    end_time: datetime | None = None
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
