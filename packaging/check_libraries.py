"""Reports libraries that won't load, e.g. because Smart App Control blocks their unsigned files.

Exit code: 0 = all fine, 1 = the app works with limits, 2 = the app can't start.
"""

import importlib
import sys

# (module, needed to start, what happens without it)
CHECKS = [
    ("PySide6.QtWebEngineWidgets", True, "the app's window and map can't open"),
    ("pymavlink.DFReader", True, ".bin and .tlog logs can't be read"),
    ("numpy", False, "PX4 .ulg logs can't be read; .bin and .tlog still work"),
    ("fastcrc", False, ".tlog logs load more slowly"),
    ("pymavlink.dfindexer.dfindexer_cy", False, ".bin logs load more slowly"),
]


def main() -> int:
    result = 0
    for module, required, effect in CHECKS:
        try:
            importlib.import_module(module)
        except Exception as exc:
            reason = (str(exc).strip() or type(exc).__name__).splitlines()[-1]
            print(f"  BLOCKED OR BROKEN: {module}: {effect}.\n    ({reason})")
            result = max(result, 2 if required else 1)
        else:
            print(f"  ok: {module}")
    if result == 1:
        print("\n  The app will still run, with the limits listed above.")
    return result


if __name__ == "__main__":
    sys.exit(main())
