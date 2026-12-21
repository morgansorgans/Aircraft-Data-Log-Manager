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

    @property
    def duration_s(self) -> float | None:
        if self.start_time and self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return None

    @property
    def has_position(self) -> bool:
        return self.latitude is not None and self.longitude is not None
