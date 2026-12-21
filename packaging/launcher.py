"""PyInstaller entry point."""

import os
import sys


def _self_test_setup() -> None:
    """For the build workflow's ``--self-test`` run of the windowed .exe.

    A windowed .exe has no console, and an unhandled error opens a dialog that would block
    the CI job forever. So send all output to a log file, turn errors into an exit code, and
    hard-exit if the app hangs.
    """
    import threading
    import traceback

    log = open(os.environ.get("ALM_SELF_TEST_LOG", "self-test.log"), "w", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr = log

    def excepthook(*exc_info) -> None:
        traceback.print_exception(*exc_info, file=log)
        log.flush()
        os._exit(1)

    sys.excepthook = excepthook
    timer = threading.Timer(90, lambda: (print("self-test: timed out", file=log), log.flush(), os._exit(3)))
    timer.daemon = True
    timer.start()


if __name__ == "__main__":
    self_test = "--self-test" in sys.argv
    if self_test:
        _self_test_setup()
    try:
        from aircraft_log_manager.app import main

        code = main()
    except BaseException:
        if not self_test:
            raise
        sys.excepthook(*sys.exc_info())
        code = 1
    if self_test:
        print(f"self-test: exit code {code}")
        sys.stdout.flush()
        # Skip interpreter/Qt teardown so a slow QtWebEngine shutdown can't hang the CI job.
        os._exit(code)
    raise SystemExit(code)
