"""Starts the app from the source folder. Used by "Start Aircraft Log Manager.bat".

It runs without a console window, so a start-up error is shown in a message box.
"""

import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def run() -> int:
    from aircraft_log_manager.app import main

    return main()


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        try:
            code = run()
        except BaseException:
            traceback.print_exc()
            code = 1
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)  # skip Qt teardown so a slow QtWebEngine shutdown can't hang the CI job
    try:
        code = run()
    except Exception:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None, f"The app could not start.\n\n{traceback.format_exc()}", "Aircraft Data Log Manager", 0x10
        )
        code = 1
    raise SystemExit(code)
