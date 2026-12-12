"""The puppetcam window's server: pages, token, host check, state and actions (no browser)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import replace

import pytest

from puppetcam.panel import PanelServer
from puppetcam.settings import Settings


class FakeApp:
    def __init__(self) -> None:
        self.settings = Settings()
        self.session = None
        self.running = False
        self.error = None
        self.calls: list = []

    def status(self) -> str:
        return "Avatar camera is off"

    def start(self):
        self.calls.append("start")

    def stop(self):
        self.calls.append("stop")

    def change(self, restart=False, **changes):
        self.settings = replace(self.settings, **changes)
        self.calls.append(("change", restart, changes))

    def set_theme(self, theme):
        self.calls.append(("theme", theme))

    def set_sensitivity(self, value):
        self.calls.append(("sensitivity", value))

    def set_badge(self, badge):
        self.calls.append(("badge", badge))

    def set_state(self, state):
        self.calls.append(("state", state))

    def toggle_away(self):
        self.calls.append("away")


@pytest.fixture
def panel(monkeypatch):
    import puppetcam.tray

    monkeypatch.setattr(puppetcam.tray, "_on_main_thread", lambda fn: fn())
    app = FakeApp()
    server = PanelServer(app, port=0)
    yield server, app
    server.close()


def request(server, path, body=None, token=True, host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}",
                                 data=None if body is None else json.dumps(body).encode())
    if token:
        req.add_header("X-Puppetcam-Token", server.token)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_pages_are_served_api_needs_the_token(panel):
    server, _ = panel
    assert server.url.endswith(f"?t={server.token}")
    status, html = request(server, "/", token=False)
    assert status == 200 and b"puppetcam" in html and b"Ko-fi" in html
    assert request(server, "/panel.js", token=False)[0] == 200
    assert request(server, "/api/state", token=False)[0] == 401
    assert request(server, "/api/action", {"name": "away"}, token=False)[0] == 403
    assert request(server, "/", host="evil.example:80")[0] == 403  # DNS rebinding


def test_state(panel):
    server, _ = panel
    status, body = request(server, "/api/state")
    state = json.loads(body)
    assert status == 200 and not state["running"]
    assert state["kofi"] == "https://ko-fi.com/cesaredavidepace"
    ids = [a["id"] for a in state["avatars"]]
    assert ids[0] == "" and "mochi" in ids and "sprout3d" in ids
    assert state["browser_url"] == "http://127.0.0.1:8765/"


def test_settings_live_restart_and_validation(panel):
    server, app = panel
    assert request(server, "/api/settings", {"theme": "winter", "badge": False})[0] == 200
    assert ("theme", "winter") in app.calls and ("badge", False) in app.calls
    assert request(server, "/api/settings", {"webcam": False})[0] == 200
    assert ("change", True, {"webcam": False}) in app.calls
    status, body = request(server, "/api/settings", {"size": "huge"})
    assert status == 400 and b"size" in body
    assert request(server, "/api/settings", {"model": "/etc/passwd"})[0] == 400  # not a panel setting
    assert not app.settings.webcam


def test_actions(panel):
    server, app = panel
    assert request(server, "/api/run", {"on": True})[0] == 200 and "start" in app.calls
    assert request(server, "/api/action", {"name": "state", "value": "happy"})[0] == 200
    assert ("state", "happy") in app.calls
    assert request(server, "/api/action", {"name": "open_url", "value": "file:///etc/passwd"})[0] == 400
    assert request(server, "/api/action", {"name": "format_disk"})[0] == 400


def test_thumbnails(panel):
    server, _ = panel
    for avatar in ("", "mochi"):
        status, png = request(server, f"/api/thumb?avatar={avatar}&theme=sprout")
        assert status == 200 and png.startswith(b"\x89PNG")
    assert request(server, "/api/preview.jpg")[0] == 204  # not running


@pytest.fixture
def windows(monkeypatch):
    """Record windows opened and raised instead of starting a browser."""
    import puppetcam.panel

    log = {"opened": [], "raised": 0, "found": True}

    def raise_app_window():
        log["raised"] += 1
        return log["found"]

    monkeypatch.setattr(puppetcam.panel, "open_app_window", log["opened"].append)
    monkeypatch.setattr(puppetcam.panel, "raise_app_window", raise_app_window)
    return log


def test_open_window_brings_back_the_open_one(panel, windows):
    server, _ = panel
    server.open_window()  # no window yet
    assert windows["opened"] == [server.url] and windows["raised"] == 0
    assert request(server, "/api/state", token=False)[0] == 401
    server.open_window()  # a stale window (old key) doesn't count
    assert len(windows["opened"]) == 2 and windows["raised"] == 0
    request(server, "/api/state")  # the window polls
    server.open_window()
    assert len(windows["opened"]) == 2 and windows["raised"] == 1
    windows["found"] = False  # it was closed a moment ago
    server.open_window()
    assert len(windows["opened"]) == 3


def test_launching_again_asks_the_running_one(panel, windows, monkeypatch, tmp_path):
    import puppetcam.tray

    server, _ = panel
    url_file = tmp_path / "panel.url"
    monkeypatch.setattr(puppetcam.tray, "panel_url_path", lambda: url_file)
    url_file.write_text(server.url, encoding="utf-8")
    request(server, "/api/state")  # its window is open
    assert puppetcam.tray.open_running_window()
    assert windows["raised"] == 1 and windows["opened"] == []
    assert request(server, "/api/window", {}, token=False)[0] == 403

    server.close()  # gone, but its address is still saved: open it anyway
    assert puppetcam.tray.open_running_window()
    assert windows["opened"] == [server.url]


def test_tray_menu_has_the_window_and_kofi(settings_file=None):
    pytest.importorskip("pystray", exc_type=Exception)
    from puppetcam.tray import TrayApp

    app = TrayApp(Settings())
    texts = [item.text for item in app.menu().items]
    assert "Support puppetcam on Ko-fi ☕" in texts
    assert "Open puppetcam…" in texts
