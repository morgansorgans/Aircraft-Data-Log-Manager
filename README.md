# Aircraft Data Log Manager

A Windows desktop app for gathering, renaming and mapping drone / UAV flight logs.

- **Reads** ArduPilot DataFlash logs (`.bin`, `.log`), MAVLink telemetry logs (`.tlog`) and PX4 logs (`.ulg`).
- **Lists** every log in a folder (and its subfolders) with start time, duration, aircraft, vehicle, firmware, flight modes and flight stats (max altitude, max speed, distance, distance from home, battery).
- **Filters** by file type, aircraft, search text, any flight stat or any parameter value, with a checkbox on every log to pick exactly the ones you want.
- **Groups** the `.bin` and `.tlog` recorded during the same flight by the same aircraft.
- **Batch renames** selected logs with a prefix, a suffix and a name template built from data inside the log, such as its GPS start time. A preview shows every new name before anything changes.
- **Maps** where each log was flown, with its GPS track, on OpenStreetMap / satellite imagery, or on Google Maps if you add an API key.

## Install and run (Windows)

1. Go to the [Releases page](../../releases) and download the latest `AircraftLogManager-…-windows.zip`.
   (Builds of every change are also available under the [Actions tab](../../actions): open a run and download the `AircraftLogManager-…-windows` artifact at the bottom of the page.)
2. Right-click the zip → **Extract All…**
3. Open the extracted `AircraftLogManager-<version>` folder and double-click **`AircraftLogManager.exe`**.

No Python or other installs are needed. Windows SmartScreen may warn that the app is from an unknown publisher because it isn't code-signed yet: click **More info → Run anyway**.

If Windows says **Smart App Control** blocked it, there is no "Run anyway". Use the launcher below instead.

## Run it with Smart App Control on

`Start Aircraft Log Manager.bat` runs the app from its source code, using Python (which is signed) instead of the unsigned `.exe`.

1. Download the [source zip](../../archive/refs/heads/main.zip). (Each release and each build under Actions also has one, named `AircraftLogManager-<version>-python`.)
2. **Before extracting**, right-click the zip → **Properties** → tick **Unblock** → **OK**. Smart App Control refuses to open any `.bat` that is marked as downloaded from the internet, and this removes the mark.
3. Right-click the zip → **Extract All…**, open the extracted folder and double-click **`Start Aircraft Log Manager.bat`**.

The first run installs Python 3.14 for your user account if you don't have Python 3.12 to 3.14, then downloads the libraries (about 300 MB) and opens the app. Later runs open the app straight away. You can drop log files or folders onto the `.bat` to open them.

The libraries are kept in `%LOCALAPPDATA%\AircraftLogManager`, so you can replace the app folder with a newer one without downloading them again. Delete that folder to undo the setup.

**What may still be blocked.** Smart App Control also checks each library file. The window and map library (PySide6) is signed. These are not signed, so Windows allows them only if Microsoft's cloud service already knows them as safe:

| Library | If Windows blocks it |
| --- | --- |
| numpy | PX4 `.ulg` logs can't be read. `.bin` and `.tlog` still work |
| fastcrc, and pymavlink's fast indexer | Logs load more slowly |

The first run tests each one and tells you which were blocked.

## Using it

| To… | Do this |
| --- | --- |
| Load logs | **Add Folders…** (Ctrl/Shift-click to pick several; searches subfolders too), **Add Files…**, or drag files/folders onto the window |
| See a log on the map | Click its row; its track is highlighted and the map zooms to it |
| Pick logs | Tick their checkboxes, or select rows and press **Space**. **Check Shown** ticks everything the filters let through, **Uncheck All** clears it |
| Rename logs | Tick logs, then **Rename…** (F2). With nothing ticked it uses the selected rows |
| Copy logs somewhere | Tick them, then **File → Copy Checked To Folder…** |
| Export the list | **File → Export List to CSV…** saves the shown logs with their stats |
| Use Google Maps | **Settings → Google Maps API Key…** ([get a key](https://developers.google.com/maps/documentation/javascript/get-api-key)). Leave it empty for the free map |

Hover over a red row to see why a log couldn't be read.

### Filtering

The bar above the list filters it as you type; the map follows the list.

- **Search box**: matches file name, folder, vehicle, flight controller, aircraft name and flight modes.
- **.bin / .tlog / .ulg**: untick a type to hide it.
- **Aircraft ▾**: tick the aircraft to show. Aircraft are told apart by the flight controller's unique ID, which ArduPilot writes into both the `.bin` and the `.tlog` (PX4 writes it into the `.ulg`). Right-click a log → **Name This Aircraft…** to give it a friendly name, or **Show Only Aircraft** to isolate it.
- **Checked only**: shows just the logs you've ticked.
- **+ Add condition**: filter on a flight stat (e.g. *Max altitude (m) > 100*, *Flight modes contains AUTO*, *Min battery (V) < 14*, *Date on or after 2024-06-01*) or on any parameter: type its name, e.g. *ARMING_CHECK = 0*. Add several and choose **Match all** or **Match any**. Conditions are kept for next time.
- The **Parameters** tab under the map lists every parameter of the clicked log. Right-click one to **show it as a column** or **filter on its value**; double-click adds the column. Right-click the list header to show, hide or remove columns.

Flight stats are worked out from GPS and battery data: altitude is relative to the first GPS fix, and distance only counts while moving faster than 1 m/s so GPS drift on the ground doesn't add up.

### Flights: grouping .bin and .tlog files

Logs recorded during the same flight get the same number in the **Flight** column, shown as e.g. `3 · bin+tlog`. Two logs are the same flight when they come from the same aircraft (same flight controller ID, or the same vehicle type if a log has no ID), their times overlap (within 2 minutes, since the `.tlog` uses the ground station's clock), and their tracks are within 2 km of each other.

Click **Group by Flight** to sort the list by flight and shade each flight's rows. Right-click a log → **Check Whole Flight** ticks all of its files. To find flights that are missing a file, add the condition *Flight has files is bin* (only a `.bin`) or *is tlog*.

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
Start Aircraft Log Manager.bat   runs from source, installing Python if needed
packaging/             PyInstaller build recipe, and the scripts the .bat uses
tests/                 pytest tests with tiny generated logs
.github/workflows/     Windows test + build + release
```

### Built with

[PySide6 (Qt)](https://doc.qt.io/qtforpython-6/) for the UI and embedded browser, [pymavlink](https://github.com/ArduPilot/pymavlink) and [pyulog](https://github.com/PX4/pyulog) for log parsing, [Leaflet](https://leafletjs.com/) with OpenStreetMap and Esri imagery for the default map, and [PyInstaller](https://pyinstaller.org/) for packaging.
