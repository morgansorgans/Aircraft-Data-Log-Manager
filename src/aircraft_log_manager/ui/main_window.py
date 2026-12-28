"""Main application window: filters and the log list on the left, map and log details on the right."""

from __future__ import annotations

import csv
import json
import shutil
import threading
from collections import Counter
from pathlib import Path

from PySide6.QtCore import (
    QItemSelectionModel,
    QObject,
    QRunnable,
    QSettings,
    QStandardPaths,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from aircraft_log_manager import APP_NAME, __version__
from aircraft_log_manager.cache import LogCache, file_state
from aircraft_log_manager.filters import PARAM_PREFIX, Rule
from aircraft_log_manager.grouping import group_flights, group_overlaps
from aircraft_log_manager.headings import GROUPINGS, NONE, LogGroup, Place, make_groups
from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers import parse_log
from aircraft_log_manager.scanner import find_logs, is_online_only
from aircraft_log_manager.timefix import clock_is_wrong, restore_fix
from aircraft_log_manager.ui.filter_panel import FilterPanel
from aircraft_log_manager.ui.folder_picker import choose_folders
from aircraft_log_manager.ui.grouped_table import GroupedTable
from aircraft_log_manager.ui.log_details import LogDetails
from aircraft_log_manager.ui.log_table import LogFilterProxy, LogTableModel
from aircraft_log_manager.ui.map_view import MapView
from aircraft_log_manager.ui.refolder_dialog import RefolderDialog
from aircraft_log_manager.ui.rename_dialog import RenameDialog
from aircraft_log_manager.ui.time_dialog import TimeDialog, load_corrections
from aircraft_log_manager.ui.updates import Updates

LOG_FILTER = "Flight logs (*.bin *.BIN *.log *.tlog *.ulg);;All files (*)"


def cache_file() -> Path:
    """On Windows: %LOCALAPPDATA%\\AircraftLogManager\\<app name>\\cache\\logs.db"""
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)) / "logs.db"


class _Loading(QObject):
    """One run of loading, from the search for logs until the last one is read or the user stops it."""

    found = Signal(object, object, object)  # self, list of (path, is online-only) to read, LogInfos already known
    parsed = Signal(object, object)  # self, LogInfo

    def __init__(self) -> None:
        super().__init__()
        self.stopped = threading.Event()

    def send(self, signal, *results) -> None:
        if not self.stopped.is_set():
            try:
                signal.emit(self, *results)
            except RuntimeError:
                pass  # the app was closed meanwhile


class _FindJob(QRunnable):
    """Search the chosen folders on a worker thread, as a big cloud folder can take minutes."""

    def __init__(self, loading: _Loading, paths: list[Path], known: set[str], cache: LogCache) -> None:
        super().__init__()
        self.loading, self.paths, self.known, self.cache = loading, paths, known, cache

    def run(self) -> None:
        found, cached = [], []
        try:
            for path in find_logs(self.paths, stopped=self.loading.stopped.is_set):
                if str(path.resolve()) in self.known:
                    continue
                log = self.cache.get(path)
                if log is not None:
                    cached.append(log)
                else:
                    found.append((path, is_online_only(path)))
        except OSError:
            pass  # e.g. a folder deleted during the search: load what was found
        self.loading.send(self.loading.found, found, cached)


class _ParseJob(QRunnable):
    """Parse one log on a worker thread so the window stays responsive."""

    def __init__(self, loading: _Loading, path: Path, cache: LogCache) -> None:
        super().__init__()
        self.loading, self.path, self.cache = loading, path, cache

    def run(self) -> None:
        if not self.loading.stopped.is_set():
            before = file_state(self.path)
            log = parse_log(self.path)
            self.cache.put(before, log)  # also when stopped meanwhile, so the work isn't lost
            self.loading.send(self.loading.parsed, log)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1500, 850)
        self.setAcceptDrops(True)
        self.settings = QSettings()
        self.pool = QThreadPool.globalInstance()
        self.cache = LogCache(cache_file())
        self._loading: _Loading | None = None
        self._searches = 0  # folder searches still running
        self._pending = 0  # logs found but not read yet
        self._total = 0
        self._cached = 0  # logs that didn't have to be read, as they were loaded before
        self._queued: set[str] = set()  # paths found in this run
        self._online = 0  # how many of the logs being loaded have to be downloaded first

        self.model = LogTableModel(self)
        self.model.aircraft_names = self._load_aircraft_names()
        self.model.places = self._load_places()
        self.corrections = load_corrections()
        self.proxy = LogFilterProxy(self.model, self)
        self.model.checkedChanged.connect(self._on_checked_changed)

        self.table = GroupedTable(self.proxy)
        self.table.heading_clicked.connect(self._on_heading_clicked)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(self.model.column_index("Start (local)"), Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionsMovable(True)
        self.table.horizontalHeader().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.horizontalHeader().customContextMenuRequested.connect(self._header_menu)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        self.table.verticalHeader().setVisible(False)
        self.table.selectionModel().currentRowChanged.connect(self._on_current_changed)
        self.table.keyPressEvent = self._table_key_press

        self.filters = FilterPanel()
        self.filters.changed.connect(self._apply_filter)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.filters)
        left_layout.addWidget(self.table, 1)

        self.map = MapView(self.settings.value("map/google_api_key", ""))
        self.map.log_clicked.connect(self._select_from_map)
        self._selecting_from_map = False
        self.details = LogDetails(self.model)
        self.details.add_param_column.connect(self.add_param_column)
        self.details.filter_on_param.connect(
            lambda name, value: self.filters.add_rule(Rule(PARAM_PREFIX + name, "=", value))
        )
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.map)
        right.addWidget(self.details)
        right.setSizes([520, 300])

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([950, 550])
        self.setCentralWidget(splitter)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(220)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setToolTip("Stop loading. Logs already in the list stay there.")
        self.stop_button.clicked.connect(self.stop_loading)
        self.stop_button.hide()
        self.statusBar().addPermanentWidget(self.stop_button)
        self.statusBar().showMessage("Add a folder or drop log files here to get started.")

        self._map_timer = QTimer(self, singleShot=True, interval=300)
        self._map_timer.timeout.connect(self._update_map)

        # Sorts new logs into their groups now and then while many are loading.
        self._regroup_timer = QTimer(self, singleShot=True, interval=1000)
        self._regroup_timer.timeout.connect(self._regroup)

        self._build_actions()
        self._apply_default_columns()
        for name in self._saved_param_columns():
            self.model.add_param_column(name)
        self.filters.restore(self.settings)
        self.set_group_by(self.settings.value("table/group_by", NONE))

    # --- UI setup -------------------------------------------------------------
    def _build_actions(self) -> None:
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        file_menu = self.menuBar().addMenu("&File")
        edit_menu = self.menuBar().addMenu("&Logs")
        check_menu = self.menuBar().addMenu("&Check")
        view_menu = self.menuBar().addMenu("&View")
        settings_menu = self.menuBar().addMenu("&Settings")

        def action(text, slot, shortcut=None, menu=None, toolbar=True, tip=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setToolTip(tip)
                a.setStatusTip(tip)
            if menu:
                menu.addAction(a)
            if toolbar:
                tb.addAction(a)
            return a

        action("Add Folders…", self.add_folder, "Ctrl+Shift+O", file_menu,
               tip="Add one or more folders of logs (Ctrl/Shift-click to pick several)")
        action("Add Files…", self.add_files, "Ctrl+O", file_menu)
        file_menu.addSeparator()
        action("Copy Checked To Folder…", self.copy_checked, None, file_menu, toolbar=False)
        action("Export List to CSV…", self.export_csv, "Ctrl+E", file_menu, toolbar=False,
               tip="Save the logs shown in the list, with their stats and parameter columns, to a CSV file")
        file_menu.addSeparator()
        action("Exit", self.close, "Ctrl+Q", file_menu, toolbar=False)
        tb.addSeparator()
        action("Rename…", self.rename_selected, "F2", edit_menu,
               tip="Rename the checked logs (or the selected rows if none are checked)")
        action("Correct Times…", self.correct_times, "Ctrl+T", edit_menu,
               tip="Fix time zone, UTC offset or clock errors in the checked logs "
                   "(or the selected rows, or every log if neither)")
        action("Sort Into Folders…", self.sort_into_folders, "Ctrl+Shift+F", edit_menu,
               tip="Copy or move the checked logs (or every log shown if none are checked) into one folder "
                   "for each day, location, aircraft or other grouping")
        action("Remove from List", self.remove_selected, "Delete", edit_menu, toolbar=False,
               tip="Remove the selected rows (or the checked logs if none are selected) from the list")
        action("Clear List", self.clear, None, edit_menu, toolbar=False)
        edit_menu.addSeparator()
        action("Name Aircraft…", self.name_aircraft, None, edit_menu, toolbar=False,
               tip="Give the selected log's aircraft a friendly name")

        tb.addSeparator()
        action("Check Shown", self.check_shown, "Ctrl+Shift+A", check_menu,
               tip="Tick every log that passes the current filters")
        action("Uncheck All", self.uncheck_all, "Ctrl+Shift+D", check_menu)
        action("Invert Shown", self.invert_shown, None, check_menu, toolbar=False)
        check_menu.addSeparator()
        action("Toggle Selected (Space)", self.toggle_selected, None, check_menu, toolbar=False)
        action("Check Whole Flight", self.check_flight, None, check_menu, toolbar=False,
               tip="Tick every log recorded during the same flight as the selected logs")

        action("Check Overlapping Logs", self.check_overlapping, None, check_menu, toolbar=False,
               tip="Tick every log in the same overlap group as the selected logs, from any aircraft")

        tip = "Show the logs under headings, such as one for each day or location"
        self.group_box = QComboBox()
        self.group_box.setToolTip(tip)
        group_menu = view_menu.addMenu("&Group By")
        choices = QActionGroup(self)
        self.group_actions: dict[str, QAction] = {}
        for key, (name, _) in GROUPINGS.items():
            self.group_box.addItem(name, key)
            a = group_menu.addAction(name)
            a.setCheckable(True)
            a.triggered.connect(lambda _checked, key=key: self.set_group_by(key))
            choices.addAction(a)
            self.group_actions[key] = a
        self.group_box.activated.connect(lambda i: self.set_group_by(self.group_box.itemData(i)))
        tb.addSeparator()
        tb.addWidget(QLabel(" Group by: "))
        tb.addWidget(self.group_box)
        self.collapse_action = action("Collapse All Groups", lambda: self._collapse_all(True), None, view_menu, toolbar=False)
        self.expand_action = action("Expand All Groups", lambda: self._collapse_all(False), None, view_menu, toolbar=False)
        view_menu.addSeparator()
        action("Add Parameter Column…", self.ask_param_column, None, view_menu, toolbar=False)
        view_menu.addAction("Columns…").setMenu(self._columns_menu())

        action("Google Maps API Key…", self.set_google_key, None, settings_menu, toolbar=False)
        action("Forget Saved Log Details", self.forget_saved_details, None, settings_menu, toolbar=False,
               tip="Read every log from its file again the next time it is loaded")
        self.updates = Updates(self, self.menuBar().addMenu("&Help"))

    def _columns_menu(self) -> QMenu:
        menu = QMenu("Columns", self)
        menu.aboutToShow.connect(lambda: self._fill_columns_menu(menu))
        return menu

    def _fill_columns_menu(self, menu: QMenu) -> None:
        menu.clear()
        header = self.table.horizontalHeader()
        for i, col in enumerate(self.model.columns):
            if i == 0:
                continue
            a = menu.addAction(col.header)
            a.setCheckable(True)
            a.setChecked(not header.isSectionHidden(i))
            a.toggled.connect(lambda on, i=i: self._set_column_visible(i, on))
        menu.addSeparator()
        menu.addAction("Add Parameter Column…").triggered.connect(self.ask_param_column)

    def _header_menu(self, pos) -> None:
        menu = QMenu(self)
        section = self.table.horizontalHeader().logicalIndexAt(pos)
        if 0 <= section < len(self.model.columns) and self.model.columns[section].param:
            name = self.model.columns[section].param
            menu.addAction(f"Remove {name} column").triggered.connect(lambda: self.remove_param_column(name))
            menu.addSeparator()
        self._fill_columns_menu(menu)
        menu.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def _set_column_visible(self, i: int, visible: bool) -> None:
        self.table.horizontalHeader().setSectionHidden(i, not visible)
        hidden = [c.header for j, c in enumerate(self.model.base_columns) if self.table.isColumnHidden(j)]
        self.settings.setValue("table/hidden_columns", json.dumps(hidden))

    def _apply_default_columns(self) -> None:
        try:
            hidden = set(json.loads(self.settings.value("table/hidden_columns", "null") or "null"))
        except (TypeError, ValueError):
            hidden = None
        for i, col in enumerate(self.model.base_columns):
            hide = col.hidden_by_default if hidden is None else col.header in hidden
            self.table.setColumnHidden(i, hide)

    def _row_menu(self, pos) -> None:
        index = self.table.indexAt(pos)
        menu = QMenu(self)
        group = self.table.group_at(index)
        if group:
            self._fill_heading_menu(menu, group)
        elif index.isValid():
            log = self._log_at(index)
            menu.addAction("Toggle Check on Selected").triggered.connect(self.toggle_selected)
            if log.flight_group:
                menu.addAction(f"Check Whole Flight {log.flight_group}").triggered.connect(self.check_flight)
            if log.overlap_group:
                menu.addAction(f"Check Overlapping Logs ({log.overlap_logs})").triggered.connect(self.check_overlapping)
            menu.addSeparator()
            menu.addAction(f"Show Only Aircraft “{self.model.aircraft_label(log)}”").triggered.connect(
                lambda: self.filters.show_only_aircraft(log.aircraft_key)
            )
            menu.addAction("Name This Aircraft…").triggered.connect(lambda: self.name_aircraft(log))
            menu.addSeparator()
            menu.addAction("Rename…").triggered.connect(self.rename_selected)
            menu.addAction("Correct Times…").triggered.connect(self.correct_times)
            menu.addAction("Remove from List").triggered.connect(self.remove_selected)
        menu.addAction("Check All Shown").triggered.connect(self.check_shown)
        menu.addAction("Uncheck All").triggered.connect(self.uncheck_all)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _fill_heading_menu(self, menu: QMenu, group: LogGroup) -> None:
        shown = self.proxy.shown_in(group)
        menu.addAction(f"Check These Logs ({len(shown)})").triggered.connect(lambda: self.model.set_checked(shown, True))
        menu.addAction("Uncheck These Logs").triggered.connect(lambda: self.model.set_checked(shown, False))
        menu.addSeparator()
        if group.position:
            menu.addAction("Name This Location…").triggered.connect(lambda: self.name_location(group))
        if self.model.group_by == "aircraft":
            menu.addAction("Name This Aircraft…").triggered.connect(lambda: self.name_aircraft(group.logs[0]))
        menu.addAction(self.collapse_action)
        menu.addAction(self.expand_action)
        menu.addSeparator()

    def _table_key_press(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.modifiers():
            self.toggle_selected()
            return
        QTableView.keyPressEvent(self.table, event)

    # --- loading --------------------------------------------------------------
    def add_folder(self) -> None:
        start = self.settings.value("last_dir", "")  # empty: the picker opens the real Documents folder
        folders = choose_folders(self, "Choose folders with logs (Ctrl/Shift-click to pick several)", start)
        if folders:
            first = folders[0]
            self.settings.setValue("last_dir", str(first.parent if len(folders) > 1 or first.is_file() else first))
            self.load_paths(folders)

    def add_files(self) -> None:
        start = self.settings.value("last_dir", str(Path.home()))
        files, _ = QFileDialog.getOpenFileNames(self, "Choose log files", start, LOG_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self.load_paths([Path(f) for f in files])

    def load_paths(self, paths: list[Path]) -> None:
        if self._loading is None:
            self._loading = _Loading()
            self._loading.found.connect(self._on_found)
            self._loading.parsed.connect(self._on_parsed)
        self._searches += 1
        self.pool.start(_FindJob(self._loading, paths, self.model.paths(), self.cache), 1)  # ahead of waiting logs
        self._show_progress()

    def _on_found(self, loading: _Loading, found: list[tuple[Path, bool]], cached: list[LogInfo]) -> None:
        if loading is not self._loading:
            return  # sent just before the user pressed Stop
        self._searches -= 1
        # Another search in the same run may have found the same logs.
        new = [(path, online) for path, online in found if str(path) not in self._queued]
        cached = [log for log in cached if str(log.path) not in self._queued]
        self._queued.update(str(path) for path, _ in new)
        self._queued.update(str(log.path) for log in cached)
        for log in cached:
            restore_fix(log, self.corrections)
        self.model.add_logs(cached)
        self._cached += len(cached)
        self._pending += len(new)
        self._total += len(new)
        self._online += sum(online for _, online in new)
        for path, _ in new:
            self.pool.start(_ParseJob(loading, path, self.cache))
        if not (self._total or self._cached or self._searches):
            self._end_loading()
            self.statusBar().showMessage("No new log files found.", 5000)
        else:
            self._after_step()

    def _on_parsed(self, loading: _Loading, log: LogInfo) -> None:
        if loading is not self._loading:
            return
        restore_fix(log, self.corrections)
        self.model.add_logs([log])
        if self.model.group_by != NONE and not self._regroup_timer.isActive():
            self._regroup_timer.start()
        self._pending -= 1
        self._after_step()

    def _after_step(self) -> None:
        if self._pending or self._searches:
            self._show_progress()
        else:
            self._end_loading()
            self._show_loaded()

    def _show_progress(self) -> None:
        self.progress.setRange(0, self._total)  # 0 to 0 shows a busy bar while searching
        self.progress.setValue(self._total - self._pending)
        self.progress.show()
        self.stop_button.show()
        if not self._total:
            self.statusBar().showMessage("Looking for logs…")
        else:
            msg = f"Reading {self._total} log(s)"
            if self._online:
                msg += f". {self._online} are online-only, so OneDrive is downloading them"
            self.statusBar().showMessage(msg)

    def _end_loading(self) -> None:
        self._loading = None
        self._searches = self._pending = self._total = self._cached = self._online = 0
        self._queued.clear()
        self.progress.hide()
        self.stop_button.hide()

    def stop_loading(self) -> None:
        """Drop every log not read yet. Files being read right now can't be interrupted; their result is ignored."""
        if self._loading is None:
            return
        skipped = self._pending
        self._loading.stopped.set()
        self.pool.clear()
        self._end_loading()
        self._show_loaded(f"Stopped, {skipped} log(s) not read. " if skipped else "Stopped. ")

    def closeEvent(self, event) -> None:
        # Without this the app keeps running unseen, reading (and downloading) every log still waiting.
        self.stop_loading()
        super().closeEvent(event)

    def _show_loaded(self, prefix: str = "") -> None:
        self._logs_changed()
        self.table.resizeColumnsToContents()
        bad = sum(1 for l in self.model.logs if l.error)
        msg = f"{prefix}{len(self.model.logs)} log(s) loaded"
        if bad:
            msg += f", {bad} could not be read (hover for details)"
        wrong = sum(1 for l in self.model.logs if clock_is_wrong(l))
        if wrong:
            msg += f". {wrong} disagree(s) with GPS time: use Correct Times to fix"
        self.statusBar().showMessage(msg)

    def _logs_changed(self) -> None:
        """Re-group flights and refresh everything that summarises the loaded logs."""
        self._regroup_timer.stop()
        group_flights(self.model.logs)
        group_overlaps(self.model.logs)
        self.model.regroup()
        self.model.refresh()
        counts = Counter(l.aircraft_key for l in self.model.logs)
        labels = {l.aircraft_key: self.model.aircraft_label(l) for l in self.model.logs}
        self.filters.set_aircraft(sorted(((k, labels[k], n) for k, n in counts.items()), key=lambda a: a[1].lower()))
        self.filters.param_names.setStringList(self.model.all_param_names())
        self._apply_filter()

    # --- filtering --------------------------------------------------------------
    def _apply_filter(self) -> None:
        self.proxy.set_filter(self.filters.log_filter(), self.filters.checked_only.isChecked())
        self.filters.save(self.settings)
        self._update_counts()
        self._map_timer.start()

    def _on_checked_changed(self) -> None:
        if self.filters.checked_only.isChecked():
            self.proxy.refresh()
            self._map_timer.start()
        self.table.viewport().update()  # the checkboxes in the headings
        self._update_counts()

    def _update_counts(self) -> None:
        visible = self.proxy.visible_logs()
        shown, total = len(visible), len(self.model.logs)
        checked = len(self.model.checked)
        flights = len({l.flight_group for l in visible if l.flight_group})
        parts = [f"Showing {shown} of {total}" if shown != total else f"{total} log(s)"]
        if flights:
            parts.append(f"{flights} flight(s)")
        parts.append(f"{checked} checked")
        self.filters.count_label.setText(" · ".join(parts))

    def _update_map(self) -> None:
        self.map.set_logs(self.proxy.visible_logs())

    # --- grouping ---------------------------------------------------------------
    def set_group_by(self, key: str) -> None:
        """Show the logs under headings, one for each group. *key* is one of headings.GROUPINGS."""
        if key not in GROUPINGS:
            key = NONE
        if key != self.model.group_by:
            self.proxy.collapsed.clear()
        self.model.group_by = key
        self.group_box.setCurrentIndex(self.group_box.findData(key))
        self.group_actions[key].setChecked(True)
        self.collapse_action.setEnabled(key != NONE)
        self.expand_action.setEnabled(key != NONE)
        self.table.setShowGrid(key == NONE)  # its lines would cross the headings, so the table draws them itself
        self.settings.setValue("table/group_by", key)
        self._regroup()

    def _regroup(self) -> None:
        group_flights(self.model.logs)
        group_overlaps(self.model.logs)
        self.model.regroup()
        self.proxy.refresh()
        self._update_counts()

    def _collapse_all(self, collapsed: bool) -> None:
        self.proxy.set_collapsed(self.model.groups, collapsed)

    def _on_heading_clicked(self, group: LogGroup, on_checkbox: bool) -> None:
        if on_checkbox:
            all_checked = self.proxy.check_state(group) == Qt.CheckState.Checked
            self.model.set_checked(self.proxy.shown_in(group), not all_checked)
        else:
            self.proxy.set_collapsed([group], not self.proxy.is_collapsed(group))

    def _load_places(self) -> list[Place]:
        try:
            places = json.loads(self.settings.value("places", "[]") or "[]")
            return [Place(str(name), float(lat), float(lon)) for name, lat, lon in places]
        except (TypeError, ValueError):
            return []

    def name_location(self, group: LogGroup) -> None:
        old = group.key[1] if group.key[0] == "place" else ""
        lat, lon = group.position
        name, ok = QInputDialog.getText(
            self, "Name location",
            f"{lat:.4f}, {lon:.4f}\nThe name applies to every log that starts within 1 km of here.\n\n"
            "Name (leave empty to clear):",
            QLineEdit.EchoMode.Normal, old,
        )
        name = name.strip()
        if not ok or name == old:
            return
        if old:
            kept = [p for p in self.model.places if p.name != old]
            renamed = [Place(name, p.latitude, p.longitude) for p in self.model.places if p.name == old and name]
            self.model.places = kept + renamed
        else:
            self.model.places.append(Place(name, lat, lon))
        self.settings.setValue("places", json.dumps([(p.name, p.latitude, p.longitude) for p in self.model.places]))
        self._regroup()

    # --- drag and drop ----------------------------------------------------------
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.load_paths([Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()])

    # --- checking -----------------------------------------------------------------
    def _log_at(self, proxy_index) -> LogInfo | None:
        return self.proxy.log_at(proxy_index)

    def _selected_logs(self) -> list[LogInfo]:
        rows = sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.logs[r] for r in rows if r < len(self.model.logs)]  # the rest are headings

    def _target_logs(self) -> list[LogInfo]:
        """Logs an action applies to: the checked ones, or the selected rows if none are checked."""
        return self.model.checked_logs() or self._selected_logs()

    def check_shown(self) -> None:
        self.model.set_checked(self.proxy.visible_logs(), True)

    def uncheck_all(self) -> None:
        self.model.set_checked(list(self.model.logs), False)

    def invert_shown(self) -> None:
        shown = self.proxy.visible_logs()
        on = [l for l in shown if not self.model.is_checked(l)]
        self.model.set_checked([l for l in shown if self.model.is_checked(l)], False)
        self.model.set_checked(on, True)

    def toggle_selected(self) -> None:
        logs = self._selected_logs()
        if logs:
            # Like a file manager: if any selected log is unchecked, check them all.
            self.model.set_checked(logs, not all(self.model.is_checked(l) for l in logs))

    def check_flight(self) -> None:
        groups = {l.flight_group for l in self._selected_logs() if l.flight_group}
        if groups:
            self.model.set_checked([l for l in self.model.logs if l.flight_group in groups], True)

    def check_overlapping(self) -> None:
        groups = {l.overlap_group for l in self._selected_logs() if l.overlap_group}
        if groups:
            self.model.set_checked([l for l in self.model.logs if l.overlap_group in groups], True)

    # --- actions ----------------------------------------------------------------
    def _on_current_changed(self, current, _previous) -> None:
        log = self._log_at(current) if current.isValid() else None
        if log:
            self.details.set_log(log)
            if log.has_position and not self._selecting_from_map:  # the map already shows it, so don't zoom
                self.map.select_log(str(log.path))
        else:
            self.details.set_log(None)

    def _select_from_map(self, log_id: str) -> None:
        row = next((r for r, l in enumerate(self.model.logs) if str(l.path) == log_id), None)
        if row is None:
            return
        rank = self.model.group_rank(row)
        if rank < len(self.model.groups) and self.proxy.is_collapsed(self.model.groups[rank]):
            self.proxy.set_collapsed([self.model.groups[rank]], False)
        index = self.proxy.mapFromSource(self.model.index(row, 0))
        if not index.isValid():
            return  # filtered out since the map was drawn
        flags = QItemSelectionModel.SelectionFlag
        sideways = self.table.horizontalScrollBar().value()
        self._selecting_from_map = True
        try:
            self.table.selectionModel().setCurrentIndex(index, flags.ClearAndSelect | flags.Rows)
        finally:
            self._selecting_from_map = False
        self.table.scrollTo(index)
        self.table.horizontalScrollBar().setValue(sideways)
        self.table.setFocus()  # so Space and the arrow keys work on the log just picked

    def rename_selected(self) -> None:
        logs = self._target_logs()
        if not logs:
            QMessageBox.information(self, "Rename", "Tick or select one or more logs in the list first.")
            return
        dialog = RenameDialog(logs, self)
        if dialog.exec():
            self.model.refresh()
            self._update_map()
            self.statusBar().showMessage(f"Renamed {dialog.renamed} file(s).", 8000)

    def correct_times(self) -> None:
        logs = self._target_logs() or list(self.model.logs)
        if not any(l.start_time for l in logs):
            QMessageBox.information(self, "Correct times", "There are no logs with a time to correct.")
            return
        dialog = TimeDialog(logs, self.corrections, self)
        if dialog.exec():
            self._logs_changed()
            self.details.set_log(self.details.log)
            self.statusBar().showMessage(f"Corrected the time of {dialog.changed} log(s).", 8000)

    def sort_into_folders(self) -> None:
        checked = self.model.checked_logs()
        logs = checked or self.proxy.visible_logs()
        if not logs:
            QMessageBox.information(self, "Sort into folders", "There are no logs in the list.")
            return
        which = f"{len(logs)} checked log(s)" if checked else f"All {len(logs)} log(s) shown (none are checked)"
        dialog = RefolderDialog(
            logs, which, self.model.group_by,
            lambda by: make_groups(self.model.logs, by, self.model.aircraft_label, self.model.places),
            self.cache, self,
        )
        dialog.exec()
        if dialog.moved:
            self._logs_changed()
            self.details.set_log(self.details.log)
        if dialog.moved or dialog.copied:
            done = f"Moved {dialog.moved}" if dialog.moved else f"Copied {dialog.copied}"
            self.statusBar().showMessage(f"{done} log(s) into folders in {dialog.dest.text().strip()}", 8000)

    def remove_selected(self) -> None:
        logs = self._selected_logs() or self.model.checked_logs()
        self.model.remove_logs(logs)
        self._logs_changed()

    def clear(self) -> None:
        self.model.clear()
        self.details.set_log(None)
        self._logs_changed()

    def copy_checked(self) -> None:
        logs = self._target_logs()
        if not logs:
            QMessageBox.information(self, "Copy", "Tick the logs you want to copy first.")
            return
        start = self.settings.value("copy_dir", self.settings.value("last_dir", str(Path.home())))
        folder = QFileDialog.getExistingDirectory(self, f"Copy {len(logs)} log(s) to", start)
        if not folder:
            return
        self.settings.setValue("copy_dir", folder)
        dest = Path(folder)
        copied, skipped, errors = 0, [], []
        for log in logs:
            target = dest / log.path.name
            if target.exists():
                skipped.append(log.path.name)
                continue
            try:
                shutil.copy2(log.path, target)
                copied += 1
            except OSError as exc:
                errors.append(f"{log.path.name}: {exc}")
        msg = f"Copied {copied} file(s) to {dest}."
        if skipped:
            msg += f"\n{len(skipped)} skipped because a file with the same name is already there."
        if errors:
            QMessageBox.warning(self, "Copy", msg + "\n\n" + "\n".join(errors[:20]))
        elif skipped:
            QMessageBox.information(self, "Copy", msg)
        else:
            self.statusBar().showMessage(msg, 8000)

    def export_csv(self) -> None:
        logs = self.proxy.visible_logs()
        if not logs:
            return
        start = str(Path(self.settings.value("last_dir", str(Path.home()))) / "logs.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Export list", start, "CSV files (*.csv)")
        if not path:
            return
        cols = self.model.columns
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["Checked", *[c.header for c in cols], "Aircraft ID", "Path"])
            for log in logs:
                w.writerow(
                    ["yes" if self.model.is_checked(log) else "", *[c.text(log) for c in cols], log.aircraft_id or "",
                     str(log.path)]
                )
        self.statusBar().showMessage(f"Exported {len(logs)} log(s) to {path}", 8000)

    # --- parameter columns -----------------------------------------------------------
    def ask_param_column(self) -> None:
        names = self.model.all_param_names()
        if not names:
            QMessageBox.information(self, "Parameter column", "None of the loaded logs contain parameters.")
            return
        name, ok = QInputDialog.getItem(self, "Add parameter column", "Parameter:", names, 0, True)
        if ok and name.strip():
            self.add_param_column(name)

    def add_param_column(self, name: str) -> None:
        if self.model.add_param_column(name):
            self._apply_default_columns()
            self._save_param_columns()
            self.table.resizeColumnToContents(len(self.model.columns) - 1)
            self.statusBar().showMessage(f"Added a {name.strip().upper()} column at the right end of the list.", 6000)

    def remove_param_column(self, name: str) -> None:
        self.model.remove_param_column(name)
        self._apply_default_columns()
        self._save_param_columns()

    def _saved_param_columns(self) -> list[str]:
        try:
            return list(json.loads(self.settings.value("table/param_columns", "[]") or "[]"))
        except (TypeError, ValueError):
            return []

    def _save_param_columns(self) -> None:
        self.settings.setValue("table/param_columns", json.dumps(self.model.param_columns))

    # --- aircraft names -----------------------------------------------------------------
    def _load_aircraft_names(self) -> dict[str, str]:
        try:
            names = json.loads(self.settings.value("aircraft/names", "{}") or "{}")
            return {str(k): str(v) for k, v in names.items()}
        except (TypeError, ValueError, AttributeError):
            return {}

    def name_aircraft(self, log: LogInfo | None = None) -> None:
        if not isinstance(log, LogInfo):
            current = self.table.currentIndex()
            if not current.isValid() or self._log_at(current) is None:
                QMessageBox.information(self, "Name aircraft", "Click a log of that aircraft first.")
                return
            log = self._log_at(current)
        key = log.aircraft_key
        hint = (
            f"Flight controller ID: {log.aircraft_id}"
            if log.aircraft_id
            else "This log has no flight controller ID, so the name applies to every\n"
            f"{log.vehicle or 'unknown'} log without one."
        )
        name, ok = QInputDialog.getText(
            self, "Name aircraft", f"{hint}\n\nName (leave empty to clear):", QLineEdit.EchoMode.Normal,
            self.model.aircraft_names.get(key, ""),
        )
        if not ok:
            return
        if name.strip():
            self.model.aircraft_names[key] = name.strip()
        else:
            self.model.aircraft_names.pop(key, None)
        self.settings.setValue("aircraft/names", json.dumps(self.model.aircraft_names))
        self._logs_changed()
        self.details.set_log(self.details.log)

    def forget_saved_details(self) -> None:
        self.cache.clear()
        self.statusBar().showMessage("Forgotten. Clear the list and add the logs again to read them from their files.", 8000)

    def set_google_key(self) -> None:
        key, ok = QInputDialog.getText(
            self,
            "Google Maps API key",
            "Paste a Google Maps JavaScript API key to use Google Maps.\n"
            "Leave empty to use the free OpenStreetMap map.",
            QLineEdit.EchoMode.Normal,
            self.settings.value("map/google_api_key", ""),
        )
        if ok:
            self.settings.setValue("map/google_api_key", key.strip())
            self.map.load_map(key.strip())
