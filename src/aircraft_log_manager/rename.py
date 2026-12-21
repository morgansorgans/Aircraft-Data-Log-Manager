"""Batch rename: build a preview plan from a template, then apply it.

Kept free of any UI code so it can be unit tested and reused from scripts.

Template fields (Python ``str.format`` syntax):

    {name}       original file name without extension
    {ext}        original extension without the dot, e.g. "bin"
    {type}       log type: bin, tlog or ulg
    {index}      1-based position in the selection (use {index:03d} for 001, 002, ...)
    {start}      start time as a datetime, use a strftime format: {start:%Y-%m-%d_%H-%M-%S}
    {date}       start date, YYYY-MM-DD
    {time}       start time, HH-MM-SS
    {vehicle}    e.g. ArduCopter, PX4
    {firmware}   e.g. V4.5.1

The prefix and suffix are added around whatever the template produces. The original
extension is always kept.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from aircraft_log_manager.models import LogInfo

DEFAULT_TEMPLATE = "{start:%Y-%m-%d_%H-%M-%S}_{vehicle}"


@dataclass(frozen=True)
class Token:
    """A building block the rename window offers as a button."""

    label: str
    text: str
    group: str
    tip: str = ""


TOKENS: list[Token] = [
    Token("Date", "{date}", "Date & time", "Start date, YYYY-MM-DD"),
    Token("Time", "{time}", "Date & time", "Start time, HH-MM-SS"),
    Token("Date + time", "{start:%Y-%m-%d_%H-%M-%S}", "Date & time", "YYYY-MM-DD_HH-MM-SS"),
    Token("Compact date", "{start:%Y%m%d}", "Date & time", "YYYYMMDD"),
    Token("Year", "{start:%Y}", "Date & time"),
    Token("Month", "{start:%m}", "Date & time", "01-12"),
    Token("Month name", "{start:%b}", "Date & time", "Jan, Feb, ..."),
    Token("Day", "{start:%d}", "Date & time", "01-31"),
    Token("Hour", "{start:%H}", "Date & time", "00-23"),
    Token("Minute", "{start:%M}", "Date & time"),
    Token("Vehicle", "{vehicle}", "Aircraft & file", "e.g. ArduCopter, PX4"),
    Token("Firmware", "{firmware}", "Aircraft & file", "e.g. V4.5.1"),
    Token("Log type", "{type}", "Aircraft & file", "bin, tlog or ulg"),
    Token("Original name", "{name}", "Aircraft & file", "The current file name without extension"),
    Token("Counter 1, 2, 3", "{index}", "Aircraft & file", "Position in the selection"),
    Token("Counter 001", "{index:03d}", "Aircraft & file", "Position in the selection, zero padded"),
    Token("_", "_", "Separators", "Underscore"),
    Token("-", "-", "Separators", "Dash"),
    Token("space", " ", "Separators", "Space"),
]

PRESETS: dict[str, str] = {
    "Date + time + vehicle": DEFAULT_TEMPLATE,
    "Date + vehicle + counter": "{date}_{vehicle}_{index:03d}",
    "Date + time": "{start:%Y-%m-%d_%H-%M-%S}",
    "Vehicle + date + time": "{vehicle}_{start:%Y-%m-%d_%H-%M-%S}",
    "Compact date + time + log type": "{start:%Y%m%d_%H%M%S}_{type}",
    "Date + original name": "{date}_{name}",
    "Keep original name": "{name}",
    "Counter only": "log_{index:03d}",
}

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


class Status(str, Enum):
    OK = "ok"
    UNCHANGED = "unchanged"
    MISSING_DATA = "missing data"
    CONFLICT = "name conflict"
    BAD_TEMPLATE = "bad template"


@dataclass
class RenameItem:
    log: LogInfo
    new_path: Path
    status: Status
    message: str = ""

    @property
    def will_rename(self) -> bool:
        return self.status is Status.OK


class _MissingField(Exception):
    pass


class _Fields(dict):
    def __missing__(self, key: str):
        raise KeyError(key)

    def __getitem__(self, key: str):
        value = super().__getitem__(key)
        if value is None:
            raise _MissingField(key)
        return value


def sanitize_filename(name: str) -> str:
    """Make a string safe to use as a Windows file name."""
    name = _INVALID_CHARS.sub("_", name).strip().rstrip(".")
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    return name or "_"


def _fields(log: LogInfo, index: int, local_time: bool) -> _Fields:
    start = log.start_time
    if start is not None and local_time:
        start = start.astimezone()
    return _Fields(
        name=log.path.stem,
        ext=log.path.suffix.lstrip("."),
        type=log.log_type.value,
        index=index,
        start=start,
        date=start.strftime("%Y-%m-%d") if start else None,
        time=start.strftime("%H-%M-%S") if start else None,
        vehicle=log.vehicle,
        firmware=log.firmware,
    )


def preview_name(template: str, log: LogInfo, index: int = 1, local_time: bool = False) -> str | None:
    """What *template* produces for one log (without prefix/suffix/extension), or None if it can't."""
    try:
        return (template or "{name}").format_map(_fields(log, index, local_time))
    except (_MissingField, KeyError, ValueError, IndexError, AttributeError):
        return None


def plan_renames(
    logs: list[LogInfo],
    template: str = DEFAULT_TEMPLATE,
    prefix: str = "",
    suffix: str = "",
    local_time: bool = False,
) -> list[RenameItem]:
    """Work out the new name for every log without touching the disk (except to check for clashes)."""
    plan: list[RenameItem] = []
    claimed: dict[Path, RenameItem] = {}
    sources = {log.path.resolve() for log in logs}

    for i, log in enumerate(logs, start=1):
        try:
            stem = (template or "{name}").format_map(_fields(log, i, local_time))
        except _MissingField as exc:
            plan.append(RenameItem(log, log.path, Status.MISSING_DATA, f"log has no {exc.args[0]}"))
            continue
        except (KeyError, ValueError, IndexError, AttributeError) as exc:
            plan.append(RenameItem(log, log.path, Status.BAD_TEMPLATE, f"template error: {exc}"))
            continue

        new_name = sanitize_filename(f"{prefix}{stem}{suffix}") + log.path.suffix
        new_path = log.path.with_name(new_name)
        key = new_path.resolve()

        if key == log.path.resolve():
            plan.append(RenameItem(log, new_path, Status.UNCHANGED))
            continue
        if key in claimed:
            item = RenameItem(log, new_path, Status.CONFLICT, f"same name as {claimed[key].log.path.name}")
        elif new_path.exists() and key not in sources:
            item = RenameItem(log, new_path, Status.CONFLICT, "a file with this name already exists")
        else:
            item = RenameItem(log, new_path, Status.OK)
        claimed.setdefault(key, item)
        plan.append(item)
    return plan


def apply_renames(plan: list[RenameItem]) -> list[tuple[RenameItem, str | None]]:
    """Rename every OK item. Returns (item, error message or None) for each attempted rename.

    Renames go through a temporary name first so that swaps within the selection
    (a -> b while b -> a) work.
    """
    todo = [item for item in plan if item.will_rename]
    staged: list[tuple[RenameItem, Path]] = []
    results: list[tuple[RenameItem, str | None]] = []
    for n, item in enumerate(todo):
        tmp = item.log.path.with_name(f".~alm_rename_{os.getpid()}_{n}{item.log.path.suffix}")
        try:
            os.rename(item.log.path, tmp)
            staged.append((item, tmp))
        except OSError as exc:
            results.append((item, str(exc)))
    for item, tmp in staged:
        try:
            if item.new_path.exists():
                raise FileExistsError(f"{item.new_path.name} already exists")
            os.rename(tmp, item.new_path)
            item.log.path = item.new_path
            results.append((item, None))
        except OSError as exc:
            os.rename(tmp, item.log.path)  # put it back
            results.append((item, str(exc)))
    return results
