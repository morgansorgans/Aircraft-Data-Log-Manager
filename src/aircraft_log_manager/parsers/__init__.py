"""Log parsers. ``parse_log`` picks the right one from the file extension."""

from __future__ import annotations

from pathlib import Path

from aircraft_log_manager.models import LogInfo, LogType
from aircraft_log_manager.scanner import log_type_for

NO_FLIGHT_DATA = "No flight data found in this file"


def parse_log(path: Path | str) -> LogInfo:
    """Read a log's summary. Never raises: problems are reported in ``LogInfo.error``."""
    path = Path(path)
    log_type = log_type_for(path)
    info = LogInfo(path=path, log_type=log_type)
    try:
        info.size_bytes = path.stat().st_size
        if log_type is LogType.DATAFLASH:
            from aircraft_log_manager.parsers.dataflash import parse_dataflash

            parse_dataflash(path, info)
        elif log_type is LogType.TLOG:
            from aircraft_log_manager.parsers.tlog import parse_tlog

            parse_tlog(path, info)
        elif log_type is LogType.ULOG:
            from aircraft_log_manager.parsers.ulog import parse_ulog

            parse_ulog(path, info)
        else:
            info.error = "Unsupported file type"
        if info.error is None and not (info.start_time or info.vehicle or info.params or info.track):
            info.error = NO_FLIGHT_DATA
    except ImportError as exc:  # e.g. Smart App Control blocking numpy's unsigned files
        reason = (str(exc).strip() or type(exc).__name__).splitlines()[-1]
        info.error = f"Windows could not load a library needed to read this file type: {reason}"
    except Exception as exc:  # a corrupt log must not take the app down
        info.error = f"{type(exc).__name__}: {exc}"
    return info
