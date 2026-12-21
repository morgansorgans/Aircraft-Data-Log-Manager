"""A folder dialog that lets the user pick several folders at once.

The native Windows folder dialog only ever returns one folder, so this uses Qt's own
file dialog in folder mode and switches its list views to multi-select (Ctrl/Shift-click).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QListView, QTreeView, QWidget


def make_folder_dialog(parent: QWidget | None, title: str, start: str) -> QFileDialog:
    dialog = QFileDialog(parent, title, start)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
    dialog.setLabelText(QFileDialog.DialogLabel.Accept, "Add")
    dialog.setLabelText(QFileDialog.DialogLabel.FileName, "Folders:")
    for view in dialog.findChildren(QListView) + dialog.findChildren(QTreeView):
        # The sidebar is a QListView too; leave it single-select.
        if view.objectName() in ("listView", "treeView"):
            view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    return dialog


def choose_folders(parent: QWidget | None, title: str, start: str) -> list[Path]:
    """Show the dialog and return the chosen folders (empty if cancelled)."""
    dialog = make_folder_dialog(parent, title, start)
    if not dialog.exec():
        return []
    folders: list[Path] = []
    for name in dialog.selectedFiles():
        path = Path(name)
        if path.is_dir() and path not in folders:
            folders.append(path)
    return folders
