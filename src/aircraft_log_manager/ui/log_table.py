"""Table model listing the loaded logs, with a checkbox per log, and the filter proxy."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette

from aircraft_log_manager.filters import LogFilter
from aircraft_log_manager.headings import GROUPINGS, NONE, LogGroup, Place, make_groups
from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.timefix import clock_is_wrong, format_offset

SORT_ROLE = Qt.ItemDataRole.UserRole + 1


def _fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _fmt_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def _fmt(value: float | None, digits: int = 1) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def fmt_param(value: float | None) -> str:
    if value is None:
        return ""
    return str(int(value)) if float(value).is_integer() else f"{value:.6g}"


def _dark_theme() -> bool:
    """True when the theme draws light text, so colors have to be chosen to stay readable with it."""
    return QGuiApplication.palette().color(QPalette.ColorRole.Text).lightness() > 127


def heading_color() -> QColor:
    """Background of the headings of grouped logs."""
    return QColor(38, 62, 100) if _dark_theme() else QColor(232, 240, 254)


@dataclass(frozen=True)
class Column:
    header: str
    text: Callable[[LogInfo], str]
    sort: Callable[[LogInfo], object]
    tip: str = ""
    param: str | None = None  # set for a parameter column
    hidden_by_default: bool = False


def _num(v):
    return -1e300 if v is None else v


class LogTableModel(QAbstractTableModel):
    """One row per log, followed by one row per heading while the logs are grouped. The proxy sorts
    each heading to the top of its logs."""

    checkedChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.logs: list[LogInfo] = []
        self.checked: set[int] = set()  # id() of checked LogInfo objects
        self.aircraft_names: dict[str, str] = {}
        self.places: list[Place] = []  # locations the user has named
        self.group_by = NONE  # a key of headings.GROUPINGS
        self.groups: list[LogGroup] = []  # one heading each, in the order to list them
        self._rank: dict[int, int] = {}  # id() of a LogInfo: position of its group in self.groups
        self.param_columns: list[str] = []
        self.base_columns = [
            Column("File", lambda l: l.path.name, lambda l: l.path.name.lower(), "Tick logs to act on them"),
            Column("Type", lambda l: l.log_type.value, lambda l: l.log_type.value),
            Column("Aircraft", self.aircraft_label, lambda l: self.aircraft_label(l).lower(),
                   "Flight controller ID read from the log. Right-click a log to give the aircraft a name."),
            Column("Flight", self._flight_text, lambda l: (l.flight_group or 1e9, l.log_type.value),
                   "Logs recorded during the same flight share a number"),
            Column("Overlap", self._overlap_text, self._overlap_sort,
                   "Logs of any aircraft whose times overlap share a number"),
            Column("Start (local)",
                   lambda l: l.start_time.astimezone().strftime("%Y-%m-%d %H:%M:%S") if l.start_time else "",
                   lambda l: l.start_time.timestamp() if l.start_time else 0),
            Column("Time Fix", lambda l: format_offset(l.time_offset_s), lambda l: l.time_offset_s,
                   "Correction added to the time recorded in the log (Logs > Correct Times)"),
            Column("Duration", lambda l: _fmt_duration(l.duration_s), lambda l: _num(l.duration_s)),
            Column("Vehicle", lambda l: l.vehicle or ("error" if l.error else ""), lambda l: l.vehicle or ""),
            Column("Firmware", lambda l: l.firmware or "", lambda l: l.firmware or ""),
            Column("Max Alt (m)", lambda l: _fmt(l.max_alt_m), lambda l: _num(l.max_alt_m),
                   "Highest point above the first GPS fix"),
            Column("Max Speed (m/s)", lambda l: _fmt(l.max_speed_ms), lambda l: _num(l.max_speed_ms),
                   "Highest GPS ground speed"),
            Column("Distance (km)", lambda l: _fmt(None if l.distance_m is None else l.distance_m / 1000, 2),
                   lambda l: _num(l.distance_m), "Distance travelled while moving faster than 1 m/s"),
            Column("Max from Home (m)", lambda l: _fmt(l.max_home_dist_m, 0), lambda l: _num(l.max_home_dist_m),
                   "Furthest distance from the first GPS fix"),
            Column("Min Batt (V)", lambda l: _fmt(l.min_voltage_v, 2), lambda l: _num(l.min_voltage_v)),
            Column("Max Current (A)", lambda l: _fmt(l.max_current_a), lambda l: _num(l.max_current_a),
                   hidden_by_default=True),
            Column("Used (mAh)", lambda l: _fmt(l.used_mah, 0), lambda l: _num(l.used_mah)),
            Column("Modes", lambda l: ", ".join(l.modes), lambda l: ", ".join(l.modes)),
            Column("Board", lambda l: l.board or "", lambda l: l.board or "", hidden_by_default=True),
            Column("Latitude", lambda l: _fmt(l.latitude, 6), lambda l: _num(l.latitude), hidden_by_default=True),
            Column("Longitude", lambda l: _fmt(l.longitude, 6), lambda l: _num(l.longitude), hidden_by_default=True),
            Column("Size", lambda l: _fmt_size(l.size_bytes), lambda l: l.size_bytes),
            Column("Folder", lambda l: str(l.path.parent), lambda l: str(l.path.parent).lower()),
        ]
        self.columns: list[Column] = list(self.base_columns)

    # --- labels ---------------------------------------------------------------
    def aircraft_label(self, log: LogInfo) -> str:
        name = self.aircraft_names.get(log.aircraft_key)
        if name:
            return name
        if log.aircraft_id:
            short = log.aircraft_id.replace(" ", "")[-8:]
            return f"{log.board or log.vehicle or 'Aircraft'} …{short}"
        return log.aircraft_key

    def _flight_text(self, log: LogInfo) -> str:
        if log.flight_group is None:
            return ""
        return f"{log.flight_group} · {log.flight_types}" if "+" in log.flight_types else str(log.flight_group)

    def _overlap_text(self, log: LogInfo) -> str:
        if log.overlap_group is None:
            return ""
        flights = f"{log.overlap_flights} flight{'s' if log.overlap_flights != 1 else ''}"
        return f"{log.overlap_group} · {log.overlap_logs} logs, {flights}"

    @staticmethod
    def _overlap_sort(log: LogInfo) -> tuple[float, float]:
        if log.overlap_start is None:
            return (1e300, 0)
        return (log.overlap_start.timestamp(), log.start_time.timestamp())

    def column_index(self, header: str) -> int:
        return next(i for i, c in enumerate(self.columns) if c.header == header)

    # --- Qt model API -------------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.logs) + len(self.groups)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or section >= len(self.columns):
            return None
        col = self.columns[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return col.header
        if role == Qt.ItemDataRole.ToolTipRole:
            return col.tip or (f"Parameter {col.param} at the start of the log" if col.param else None)
        return None

    def flags(self, index: QModelIndex):
        if index.isValid() and self.group_at(index.row()):
            return Qt.ItemFlag.NoItemFlags  # can't be selected, and the arrow keys skip it
        f = super().flags(index)
        if index.isValid() and index.column() == 0:
            f |= Qt.ItemFlag.ItemIsUserCheckable
        return f

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        group = self.group_at(index.row())
        if group:
            return group.label if role == Qt.ItemDataRole.DisplayRole and index.column() == 0 else None
        log = self.logs[index.row()]
        col = self.columns[index.column()]
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            return Qt.CheckState.Checked if id(log) in self.checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ToolTipRole:
            if log.error:
                return log.error
            tip = str(log.path)
            if clock_is_wrong(log):
                off = format_offset(log.time_offset_s - log.gps_offset_s)
                tip += f"\nThis log's time is {off} from GPS time. Use Logs > Correct Times to fix it."
            return tip
        if role == Qt.ItemDataRole.ForegroundRole and log.error:
            return QColor(255, 140, 140) if _dark_theme() else QColor(Qt.GlobalColor.red)
        if role == SORT_ROLE:
            return col.sort(log)
        if role == Qt.ItemDataRole.DisplayRole:
            return col.text(log)
        return None

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role == Qt.ItemDataRole.CheckStateRole and index.isValid() and index.column() == 0:
            checked = Qt.CheckState(value) == Qt.CheckState.Checked
            self.set_checked([self.logs[index.row()]], checked)
            return True
        return False

    # --- grouping -------------------------------------------------------------
    def group_at(self, row: int) -> LogGroup | None:
        """The group whose heading is on this row, or None for a log's row."""
        i = row - len(self.logs)
        return self.groups[i] if 0 <= i < len(self.groups) else None

    def group_rank(self, row: int) -> int:
        """Position of the row's group. A log that is not in a group yet comes after all of them."""
        i = row - len(self.logs)
        return i if i >= 0 else self._rank.get(id(self.logs[row]), len(self.groups))

    def regroup(self) -> None:
        """Work out the groups again. Refresh the proxy afterwards."""
        groups = make_groups(self.logs, self.group_by, self.aircraft_label, self.places)
        # Only add or remove the difference, so the list doesn't lose its scroll position.
        first, old, new = len(self.logs), len(self.groups), len(groups)
        if new > old:
            self.beginInsertRows(QModelIndex(), first + old, first + new - 1)
        elif new < old:
            self.beginRemoveRows(QModelIndex(), first + new, first + old - 1)
        self.groups = groups
        self._rank = {id(log): i for i, group in enumerate(groups) for log in group.logs}
        if new > old:
            self.endInsertRows()
        elif new < old:
            self.endRemoveRows()

    # --- checking -------------------------------------------------------------
    def set_checked(self, logs: list[LogInfo], checked: bool) -> None:
        changed = False
        for log in logs:
            key = id(log)
            if checked and key not in self.checked:
                self.checked.add(key)
                changed = True
            elif not checked and key in self.checked:
                self.checked.discard(key)
                changed = True
        if changed:
            self._emit_column(0)
            self.checkedChanged.emit()

    def checked_logs(self) -> list[LogInfo]:
        return [l for l in self.logs if id(l) in self.checked]

    def is_checked(self, log: LogInfo) -> bool:
        return id(log) in self.checked

    # --- columns ---------------------------------------------------------------
    def add_param_column(self, name: str) -> bool:
        name = name.strip().upper()
        if not name or name in self.param_columns:
            return False
        self.beginResetModel()
        self.param_columns.append(name)
        self._rebuild_columns()
        self.endResetModel()
        return True

    def remove_param_column(self, name: str) -> None:
        if name in self.param_columns:
            self.beginResetModel()
            self.param_columns.remove(name)
            self._rebuild_columns()
            self.endResetModel()

    def _rebuild_columns(self) -> None:
        params = [
            Column(name, lambda l, n=name: fmt_param(l.params.get(n)), lambda l, n=name: _num(l.params.get(n)), param=name)
            for name in self.param_columns
        ]
        self.columns = self.base_columns + params

    def all_param_names(self) -> list[str]:
        return sorted({name for log in self.logs for name in log.params})

    # --- helpers ------------------------------------------------------------
    def add_logs(self, logs: list[LogInfo]) -> None:
        if logs:
            row = len(self.logs)
            self.beginInsertRows(QModelIndex(), row, row + len(logs) - 1)
            self.logs.extend(logs)
            self.endInsertRows()

    def remove_logs(self, logs: list[LogInfo]) -> None:
        drop = {id(l) for l in logs}
        for row in reversed(range(len(self.logs))):
            if id(self.logs[row]) in drop:
                self.beginRemoveRows(QModelIndex(), row, row)
                del self.logs[row]
                self.endRemoveRows()
        if self.checked & drop:
            self.checked -= drop
            self.checkedChanged.emit()

    def clear(self) -> None:
        self.beginResetModel()
        self.logs.clear()
        self.groups = []
        self._rank = {}
        self.checked.clear()
        self.endResetModel()
        self.checkedChanged.emit()

    def refresh(self) -> None:
        if self.logs:
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount() - 1, len(self.columns) - 1))

    def _emit_column(self, col: int) -> None:
        if self.logs:
            self.dataChanged.emit(self.index(0, col), self.index(len(self.logs) - 1, col))

    def paths(self) -> set[str]:
        return {str(log.path.resolve()) for log in self.logs}


class LogFilterProxy(QSortFilterProxyModel):
    """Shows only the logs that pass the current ``LogFilter`` (and, optionally, only checked ones),
    under the headings of their groups."""

    def __init__(self, model: LogTableModel, parent=None) -> None:
        super().__init__(parent)
        self.setSourceModel(model)
        self.setSortRole(SORT_ROLE)
        self.log_model = model
        self.log_filter = LogFilter()
        self.checked_only = False
        self.collapsed: set[object] = set()  # keys of the collapsed groups
        self._shown: dict[object, list[LogInfo]] = {}  # group key: its logs that pass the filter

    def set_filter(self, log_filter: LogFilter, checked_only: bool) -> None:
        self.log_filter = log_filter
        self.checked_only = checked_only
        self.refresh()

    def refresh(self) -> None:
        """Filter and sort again, after a change to the filter, the groups or what is checked or collapsed."""
        self._shown = {g.key: [l for l in g.logs if self._passes(l)] for g in self.log_model.groups}
        self.invalidate()

    def _passes(self, log: LogInfo) -> bool:
        if self.checked_only and not self.log_model.is_checked(log):
            return False
        return self.log_filter.matches(log, self.log_model.aircraft_names)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.log_model
        group = model.group_at(source_row)
        if group:
            return bool(self._shown.get(group.key))
        if self.collapsed:
            rank = model.group_rank(source_row)
            if rank < len(model.groups) and self.is_collapsed(model.groups[rank]):
                return False
        return self._passes(model.logs[source_row])

    def log_at(self, index: QModelIndex) -> LogInfo | None:
        """The log on this row, or None for a heading."""
        row = self.mapToSource(index).row()
        return self.log_model.logs[row] if 0 <= row < len(self.log_model.logs) else None

    def visible_logs(self) -> list[LogInfo]:
        """The logs that pass the filter in the order listed, including those in collapsed groups."""
        logs: list[LogInfo] = []
        for row in range(self.rowCount()):
            index = self.index(row, 0)
            group = self.group_at(index)
            if group is None:
                logs.append(self.log_at(index))
            elif self.is_collapsed(group):
                column = self.log_model.columns[max(self.sortColumn(), 0)]
                descending = self.sortOrder() == Qt.SortOrder.DescendingOrder
                logs += sorted(self._shown[group.key], key=column.sort, reverse=descending)
        return logs

    # --- groups -----------------------------------------------------------------
    def group_at(self, index: QModelIndex) -> LogGroup | None:
        return self.log_model.group_at(self.mapToSource(index).row())

    def shown_in(self, group: LogGroup) -> list[LogInfo]:
        return self._shown.get(group.key, [])

    def is_collapsed(self, group: LogGroup) -> bool:
        return group.key in self.collapsed

    def set_collapsed(self, groups: list[LogGroup], collapsed: bool) -> None:
        keys = {g.key for g in groups}
        self.collapsed = self.collapsed | keys if collapsed else self.collapsed - keys
        self.refresh()

    def check_state(self, group: LogGroup) -> Qt.CheckState:
        checked = {self.log_model.is_checked(l) for l in self.shown_in(group)}
        if len(checked) == 2:
            return Qt.CheckState.PartiallyChecked
        return Qt.CheckState.Checked if True in checked else Qt.CheckState.Unchecked

    def heading_text(self, group: LogGroup) -> str:
        logs = self.shown_in(group)
        text = f"{group.label}   ({len(logs)} log{'s' if len(logs) != 1 else ''}"
        flights = len({l.flight_group for l in logs if l.flight_group})
        if flights and self.log_model.group_by != "flight":
            text += f", {flights} flight{'s' if flights != 1 else ''}"
        return text + ")"

    # --- sorting ----------------------------------------------------------------
    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        model = self.log_model
        if model.groups:
            # A group's logs stay together, below its heading, whichever way the column is sorted.
            a, b = ((model.group_rank(i.row()), model.group_at(i.row()) is None) for i in (left, right))
            if a != b:
                if self.sortOrder() == Qt.SortOrder.AscendingOrder:
                    return a < b
                # Qt swaps left and right to sort in descending order. Keep that for the groups only
                # when sorting by what they are grouped by, e.g. the newest day first.
                follow = model.columns[left.column()].header in GROUPINGS[model.group_by][1]
                last = any(r == len(model.groups) or model.groups[r].missing for r in (a[0], b[0]))
                return a < b if follow and a[0] != b[0] and not last else a > b
        x, y = left.data(SORT_ROLE), right.data(SORT_ROLE)
        try:
            return x < y
        except TypeError:
            return str(x) < str(y)
