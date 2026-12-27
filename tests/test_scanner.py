from types import SimpleNamespace

from aircraft_log_manager import scanner
from aircraft_log_manager.scanner import find_logs, is_online_only


def test_find_logs(tmp_path):
    (tmp_path / "sub").mkdir()
    for name in ("a.BIN", "b.tlog", "sub/c.ulg", "notes.txt", "sub/d.png"):
        (tmp_path / name).write_bytes(b"")
    found = sorted(p.name for p in find_logs([tmp_path]))
    assert found == ["a.BIN", "b.tlog", "c.ulg"]
    assert sorted(p.name for p in find_logs([tmp_path], recursive=False)) == ["a.BIN", "b.tlog"]
    # passing the same file twice does not duplicate it
    assert len(list(find_logs([tmp_path / "a.BIN", tmp_path]))) == 3


def test_find_logs_can_be_stopped(tmp_path):
    for i in range(5):
        (tmp_path / f"{i}.bin").write_bytes(b"")
    found = []
    for path in find_logs([tmp_path], stopped=lambda: len(found) >= 2):
        found.append(path)
    assert len(found) == 2


def test_online_only_files_are_recognised(tmp_path, monkeypatch):
    log = tmp_path / "a.bin"
    log.write_bytes(b"x")
    assert not is_online_only(log)
    assert not is_online_only(tmp_path / "missing.bin")
    for flag in (0x400000, 0x1000):
        monkeypatch.setattr(scanner.os, "stat", lambda path, flag=flag: SimpleNamespace(st_file_attributes=0x20 | flag))
        assert is_online_only(log)
