"""Help menu entries and status bar button for updates. The work is done in updater.py."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QSettings, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QMainWindow, QMenu, QMessageBox, QPushButton

from aircraft_log_manager import APP_NAME, __version__, updater

AUTO_KEY = "updates/automatic"


class Updates(QObject):
    _finished = Signal(object, str)  # Update or None, error message

    def __init__(self, window: QMainWindow, menu: QMenu) -> None:
        super().__init__(window)
        self.window = window
        self.kind = updater.install_kind()
        self.found: updater.Update | None = None
        self._busy = False
        self._asked = False  # the user is waiting for an answer, so show one
        self._finished.connect(self._on_finished)

        self.check_action = QAction("Check for Updates…", self)
        self.check_action.triggered.connect(lambda: self.check(asked=True))
        menu.addAction(self.check_action)
        self.auto_action = QAction("Update Automatically", self, checkable=True)
        self.auto_action.setStatusTip("Look for a new version on GitHub each time the app starts")
        self.auto_action.setChecked(QSettings().value(AUTO_KEY, True, type=bool))
        self.auto_action.toggled.connect(lambda on: QSettings().setValue(AUTO_KEY, on))
        self.auto_action.setEnabled(self.kind != "git")
        menu.addAction(self.auto_action)

        self.button = QPushButton()
        self.button.hide()
        self.button.clicked.connect(self._on_button)
        window.statusBar().addPermanentWidget(self.button)

    def check_at_start(self) -> None:
        if self.kind != "git" and self.auto_action.isChecked():
            self.check()

    def check(self, asked: bool = False) -> None:
        if self.kind == "git":
            self._tell("This copy is a git clone, so update it with git pull.")
            return
        self._asked = self._asked or asked
        if asked:
            self.window.statusBar().showMessage("Checking GitHub for a new version…")
        if self._busy:
            return
        self._busy = True
        # A daemon thread, so closing the app never waits for the network.
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        found, error = None, ""
        try:
            found = updater.find_update(updater.current_commit())
            if found and self.kind == "folder" and updater.waiting_commit() != found.commit:
                updater.download(found)
        except updater.UpdateError as exc:
            error = str(exc)
        except Exception as exc:
            error = f"Unexpected problem: {type(exc).__name__}: {exc}"
        try:
            self._finished.emit(found, error)
        except RuntimeError:
            pass  # the app was closed meanwhile

    def _on_finished(self, found: updater.Update | None, error: str) -> None:
        asked, self._asked, self._busy = self._asked, False, False
        if asked:
            self.window.statusBar().clearMessage()
        if error:
            # A check nobody asked for stays quiet, e.g. when working offline.
            if asked:
                self._tell(f"Could not update.\n\n{error}", QMessageBox.Icon.Warning)
            return
        if not found:
            if asked:
                commit = updater.current_commit()
                build = f" (build {commit[:7]})" if commit else ""
                self._tell(f"You have the latest version, {__version__}{build}.")
            return
        self.found = found
        if self.kind == "folder":
            self.button.setText("Update ready: restart to install")
            self.button.setToolTip(self._changes() + "It also installs by itself the next time you start the app.")
        else:
            self.button.setText("New version: open download page")
            self.button.setToolTip(self._changes() + "Sign in to GitHub to see the download at the bottom of the page.")
        self.button.show()
        if asked:
            self._on_button()

    def _changes(self) -> str:
        lines = self.found.changes[:10]
        return "What's new:\n" + "\n".join(f"• {line}" for line in lines) + "\n\n" if lines else ""

    def _on_button(self) -> None:
        if self.kind == "exe":
            QDesktopServices.openUrl(QUrl(self.found.page))
            return
        box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, "A new version is ready. Restart now to install it?",
                          parent=self.window)
        box.setInformativeText(self._changes() + "Restarting clears the log list. Your log files and settings are kept.")
        restart = box.addButton("Restart Now", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Next Time I Start", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is restart:
            self._restart()

    def _restart(self) -> None:
        try:
            updater.start_launcher([])
        except OSError as exc:
            self._tell(f"Could not restart. Close the app and start it again.\n\n{exc}", QMessageBox.Icon.Warning)
            return
        self.window.close()

    def _tell(self, text: str, icon=QMessageBox.Icon.Information) -> None:
        QMessageBox(icon, APP_NAME, text, parent=self.window).exec()
