import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from aircraft_log_manager import updater  # noqa: E402
from aircraft_log_manager.ui.updates import Updates  # noqa: E402

FOUND = updater.Update("2" * 40, "https://example.com/run", ["Add a thing"])


@pytest.fixture
def make(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = QtWidgets.QMainWindow()

    def build(kind):
        monkeypatch.setattr(updater, "install_kind", lambda: kind)
        updates = Updates(window, window.menuBar().addMenu("Help"))
        updates.told = []
        monkeypatch.setattr(updates, "_tell", lambda text, icon=None: updates.told.append(text))
        return updates

    yield build
    window.deleteLater()
    app.processEvents()


def test_button_appears_only_when_there_is_an_update(make):
    updates = make("folder")
    updates._on_finished(None, None)
    assert updates.button.isHidden()
    updates._on_finished(FOUND, None)
    assert not updates.button.isHidden()
    assert "Add a thing" in updates.button.toolTip()


def test_errors_are_shown_only_when_asked(make):
    updates = make("folder")
    updates._on_finished(None, updater.UpdateError("no internet"))
    assert updates.told == []
    updates._asked = True
    updates._on_finished(None, updater.UpdateError("no internet"))
    assert "no internet" in updates.told[0]


def test_only_the_source_folder_downloads(make, monkeypatch):
    downloads = []
    monkeypatch.setattr(updater, "find_update", lambda current: FOUND)
    monkeypatch.setattr(updater, "waiting_commit", lambda: None)
    monkeypatch.setattr(updater, "download", downloads.append)
    make("exe")._work()
    assert downloads == []
    make("folder")._work()
    assert downloads == [FOUND]


def test_missing_key_is_shown_without_being_asked(make, monkeypatch):
    monkeypatch.setattr(updater.github_key, "available", lambda: True)
    updates = make("folder")
    opened = []
    monkeypatch.setattr(updates, "ask_key", lambda: opened.append(1))
    updates._on_finished(None, updater.AccessError("private"))
    assert not updates.button.isHidden() and "key" in updates.button.text()
    assert opened == [] and updates.told == []
    updates.button.click()
    assert opened == [1]
    updates._on_finished(None, None)  # a working key was saved
    assert updates.button.isHidden()


def test_saved_key_is_tried_at_once(make, monkeypatch):
    updates = make("folder")
    saved, checks = [], []
    monkeypatch.setattr(updater.github_key, "save", saved.append)
    monkeypatch.setattr(updates, "check", lambda asked: checks.append(asked))
    updates.save_key("abc")
    updates.save_key("")
    assert (saved, checks) == (["abc", ""], [True])


def test_key_window_opens(make, monkeypatch):
    updates = make("folder")
    texts = []
    monkeypatch.setattr(QtWidgets.QInputDialog, "exec", lambda self: texts.append(self.labelText()) or 0)
    updates.ask_key()
    assert "personal-access-tokens/new" in texts[0]
