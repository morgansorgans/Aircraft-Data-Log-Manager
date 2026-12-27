"""Filter bar above the log list: search, file types, aircraft, and condition rules
on flight statistics and parameter values."""

from __future__ import annotations

import json

from PySide6.QtCore import QSettings, QStringListModel, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from aircraft_log_manager.filters import FIELDS, NO_VALUE_OPS, OPS, PARAM_PREFIX, LogFilter, Rule, field_for
from aircraft_log_manager.models import LogType

_TYPES = [(LogType.DATAFLASH.value, ".bin"), (LogType.TLOG.value, ".tlog"), (LogType.ULOG.value, ".ulg")]
_LABEL_TO_KEY = {f.label: f.key for f in FIELDS}
_KEY_TO_LABEL = {f.key: f.label for f in FIELDS}


class RuleRow(QWidget):
    changed = Signal()
    removed = Signal(object)

    def __init__(self, param_names: QStringListModel, rule: Rule | None = None, parent=None) -> None:
        super().__init__(parent)
        self.field = QComboBox()
        self.field.setEditable(True)
        self.field.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.field.addItems([f.label for f in FIELDS])
        self.field.setMinimumWidth(170)
        self.field.setToolTip("Pick a flight statistic, or type a parameter name such as ARMING_CHECK")
        self.field.lineEdit().setPlaceholderText("Statistic or parameter")
        # Type-ahead over the statistics and every parameter name found in the loaded logs.
        self._completer_model = QStringListModel()
        self._param_names = param_names
        completer = QCompleter(self._completer_model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setMaxVisibleItems(20)
        self.field.setCompleter(completer)
        param_names.modelReset.connect(self._update_completions)
        self._update_completions()

        self.op = QComboBox()
        self.value = QLineEdit()
        self.value.setMinimumWidth(80)
        remove = QToolButton()
        remove.setText("✕")
        remove.setToolTip("Remove this condition")
        remove.clicked.connect(lambda: self.removed.emit(self))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.field, 3)
        layout.addWidget(self.op, 1)
        layout.addWidget(self.value, 2)
        layout.addWidget(remove)

        if rule is not None:
            self.field.setCurrentText(_KEY_TO_LABEL.get(rule.field_key, rule.field_key.removeprefix(PARAM_PREFIX)))
        else:
            self.field.setCurrentIndex(_index_of(FIELDS, "max_alt"))
        self._update_ops()
        if rule is not None:
            self.op.setCurrentText(rule.op)
            self.value.setText(rule.value)
        self._update_value_box()

        self.field.currentTextChanged.connect(self._on_field_changed)
        self.op.currentTextChanged.connect(self._on_op_changed)
        self.value.textChanged.connect(self._on_value_changed)

    def _update_completions(self) -> None:
        self._completer_model.setStringList([f.label for f in FIELDS] + self._param_names.stringList())

    def field_key(self) -> str:
        text = self.field.currentText().strip()
        return _LABEL_TO_KEY.get(text, PARAM_PREFIX + text.upper() if text else "")

    def rule(self) -> Rule:
        return Rule(self.field_key(), self.op.currentText(), self.value.text())

    def _update_ops(self) -> None:
        f = field_for(self.field_key())
        ops = OPS[f.kind] if f else []
        current = self.op.currentText()
        self.op.blockSignals(True)
        self.op.clear()
        self.op.addItems(ops)
        if current in ops:
            self.op.setCurrentText(current)
        self.op.blockSignals(False)

    def _update_value_box(self) -> None:
        f = field_for(self.field_key())
        self.value.setEnabled(self.op.currentText() not in NO_VALUE_OPS)
        self.value.setPlaceholderText({"date": "YYYY-MM-DD", "number": "value"}.get(f.kind, "text") if f else "")
        rule = self.rule()
        bad = self.value.isEnabled() and self.value.text().strip() and not rule.is_valid()
        self.value.setStyleSheet("background:#fdd; color:black" if bad else "")

    def _on_field_changed(self) -> None:
        self._update_ops()
        self._update_value_box()
        self.changed.emit()

    def _on_op_changed(self) -> None:
        self._update_value_box()
        self.changed.emit()

    def _on_value_changed(self) -> None:
        self._update_value_box()
        self.changed.emit()


class _StayOpenMenu(QMenu):
    """A menu whose tick boxes can be toggled several times without it closing."""

    def mouseReleaseEvent(self, event) -> None:
        action = self.activeAction()
        if action is not None and action.isEnabled() and action.isCheckable():
            action.trigger()
            return
        super().mouseReleaseEvent(event)


def _index_of(fields, key) -> int:
    return next(i for i, f in enumerate(fields) if f.key == key)


class FilterPanel(QWidget):
    """Emits ``changed`` (debounced) whenever the filter is edited."""

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.param_names = QStringListModel(self)
        self._aircraft: list[tuple[str, str, int]] = []  # (key, label, count)
        self._excluded_aircraft: set[str] = set()
        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self._emit_changed)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, folder, vehicle, aircraft, mode…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._schedule)

        self.type_boxes: dict[str, QCheckBox] = {}
        top = QHBoxLayout()
        top.addWidget(self.search, 3)
        for value, label in _TYPES:
            box = QCheckBox(label)
            box.setChecked(True)
            box.toggled.connect(self._schedule)
            self.type_boxes[value] = box
            top.addWidget(box)

        self.aircraft_btn = QToolButton()
        self.aircraft_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.aircraft_menu = _StayOpenMenu(self)
        self.aircraft_menu.aboutToShow.connect(self._fill_aircraft_menu)
        self.aircraft_btn.setMenu(self.aircraft_menu)
        top.addWidget(self.aircraft_btn)

        self.checked_only = QCheckBox("Checked only")
        self.checked_only.setToolTip("Show only the logs you have ticked")
        self.checked_only.toggled.connect(self._schedule)
        top.addWidget(self.checked_only)
        self.hide_errors = QCheckBox("Hide unreadable")
        self.hide_errors.toggled.connect(self._schedule)
        top.addWidget(self.hide_errors)

        self.rules_box = QVBoxLayout()
        self.rules_box.setContentsMargins(0, 0, 0, 0)
        self.rules: list[RuleRow] = []

        add = QPushButton("+ Add condition")
        add.setToolTip("Filter on a flight statistic or a parameter value")
        add.clicked.connect(lambda: self.add_rule())
        self.match = QComboBox()
        self.match.addItems(["Match all conditions", "Match any condition"])
        self.match.currentIndexChanged.connect(self._schedule)
        clear = QPushButton("Clear filters")
        clear.clicked.connect(self.clear)
        self.count_label = QLabel()
        bottom = QHBoxLayout()
        bottom.addWidget(add)
        bottom.addWidget(self.match)
        bottom.addWidget(clear)
        bottom.addStretch(1)
        bottom.addWidget(self.count_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 0)
        layout.addLayout(top)
        layout.addLayout(self.rules_box)
        layout.addLayout(bottom)
        self._update_aircraft_button()
        self._update_match_visibility()

    # --- rules -------------------------------------------------------------------
    def add_rule(self, rule: Rule | None = None) -> RuleRow:
        row = RuleRow(self.param_names, rule)
        row.changed.connect(self._schedule)
        row.removed.connect(self._remove_rule)
        self.rules.append(row)
        self.rules_box.addWidget(row)
        self._update_match_visibility()
        self._schedule()
        if rule is None:
            row.field.setFocus()
        return row

    def _remove_rule(self, row: RuleRow) -> None:
        self.rules.remove(row)
        row.setParent(None)
        row.deleteLater()
        self._update_match_visibility()
        self._schedule()

    def _update_match_visibility(self) -> None:
        self.match.setVisible(len(self.rules) > 1)

    # --- aircraft ------------------------------------------------------------------
    def set_aircraft(self, aircraft: list[tuple[str, str, int]]) -> None:
        """Set the aircraft in the loaded logs as (key, label, number of logs)."""
        self._aircraft = aircraft
        self._update_aircraft_button()

    def _fill_aircraft_menu(self) -> None:
        menu = self.aircraft_menu
        menu.clear()
        menu.addAction("Show all").triggered.connect(lambda: self._set_excluded(set()))
        menu.addAction("Show none").triggered.connect(lambda: self._set_excluded({k for k, _, _ in self._aircraft}))
        menu.addSeparator()
        for key, label, count in self._aircraft:
            a = menu.addAction(f"{label}  ({count})")
            a.setCheckable(True)
            a.setChecked(key not in self._excluded_aircraft)
            a.setToolTip(key)
            a.toggled.connect(lambda on, k=key: self._toggle_aircraft(k, on))
        if not self._aircraft:
            menu.addAction("No logs loaded").setEnabled(False)

    def _toggle_aircraft(self, key: str, on: bool) -> None:
        if on:
            self._excluded_aircraft.discard(key)
        else:
            self._excluded_aircraft.add(key)
        self._update_aircraft_button()
        self._schedule()

    def _set_excluded(self, keys: set[str]) -> None:
        self._excluded_aircraft = set(keys)
        self._update_aircraft_button()
        self._schedule()

    def show_only_aircraft(self, key: str) -> None:
        self._set_excluded({a for a, _, _ in self._aircraft} - {key})

    def _update_aircraft_button(self) -> None:
        keys = {k for k, _, _ in self._aircraft}
        shown = keys - self._excluded_aircraft
        if not self._excluded_aircraft & keys:
            text = f"Aircraft: all ({len(keys)})"
        elif len(shown) == 1:
            key = next(iter(shown))
            text = "Aircraft: " + next(label for k, label, _ in self._aircraft if k == key)
        else:
            text = f"Aircraft: {len(shown)} of {len(keys)}"
        self.aircraft_btn.setText(text + " ▾")

    # --- state -------------------------------------------------------------------
    def log_filter(self) -> LogFilter:
        types = {t for t, box in self.type_boxes.items() if box.isChecked()}
        keys = {k for k, _, _ in self._aircraft}
        excluded = self._excluded_aircraft & keys
        return LogFilter(
            text=self.search.text(),
            types=None if len(types) == len(self.type_boxes) else types,
            aircraft=None if not excluded else keys - excluded,
            rules=[r.rule() for r in self.rules],
            match_any=self.match.currentIndex() == 1,
            hide_errors=self.hide_errors.isChecked(),
        )

    def clear(self) -> None:
        self.blockSignals(True)
        self.search.clear()
        for box in self.type_boxes.values():
            box.setChecked(True)
        self._excluded_aircraft.clear()
        self.checked_only.setChecked(False)
        self.hide_errors.setChecked(False)
        for row in list(self.rules):
            self._remove_rule(row)
        self.blockSignals(False)
        self._update_aircraft_button()
        self._schedule()

    def save(self, settings: QSettings) -> None:
        rules = [r.rule().__dict__ for r in self.rules]
        settings.setValue("filter/rules", json.dumps(rules))
        settings.setValue("filter/match_any", self.match.currentIndex() == 1)

    def restore(self, settings: QSettings) -> None:
        try:
            rules = json.loads(settings.value("filter/rules", "[]") or "[]")
        except ValueError:
            rules = []
        for r in rules:
            try:
                self.add_rule(Rule(**r))
            except TypeError:
                continue
        self.match.setCurrentIndex(1 if settings.value("filter/match_any", False, type=bool) else 0)

    def _schedule(self, *_args) -> None:
        self._timer.start()

    def _emit_changed(self) -> None:
        self.changed.emit()
