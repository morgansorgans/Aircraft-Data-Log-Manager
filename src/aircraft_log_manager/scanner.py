"""Find log files on disk."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path

from aircraft_log_manager.models import LogType

EXTENSIONS: dict[str, LogType] = {
    ".bin": LogType.DATAFLASH,
    ".log": LogType.DATAFLASH,  # older ArduPilot text/binary dataflash logs
    ".tlog": LogType.TLOG,
    ".ulg": LogType.ULOG,
}


def log_type_for(path: Path) -> LogType:
    return EXTENSIONS.get(path.suffix.lower(), LogType.UNKNOWN)


def find_logs(paths: Iterable[Path | str], recursive: bool = True) -> Iterator[Path]:
    """Yield every supported log file in ``paths`` (files or folders), without duplicates."""
    seen: set[Path] = set()
    for p in map(Path, paths):
        if p.is_file():
            candidates: Iterable[Path] = [p]
        elif p.is_dir():
            candidates = p.rglob("*") if recursive else p.glob("*")
        else:
            continue
        for c in candidates:
            if c.is_file() and log_type_for(c) is not LogType.UNKNOWN:
                key = c.resolve()
                if key not in seen:
                    seen.add(key)
                    yield c
