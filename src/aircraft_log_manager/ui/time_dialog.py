"""Dialog to correct log times that are off by a time zone, a UTC offset or a wrong clock."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from PySide6.QtCore import QDateTime, QSettings, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.timefix import (
    UTC_OFFSETS_MIN,
    apply_fixes,
    clock_is_wrong,
    format_offset,
    format_utc_offset,
    from_gps,
    from_this_pc_zone,
    from_utc_offset,
    plan_fixes,
    shift_by,
    start_at,
)

CORRECTIONS_KEY = "times/corrections"
HELP = (
    "Corrections are remembered by this app and used for the list, grouping, filters and new names. "
    "The log files themselves are not changed. Each correction replaces any earlier one."
)


def load_corrections() -> dict[str, float]:
    try:
        data = json.loads(QSettings().value(CORRECTIONS_KEY, "{}") or "{}")
        return {str(k): float(v) for k, v in data.items()}
    except (TypeError, ValueError, AttributeError):
        return {}


def save_corrections(corrections: dict[str, float]) -> None:
    QSettings().setValue(CORRECTIONS_KEY, json.dumps(corrections))


def _local(t: datetime | None) -> str:
    return t.astimezone().strftime("%Y-%m-%d %H:%M:%S") if t else ""


class TimeDialog(QDialog):
    def __init__(self, logs: list[LogInfo], corrections: dict[str, float], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Correct times of {len(logs)} log(s)")
        self.resize(900, 620)
        self.logs = logs
        self.corrections = corrections
        self.changed = 0

        self.gps = QRadioButton("Match GPS time")
        self.gps.setToolTip("Compares the ground station's clock with the GPS time the aircraft sent it")
        self.zone = QRadioButton("Recorded in local time instead of UTC, in")
        self.shift = QRadioButton("Shift the recorded time")
        self.start = QRadioButton("Set the first log's start (local) to")
        self.reset = QRadioButton("Remove corrections")
        self.methods = QButtonGroup(self)

        self.zone_box = QComboBox()
        self.zone_box.addItem("This PC's time zone (handles daylight saving)", None)
        for minutes in UTC_OFFSETS_MIN:
            if minutes:
                self.zone_box.addItem(format_utc_offset(minutes), minutes)

        self.direction = QComboBox()
        self.direction.addItem("later (+)", 1)
        self.direction.addItem("earlier (-)", -1)
        self.days, self.hours, self.minutes, self.seconds = (
            self._spin(top, unit) for top, unit in ((9999, " days"), (23, " h"), (59, " min"), (59, " s"))
        )
        shift_row = QWidget()
        row = QHBoxLayout(shift_row)
        row.setContentsMargins(0, 0, 0, 0)
        for w in (self.days, self.hours, self.minutes, self.seconds, self.direction):
            row.addWidget(w)

        self.start_edit = QDateTimeEdit()
        self.start_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.start_edit.setCalendarPopup(True)
        self.start_edit.setToolTip("The other logs are shifted by the same amount")

        grid = QGridLayout()
        grid.setColumnStretch(2, 1)
        rows = (
            (self.gps, None),
            (self.zone, self.zone_box),
            (self.shift, shift_row),
            (self.start, self.start_edit),
            (self.reset, None),
        )
        for i, (button, editor) in enumerate(rows):
            self.methods.addButton(button)
            grid.addWidget(button, i, 0)
            if editor is not None:
                grid.addWidget(editor, i, 1)
                editor.setEnabled(False)
                button.toggled.connect(editor.setEnabled)

        self.skip_gps = QCheckBox("Leave .bin and .ulg logs alone (their time comes from GPS)")
        timed = [l for l in logs if l.start_time]
        both = len({l.has_gps_clock for l in timed}) == 2
        self.skip_gps.setChecked(both)
        self.skip_gps.setVisible(both)

        help_label = QLabel(HELP)
        help_label.setWordWrap(True)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["File", "Recorded (local)", "Corrected (local)", "Correction", "Note"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

        self.summary = QLabel()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = buttons.addButton("Correct Times", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addWidget(self.skip_gps)
        layout.addWidget(help_label)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addWidget(buttons)

        self._load_current_shift(timed)
        self._reset_start()
        (self.gps if any(clock_is_wrong(l) for l in timed) else self.zone).setChecked(True)

        self.methods.buttonToggled.connect(lambda _b, on: on and self._preview())
        for combo in (self.zone_box, self.direction):
            combo.currentIndexChanged.connect(self._preview)
        for spin in (self.days, self.hours, self.minutes, self.seconds):
            spin.valueChanged.connect(self._preview)
        self.start_edit.dateTimeChanged.connect(self._preview)
        self.skip_gps.toggled.connect(self._reset_start)
        self.skip_gps.toggled.connect(self._preview)
        self._preview()

    @staticmethod
    def _spin(maximum: int, unit: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setMaximum(maximum)
        spin.setSuffix(unit)
        return spin

    def _load_current_shift(self, timed: list[LogInfo]) -> None:
        """Start from the correction the logs already have, if they share one."""
        offsets = {l.time_offset_s for l in timed}
        if len(offsets) != 1:
            return
        offset = offsets.pop()
        total = round(abs(offset))
        self.direction.setCurrentIndex(1 if offset < 0 else 0)
        self.days.setValue(total // 86400)
        self.hours.setValue(total // 3600 % 24)
        self.minutes.setValue(total // 60 % 60)
        self.seconds.setValue(total % 60)

    def _first_log(self) -> LogInfo | None:
        logs = [l for l in self.logs if l.start_time and not (self.skip_gps.isChecked() and l.has_gps_clock)]
        return min(logs, key=lambda l: l.recorded_start, default=None)

    def _reset_start(self) -> None:
        first = self._first_log()
        if first is not None:
            self.start_edit.blockSignals(True)
            self.start_edit.setDateTime(QDateTime.fromSecsSinceEpoch(int(first.start_time.timestamp())))
            self.start_edit.blockSignals(False)

    def _method(self):
        if self.gps.isChecked():
            return from_gps
        if self.zone.isChecked():
            minutes = self.zone_box.currentData()
            return from_this_pc_zone if minutes is None else from_utc_offset(minutes)
        if self.start.isChecked():
            wanted = datetime.fromtimestamp(self.start_edit.dateTime().toSecsSinceEpoch(), tz=timezone.utc)
            return start_at(self._first_log(), wanted)
        if self.shift.isChecked():
            total = ((self.days.value() * 24 + self.hours.value()) * 60 + self.minutes.value()) * 60
            return shift_by((total + self.seconds.value()) * self.direction.currentData())
        return shift_by(0)

    def _plan(self):
        # Removing corrections applies to every log, whatever clock it uses.
        skip = self.skip_gps.isChecked() and not self.reset.isChecked()
        return plan_fixes(self.logs, self._method(), skip)

    def _preview(self) -> None:
        plan = self._plan()
        self.table.setRowCount(len(plan))
        for row, fix in enumerate(plan):
            offset = fix.log.time_offset_s if fix.offset_s is None else fix.offset_s
            cells = [
                fix.log.path.name,
                _local(fix.log.recorded_start),
                _local(fix.new_start),
                format_offset(offset) or "none",
                fix.note or ("" if fix.will_change else "no change"),
            ]
            for col, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if not fix.will_change:
                    cell.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(row, col, cell)
        n = sum(f.will_change for f in plan)
        self.summary.setText(f"{n} of {len(plan)} log(s) will be corrected.")
        self.apply_btn.setEnabled(n > 0)

    def _apply(self) -> None:
        self.changed = apply_fixes(self._plan(), self.corrections)
        save_corrections(self.corrections)
        self.accept()
