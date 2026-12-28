"""Sort logs into one folder per group, by copying or moving them.

These are often the only copy of a flight, so nothing is ever overwritten, and a log is deleted
from its old place only once a complete, identical copy is in the new one. No UI code here, so it
can be unit tested.
"""

from __future__ import annotations

import errno
import os
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from aircraft_log_manager.headings import LogGroup
from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.rename import sanitize_filename

_CHUNK = 1024 * 1024
_WIN_NOT_SAME_DEVICE = 17
_SAME_TIME_NS = 2_000_000_000  # some drives store times to 2 seconds


class Stopped(Exception):
    """The user stopped the copy. The log is still where it was."""


class Status(str, Enum):
    OK = "ok"
    RENAMED = "new name, as this one is taken"
    IN_PLACE = "already in this folder"
    ALREADY_THERE = "already has a copy there"
    MISSING = "file not found"


@dataclass
class FolderItem:
    log: LogInfo
    target: Path
    status: Status

    @property
    def will_act(self) -> bool:
        return self.status in (Status.OK, Status.RENAMED)


def folder_names(groups: Sequence[LogGroup]) -> list[str]:
    """A different, valid folder name for each group."""
    names: list[str] = []
    used: set[str] = set()
    for group in groups:
        base = name = sanitize_filename(group.folder or group.label)
        n = 2
        while name.casefold() in used:
            name = f"{base} ({n})"
            n += 1
        used.add(name.casefold())
        names.append(name)
    return names


def plan_folders(groups: Sequence[LogGroup], logs: Sequence[LogInfo], dest: Path) -> list[FolderItem]:
    """Work out where each of *logs* goes below *dest*, without changing anything on disk.

    *groups* should be made from every loaded log, so the folders match the headings in the list.
    """
    wanted = {id(log) for log in logs}
    plan: list[FolderItem] = []
    claimed: set[str] = set()
    for group, name in zip(groups, folder_names(groups)):
        for log in group.logs:
            if id(log) in wanted:
                plan.append(_plan_one(log, dest / name, claimed))
    return plan


def _plan_one(log: LogInfo, folder: Path, claimed: set[str]) -> FolderItem:
    try:
        source = os.stat(log.path)
    except OSError:
        return FolderItem(log, folder / log.path.name, Status.MISSING)
    n = 1
    while True:
        # Flight controllers reuse names like 00000001.BIN, so different logs often share one.
        target = folder / (log.path.name if n == 1 else f"{log.path.stem} ({n}){log.path.suffix}")
        n += 1
        key = str(target).casefold()
        if key in claimed:
            continue
        try:
            there = os.stat(target)
        except FileNotFoundError:
            there = None
        if there is None:
            claimed.add(key)
            return FolderItem(log, target, Status.OK if n == 2 else Status.RENAMED)
        if os.path.samestat(there, source):
            claimed.add(key)
            return FolderItem(log, target, Status.IN_PLACE)
        if there.st_size == source.st_size and abs(there.st_mtime_ns - source.st_mtime_ns) <= _SAME_TIME_NS:
            return FolderItem(log, target, Status.ALREADY_THERE)


def copy_log(source: Path, target: Path, stopped: Callable[[], bool] = lambda: False, verify: bool = False) -> None:
    """Copy a log without ever replacing a file. *target* appears only once it is complete."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(errno.EEXIST, "a file with this name is already there", str(target))
    temp = target.with_name(f".~alm_copy_{os.getpid()}_{target.name}.tmp")
    try:
        with open(source, "rb") as src, open(temp, "wb") as dst:
            while chunk := src.read(_CHUNK):
                if stopped():
                    raise Stopped
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        shutil.copystat(source, temp)
        if verify and not _same_contents(source, temp, stopped):
            raise OSError("the copy doesn't match the original")
        _rename(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def move_log(source: Path, target: Path, stopped: Callable[[], bool] = lambda: False) -> None:
    """Move a log without ever replacing a file."""
    if stopped():
        raise Stopped
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        _rename(source, target)  # within a drive: instant, and OneDrive downloads nothing
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != _WIN_NOT_SAME_DEVICE:
            raise
    copy_log(source, target, stopped, verify=True)
    try:
        os.unlink(source)
    except OSError as exc:
        raise OSError(f"copied to {target}, but the original couldn't be deleted: {exc}") from exc


def _rename(source: Path, target: Path) -> None:
    if target.exists():  # Windows refuses to replace a file by itself, other systems don't
        raise FileExistsError(errno.EEXIST, "a file with this name is already there", str(target))
    os.rename(source, target)


def _same_contents(a: Path, b: Path, stopped: Callable[[], bool]) -> bool:
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            if stopped():
                raise Stopped
            x, y = fa.read(_CHUNK), fb.read(_CHUNK)
            if x != y:
                return False
            if not x:
                return True
