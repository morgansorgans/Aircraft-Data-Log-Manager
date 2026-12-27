"""Map panel: an embedded web page (Leaflet/OpenStreetMap, or Google Maps with an API key)."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QFile, QIODevice, QObject, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

from aircraft_log_manager.models import LogInfo

_HERE = Path(__file__).parent
_VENDOR = _HERE / "vendor" / "leaflet"


def _leaflet_css() -> str:
    """Leaflet's CSS with its images embedded, since the page has no folder to load them from."""

    def embed(m: re.Match) -> str:
        data = base64.b64encode((_VENDOR / "images" / m.group(1)).read_bytes()).decode()
        return f"url(data:image/png;base64,{data})"

    return re.sub(r"url\(images/([\w.-]+\.png)\)", embed, (_VENDOR / "leaflet.css").read_text(encoding="utf-8"))


def _webchannel_js() -> str:
    """The page's side of QWebChannel, which Qt keeps in its resources."""
    file = QFile(":/qtwebchannel/qwebchannel.js")
    if not file.open(QIODevice.OpenModeFlag.ReadOnly):
        raise RuntimeError("Qt's qwebchannel.js is missing")
    return bytes(file.readAll().data()).decode()


class _Bridge(QObject):
    """The only object the map page can call."""

    clicked = Signal(str)

    @Slot(str)
    def logClicked(self, log_id: str) -> None:
        self.clicked.emit(log_id)


class MapView(QWebEngineView):
    log_clicked = Signal(str)  # path of the log whose track or pin was clicked

    def __init__(self, google_api_key: str = "", parent=None) -> None:
        super().__init__(parent)
        s = self.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        self._ready = False
        self._logs_js: str | None = None
        self._selected: str | None = None
        self._bridge = _Bridge(self)
        self._bridge.clicked.connect(self._on_clicked)
        channel = QWebChannel(self)
        channel.registerObject("bridge", self._bridge)
        self.page().setWebChannel(channel)
        self.loadFinished.connect(self._on_loaded)
        self.load_map(google_api_key)

    def load_map(self, google_api_key: str = "") -> None:
        self._ready = False
        if google_api_key:
            html = (_HERE / "map_google.html").read_text(encoding="utf-8")
            html = html.replace("__API_KEY__", quote(google_api_key.strip(), safe=""))
        else:
            html = (
                (_HERE / "map_leaflet.html")
                .read_text(encoding="utf-8")
                .replace("/*__LEAFLET_CSS__*/", _leaflet_css())
                .replace("/*__LEAFLET_JS__*/", (_VENDOR / "leaflet.js").read_text(encoding="utf-8"))
            )
        html = html.replace("/*__WEBCHANNEL_JS__*/", _webchannel_js()).replace(
            "/*__COMMON_JS__*/", (_HERE / "map_common.js").read_text(encoding="utf-8")
        )
        # A real http origin keeps tile servers and the Google API key's referrer check happy.
        self.setHtml(html, QUrl("http://localhost/"))

    def _on_loaded(self, ok: bool) -> None:
        self._ready = ok
        if ok and self._logs_js is not None:
            self.page().runJavaScript(self._logs_js)
            if self._selected:
                self.select_log(self._selected)

    def _on_clicked(self, log_id: str) -> None:
        self._selected = log_id
        self.log_clicked.emit(log_id)

    def set_logs(self, logs: list[LogInfo]) -> None:
        payload = [
            {
                "id": str(log.path),
                "name": log.path.name,
                "label": " · ".join(
                    x
                    for x in (
                        log.start_time.astimezone().strftime("%Y-%m-%d %H:%M") if log.start_time else None,
                        log.vehicle,
                    )
                    if x
                ),
                "lat": log.latitude,
                "lon": log.longitude,
                "track": log.track or [(log.latitude, log.longitude)],
            }
            for log in logs
            if log.has_position
        ]
        self._logs_js = f"window.setLogs({json.dumps(payload)});"
        if self._ready:
            self.page().runJavaScript(self._logs_js)

    def select_log(self, log_id: str) -> None:
        self._selected = log_id
        if self._ready:
            self.page().runJavaScript(f"window.selectLog({json.dumps(log_id)});")
