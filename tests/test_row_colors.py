import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from aircraft_log_manager.models import LogInfo, LogType  # noqa: E402
from aircraft_log_manager.ui.log_table import LogTableModel  # noqa: E402


def _luminance(color: QColor) -> float:
    parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color.getRgbF()[:3]]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def _contrast(a: QColor, b: QColor) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("text, base", [("white", "#2c2c2c"), ("black", "white")])
def test_shaded_rows_are_readable_in_dark_and_light_themes(text, base):
    app = QApplication.instance() or QApplication([])
    before = app.palette()
    palette = QPalette(before)
    palette.setColor(QPalette.ColorRole.Text, QColor(text))
    palette.setColor(QPalette.ColorRole.Base, QColor(base))
    app.setPalette(palette)
    try:
        model = LogTableModel()
        log = LogInfo(path=Path("a.bin"), log_type=LogType.DATAFLASH)
        log.flight_group = 1
        model.logs = [log]
        model.group_shading = "flight"
        shade = model.data(model.index(0, 0), Qt.ItemDataRole.BackgroundRole)
        assert _contrast(shade, QColor(text)) >= 7
        assert shade != QColor(base)
        log.error = "broken"
        assert _contrast(shade, model.data(model.index(0, 0), Qt.ItemDataRole.ForegroundRole)) >= 3
    finally:
        app.setPalette(before)
