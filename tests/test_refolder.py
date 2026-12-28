"""Sorting logs into folders must never overwrite or lose a file."""

import errno
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from aircraft_log_manager import refolder
from aircraft_log_manager.headings import GROUPINGS, NONE, make_groups
from aircraft_log_manager.models import LogInfo, LogType
from aircraft_log_manager.refolder import Status, Stopped, copy_log, folder_names, move_log, plan_folders

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _log(path: Path, data: bytes, day=1, **kw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (1_700_000_000 + len(data), 1_700_000_000 + len(data)))
    start = datetime(2024, 6, day, 12).astimezone()
    return LogInfo(path=path, log_type=LogType.DATAFLASH, size_bytes=len(data), start_time=start,
                   end_time=start + timedelta(minutes=5), **kw)


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def logs(tmp_path):
    return [
        _log(tmp_path / "in/a/00000001.BIN", b"one"),
        _log(tmp_path / "in/b/00000001.BIN", b"three"),
        _log(tmp_path / "in/b/00000002.BIN", b"seventh", day=2),
    ]


def _run(plan, act):
    for item in plan:
        if item.will_act:
            act(item.log.path, item.target)


@pytest.mark.parametrize("act", [copy_log, move_log])
def test_logs_with_the_same_name_are_all_kept(tmp_path, logs, act):
    before = _files(tmp_path / "in")
    plan = plan_folders(make_groups(logs, "day"), logs, tmp_path / "out")
    assert [i.status for i in plan] == [Status.OK, Status.RENAMED, Status.OK]
    _run(plan, act)
    assert _files(tmp_path / "out") == {
        "2024-06-01/00000001.BIN": b"one", "2024-06-01/00000001 (2).BIN": b"three", "2024-06-02/00000002.BIN": b"seventh"}
    assert _files(tmp_path / "in") == (before if act is copy_log else {})


def test_existing_files_are_kept_and_earlier_copies_are_skipped(tmp_path, logs):
    other = tmp_path / "out/2024-06-02/00000002.BIN"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"something else")
    groups = make_groups(logs, "day")
    _run(plan_folders(groups, logs, tmp_path / "out"), copy_log)
    assert other.read_bytes() == b"something else"
    assert (other.parent / "00000002 (2).BIN").read_bytes() == b"seventh"
    again = plan_folders(groups, logs, tmp_path / "out")
    assert {i.status for i in again} == {Status.ALREADY_THERE}


def test_only_the_chosen_logs_and_not_those_in_place(tmp_path, logs):
    groups = make_groups(logs, "day")
    _run(plan_folders(groups, logs[2:], tmp_path / "out"), copy_log)
    assert len(_files(tmp_path / "out")) == 1
    logs[2].path = tmp_path / "out/2024-06-02/00000002.BIN"
    assert [i.status for i in plan_folders(groups, logs[2:], tmp_path / "out")] == [Status.IN_PLACE]
    logs[0].path.unlink()
    assert plan_folders(groups, logs[:1], tmp_path / "out")[0].status == Status.MISSING


@pytest.mark.parametrize("act", [copy_log, move_log])
def test_a_file_that_appeared_after_the_preview_is_not_replaced(tmp_path, logs, act):
    target = tmp_path / "x.BIN"
    target.write_bytes(b"new")
    with pytest.raises(FileExistsError):
        act(logs[0].path, target)
    assert target.read_bytes() == b"new" and logs[0].path.read_bytes() == b"one"


def _other_drive(monkeypatch):
    real = os.rename

    def rename(a, b):
        if ".~alm_copy_" not in str(a):
            raise OSError(errno.EXDEV, "different drive")
        real(a, b)

    monkeypatch.setattr(refolder.os, "rename", rename)


def test_moving_to_another_drive(tmp_path, logs, monkeypatch):
    _other_drive(monkeypatch)
    move_log(logs[0].path, tmp_path / "out/x.BIN")
    assert _files(tmp_path / "out") == {"x.BIN": b"one"} and not logs[0].path.exists()


def test_a_bad_or_stopped_copy_keeps_the_original_and_leaves_no_rest(tmp_path, logs, monkeypatch):
    _other_drive(monkeypatch)
    with pytest.raises(Stopped):
        copy_log(logs[0].path, tmp_path / "out/x.BIN", stopped=lambda: True)
    monkeypatch.setattr(refolder, "_same_contents", lambda *a: False)
    with pytest.raises(OSError):
        move_log(logs[0].path, tmp_path / "out/x.BIN")
    assert _files(tmp_path / "out") == {} and logs[0].path.read_bytes() == b"one"


def test_folder_names_are_valid_and_different(tmp_path, logs):
    logs[0].vehicle, logs[1].vehicle, logs[2].vehicle = "A/B", "a:b", None
    assert folder_names(make_groups(logs, "vehicle")) == ["A_B", "a_b (2)", "Unknown vehicle"]
    for by in set(GROUPINGS) - {NONE}:
        for name in folder_names(make_groups(logs, by)):
            assert name and not set(name) & set('<>:"/\\|?*'), (by, name)


# --- the dialog -------------------------------------------------------------------


@pytest.mark.parametrize("move", [False, True])
def test_dialog_sorts_the_logs_and_remembers_their_details(tmp_path, logs, move):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QSettings

    from aircraft_log_manager.cache import LogCache, file_state
    from aircraft_log_manager.ui.refolder_dialog import RefolderDialog

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    cache = LogCache(tmp_path / "logs.db")
    recorded = logs[0].start_time
    logs[0].set_time_offset(3600)
    cache.put(file_state(logs[1].path), logs[1])
    dialog = RefolderDialog(logs, "", "day", lambda by: make_groups(logs, by), cache)
    assert not dialog.apply_button.isEnabled()  # no destination yet
    assert dialog.copy_button.isChecked()
    (tmp_path / "out").mkdir()
    dialog.dest.setText(str(tmp_path / "out"))
    dialog.move_button.setChecked(move)
    before = [l.path for l in logs]
    dialog.apply_button.click()
    deadline = time.monotonic() + 20
    while not dialog.result() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert (dialog.moved, dialog.copied) == ((3, 0) if move else (0, 3)) and not dialog.errors
    assert len(_files(tmp_path / "out")) == 3
    assert all((l.path == p) != move and l.path.exists() for l, p in zip(logs, before))
    known = cache.get(tmp_path / "out/2024-06-01/00000001.BIN")
    assert known is not None and known.start_time == recorded  # without the correction
    cache.close()
