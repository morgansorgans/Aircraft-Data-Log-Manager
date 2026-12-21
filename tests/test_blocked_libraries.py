"""Smart App Control can block unsigned library files. Only .ulg logs may depend on them."""

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from logfactory import write_dataflash, write_tlog

SRC = Path(__file__).resolve().parent.parent / "src"
START = datetime(2024, 6, 1, 12, 30, 0, tzinfo=timezone.utc)
POINTS = [(47.397742 + i * 1e-4, 8.545594 + i * 1e-4) for i in range(10)]

# None in sys.modules makes "import x" raise ImportError, like a blocked file does.
SCRIPT = """
import sys
for name in ("numpy", "fastcrc", "lxml", "pymavlink.dfindexer.dfindexer_cy"):
    sys.modules[name] = None
sys.path.insert(0, sys.argv[1])
from aircraft_log_manager.parsers import parse_log
for path in sys.argv[2:]:
    info = parse_log(path)
    print(len(info.track), info.error)
"""


def test_bin_and_tlog_work_without_unsigned_libraries(tmp_path):
    paths = [tmp_path / "a.bin", tmp_path / "b.tlog", tmp_path / "c.ulg"]
    write_dataflash(paths[0], START, POINTS, "ArduCopter V4.5.1 (12345678)")
    write_tlog(paths[1], START, POINTS)
    paths[2].write_bytes(b"")  # never read: importing pyulog fails first
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(SRC), *map(str, paths)], capture_output=True, text=True, check=True
    )
    bin_, tlog, ulg = result.stdout.splitlines()[-3:]
    assert bin_ == "10 None"
    assert tlog == "10 None"
    assert ulg.startswith("0 Windows could not load a library")
