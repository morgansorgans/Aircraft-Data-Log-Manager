# PyInstaller build recipe. Run from the repository root:
#     pyinstaller packaging/aircraft_log_manager.spec --noconfirm
# Output: dist/AircraftLogManager/AircraftLogManager.exe (one-folder build).
#
# A one-folder build is used instead of --onefile because QtWebEngine is large: a one-file
# .exe would unpack ~200 MB to a temp folder on every launch, making start-up slow.

from pathlib import Path

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"

# mavutil loads its MAVLink dialect modules by name at run time, so PyInstaller can't see them.
hiddenimports = [
    f"pymavlink.dialects.{ver}.{dialect}"
    for ver in ("v10", "v20")
    for dialect in ("ardupilotmega", "common", "minimal")
]

# The map pages and bundled Leaflet. Listed from the source tree, so the build works without
# the package being pip-installed.
_UI = SRC / "aircraft_log_manager" / "ui"
datas = [
    (str(f), str(f.parent.relative_to(SRC)))
    for f in [*_UI.glob("*.html"), *_UI.glob("*.js"), *(_UI / "vendor").rglob("*")]
    if f.is_file()
]
datas.append((str(SRC / "aircraft_log_manager" / "build_commit.txt"), "aircraft_log_manager"))

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(SRC)],
    hiddenimports=hiddenimports,
    datas=datas,
    excludes=["tkinter", "matplotlib", "pytest"],
)
# PySide6 ships every Qt module. Drop the big ones this app never uses to shrink the download.
_UNUSED = (
    "qt63d", "qt3d", "quick3d", "quickcontrols2", "quickdialogs2", "quicktemplates2", "labs",
    "qt6charts", "qt6graphs", "datavisualization", "multimedia", "spatialaudio", "qt6pdf",
    "designer", "bluetooth", "nfc", "sensors", "serialbus", "texttospeech", "virtualkeyboard",
    "qt6scxml", "statemachine", "remoteobjects", "location", "httpserver", "qt6help",
    "shadertools", "qt6test", "qt6sql", "/qml/", "/translations/qt",
)


def _wanted(entry) -> bool:
    dest = entry[0].replace("\\", "/").lower()
    if "qtwebengine_locales" in dest:
        return dest.endswith("en-us.pak")
    return not any(p in dest for p in _UNUSED)


a.binaries = [b for b in a.binaries if _wanted(b)]
a.datas = [d for d in a.datas if _wanted(d)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AircraftLogManager",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="AircraftLogManager", upx=False)
