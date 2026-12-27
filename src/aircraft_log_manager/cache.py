"""Remembers what was read from each log, so a log that was loaded before opens without reading it again.

A log counts as unchanged while its file ID, size and modified time stay the same. Checking those
doesn't open the file, so OneDrive has no reason to download it, and renaming a log or moving it
within its drive changes none of them. A copy of a log has a new ID, so it is read once more.

No UI code here, so it can be unit tested.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import threading
import zlib
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers import NO_FLIGHT_DATA
from aircraft_log_manager.scanner import log_type_for

# Oldest entries beyond this are dropped at start. An entry takes about 10 to 20 KB.
MAX_LOGS = 20_000

# What the parsers fill in. Everything else in LogInfo is worked out again after loading.
_FIELDS = (
    "start_time", "end_time", "gps_offset_s", "vehicle", "firmware", "latitude", "longitude", "track", "error",
    "board", "aircraft_id", "max_alt_m", "max_speed_ms", "distance_m", "max_home_dist_m", "min_voltage_v",
    "max_current_a", "used_mah", "modes", "params",
)  # fmt: skip


class FileState(NamedTuple):
    """Changes whenever the contents of a log file do."""

    file_id: str
    size: int
    modified_ns: int
    suffix: str  # decides which parser reads the file


def file_state(path: Path) -> FileState | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not st.st_ino:  # a drive without file IDs
        return None
    return FileState(f"{st.st_dev}-{st.st_ino}", st.st_size, st.st_mtime_ns, path.suffix.lower())


class LogCache:
    """Log summaries kept in a small database. Can be used from several threads.

    Never raises for a missing, damaged or locked database: the logs are just read again.
    """

    def __init__(self, file: Path) -> None:
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            try:
                self._db = self._open(file)
            except sqlite3.OperationalError:
                raise  # e.g. in use by another copy of the app: leave it alone
            except sqlite3.DatabaseError:  # damaged
                for name in (file.name, f"{file.name}-wal", f"{file.name}-shm"):
                    file.with_name(name).unlink(missing_ok=True)
                self._db = self._open(file)
        except (OSError, sqlite3.Error):
            pass

    @staticmethod
    def _open(file: Path) -> sqlite3.Connection:
        db = sqlite3.connect(file, timeout=5, check_same_thread=False, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS logs (file_id TEXT PRIMARY KEY, size INTEGER, modified_ns INTEGER,"
                " suffix TEXT, reader TEXT, data BLOB)"
            )
            # Another version of the app may read more, or read it differently.
            db.execute("DELETE FROM logs WHERE reader != ?", (_reader_version(),))
            db.execute(
                "DELETE FROM logs WHERE rowid <= (SELECT rowid FROM logs ORDER BY rowid DESC LIMIT 1 OFFSET ?)",
                (MAX_LOGS,),
            )
        except BaseException:
            db.close()
            raise
        return db

    def get(self, path: Path) -> LogInfo | None:
        """The saved summary of the log, or None if it has to be read."""
        state = file_state(path)
        if self._db is None or state is None:
            return None
        try:
            with self._lock:
                row = self._db.execute(
                    "SELECT data FROM logs WHERE file_id = ? AND size = ? AND modified_ns = ? AND suffix = ?"
                    " AND reader = ?",
                    (*state, _reader_version()),
                ).fetchone()
            return _unpack(row[0], path, state.size) if row else None
        except (sqlite3.Error, zlib.error, ValueError, TypeError, KeyError):
            return None

    def put(self, state: FileState | None, info: LogInfo) -> None:
        """Save a freshly read log. *state* is its ``file_state`` from before it was read."""
        if self._db is None or state is None:
            return
        if info.error not in (None, NO_FLIGHT_DATA):
            return  # may work next time, e.g. a failed download
        if file_state(info.path) != state:
            return  # still being written
        try:
            data = _pack(info)
            with self._lock:
                self._db.execute(
                    "INSERT OR REPLACE INTO logs VALUES (?, ?, ?, ?, ?, ?)", (*state, _reader_version(), data)
                )
        except (sqlite3.Error, ValueError, TypeError):
            pass

    def clear(self) -> None:
        if self._db is not None:
            try:
                with self._lock:
                    self._db.execute("DELETE FROM logs")
                    self._db.execute("VACUUM")
            except sqlite3.Error:
                pass

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None


def _pack(info: LogInfo) -> bytes:
    values = {name: getattr(info, name) for name in _FIELDS}
    for name in ("start_time", "end_time"):
        values[name] = values[name] and values[name].isoformat()
    return zlib.compress(json.dumps(values, separators=(",", ":")).encode(), 3)


def _unpack(data: bytes, path: Path, size: int) -> LogInfo:
    values = json.loads(zlib.decompress(data))
    for name in ("start_time", "end_time"):
        values[name] = values[name] and datetime.fromisoformat(values[name])
    values["track"] = [(lat, lon) for lat, lon in values["track"]]
    return LogInfo(path=path, log_type=log_type_for(path), size_bytes=size, **values)


_version: str | None = None


def _reader_version() -> str:
    """Changes when the code that reads logs does, so an update never shows details an older version saved."""
    global _version
    if _version is None:
        folder = Path(__file__).parent
        digest = hashlib.sha256()
        if getattr(sys, "frozen", False):  # the .exe has no source files, so any new build counts as a change
            st = os.stat(sys.executable)
            digest.update(f"{st.st_size} {st.st_mtime_ns}".encode())
        else:
            for file in [Path(__file__), folder / "models.py", *sorted((folder / "parsers").glob("*.py"))]:
                digest.update(file.read_bytes())
        _version = digest.hexdigest()[:16]
    return _version
