import io
import json
import shutil
import zipfile

import pytest

from aircraft_log_manager import updater

OLD, NEW = "1" * 40, "2" * 40
PKG = "src/aircraft_log_manager"
OLD_FILES = {
    updater.LAUNCHER: "old bat",
    "requirements.txt": "libs",
    "packaging/run_app.pyw": "old run",
    f"{PKG}/app.py": "old app",
    f"{PKG}/dropped.py": "old only",
    f"{PKG}/build_commit.txt": OLD,
    "my flight.bin": "user file",
}
NEW_FILES = {
    updater.LAUNCHER: "new bat",
    "requirements.txt": "libs",
    "packaging/run_app.pyw": "new run",
    f"{PKG}/app.py": "new app",
    f"{PKG}/ui/added.py": "new only",
    f"{PKG}/build_commit.txt": "$Format:%H$",
}


def make_zip(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        for name, text in files.items():
            zf.writestr(f"Repo-{NEW}/{name}", text)
    return data.getvalue()


def contents(root):
    return {f.relative_to(root).as_posix(): f.read_text().strip() for f in root.rglob("*") if f.is_file()}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(updater, "_get", lambda url: make_zip(NEW_FILES))
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    root = tmp_path / "app & (1)"
    for name, text in OLD_FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def fake_github(monkeypatch, status="ahead", runs=True):
    urls = []

    def get(url):
        urls.append(url)
        if "/runs?" in url:
            return json.dumps({"workflow_runs": [{"head_sha": NEW, "html_url": "page"}] if runs else []}).encode()
        commits = [("First\n\nbody", 1), ("Second", 1), ("Merge pull request", 2)]
        return json.dumps(
            {"status": status, "commits": [{"commit": {"message": m}, "parents": [{}] * n} for m, n in commits]}
        ).encode()

    monkeypatch.setattr(updater, "_get", get)
    return urls


def test_finds_newer_version_with_its_changes(monkeypatch):
    urls = fake_github(monkeypatch)
    update = updater.find_update(OLD)
    assert (update.commit, update.changes) == (NEW, ["Second", "First"])
    assert all(part in urls[0] for part in ("branch=main", "event=push", "status=success"))


@pytest.mark.parametrize("status", ["behind", "diverged", "identical"])
def test_never_goes_back_to_an_older_version(monkeypatch, status):
    fake_github(monkeypatch, status)
    assert updater.find_update(OLD) is None


def test_same_no_builds_and_unknown_version(monkeypatch):
    fake_github(monkeypatch)
    assert updater.find_update(NEW) is None
    assert updater.find_update(None).commit == NEW
    fake_github(monkeypatch, runs=False)
    assert updater.find_update(OLD) is None


def test_download_then_install(root):
    updater.download(updater.Update(NEW, ""), root)
    assert contents(root) == OLD_FILES  # nothing changes while the app is running
    assert updater.install_waiting(root)
    assert contents(root) == {**NEW_FILES, f"{PKG}/build_commit.txt": NEW, "my flight.bin": "user file"}
    assert not updater.install_waiting(root)


def test_waiting_update_for_another_or_replaced_copy_is_ignored(root, tmp_path):
    updater.download(updater.Update(NEW, ""), root)
    other = tmp_path / "other"
    shutil.copytree(root, other)
    assert not updater.install_waiting(other)
    (root / PKG / "build_commit.txt").write_text("3" * 40)
    assert not updater.install_waiting(root)


def test_failed_install_puts_the_old_version_back(root, monkeypatch):
    updater.download(updater.Update(NEW, ""), root)
    real = updater._copy

    def fail_on_run_app(source, target):
        if source == updater.update_dir() / "new" / PKG / "ui" / "added.py":
            raise PermissionError("locked")
        real(source, target)

    monkeypatch.setattr(updater, "_copy", fail_on_run_app)
    with pytest.raises(PermissionError):
        updater.install_waiting(root)
    assert contents(root) == OLD_FILES
    monkeypatch.setattr(updater, "_copy", real)
    assert updater.install_waiting(root)  # and it can be tried again


def test_new_libraries_wait_until_online(root, monkeypatch):
    monkeypatch.setattr(updater, "_get", lambda url: make_zip({**NEW_FILES, "requirements.txt": "more libs"}))
    updater.download(updater.Update(NEW, ""), root)
    monkeypatch.setattr(updater, "_online", lambda: False)
    assert not updater.install_waiting(root)
    assert contents(root) == OLD_FILES
    monkeypatch.setattr(updater, "_online", lambda: True)
    assert updater.install_waiting(root)


@pytest.mark.parametrize(
    "data",
    [b"not a zip", make_zip({"README.md": ""}), make_zip({**NEW_FILES, "../../evil.py": ""}),
     make_zip({**NEW_FILES, "C:/evil.py": ""})],
)
def test_bad_download_is_refused(root, monkeypatch, data):
    monkeypatch.setattr(updater, "_get", lambda url: data)
    with pytest.raises(updater.UpdateError):
        updater.download(updater.Update(NEW, ""), root)
    assert updater.waiting_commit(root) is None


def test_git_clone_is_left_alone(root):
    updater.download(updater.Update(NEW, ""), root)
    (root / ".git").mkdir()
    assert not updater.install_waiting(root)
