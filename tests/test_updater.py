import http.server
import io
import json
import shutil
import threading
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


# --- private repository ---------------------------------------------------------------
@pytest.fixture
def server(monkeypatch):
    """A stand-in for GitHub that passes the download on to another server, like the real one."""
    seen = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen[self.path] = self.headers.get("Authorization")
            code = int(self.path.rsplit("/", 1)[1])
            self.send_response(code)
            if code == 302:
                self.send_header("Location", "/other/200")
            if "limited" in self.path:
                self.send_header("x-ratelimit-remaining", "0")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    yield f"http://127.0.0.1:{httpd.server_port}", seen
    httpd.shutdown()
    httpd.server_close()


def test_key_goes_to_github_but_not_to_the_download_server(server, monkeypatch):
    url, seen = server
    monkeypatch.setattr(updater.github_key, "load", lambda: "secret")
    updater._get(f"{url}/zip/302")
    assert seen == {"/zip/302": "Bearer secret", "/other/200": None}


@pytest.mark.parametrize(
    "key, path, needs_key",
    [("", "a/404", True), ("old", "a/401", True), ("k", "a/404", True), ("k", "a/403", True),
     ("k", "limited/403", False), ("", "a/403", False), ("", "a/500", False)],
)
def test_asks_for_a_key_only_when_that_is_the_problem(server, monkeypatch, key, path, needs_key):
    monkeypatch.setattr(updater.github_key, "load", lambda: key)
    with pytest.raises(updater.UpdateError) as caught:
        updater._get(f"{server[0]}/{path}")
    assert isinstance(caught.value, updater.AccessError) == needs_key


@pytest.mark.skipif(not updater.github_key.available(), reason="uses Windows Credential Manager")
def test_key_is_kept_by_windows():
    target = "AircraftLogManager/test"
    try:
        updater.github_key.save("github_pat_äbc", target)
        assert updater.github_key.load(target) == "github_pat_äbc"
    finally:
        updater.github_key.save("", target)
    assert updater.github_key.load(target) == ""
    updater.github_key.save("", target)  # removing it twice is fine
