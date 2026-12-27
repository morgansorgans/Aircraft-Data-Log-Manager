"""Finds, downloads and installs new versions from GitHub. Standard library only, no UI code.

The newest version is the latest commit on main whose tests and Windows build passed.

An update is installed in two steps, because the running app may still need its own files:
``download`` puts the new version in a waiting folder, and ``install_waiting`` (called by
packaging/run_app.pyw before the app is imported) copies it over the app folder at the next start.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from aircraft_log_manager import github_key

REPO = "morgansorgans/Aircraft-Data-Log-Manager"
API = f"https://api.github.com/repos/{REPO}"
PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent.parent
COMMIT_FILE = "build_commit.txt"
LAUNCHER = "Start Aircraft Log Manager.bat"
# A download without these isn't a usable copy of the app.
REQUIRED = (LAUNCHER, "requirements.txt", "packaging/run_app.pyw", "src/aircraft_log_manager/app.py")
# Files in these folders that the new version no longer has are deleted.
OWN_FOLDERS = ("src/aircraft_log_manager", "packaging")


class UpdateError(Exception):
    """The message is shown to the user."""


class AccessError(UpdateError):
    """The repository is private, and the user's GitHub key is missing or doesn't open it."""


@dataclass
class Update:
    commit: str
    page: str  # the build's page, where the packaged .exe can be downloaded
    changes: list[str] = field(default_factory=list)  # newest first


def update_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "AircraftLogManager" / "update"


def current_commit(package: Path = PACKAGE) -> str | None:
    """The commit this copy was made from, or None if unknown."""
    try:
        text = (package / COMMIT_FILE).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if re.fullmatch(r"[0-9a-f]{40}", text) else None


def install_kind(root: Path = ROOT) -> str:
    """"exe" (packaged), "git" (a developer's clone) or "folder" (source folder run by the .bat)."""
    if getattr(sys, "frozen", False):
        return "exe"
    if (root / LAUNCHER).is_file() and not (root / ".git").exists():
        return "folder"
    return "git"


# --- finding and downloading ----------------------------------------------------
def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "AircraftLogManager"})
    key = github_key.load()
    if key:
        # Unredirected: GitHub sends the download on to another server, which must not get the key.
        request.add_unredirected_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        limited = exc.code == 429 or (exc.code == 403 and (not key or exc.headers.get("x-ratelimit-remaining") == "0"))
        if exc.code == 401 or (key and exc.code in (403, 404) and not limited):
            raise AccessError("GitHub did not accept the key. It may have expired, or not cover this app.") from exc
        if exc.code == 404:  # what GitHub answers for a private repository
            raise AccessError("The app's GitHub page is private, so updates need a GitHub key.") from exc
        if limited:
            raise UpdateError("GitHub is limiting requests from this network. Try again in an hour.") from exc
        raise UpdateError(f"GitHub answered with error {exc.code}.") from exc
    except OSError as exc:
        raise UpdateError(f"Could not reach GitHub ({getattr(exc, 'reason', exc)}).") from exc


def _get_json(url: str) -> dict:
    try:
        return json.loads(_get(url))
    except ValueError as exc:
        raise UpdateError("GitHub's answer could not be read.") from exc


def find_update(current: str | None) -> Update | None:
    """The newest version, or None if ``current`` is already that or newer."""
    # event=push matters: a pull request from someone's fork can also come from a branch called main.
    runs = _get_json(f"{API}/actions/workflows/build.yml/runs?branch=main&event=push&status=success&per_page=1")
    if not runs.get("workflow_runs"):
        return None
    run = runs["workflow_runs"][0]
    update = Update(run["head_sha"], run["html_url"])
    if current is None:
        return update
    if current == update.commit:
        return None
    diff = _get_json(f"{API}/compare/{current}...{update.commit}")
    if diff.get("status") != "ahead":
        return None  # this copy is newer, or is a build of a branch
    update.changes = [
        c["commit"]["message"].splitlines()[0] for c in reversed(diff["commits"]) if len(c["parents"]) < 2
    ]
    return update


def download(update: Update, root: Path = ROOT) -> None:
    """Put the new version in the waiting folder, to be installed at the next start."""
    data = _get(f"{API}/zipball/{update.commit}")
    home = update_dir()
    try:
        shutil.rmtree(home, ignore_errors=True)
        _unpack(data, home / "new")
        (home / "new" / "src" / "aircraft_log_manager" / COMMIT_FILE).write_text(update.commit + "\n", encoding="utf-8")
        # Written last: without it the waiting folder is ignored.
        info = {"commit": update.commit, "replaces": current_commit(_package(root)), "folder": str(root)}
        (home / "ready.json").write_text(json.dumps(info), encoding="utf-8")
    except OSError as exc:
        raise UpdateError(f"The update could not be saved ({exc}).") from exc


def _unpack(data: bytes, dest: Path) -> None:
    """Unpack GitHub's zip without its single top folder."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for item in zf.infolist():
                parts = item.filename.split("/")[1:]
                if item.is_dir() or not parts:
                    continue
                if any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
                    raise UpdateError("The downloaded update has an unexpected file name in it.")
                target = dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(item))
    except zipfile.BadZipFile as exc:
        raise UpdateError("The download was damaged. Try again.") from exc
    if not all((dest / name).is_file() for name in REQUIRED):
        raise UpdateError("The downloaded update is incomplete.")


# --- installing -------------------------------------------------------------------
def _package(root: Path) -> Path:
    return root / "src" / "aircraft_log_manager"


def waiting_commit(root: Path = ROOT) -> str | None:
    """The commit that is downloaded and ready to install into ``root``, if any."""
    try:
        info = json.loads((update_dir() / "ready.json").read_text(encoding="utf-8"))
        # "replaces" stops an old download from undoing a newer copy the user put here by hand.
        fits = info["folder"] == str(root) and info["replaces"] == current_commit(_package(root))
        return info["commit"] if fits else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def install_waiting(root: Path = ROOT) -> bool:
    """Install the downloaded version, if there is one. On an error the old version is put back."""
    if install_kind(root) != "folder" or not waiting_commit(root):
        return False
    home = update_dir()
    new = home / "new"
    old_requirements = (root / "requirements.txt").read_bytes()
    if (new / "requirements.txt").read_bytes() != old_requirements and not _online():
        return False  # the new libraries can't be downloaded now, so keep the working version
    _replace_files(new, root, home / "old")
    shutil.rmtree(home, ignore_errors=True)
    (home / "ready.json").unlink(missing_ok=True)
    return True


def _online() -> bool:
    try:
        urllib.request.urlopen("https://pypi.org/simple/pip/", timeout=5).close()
        return True
    except OSError:
        return False


def _files(folder: Path) -> set[str]:
    return {
        f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file() and "__pycache__" not in f.parts
    }


def _replace_files(new: Path, root: Path, backup: Path) -> None:
    wanted = _files(new)
    # The commit file goes last, so an install that was cut off is not taken for a finished one.
    commit_file = f"src/aircraft_log_manager/{COMMIT_FILE}"
    order = sorted(wanted, key=lambda name: (name == commit_file, name))
    gone = [
        f"{folder}/{name}"
        for folder in OWN_FOLDERS
        for name in sorted(_files(root / folder))
        if f"{folder}/{name}" not in wanted
    ]
    existing = {name for name in [*order, *gone] if (root / name).is_file()}
    # Keep a backup from an install that was cut off: it holds the last whole version.
    if not (backup / "complete").exists():
        shutil.rmtree(backup, ignore_errors=True)
        for name in existing:
            _copy(root / name, backup / "files" / name)
        (backup / "complete").touch()
    try:
        for name in order:
            _copy(new / name, root / name)
        for name in gone:
            _retry(lambda name=name: (root / name).unlink(missing_ok=True))
    except OSError:
        for name in _files(backup / "files"):
            _copy(backup / "files" / name, root / name)
        for name in wanted - _files(backup / "files"):
            (root / name).unlink(missing_ok=True)
        shutil.rmtree(backup, ignore_errors=True)
        raise


def _copy(source: Path, target: Path) -> None:
    """Copy so that ``target`` is always either the whole old file or the whole new one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".new")
    try:
        _retry(lambda: shutil.copyfile(source, part))
        _retry(lambda: os.replace(part, target))
    finally:
        part.unlink(missing_ok=True)


def _retry(step) -> None:
    """Virus scanners and OneDrive hold on to files for a moment."""
    for attempt in range(6):
        try:
            step()
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.3)


def start_launcher(args: list[str], root: Path = ROOT) -> None:
    """Start the app again through the .bat, which also installs libraries the new version added."""
    import subprocess

    os.startfile(str(root / LAUNCHER), arguments=subprocess.list2cmdline(args))
