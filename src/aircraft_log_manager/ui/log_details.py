"""Details of the current log: its flight statistics and its full parameter list."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.timefix import format_offset
from aircraft_log_manager.ui.log_table import _fmt_duration, fmt_param


def _table(cols: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    return t


class LogDetails(QTabWidget):
    add_param_column = Signal(str)
    filter_on_param = Signal(str, str)  # name, value

    def __init__(self, model, parent=None) -> None:
        super().__init__(parent)
        self.model = model  # LogTableModel, for aircraft names
        self.log: LogInfo | None = None

        self.stats = _table(["", ""])
        self.stats.horizontalHeader().setVisible(False)
        self.addTab(self.stats, "Flight")

        params_page = QWidget()
        self.param_search = QLineEdit()
        self.param_search.setPlaceholderText("Search parameters…")
        self.param_search.setClearButtonEnabled(True)
        self.param_search.textChanged.connect(self._fill_params)
        self.param_count = QLabel()
        bar = QHBoxLayout()
        bar.addWidget(self.param_search, 1)
        bar.addWidget(self.param_count)
        self.params = _table(["Parameter", "Value"])
        self.params.setToolTip("Right-click a parameter to show it as a column or filter on it")
        self.params.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.params.customContextMenuRequested.connect(self._param_menu)
        self.params.itemDoubleClicked.connect(lambda item: self._emit_column(item.row()))
        layout = QVBoxLayout(params_page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.params)
        self.addTab(params_page, "Parameters")
        self.set_log(None)

    def set_log(self, log: LogInfo | None) -> None:
        self.log = log
        rows: list[tuple[str, str]] = []
        if log is None:
            rows = [("", "Click a log to see its details")]
        else:
            def f(v, unit, digits=1):
                return "" if v is None else f"{v:.{digits}f} {unit}"

            rows = [
                ("File", str(log.path)),
                ("Aircraft", self.model.aircraft_label(log)),
                ("Aircraft ID", log.aircraft_id or "not in log"),
                ("Flight controller", log.board or ""),
                ("Vehicle / firmware", " ".join(x for x in (log.vehicle, log.firmware) if x)),
                ("Flight", self.model._flight_text(log)),
                ("Overlap", self.model._overlap_text(log)),
                ("Start (local)", log.start_time.astimezone().strftime("%Y-%m-%d %H:%M:%S") if log.start_time else ""),
                ("Time correction", format_offset(log.time_offset_s) or "none"),
                ("Duration", _fmt_duration(log.duration_s)),
                ("Max altitude", f(log.max_alt_m, "m above takeoff")),
                ("Max speed", f(log.max_speed_ms, "m/s")),
                ("Distance", f(None if log.distance_m is None else log.distance_m / 1000, "km", 2)),
                ("Max from home", f(log.max_home_dist_m, "m", 0)),
                ("Min battery", f(log.min_voltage_v, "V", 2)),
                ("Max current", f(log.max_current_a, "A")),
                ("Used", f(log.used_mah, "mAh", 0)),
                ("Flight modes", ", ".join(log.modes)),
                ("Parameters", str(len(log.params))),
            ]
            if log.error:
                rows.insert(0, ("Error", log.error))
        self.stats.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            self.stats.setItem(i, 0, QTableWidgetItem(k))
            self.stats.setItem(i, 1, QTableWidgetItem(v))
        self._fill_params()

    def _fill_params(self) -> None:
        params = self.log.params if self.log else {}
        words = self.param_search.text().upper().split()
        names = [n for n in sorted(params) if all(w in n for w in words)]
        self.params.setRowCount(len(names))
        for i, name in enumerate(names):
            self.params.setItem(i, 0, QTableWidgetItem(name))
            self.params.setItem(i, 1, QTableWidgetItem(fmt_param(params[name])))
        self.param_count.setText(f"{len(names)} of {len(params)}" if words else f"{len(params)}")

    def _param_menu(self, pos) -> None:
        item = self.params.itemAt(pos)
        if item is None:
            return
        row = item.row()
        name = self.params.item(row, 0).text()
        value = self.params.item(row, 1).text()
        menu = QMenu(self)
        menu.addAction(f"Show {name} as a column").triggered.connect(lambda: self._emit_column(row))
        menu.addAction(f"Filter: {name} = {value}").triggered.connect(lambda: self.filter_on_param.emit(name, value))
        menu.exec(self.params.viewport().mapToGlobal(pos))

    def _emit_column(self, row: int) -> None:
        self.add_param_column.emit(self.params.item(row, 0).text())
