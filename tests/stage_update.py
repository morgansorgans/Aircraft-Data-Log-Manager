"""Used by the build workflow: leaves an update waiting for the app folder given as argument.

The "new version" is the same app with another name in its title bar.
"""

import io
import sys
import zipfile
from pathlib import Path

app = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(app / "src"))
from aircraft_log_manager import updater  # noqa: E402

COMMIT = "a" * 40

data = io.BytesIO()
with zipfile.ZipFile(data, "w") as zf:
    for f in app.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts:
            content = f.read_bytes()
            if f == updater.PACKAGE / "__init__.py":
                content = content.replace(b'APP_NAME = "Aircraft Data Log Manager"', b'APP_NAME = "Updated app"')
                assert b"Updated app" in content
            zf.writestr("top/" + f.relative_to(app).as_posix(), content)
(app / "packaging" / "removed.txt").write_text("not in the new version")

updater._get = lambda url: data.getvalue()
updater.download(updater.Update(COMMIT, ""), app)
assert updater.waiting_commit(app) == COMMIT
