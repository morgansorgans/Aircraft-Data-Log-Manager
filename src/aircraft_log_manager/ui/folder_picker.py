"""A dialog that lets the user pick several folders (and log files) at once.

The native Windows folder dialog only ever returns one folder, so this uses Qt's own
file dialog in folder mode and switches its list views to multi-select (Ctrl/Shift-click).
Log files are shown too, so a folder full of logs doesn't look empty, and they can be
picked alongside folders.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QAbstractItemView, QDialog, QFileDialog, QListView, QTreeView, QWidget

LOG_NAME_FILTERS = ["Flight logs and folders (*.bin *.BIN *.log *.LOG *.tlog *.TLOG *.ulg *.ULG)", "All files (*)"]


class _FolderAndLogDialog(QFileDialog):
    def accept(self) -> None:
        picked = self.selectedFiles()
        # Qt's folder mode refuses to accept when only files are selected, so accept those ourselves.
        if picked and any(Path(p).is_file() for p in picked):
            QDialog.accept(self)
            return
        super().accept()


def make_folder_dialog(parent: QWidget | None, title: str, start: str) -> QFileDialog:
    dialog = _FolderAndLogDialog(parent, title, start)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dialog.setNameFilters(LOG_NAME_FILTERS)
    dialog.setLabelText(QFileDialog.DialogLabel.Accept, "Add")
    dialog.setLabelText(QFileDialog.DialogLabel.FileName, "Selected:")
    for view in dialog.findChildren(QListView) + dialog.findChildren(QTreeView):
        # The sidebar is a QListView too; leave it single-select.
        if view.objectName() in ("listView", "treeView"):
            view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    return dialog


def choose_folders(parent: QWidget | None, title: str, start: str) -> list[Path]:
    """Show the dialog and return the chosen folders and log files (empty if cancelled).

    With nothing selected, Add returns the folder currently open in the dialog.
    """
    dialog = make_folder_dialog(parent, title, start)
    if not dialog.exec():
        return []
    chosen: list[Path] = []
    for name in dialog.selectedFiles():
        path = Path(name)
        if path.exists() and path not in chosen:
            chosen.append(path)
    return chosen
