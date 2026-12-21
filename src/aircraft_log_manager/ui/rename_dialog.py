"""Batch rename dialog with a live preview."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.rename import DEFAULT_TEMPLATE, Status, apply_renames, plan_renames

HELP = (
    "Fields: {name} {ext} {type} {index} {index:03d} {date} {time} {vehicle} {firmware} "
    "and {start:<strftime>}, e.g. {start:%Y%m%d_%H%M}. Use {name} alone to keep the "
    "original name and only add a prefix/suffix."
)


class RenameDialog(QDialog):
    def __init__(self, logs: list[LogInfo], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Rename {len(logs)} log(s)")
        self.resize(900, 520)
        self.logs = logs
        self.renamed = 0
        settings = QSettings()

        self.template = QLineEdit(settings.value("rename/template", DEFAULT_TEMPLATE))
        self.prefix = QLineEdit(settings.value("rename/prefix", ""))
        self.suffix = QLineEdit(settings.value("rename/suffix", ""))
        self.local_time = QCheckBox("Use local time instead of UTC")
        self.local_time.setChecked(settings.value("rename/local_time", False, type=bool))

        form = QFormLayout()
        form.addRow("Prefix", self.prefix)
        form.addRow("Name template", self.template)
        form.addRow("Suffix", self.suffix)
        form.addRow("", self.local_time)
        help_label = QLabel(HELP)
        help_label.setWordWrap(True)
        help_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("", help_label)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Current name", "New name", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        self.summary = QLabel()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = buttons.addButton("Rename", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table)
        layout.addWidget(self.summary)
        layout.addWidget(buttons)

        for w in (self.template, self.prefix, self.suffix):
            w.textChanged.connect(self._preview)
        self.local_time.toggled.connect(self._preview)
        self._preview()

    def _plan(self):
        return plan_renames(
            self.logs,
            template=self.template.text(),
            prefix=self.prefix.text(),
            suffix=self.suffix.text(),
            local_time=self.local_time.isChecked(),
        )

    def _preview(self) -> None:
        plan = self._plan()
        self.table.setRowCount(len(plan))
        for row, item in enumerate(plan):
            status = item.status.value + (f": {item.message}" if item.message else "")
            cells = [item.log.path.name, item.new_path.name, status]
            for col, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if item.status in (Status.CONFLICT, Status.BAD_TEMPLATE, Status.MISSING_DATA):
                    cell.setForeground(Qt.GlobalColor.red)
                self.table.setItem(row, col, cell)
        n_ok = sum(i.will_rename for i in plan)
        self.summary.setText(f"{n_ok} of {len(plan)} file(s) will be renamed.")
        self.apply_btn.setEnabled(n_ok > 0)

    def _apply(self) -> None:
        settings = QSettings()
        settings.setValue("rename/template", self.template.text())
        settings.setValue("rename/prefix", self.prefix.text())
        settings.setValue("rename/suffix", self.suffix.text())
        settings.setValue("rename/local_time", self.local_time.isChecked())

        results = apply_renames(self._plan())
        errors = [f"{item.log.path.name}: {err}" for item, err in results if err]
        self.renamed = sum(1 for _, err in results if err is None)
        if errors:
            QMessageBox.warning(self, "Some files were not renamed", "\n".join(errors[:20]))
        self.accept()
