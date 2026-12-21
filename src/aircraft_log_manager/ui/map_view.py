"""Map panel: an embedded web page (Leaflet/OpenStreetMap, or Google Maps with an API key)."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QUrl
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


class MapView(QWebEngineView):
    def __init__(self, google_api_key: str = "", parent=None) -> None:
        super().__init__(parent)
        s = self.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        self._ready = False
        self._logs_js: str | None = None
        self._selected: str | None = None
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
        # A real http origin keeps tile servers and the Google API key's referrer check happy.
        self.setHtml(html, QUrl("http://localhost/"))

    def _on_loaded(self, ok: bool) -> None:
        self._ready = ok
        if ok and self._logs_js is not None:
            self.page().runJavaScript(self._logs_js)
            if self._selected:
                self.select_log(self._selected)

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
