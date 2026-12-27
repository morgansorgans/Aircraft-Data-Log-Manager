"""Find log files on disk."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterable, Iterator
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


# Windows sets these on files that are only in the cloud. Reading such a file downloads it.
_ONLINE_ONLY = 0x400000 | stat.FILE_ATTRIBUTE_OFFLINE  # RECALL_ON_DATA_ACCESS, which ``stat`` has no name for


def is_online_only(path: Path) -> bool:
    """Whether OneDrive (or similar) would have to download the file. Checking doesn't download it."""
    try:
        return bool(getattr(os.stat(path), "st_file_attributes", 0) & _ONLINE_ONLY)
    except OSError:
        return False


def find_logs(
    paths: Iterable[Path | str], recursive: bool = True, stopped: Callable[[], bool] = lambda: False
) -> Iterator[Path]:
    """Yield every supported log file in ``paths`` (files or folders), without duplicates.

    ``stopped`` is asked before each file, so a search through a huge folder can be ended early.
    """
    seen: set[Path] = set()
    for p in map(Path, paths):
        if p.is_file():
            candidates: Iterable[Path] = [p]
        elif p.is_dir():
            candidates = p.rglob("*") if recursive else p.glob("*")
        else:
            continue
        for c in candidates:
            if stopped():
                return
            if log_type_for(c) is not LogType.UNKNOWN and c.is_file():
                key = c.resolve()
                if key not in seen:
                    seen.add(key)
                    yield c
