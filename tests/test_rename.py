from datetime import datetime, timezone
from pathlib import Path

from aircraft_log_manager.models import LogInfo, LogType
from aircraft_log_manager.rename import Status, apply_renames, plan_renames, sanitize_filename


def make_log(path: Path, start=datetime(2024, 6, 1, 12, 30, 5, tzinfo=timezone.utc), vehicle="ArduCopter") -> LogInfo:
    path.write_bytes(b"x")
    return LogInfo(path=path, log_type=LogType.DATAFLASH, start_time=start, vehicle=vehicle, firmware="V4.5.1")


def test_template_prefix_suffix(tmp_path):
    log = make_log(tmp_path / "00000001.BIN")
    [item] = plan_renames([log], "{start:%Y%m%d_%H%M%S}_{vehicle}", prefix="SiteA_", suffix="_v1")
    assert item.status is Status.OK
    assert item.new_path.name == "SiteA_20240601_123005_ArduCopter_v1.BIN"


def test_keep_name_with_prefix_only(tmp_path):
    log = make_log(tmp_path / "flight.tlog")
    [item] = plan_renames([log], "{name}", prefix="2024_")
    assert item.new_path.name == "2024_flight.tlog"


def test_index_field(tmp_path):
    logs = [make_log(tmp_path / f"{n}.bin") for n in ("a", "b")]
    plan = plan_renames(logs, "log_{index:03d}")
    assert [i.new_path.name for i in plan] == ["log_001.bin", "log_002.bin"]


def test_missing_time_is_skipped(tmp_path):
    log = make_log(tmp_path / "a.bin", start=None)
    [item] = plan_renames([log], "{date}")
    assert item.status is Status.MISSING_DATA
    assert not item.will_rename


def test_bad_template(tmp_path):
    [item] = plan_renames([make_log(tmp_path / "a.bin")], "{nope}")
    assert item.status is Status.BAD_TEMPLATE


def test_duplicate_names_conflict(tmp_path):
    logs = [make_log(tmp_path / "a.bin"), make_log(tmp_path / "b.bin")]
    plan = plan_renames(logs, "{vehicle}")
    assert [i.status for i in plan] == [Status.OK, Status.CONFLICT]


def test_existing_file_conflict(tmp_path):
    (tmp_path / "ArduCopter.bin").write_bytes(b"other")
    [item] = plan_renames([make_log(tmp_path / "a.bin")], "{vehicle}")
    assert item.status is Status.CONFLICT


def test_unchanged(tmp_path):
    [item] = plan_renames([make_log(tmp_path / "a.bin")], "{name}")
    assert item.status is Status.UNCHANGED


def test_apply_renames_and_swap(tmp_path):
    a, b = make_log(tmp_path / "a.bin"), make_log(tmp_path / "b.bin")
    (tmp_path / "a.bin").write_bytes(b"A")
    (tmp_path / "b.bin").write_bytes(b"B")
    a.vehicle, b.vehicle = "b", "a"  # swap names
    plan = plan_renames([a, b], "{vehicle}")
    assert all(i.status is Status.OK for i in plan)
    results = apply_renames(plan)
    assert all(err is None for _, err in results)
    assert (tmp_path / "b.bin").read_bytes() == b"A"
    assert (tmp_path / "a.bin").read_bytes() == b"B"
    assert a.path.name == "b.bin"


def test_sanitize_filename():
    assert sanitize_filename('a:b*c?"d') == "a_b_c__d"
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("name. ") == "name"


def test_every_token_and_preset_is_valid(tmp_path):
    from aircraft_log_manager.rename import PRESETS, TOKENS, preview_name

    log = make_log(tmp_path / "a.bin")
    for token in TOKENS:
        assert preview_name(token.text, log) is not None, token
    for name, template in PRESETS.items():
        [item] = plan_renames([log], template)
        assert item.status in (Status.OK, Status.UNCHANGED), name


def test_preview_name(tmp_path):
    from aircraft_log_manager.rename import preview_name

    log = make_log(tmp_path / "a.bin")
    assert preview_name("{start:%Y}_{vehicle}", log) == "2024_ArduCopter"
    assert preview_name("{nope}", log) is None
    assert preview_name("{date}", make_log(tmp_path / "b.bin", start=None)) is None
