"""A dialog that lets the user pick several folders (and log files) at once.

The native Windows folder dialog only ever returns one folder, so this uses Qt's own
file dialog in folder mode and switches its list views to multi-select (Ctrl/Shift-click).
Log files are shown too, so a folder full of logs doesn't look empty, and they can be
picked alongside folders.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QDir, QFileInfo, QStandardPaths, QUrl
from PySide6.QtGui import QAbstractFileIconProvider, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QLineEdit,
    QListView,
    QStyle,
    QTreeView,
    QWidget,
)

LOG_NAME_FILTERS = ["Flight logs and folders (*.bin *.BIN *.log *.LOG *.tlog *.TLOG *.ulg *.ULG)", "All files (*)"]


def sidebar_places() -> list[Path]:
    """Folders for the dialog's sidebar, like the places in Explorer's navigation pane.

    Qt's own dialog only lists the home folder. With OneDrive backing up Documents and Desktop,
    C:\\Users\\<name>\\Documents is a nearly empty local folder and the real one lives under
    OneDrive, so add Windows' actual Desktop/Documents/Downloads locations and the OneDrive folders.
    """
    places: list[Path] = []

    def add(path: str | None) -> None:
        if path:
            p = Path(path)
            if p.is_dir() and p not in places:
                places.append(p)

    add(str(Path.home()))
    for location in (
        QStandardPaths.StandardLocation.DesktopLocation,
        QStandardPaths.StandardLocation.DocumentsLocation,
        QStandardPaths.StandardLocation.DownloadLocation,
    ):
        add(QStandardPaths.writableLocation(location))
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        add(os.environ.get(var))
    for drive in QDir.drives():
        add(drive.absoluteFilePath())
    return places


def default_start_folder() -> str:
    """Where to open the dialog when there's no remembered folder: the real Documents folder."""
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    return docs if docs and Path(docs).is_dir() else str(Path.home())


def _is_stale_local_documents(path: str) -> bool:
    """True for C:\\Users\\<name>\\Documents when OneDrive keeps the real Documents elsewhere."""
    real = default_start_folder()
    local = Path.home() / "Documents"
    try:
        return Path(path).resolve() == local.resolve() and Path(real).resolve() != local.resolve()
    except OSError:
        return False


class _NameOnlyIconProvider(QAbstractFileIconProvider):
    """Icons and type names worked out from the file name alone.

    Qt's own provider opens files to find their type or icon (every .bin, .tlog and .ulg, among
    others), which makes OneDrive download everything in the folder on show.
    """

    def __init__(self) -> None:
        super().__init__()
        # Made up front, because Qt calls icon() and type() from a worker thread.
        style = QApplication.style()
        kind, pixmap = QAbstractFileIconProvider.IconType, QStyle.StandardPixmap
        self._icons = {
            kind.Computer: style.standardIcon(pixmap.SP_ComputerIcon),
            kind.Desktop: style.standardIcon(pixmap.SP_DesktopIcon),
            kind.Trashcan: style.standardIcon(pixmap.SP_TrashIcon),
            kind.Network: style.standardIcon(pixmap.SP_DriveNetIcon),
            kind.Drive: style.standardIcon(pixmap.SP_DriveHDIcon),
            kind.Folder: style.standardIcon(pixmap.SP_DirIcon),
            kind.File: style.standardIcon(pixmap.SP_FileIcon),
        }

    def icon(self, what: QAbstractFileIconProvider.IconType | QFileInfo) -> QIcon:
        kind = QAbstractFileIconProvider.IconType
        if isinstance(what, QFileInfo):
            what = kind.Drive if what.isRoot() else kind.Folder if what.isDir() else kind.File
        return self._icons.get(what, self._icons[kind.File])

    def type(self, info: QFileInfo) -> str:
        if info.isRoot():
            return "Drive"
        if info.isDir():
            return "File folder"
        return f"{info.suffix().upper()} file".strip()


class _FolderAndLogDialog(QFileDialog):
    icon_provider: _NameOnlyIconProvider

    def accept(self) -> None:
        view = self.findChild(QListView, "listView")
        edit = self.findChild(QLineEdit, "fileNameEdit")
        if view is not None and not view.selectionModel().hasSelection() and not (edit and edit.text().strip()):
            # Qt would add the whole open folder. Under OneDrive that can mean scanning (and downloading)
            # all of Documents, so only add what the user actually picked.
            QApplication.beep()
            return
        picked = self.selectedFiles()
        # Qt's folder mode refuses to accept when only files are selected, so accept those ourselves.
        if picked and any(Path(p).is_file() for p in picked):
            QDialog.accept(self)
            return
        super().accept()


def make_folder_dialog(parent: QWidget | None, title: str, start: str) -> QFileDialog:
    if not start or not Path(start).is_dir() or _is_stale_local_documents(start):
        start = default_start_folder()
    dialog = _FolderAndLogDialog(parent, title, start)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dialog.setOption(QFileDialog.Option.DontResolveSymlinks, True)  # following a .lnk means opening it
    dialog.icon_provider = _NameOnlyIconProvider()  # kept here because Qt doesn't take ownership
    dialog.setIconProvider(dialog.icon_provider)
    dialog.setNameFilters(LOG_NAME_FILTERS)
    dialog.setSidebarUrls([QUrl("file:")] + [QUrl.fromLocalFile(str(p)) for p in sidebar_places()])
    dialog.setLabelText(QFileDialog.DialogLabel.Accept, "Add")
    dialog.setLabelText(QFileDialog.DialogLabel.FileName, "Selected:")
    for view in dialog.findChildren(QListView) + dialog.findChildren(QTreeView):
        # The sidebar is a QListView too; leave it single-select.
        if view.objectName() in ("listView", "treeView"):
            view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    return dialog


def choose_folders(parent: QWidget | None, title: str, start: str) -> list[Path]:
    """Show the dialog and return the chosen folders and log files (empty if cancelled).

    Add does nothing until something is selected, so it never adds the whole open folder by accident.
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
