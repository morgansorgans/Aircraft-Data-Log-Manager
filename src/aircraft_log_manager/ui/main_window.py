"""Main application window: log list on the left, map on the right."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSettings, QSortFilterProxyModel, Qt, QThreadPool, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSplitter,
    QTableView,
)

from aircraft_log_manager import APP_NAME, __version__
from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.parsers import parse_log
from aircraft_log_manager.scanner import find_logs
from aircraft_log_manager.ui.log_table import SORT_ROLE, LogTableModel
from aircraft_log_manager.ui.map_view import MapView
from aircraft_log_manager.ui.rename_dialog import RenameDialog

LOG_FILTER = "Flight logs (*.bin *.BIN *.log *.tlog *.ulg);;All files (*)"


class _ParseSignals(QObject):
    done = Signal(object)  # LogInfo


class _ParseJob(QRunnable):
    """Parse one log on a worker thread so the window stays responsive."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        self.signals = _ParseSignals()

    def run(self) -> None:
        self.signals.done.emit(parse_log(self.path))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1400, 800)
        self.setAcceptDrops(True)
        self.settings = QSettings()
        self.pool = QThreadPool.globalInstance()
        self._pending = 0
        self._total = 0

        self.model = LogTableModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.selectionModel().currentRowChanged.connect(self._on_current_changed)

        self.map = MapView(self.settings.value("map/google_api_key", ""))

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.table)
        splitter.addWidget(self.map)
        splitter.setSizes([800, 600])
        self.setCentralWidget(splitter)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(220)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().showMessage("Add a folder or drop log files here to get started.")

        self._build_actions()

    # --- UI setup -------------------------------------------------------------
    def _build_actions(self) -> None:
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        file_menu = self.menuBar().addMenu("&File")
        edit_menu = self.menuBar().addMenu("&Logs")
        settings_menu = self.menuBar().addMenu("&Settings")

        def action(text, slot, shortcut=None, menu=None, toolbar=True):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if menu:
                menu.addAction(a)
            if toolbar:
                tb.addAction(a)
            return a

        action("Add Folder…", self.add_folder, "Ctrl+Shift+O", file_menu)
        action("Add Files…", self.add_files, "Ctrl+O", file_menu)
        file_menu.addSeparator()
        action("Exit", self.close, "Ctrl+Q", file_menu, toolbar=False)
        tb.addSeparator()
        action("Rename Selected…", self.rename_selected, "F2", edit_menu)
        action("Remove from List", self.remove_selected, "Delete", edit_menu)
        action("Clear List", self.clear, None, edit_menu)
        action("Google Maps API Key…", self.set_google_key, None, settings_menu, toolbar=False)

    # --- loading --------------------------------------------------------------
    def add_folder(self) -> None:
        start = self.settings.value("last_dir", str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder with logs", start)
        if folder:
            self.settings.setValue("last_dir", folder)
            self.load_paths([Path(folder)])

    def add_files(self) -> None:
        start = self.settings.value("last_dir", str(Path.home()))
        files, _ = QFileDialog.getOpenFileNames(self, "Choose log files", start, LOG_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self.load_paths([Path(f) for f in files])

    def load_paths(self, paths: list[Path]) -> None:
        known = self.model.paths()
        new = [p for p in find_logs(paths) if str(p.resolve()) not in known]
        if not new:
            self.statusBar().showMessage("No new log files found.", 5000)
            return
        self._pending += len(new)
        self._total += len(new)
        self.progress.setRange(0, self._total)
        self.progress.setValue(self._total - self._pending)
        self.progress.show()
        for path in new:
            job = _ParseJob(path)
            job.signals.done.connect(self._on_parsed)
            self.pool.start(job)

    def _on_parsed(self, log: LogInfo) -> None:
        self.model.add_log(log)
        self._pending -= 1
        self.progress.setValue(self._total - self._pending)
        if self._pending == 0:
            self.progress.hide()
            self._total = 0
            self.table.resizeColumnsToContents()
            self.map.set_logs(self.model.logs)
            bad = sum(1 for l in self.model.logs if l.error)
            msg = f"{len(self.model.logs)} log(s) loaded"
            self.statusBar().showMessage(msg + (f", {bad} could not be read (hover for details)" if bad else ""))

    # --- drag and drop ----------------------------------------------------------
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.load_paths([Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()])

    # --- actions ----------------------------------------------------------------
    def _selected_rows(self) -> list[int]:
        return sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})

    def _on_current_changed(self, current, _previous) -> None:
        if current.isValid():
            log = self.model.logs[self.proxy.mapToSource(current).row()]
            if log.has_position:
                self.map.select_log(str(log.path))

    def rename_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "Rename", "Select one or more logs in the list first.")
            return
        logs = [self.model.logs[r] for r in rows]
        dialog = RenameDialog(logs, self)
        if dialog.exec():
            self.model.refresh()
            self.map.set_logs(self.model.logs)
            self.statusBar().showMessage(f"Renamed {dialog.renamed} file(s).", 8000)

    def remove_selected(self) -> None:
        self.model.remove_rows(self._selected_rows())
        self.map.set_logs(self.model.logs)

    def clear(self) -> None:
        self.model.clear()
        self.map.set_logs([])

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
