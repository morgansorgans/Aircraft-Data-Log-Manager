import os
import shutil
import sqlite3
from dataclasses import fields
from datetime import datetime, timezone

import pytest

from aircraft_log_manager import cache as cache_module
from aircraft_log_manager.cache import LogCache, file_state
from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers import parse_log
from logfactory import write_dataflash, write_tlog, write_ulog

START = datetime(2024, 6, 1, 12, 30, 0, tzinfo=timezone.utc)
POINTS = [(47.397742 + i * 1e-4, 8.545594 + i * 1e-4) for i in range(10)]
BANNER = "ArduCopter V4.5.1 (12345678)"


@pytest.fixture
def cache(tmp_path):
    c = LogCache(tmp_path / "cache" / "logs.db")
    yield c
    c.close()


def _load(cache, path):
    before = file_state(path)
    info = parse_log(path)
    cache.put(before, info)
    return info


def _bin(path, start=START):
    write_dataflash(path, start, POINTS, BANNER, params={"ARMING_CHECK": 1.0}, modes=[(0, 0), (3, 5)])
    return path


@pytest.mark.parametrize("kind", ["bin", "tlog", "ulg"])
def test_gives_back_exactly_what_was_read(cache, tmp_path, kind):
    path = tmp_path / f"flight.{kind}"
    if kind == "bin":
        _bin(path)
    elif kind == "tlog":
        write_tlog(path, START, POINTS)
    else:
        flat = [1.0] * len(POINTS)
        write_ulog(
            path, START, POINTS, alts=flat, speeds=flat, params={"BAT1_N_CELLS": 4.0}, uuid="0001", nav_states=[3] * len(POINTS),
            volts=flat,
        )  # fmt: skip
    assert cache.get(path) is None
    info = _load(cache, path)
    assert info.error is None
    assert cache.get(path) == info


def test_every_field_is_saved_or_worked_out_after_loading():
    after_loading = {
        "path", "log_type", "size_bytes", "time_offset_s", "flight_group", "flight_types", "overlap_group",
        "overlap_start", "overlap_logs", "overlap_flights",
    }  # fmt: skip
    assert {f.name for f in fields(LogInfo)} == after_loading | set(cache_module._FIELDS)


def test_survives_restart_rename_and_move(cache, tmp_path):
    info = _load(cache, _bin(tmp_path / "a.bin"))
    cache.close()
    (tmp_path / "sub").mkdir()
    new = (tmp_path / "a.bin").rename(tmp_path / "sub" / "renamed.BIN")
    again = LogCache(tmp_path / "cache" / "logs.db")
    found = again.get(new)
    again.close()
    assert found.path == new
    assert (found.start_time, found.track, found.params) == (info.start_time, info.track, info.params)


def test_changed_or_replaced_file_is_read_again(cache, tmp_path):
    path = _bin(tmp_path / "a.bin")
    _load(cache, path)
    times = os.stat(path)
    # Same name, size and modified time, but another file: how a corrected log replaces the original.
    other = _bin(tmp_path / "b.bin", datetime(2025, 1, 1, tzinfo=timezone.utc))
    os.utime(other, ns=(times.st_atime_ns, times.st_mtime_ns))
    os.replace(other, path)
    assert os.stat(path).st_size == times.st_size
    assert cache.get(path) is None
    _load(cache, path)
    with path.open("ab") as fh:
        fh.write(b"more")
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
    assert cache.get(path) is None
    _load(cache, path)
    os.utime(path, (1, 1))
    assert cache.get(path) is None


def test_file_that_grew_while_being_read_is_not_saved(cache, tmp_path):
    path = _bin(tmp_path / "a.bin")
    before = file_state(path)
    info = parse_log(path)
    with path.open("ab") as fh:
        fh.write(b"more")
    cache.put(before, info)
    assert cache.get(path) is None


def test_failed_reads_are_tried_again(cache, tmp_path):
    path = tmp_path / "broken.ulg"
    path.write_bytes(b"not a ulog")
    assert _load(cache, path).error
    assert cache.get(path) is None


def test_other_reader_version_is_not_used(cache, tmp_path, monkeypatch):
    path = _bin(tmp_path / "a.bin")
    _load(cache, path)
    monkeypatch.setattr(cache_module, "_version", "newer")
    assert cache.get(path) is None


def test_oldest_logs_are_dropped(cache, tmp_path, monkeypatch):
    paths = [_bin(tmp_path / f"{i}.bin") for i in range(4)]
    for p in paths:
        _load(cache, p)
    cache.close()
    monkeypatch.setattr(cache_module, "MAX_LOGS", 2)
    again = LogCache(tmp_path / "cache" / "logs.db")
    assert [again.get(p) is not None for p in paths] == [False, False, True, True]
    again.close()


def test_clear(cache, tmp_path):
    path = _bin(tmp_path / "a.bin")
    _load(cache, path)
    cache.clear()
    assert cache.get(path) is None


def test_damaged_database_is_replaced(tmp_path):
    file = tmp_path / "logs.db"
    file.write_bytes(b"garbage" * 1000)
    c = LogCache(file)
    path = _bin(tmp_path / "a.bin")
    _load(c, path)
    assert c.get(path) is not None
    c.close()


def test_damaged_entry_is_read_again(cache, tmp_path):
    path = _bin(tmp_path / "a.bin")
    _load(cache, path)
    db = sqlite3.connect(tmp_path / "cache" / "logs.db")
    db.execute("UPDATE logs SET data = x'00'")
    db.commit()
    db.close()
    assert cache.get(path) is None


def test_works_without_a_database(tmp_path):
    (tmp_path / "file").write_text("")
    c = LogCache(tmp_path / "file" / "logs.db")  # the folder can't be made
    path = _bin(tmp_path / "a.bin")
    _load(c, path)
    assert c.get(path) is None
    c.clear()
    c.close()


def test_copy_is_read_on_its_own(cache, tmp_path):
    path = _bin(tmp_path / "a.bin")
    _load(cache, path)
    copy = tmp_path / "copy.bin"
    shutil.copy2(path, copy)
    assert cache.get(copy) is None
