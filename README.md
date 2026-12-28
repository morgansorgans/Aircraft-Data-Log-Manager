# Aircraft Data Log Manager

A Windows desktop app for gathering, renaming and mapping drone / UAV flight logs.

- **Reads** ArduPilot DataFlash logs (`.bin`, `.log`), MAVLink telemetry logs (`.tlog`) and PX4 logs (`.ulg`).
- **Lists** every log in a folder (and its subfolders) with start time, duration, aircraft, vehicle, firmware, flight modes and flight stats (max altitude, max speed, distance, distance from home, battery).
- **Filters** by file type, aircraft, search text, any flight stat or any parameter value, with a checkbox on every log to pick exactly the ones you want.
- **Groups** the list under headings by day, month, location, aircraft, flight and more.
- **Matches** the `.bin` and `.tlog` recorded during the same flight by the same aircraft.
- **Corrects** log times that are off by a time zone, a UTC offset or a wrong ground station clock.
- **Finds overlaps**: groups logs of any aircraft that were recorded at the same time.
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

The libraries are kept in `%LOCALAPPDATA%\AircraftLogManager`, so an update doesn't download them again unless it needs new ones. Delete that folder to undo the setup.

**What may still be blocked.** Smart App Control also checks each library file. The window and map library (PySide6) is signed. These are not signed, so Windows allows them only if Microsoft's cloud service already knows them as safe:

| Library | If Windows blocks it |
| --- | --- |
| numpy | PX4 `.ulg` logs can't be read. `.bin` and `.tlog` still work |
| fastcrc, and pymavlink's fast indexer | Logs load more slowly |

The first run tests each one and tells you which were blocked.

## Updates

Each time it starts, the app looks on GitHub for a newer version: the latest change on `main` whose tests and Windows build passed.

- **Started with the `.bat`**: the new version downloads in the background, and an **Update ready** button appears at the bottom of the window. Click it to restart and install, or carry on working and it installs the next time you start the app. If something goes wrong while installing, the old version is put back.
- **The `.exe`**: a **New version** button opens the download page. The `.exe` doesn't replace itself.

**While this repository is private**, updating needs a key from a GitHub account that can see it. The app shows **Updates need a GitHub key** at the bottom of the window: click it (or **Help → GitHub Key for Updates…**), follow the link to make a read-only key for this repository, and paste it in. Windows Credential Manager keeps it. When the key expires, the app asks for a new one. The downloads linked above need you to be signed in to that GitHub account.

**Help → Check for Updates…** checks right away, and **Help → Update Automatically** turns the check at start off. Your log files and settings are not touched. Files of the app that you edited yourself are overwritten. Copies downloaded before this feature existed have to be replaced by hand once.

## Using it

| To… | Do this |
| --- | --- |
| Load logs | **Add Folders…** (Ctrl/Shift-click to pick several folders or log files; folders are searched through their subfolders too), **Add Files…**, or drag files/folders onto the window |
| See a log on the map | Click its row; its track is highlighted and the map zooms to it |
| Find a log from the map | Click its track or pin; its row is selected in the list. If several logs are there, the popup lists the others under **Also here**: click a name to select that one instead |
| Pick logs | Tick their checkboxes, or select rows and press **Space**. **Check Shown** ticks everything the filters let through, **Uncheck All** clears it |
| Rename logs | Tick logs, then **Rename…** (F2). With nothing ticked it uses the selected rows |
| Sort logs into folders by day, location, aircraft… | Tick logs, then **Logs → Sort Into Folders…** (Ctrl+Shift+F). With nothing ticked it uses every log shown |
| Fix wrong times | Tick logs, then **Logs → Correct Times…** (Ctrl+T) |
| Show logs under headings, e.g. one per day | Pick from **Group by** in the toolbar |
| See what flew at the same time | Set **Group by** to **Overlapping times** |
| Copy logs somewhere | Tick them, then **File → Copy Checked To Folder…** |
| Export the list | **File → Export List to CSV…** saves the shown logs with their stats |
| Use Google Maps | **Settings → Google Maps API Key…** ([get a key](https://developers.google.com/maps/documentation/javascript/get-api-key)). Leave it empty for the free map |

Hover over a red row to see why a log couldn't be read.

**Logs in OneDrive.** The app has to read a log to list it, so adding a folder makes OneDrive download the online-only logs in it and its subfolders. Nothing outside the folders you add is downloaded. The bottom of the window says how many logs are being downloaded. **Stop** ends the loading, and so does closing the app; at most the few files being read at that moment still finish downloading.

**Logs you've loaded before** open almost at once, even after restarting the app. The app keeps the details it read from each log in `%LOCALAPPDATA%\AircraftLogManager`, so it doesn't read the log again, and OneDrive doesn't download it again, unless the file has changed. Renaming a log or moving it to another folder on the same drive is fine. The first load after an update of the app reads the logs again if the update changed how logs are read. To make the app read every log again, use **Settings → Forget Saved Log Details**.

### Filtering

The bar above the list filters it as you type; the map follows the list.

- **Search box**: matches file name, folder, vehicle, flight controller, aircraft name and flight modes.
- **.bin / .tlog / .ulg**: untick a type to hide it.
- **Aircraft ▾**: tick the aircraft to show. Aircraft are told apart by the flight controller's unique ID, which ArduPilot writes into both the `.bin` and the `.tlog` (PX4 writes it into the `.ulg`). Right-click a log → **Name This Aircraft…** to give it a friendly name, or **Show Only Aircraft** to isolate it.
- **Checked only**: shows just the logs you've ticked.
- **+ Add condition**: filter on a flight stat (e.g. *Max altitude (m) > 100*, *Flight modes contains AUTO*, *Min battery (V) < 14*, *Date on or after 2024-06-01*) or on any parameter: type its name, e.g. *ARMING_CHECK = 0*. Add several and choose **Match all** or **Match any**. Conditions are kept for next time.
- The **Parameters** tab under the map lists every parameter of the clicked log. Right-click one to **show it as a column** or **filter on its value**; double-click adds the column. Right-click the list header to show, hide or remove columns.

Flight stats are worked out from GPS and battery data: altitude is relative to the first GPS fix, and distance only counts while moving faster than 1 m/s so GPS drift on the ground doesn't add up.

### Grouping under headings

**Group by** in the toolbar (or **View → Group By**) lists the logs under a heading for each day, month, location, aircraft, flight, overlap in time, vehicle type, file type or folder. The app remembers your choice.

- Click a heading to collapse or expand it. **View → Collapse All Groups** and **Expand All Groups** do it for the whole list. Collapsed logs stay on the map and still count as shown.
- Tick a heading's checkbox to tick all of its logs that pass the filters.
- Clicking a column header sorts the logs inside each group. Sorting by **Start** also turns the days and months around, so the newest can come first.
- Days and months are in this PC's time zone and include time corrections. Logs without the needed data are at the end, e.g. under *No date*.
- **Location** groups logs that start within 1 km of each other. The heading shows coordinates until you right-click it → **Name This Location…**.

### Sorting logs into folders

**Sort Into Folders…** makes one folder per group in a folder you choose, e.g. `2024-06-01` for a day or `Home field` for a named location, and copies or moves the logs into them. It starts with the grouping the list is showing. The preview shows where every log goes before anything changes.

- **Nothing is overwritten.** If a different log with the same name is already there, the new one gets a number, e.g. `00000001 (2).BIN`. A log that already has a copy there (same name, size and modified time) is skipped.
- **Copy** leaves the originals alone, and the list keeps showing the originals. Online-only logs in OneDrive have to be downloaded to be copied.
- **Move** within a drive downloads nothing. To another drive, the original is deleted only after the copy was compared with it. The list follows the logs to their new place. Folders that end up empty stay.
- **Stop** leaves the log in progress where it was. Logs already copied or moved stay done.

### Flights: grouping .bin and .tlog files

Logs recorded during the same flight get the same number in the **Flight** column, shown as e.g. `3 · bin+tlog`. Two logs are the same flight when they come from the same aircraft (same flight controller ID, or the same vehicle type if a log has no ID), their times overlap (within 2 minutes, since the `.tlog` uses the ground station's clock), and their tracks are within 2 km of each other.

Set **Group by** to **Flight** to list each flight's files under one heading. Right-click a log → **Check Whole Flight** ticks all of its files. To find flights that are missing a file, add the condition *Flight has files is bin* (only a `.bin`) or *is tlog*.

### Logs that overlap in time

Set **Group by** to **Overlapping times** to list logs recorded at the same time under one heading, whatever aircraft they are from. The **Overlap** column shows e.g. `2 · 3 logs, 2 flights`; logs that overlap nothing are left blank. Overlaps chain: if A overlaps B and B overlaps C, all three are one group, even if A and C don't overlap. A log's time runs from its first to its last GPS fix, so it includes time on the ground.

Right-click a log → **Check Overlapping Logs** ticks its whole group. To list only the times when several flights were in progress, add the condition *Overlapping flights > 1*.

### Correcting times

`.bin` and `.ulg` logs get their time from GPS, so they are normally right. A `.tlog` is stamped by the ground station's clock, so it is wrong when that computer's clock or time zone was. Tick the logs and open **Logs → Correct Times…** (with nothing ticked or selected it covers every log):

| Option | Use it when |
| --- | --- |
| **Match GPS time** | The `.tlog` holds the aircraft's GPS time, so the app can measure the error itself. The app tells you after loading if any log needs this |
| **Recorded in local time instead of UTC** | The clock was a time zone off. Pick this PC's zone (daylight saving is handled per log) or a fixed UTC offset |
| **Shift the recorded time** | You know the error, down to the second |
| **Set the first log's start** | You know when the first log really started. The other logs shift by the same amount |
| **Remove corrections** | You want the recorded times back |

The preview shows every new time first. Corrections are saved by the app, not written into the log files, and still apply after a log is renamed or moved. The list, grouping, filters, map and rename templates all use the corrected times, and the **Time Fix** column shows what was added.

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
  cache.py             remembers the details of logs loaded before (no UI code, unit tested)
  grouping.py          groups logs by flight and by overlapping times
  timefix.py           works out and applies time corrections
  github_key.py        keeps the GitHub key for updates in Windows Credential Manager
  updater.py           finds, downloads and installs new versions (no UI code, unit tested)
  rename.py            rename templates, preview and apply (no UI code, unit tested)
  parsers/
    dataflash.py       .bin / .log  (pymavlink DFReader)
    tlog.py            .tlog        (pymavlink mavutil)
    ulog.py            .ulg         (pyulog)
  ui/
    main_window.py     window, toolbar, background loading
    log_table.py       the log list
    time_dialog.py     time correction dialog with live preview
    rename_dialog.py   batch rename dialog with live preview
    updates.py         Help menu entries and the update button
    map_view.py        embedded map (map_leaflet.html / map_google.html)
    vendor/leaflet/    bundled Leaflet map library (BSD-2-Clause)
Start Aircraft Log Manager.bat   runs from source, installing Python if needed
packaging/             PyInstaller build recipe, and the scripts the .bat uses
tests/                 pytest tests with tiny generated logs
.github/workflows/     Windows test + build + release
```

### Built with

[PySide6 (Qt)](https://doc.qt.io/qtforpython-6/) for the UI and embedded browser, [pymavlink](https://github.com/ArduPilot/pymavlink) and [pyulog](https://github.com/PX4/pyulog) for log parsing, [Leaflet](https://leafletjs.com/) with OpenStreetMap and Esri imagery for the default map, and [PyInstaller](https://pyinstaller.org/) for packaging.
