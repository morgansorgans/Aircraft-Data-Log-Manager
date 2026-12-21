"""Batch rename dialog with a live preview."""

from __future__ import annotations

import json

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
)

from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.rename import (
    DEFAULT_TEMPLATE,
    PRESETS,
    TOKENS,
    Status,
    apply_renames,
    plan_renames,
    preview_name,
)

HELP = (
    "Click the buttons to build a name, or pick a preset. You can also type in the box: "
    "anything outside {braces} is kept as written, and {start:%Y%m%d_%H%M} accepts any "
    "strftime format."
)
CUSTOM = "Custom"
USER_PRESETS_KEY = "rename/user_presets"


def load_user_presets() -> dict[str, str]:
    try:
        data = json.loads(QSettings().value(USER_PRESETS_KEY, "{}") or "{}")
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def save_user_presets(presets: dict[str, str]) -> None:
    QSettings().setValue(USER_PRESETS_KEY, json.dumps(presets))


class RenameDialog(QDialog):
    def __init__(self, logs: list[LogInfo], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Rename {len(logs)} log(s)")
        self.resize(920, 680)
        self.logs = logs
        self.renamed = 0
        settings = QSettings()

        self.template = QLineEdit(settings.value("rename/template", DEFAULT_TEMPLATE))
        self.template.setClearButtonEnabled(True)
        self.template.setPlaceholderText("Empty keeps the original name")
        self.prefix = QLineEdit(settings.value("rename/prefix", ""))
        self.suffix = QLineEdit(settings.value("rename/suffix", ""))
        self.local_time = QCheckBox("Use local time instead of UTC")
        self.local_time.setChecked(settings.value("rename/local_time", False, type=bool))

        self.user_presets = load_user_presets()
        self.preset = QComboBox()
        self.preset.setMinimumContentsLength(28)
        self.preset.activated.connect(self._preset_chosen)
        self.save_preset_btn = QPushButton("Save as preset…")
        self.save_preset_btn.clicked.connect(self._save_preset)
        self.delete_preset_btn = QPushButton("Delete preset")
        self.delete_preset_btn.clicked.connect(self._delete_preset)
        preset_row = QHBoxLayout()
        preset_row.addWidget(self.preset, 1)
        preset_row.addWidget(self.save_preset_btn)
        preset_row.addWidget(self.delete_preset_btn)

        undo_btn = QToolButton()
        undo_btn.setText("⌫ Remove last")
        undo_btn.setToolTip("Remove the last block or character from the name template")
        undo_btn.clicked.connect(self._remove_last)
        template_row = QHBoxLayout()
        template_row.addWidget(self.template, 1)
        template_row.addWidget(undo_btn)

        form = QFormLayout()
        form.addRow("Preset", preset_row)
        form.addRow("Prefix", self.prefix)
        form.addRow("Name template", template_row)
        form.addRow("", self._token_buttons())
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
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addWidget(buttons)

        for w in (self.template, self.prefix, self.suffix):
            w.textChanged.connect(self._preview)
        self.template.textChanged.connect(self._sync_preset)
        self.local_time.toggled.connect(self._preview)
        self._fill_presets()
        self._preview()

    # ---- template building -------------------------------------------------

    def _token_buttons(self) -> QGroupBox:
        box = QGroupBox("Add to name")
        rows = QVBoxLayout(box)
        rows.setSpacing(4)
        groups: dict[str, QHBoxLayout] = {}
        self.token_buttons: list[tuple[QToolButton, object]] = []
        for token in TOKENS:
            if token.group not in groups:
                row = QHBoxLayout()
                label = QLabel(token.group)
                label.setMinimumWidth(90)
                row.addWidget(label)
                rows.addLayout(row)
                groups[token.group] = row
            btn = QToolButton()
            btn.setText(token.label)
            btn.clicked.connect(lambda _=False, t=token.text: self._insert(t))
            groups[token.group].addWidget(btn)
            self.token_buttons.append((btn, token))
        for row in groups.values():
            row.addStretch(1)
        return box

    def _update_token_tips(self) -> None:
        """Show what each button would produce for the first selected log."""
        log = self.logs[0] if self.logs else None
        for btn, token in self.token_buttons:
            tip = token.tip
            if log is not None and token.group != "Separators":
                example = preview_name(token.text, log, 1, self.local_time.isChecked())
                tip = f"{tip}\n" if tip else ""
                tip += f"Example: {example}" if example is not None else "Not available for this log"
            btn.setToolTip(tip)

    def _insert(self, text: str) -> None:
        """Insert a block at the cursor, adding an underscore between blocks when needed."""
        current = self.template.text()
        pos = self.template.cursorPosition()
        if self.template.hasSelectedText():
            pos = self.template.selectionStart()
            current = current[:pos] + current[pos + len(self.template.selectedText()):]
        before = current[:pos]
        is_block = text.startswith("{")
        if is_block and before and before[-1] not in "_- .([":
            text = "_" + text
        self.template.setText(before + text + current[pos:])
        self.template.setCursorPosition(len(before) + len(text))
        self.template.setFocus()

    def _remove_last(self) -> None:
        """Delete the {block} (with its separator) or character just before the cursor."""
        text = self.template.text()
        pos = self.template.cursorPosition() or len(text)
        before = text[:pos]
        if not before:
            return
        start = pos - 1
        if before.endswith("}") and "{" in before:
            start = before.rfind("{")
            if start > 0 and before[start - 1] in "_-":
                start -= 1  # take the separator the block was joined with
        self.template.setText(text[:start] + text[pos:])
        self.template.setCursorPosition(start)

    # ---- presets -----------------------------------------------------------

    def _all_presets(self) -> dict[str, str]:
        return {**PRESETS, **self.user_presets}

    def _fill_presets(self) -> None:
        self.preset.blockSignals(True)
        self.preset.clear()
        for name, template in PRESETS.items():
            self.preset.addItem(name, template)
        if self.user_presets:
            self.preset.insertSeparator(self.preset.count())
            for name, template in self.user_presets.items():
                self.preset.addItem(f"★ {name}", template)
        self.preset.addItem(CUSTOM, None)
        self.preset.blockSignals(False)
        self._sync_preset()

    def _sync_preset(self) -> None:
        """Select the preset that matches the template, or Custom."""
        text = self.template.text()
        index = self.preset.count() - 1
        for i in range(self.preset.count()):
            if self.preset.itemData(i) == text:
                index = i
                break
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(index)
        self.preset.blockSignals(False)
        self.delete_preset_btn.setEnabled(self._current_user_preset() is not None)

    def _current_user_preset(self) -> str | None:
        label = self.preset.currentText()
        if label.startswith("★ ") and label[2:] in self.user_presets:
            return label[2:]
        return None

    def _preset_chosen(self, index: int) -> None:
        template = self.preset.itemData(index)
        if template is not None:
            self.template.setText(template)
            self.template.setFocus()

    def _save_preset(self) -> None:
        template = self.template.text()
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
        name = name.strip()
        if not ok or not name:
            return
        if name in PRESETS or name == CUSTOM:
            QMessageBox.information(self, "Save preset", "That name is used by a built-in preset.")
            return
        self.user_presets[name] = template
        save_user_presets(self.user_presets)
        self._fill_presets()

    def _delete_preset(self) -> None:
        name = self._current_user_preset()
        if name is None:
            return
        del self.user_presets[name]
        save_user_presets(self.user_presets)
        self._fill_presets()

    def _plan(self):
        return plan_renames(
            self.logs,
            template=self.template.text(),
            prefix=self.prefix.text(),
            suffix=self.suffix.text(),
            local_time=self.local_time.isChecked(),
        )

    def _preview(self) -> None:
        self._update_token_tips()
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
