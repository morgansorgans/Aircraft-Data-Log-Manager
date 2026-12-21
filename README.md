# Aircraft Data Log Manager

A Windows desktop app for gathering, renaming and mapping drone / UAV flight logs.

- **Reads** ArduPilot DataFlash logs (`.bin`, `.log`), MAVLink telemetry logs (`.tlog`) and PX4 logs (`.ulg`).
- **Lists** every log in a folder (and its subfolders) with start time, duration, vehicle, firmware and GPS position.
- **Batch renames** selected logs with a prefix, a suffix and a name template built from data inside the log, such as its GPS start time. A preview shows every new name before anything changes.
- **Maps** where each log was flown, with its GPS track, on OpenStreetMap / satellite imagery, or on Google Maps if you add an API key.

## Install and run (Windows)

1. Go to the [Releases page](../../releases) and download the latest `AircraftLogManager-…-windows.zip`.
   (Builds of every change are also available under the [Actions tab](../../actions): open a run and download the `AircraftLogManager-…-windows` artifact at the bottom of the page.)
2. Right-click the zip → **Extract All…**
3. Open the extracted `AircraftLogManager-<version>` folder and double-click **`AircraftLogManager.exe`**.

No Python or other installs are needed. Windows SmartScreen may warn that the app is from an unknown publisher because it isn't code-signed yet: click **More info → Run anyway**.

## Using it

| To… | Do this |
| --- | --- |
| Load logs | **Add Folder…** (searches subfolders too), **Add Files…**, or drag files/folders onto the window |
| See a log on the map | Click its row; its track is highlighted and the map zooms to it |
| Rename logs | Select rows (Ctrl/Shift-click, Ctrl+A), then **Rename Selected…** (F2) |
| Use Google Maps | **Settings → Google Maps API Key…** ([get a key](https://developers.google.com/maps/documentation/javascript/get-api-key)). Leave it empty for the free map |

Hover over a red row to see why a log couldn't be read.

### Rename templates

The new name is `prefix + template + suffix`, and the original extension is kept. Template fields:

| Field | Example output |
| --- | --- |
| `{start:%Y-%m-%d_%H-%M-%S}` | `2024-06-01_12-30-05` (any [strftime](https://strftime.org/) format) |
| `{date}` / `{time}` | `2024-06-01` / `12-30-05` |
| `{vehicle}` / `{firmware}` | `ArduCopter` / `V4.5.1` |
| `{name}` | the current file name (use `{name}` alone to only add a prefix/suffix) |
| `{index:03d}` | `001`, `002`, … in the order selected |
| `{type}` / `{ext}` | `bin` / `BIN` |

Times come from GPS and are UTC unless you tick **Use local time**. Logs without the needed data (for example no GPS fix) are skipped, and names that would clash with each other or with an existing file are flagged in the preview and not renamed.

## Development

Requires Python 3.10+ (3.12 recommended).

```bat
git clone https://github.com/morgansorgans/Aircraft-Data-Log-Manager.git
cd Aircraft-Data-Log-Manager
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pip install -e .

python -m aircraft_log_manager     :: run the app
python -m pytest                   :: run the tests
```

### Building the .exe yourself

```bat
pyinstaller packaging\aircraft_log_manager.spec --noconfirm
```

The app is created in `dist\AircraftLogManager\`. It is a one-folder build rather than a single .exe because the embedded map browser (QtWebEngine) is large, and a single .exe would have to unpack it on every launch.

### Making a release

Push a version tag and GitHub Actions builds the zip and attaches it to a new Release:

```bat
git tag v0.1.0
git push origin v0.1.0
```

### Project layout

```
src/aircraft_log_manager/
  app.py               entry point
  models.py            LogInfo: the summary read from each log
  scanner.py           finds log files in folders
  rename.py            rename templates, preview and apply (no UI code, unit tested)
  parsers/
    dataflash.py       .bin / .log  (pymavlink DFReader)
    tlog.py            .tlog        (pymavlink mavutil)
    ulog.py            .ulg         (pyulog)
  ui/
    main_window.py     window, toolbar, background loading
    log_table.py       the log list
    rename_dialog.py   batch rename dialog with live preview
    map_view.py        embedded map (map_leaflet.html / map_google.html)
    vendor/leaflet/    bundled Leaflet map library (BSD-2-Clause)
packaging/             PyInstaller build recipe
tests/                 pytest tests with tiny generated logs
.github/workflows/     Windows test + build + release
```

### Built with

[PySide6 (Qt)](https://doc.qt.io/qtforpython-6/) for the UI and embedded browser, [pymavlink](https://github.com/ArduPilot/pymavlink) and [pyulog](https://github.com/PX4/pyulog) for log parsing, [Leaflet](https://leafletjs.com/) with OpenStreetMap and Esri imagery for the default map, and [PyInstaller](https://pyinstaller.org/) for packaging.
