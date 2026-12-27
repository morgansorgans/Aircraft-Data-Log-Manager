"""Application entry point."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from aircraft_log_manager import APP_NAME, __version__

# QtWebEngine has to be imported before the QApplication is created.
from aircraft_log_manager.ui.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setOrganizationName("AircraftLogManager")
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)

    window = MainWindow()
    window.show()
    if "--self-test" in argv:
        # Used by the build workflow to check the packaged .exe starts and has every module it needs.
        return _self_test(app, window)
    window.updates.check_at_start()
    # Files or folders passed on the command line (or dropped onto the .exe) are loaded at start.
    if len(argv) > 1:
        window.load_paths([Path(a) for a in argv[1:]])
    code = app.exec()
    if not window.pool.waitForDone(2000):
        # A log is still being read, maybe downloading from OneDrive. Qt would wait for it, unseen.
        window.settings.sync()
        os._exit(code)
    return code


def _self_test(app: QApplication, window: MainWindow) -> int:
    """Exit 0 once the map page has loaded its JavaScript, 1 on failure, 2 on timeout."""
    from PySide6.QtCore import QTimer
    from pymavlink import mavutil

    import aircraft_log_manager.parsers.dataflash  # noqa: F401
    import aircraft_log_manager.parsers.tlog  # noqa: F401
    import aircraft_log_manager.parsers.ulog  # noqa: F401

    from PySide6.QtCore import qInstallMessageHandler

    mavutil.set_dialect("ardupilotmega")
    qInstallMessageHandler(lambda _mode, _ctx, msg: print(f"qt: {msg}", flush=True))
    print("self-test: window created, waiting for map", flush=True)

    def finish(ok: bool, result) -> None:
        print(f"self-test: map loaded={ok}, page has {result!r}", flush=True)
        app.exit(0 if ok and result == "function function" else 1)

    def check(ok: bool) -> None:
        window.map.page().runJavaScript("typeof window.setLogs + ' ' + typeof mapClicked", 0, lambda result: finish(ok, result))

    window.map.loadFinished.connect(check)
    QTimer.singleShot(30000, lambda: app.exit(2))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
