"""Table model listing the loaded logs."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from aircraft_log_manager.models import LogInfo

COLUMNS = ["File", "Type", "Start (local)", "Duration", "Vehicle", "Firmware", "Latitude", "Longitude", "Size", "Folder"]
SORT_ROLE = Qt.ItemDataRole.UserRole + 1


def _fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


class LogTableModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.logs: list[LogInfo] = []

    # --- Qt model API -------------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.logs)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        log = self.logs[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.ToolTipRole:
            return log.error or str(log.path)
        if role == Qt.ItemDataRole.ForegroundRole and log.error:
            return Qt.GlobalColor.red
        if role == SORT_ROLE:
            return [
                log.path.name.lower(),
                log.log_type.value,
                log.start_time.timestamp() if log.start_time else 0,
                log.duration_s or 0,
                log.vehicle or "",
                log.firmware or "",
                log.latitude or 0,
                log.longitude or 0,
                log.size_bytes,
                str(log.path.parent).lower(),
            ][col]
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if col == 0:
            return log.path.name
        if col == 1:
            return log.log_type.value
        if col == 2:
            return log.start_time.astimezone().strftime("%Y-%m-%d %H:%M:%S") if log.start_time else ""
        if col == 3:
            return _fmt_duration(log.duration_s)
        if col == 4:
            return log.vehicle or ("error" if log.error else "")
        if col == 5:
            return log.firmware or ""
        if col == 6:
            return f"{log.latitude:.6f}" if log.latitude is not None else ""
        if col == 7:
            return f"{log.longitude:.6f}" if log.longitude is not None else ""
        if col == 8:
            return _fmt_size(log.size_bytes)
        if col == 9:
            return str(log.path.parent)
        return None

    # --- helpers ------------------------------------------------------------
    def add_log(self, log: LogInfo) -> None:
        row = len(self.logs)
        self.beginInsertRows(QModelIndex(), row, row)
        self.logs.append(log)
        self.endInsertRows()

    def remove_rows(self, rows: list[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            self.beginRemoveRows(QModelIndex(), row, row)
            del self.logs[row]
            self.endRemoveRows()

    def clear(self) -> None:
        self.beginResetModel()
        self.logs.clear()
        self.endResetModel()

    def refresh(self) -> None:
        if self.logs:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.logs) - 1, len(COLUMNS) - 1))

    def paths(self) -> set[str]:
        return {str(log.path.resolve()) for log in self.logs}
