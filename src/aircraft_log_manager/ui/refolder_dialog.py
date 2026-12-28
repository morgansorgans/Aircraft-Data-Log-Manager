"""Sort Into Folders: copy or move logs into one folder per group, after a preview."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from aircraft_log_manager.cache import LogCache, file_state
from aircraft_log_manager.headings import GROUPINGS, NONE, LogGroup
from aircraft_log_manager.models import LogInfo
from aircraft_log_manager.refolder import FolderItem, Status, Stopped, copy_log, move_log, plan_folders
from aircraft_log_manager.scanner import is_online_only


class _Signals(QObject):
    done = Signal(object, object)  # FolderItem, error message or None
    finished = Signal()


class _Job(QRunnable):
    """Copies or moves the files on a worker thread, as big or online-only logs can take minutes."""

    def __init__(self, plan: list[FolderItem], move: bool, cache: LogCache) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.plan, self.move, self.cache = plan, move, cache
        self.signals = _Signals()
        self.stopped = threading.Event()

    def run(self) -> None:
        for item in self.plan:
            if self.stopped.is_set():
                break
            error = None
            try:
                (move_log if self.move else copy_log)(item.log.path, item.target, self.stopped.is_set)
                self._remember(item)
            except Stopped:
                break
            except Exception as exc:  # whatever went wrong, the window must not wait forever
                error = getattr(exc, "strerror", None) or str(exc)
            self.signals.done.emit(item, error)
        self.signals.finished.emit()

    def _remember(self, item: FolderItem) -> None:
        """Save the log's details for the new file too, so that adding it later doesn't read it again."""
        state = file_state(item.target)
        if state is not None and state.size == item.log.size_bytes:
            info = replace(item.log, path=item.target)
            info.set_time_offset(0)  # the saved details are without time corrections
            self.cache.put(state, info)


class RefolderDialog(QDialog):
    def __init__(
        self, logs: Sequence[LogInfo], which: str, group_by: str, make_groups: Callable[[str], list[LogGroup]],
        cache: LogCache, parent=None,
    ) -> None:
        """*which* describes the logs, e.g. "3 checked log(s)". *make_groups* groups every loaded log."""
        super().__init__(parent)
        self.setWindowTitle("Sort Into Folders")
        self.resize(900, 560)
        self.logs = list(logs)
        self.make_groups = make_groups
        self.cache = cache
        self.moved = self.copied = 0
        self.errors: list[str] = []
        self.job: _Job | None = None
        self._online = sum(is_online_only(l.path) for l in self.logs)

        self.group_box = QComboBox()
        for key, (name, _) in GROUPINGS.items():
            if key != NONE:
                self.group_box.addItem(name, key)
        self.group_box.setCurrentIndex(max(0, self.group_box.findData(group_by)))
        self.dest = QLineEdit(QSettings().value("refolder/dest", ""))
        self.dest.setPlaceholderText("Choose where to make the folders")
        self.browse = QPushButton("Browse…")
        self.copy_button = QRadioButton("Copy (the originals stay where they are)")
        self.move_button = QRadioButton("Move")
        self.copy_button.setChecked(True)  # always start with the choice that changes no original
        choice = QButtonGroup(self)
        choice.addButton(self.copy_button)
        choice.addButton(self.move_button)

        form = QGridLayout()
        form.addWidget(QLabel("Logs:"), 0, 0)
        form.addWidget(QLabel(which), 0, 1, 1, 2)
        form.addWidget(QLabel("One folder for each:"), 1, 0)
        form.addWidget(self.group_box, 1, 1, Qt.AlignmentFlag.AlignLeft)
        form.addWidget(QLabel("Make them in:"), 2, 0)
        form.addWidget(self.dest, 2, 1)
        form.addWidget(self.browse, 2, 2)
        row = QHBoxLayout()
        row.addWidget(self.copy_button)
        row.addWidget(self.move_button)
        row.addStretch(1)
        form.addLayout(row, 3, 1, 1, 2)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Log", "Goes to", "Status"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 240)
        self.table.setColumnWidth(2, 230)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.hide()
        self.apply_button = QPushButton()
        self.apply_button.setDefault(True)
        self.cancel_button = QPushButton("Cancel")
        buttons = QHBoxLayout()
        buttons.addWidget(self.progress, 1)
        buttons.addStretch(1)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.cancel_button)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addLayout(buttons)

        self.browse.clicked.connect(self._browse)
        self.group_box.currentIndexChanged.connect(self._preview)
        self.dest.textChanged.connect(self._preview)
        self.move_button.toggled.connect(self._preview)
        self.apply_button.clicked.connect(self._apply)
        self.cancel_button.clicked.connect(self.reject)
        self._preview()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Make the folders in", self.dest.text())
        if folder:
            self.dest.setText(str(Path(folder)))

    def _dest_folder(self) -> Path | None:
        text = self.dest.text().strip()
        folder = Path(text)
        return folder if text and folder.is_absolute() and folder.is_dir() else None

    def _preview(self) -> None:
        dest = self._dest_folder()
        groups = self.make_groups(self.group_box.currentData())
        self.plan = plan_folders(groups, self.logs, dest or Path())
        self.table.setRowCount(len(self.plan))
        for row, item in enumerate(self.plan):
            where = item.target.relative_to(dest or Path())
            for col, text in enumerate((item.log.path.name, str(where), item.status.value if dest else "")):
                cell = QTableWidgetItem(text)
                cell.setToolTip(str(item.log.path) if col == 0 else text)
                self.table.setItem(row, col, cell)

        move = self.move_button.isChecked()
        todo = [i for i in self.plan if i.will_act]
        folders = len({i.target.parent for i in todo})
        verb = "Move" if move else "Copy"
        self.apply_button.setText(f"{verb} {len(todo)} Log(s)" if dest else verb)
        self.apply_button.setEnabled(bool(dest and todo))
        if not dest:
            self.summary.setText("Choose an existing folder to make the new folders in.")
            return
        text = f"{len(todo)} log(s) will be {'moved' if move else 'copied'} into {folders} folder(s)."
        if len(todo) < len(self.plan):
            text += f" {len(self.plan) - len(todo)} will be left alone (see Status)."
        text += " No file is ever overwritten."
        if move:
            text += " Folders that end up empty are not deleted."
        elif self._online:
            text += f" {self._online} of the logs are online-only, so OneDrive will download them to copy them."
        self.summary.setText(text)

    # --- doing it ---------------------------------------------------------------
    def _apply(self) -> None:
        self._preview()  # files may have changed since
        todo = [i for i in self.plan if i.will_act]
        if not self._dest_folder() or not todo:
            return
        QSettings().setValue("refolder/dest", self.dest.text().strip())
        for w in (self.group_box, self.dest, self.browse, self.copy_button, self.move_button, self.apply_button):
            w.setEnabled(False)
        self.cancel_button.setText("Stop")
        self.progress.setRange(0, len(todo))
        self.progress.setValue(0)
        self.progress.show()
        self.job = _Job(todo, self.move_button.isChecked(), self.cache)
        self.job.signals.done.connect(self._on_done)
        self.job.signals.finished.connect(self._on_finished)
        QThreadPool.globalInstance().start(self.job, 1)  # ahead of logs waiting to be read

    def _on_done(self, item: FolderItem, error: str | None) -> None:
        self.progress.setValue(self.progress.value() + 1)
        if error:
            self.errors.append(f"{item.log.path.name}: {error}")
        elif self.job.move:
            item.log.path = item.target
            self.moved += 1
        else:
            self.copied += 1

    def _on_finished(self) -> None:
        self.job = None
        if self.errors:
            more = f"\n… and {len(self.errors) - 20} more" if len(self.errors) > 20 else ""
            QMessageBox.warning(self, "Some logs were left where they were", "\n".join(self.errors[:20]) + more)
        self.accept()

    def reject(self) -> None:
        """Cancel, Esc or the window's X. While working, stop first; the log in progress stays where it was."""
        if self.job is None:
            super().reject()
        else:
            self.job.stopped.set()
            self.cancel_button.setEnabled(False)
            self.summary.setText("Stopping…")
