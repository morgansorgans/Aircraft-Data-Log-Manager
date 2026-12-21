from aircraft_log_manager.scanner import find_logs


def test_find_logs(tmp_path):
    (tmp_path / "sub").mkdir()
    for name in ("a.BIN", "b.tlog", "sub/c.ulg", "notes.txt", "sub/d.png"):
        (tmp_path / name).write_bytes(b"")
    found = sorted(p.name for p in find_logs([tmp_path]))
    assert found == ["a.BIN", "b.tlog", "c.ulg"]
    assert sorted(p.name for p in find_logs([tmp_path], recursive=False)) == ["a.BIN", "b.tlog"]
    # passing the same file twice does not duplicate it
    assert len(list(find_logs([tmp_path / "a.BIN", tmp_path]))) == 3
