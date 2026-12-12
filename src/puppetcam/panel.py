"""The puppetcam window: a control panel served on localhost, shown in an app-style window.

The tray icon stays the always-there switch; this is where you see the avatar,
pick it, and change settings without a text file. It's a small web page
(``puppetcam/web/``) talking to a JSON API, so it looks the same on every OS
and needs no GUI toolkit. It opens as a chromeless window when Chrome, Edge,
Brave or Chromium is installed, otherwise in the default browser.

Security: it listens on 127.0.0.1 only, checks the Host header (no DNS
rebinding) and every API call needs a random token that only the window's URL
carries, sent in a custom header (so other web pages can't call it).
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

import cv2

from . import __version__

log = logging.getLogger(__name__)

KOFI_URL = "https://ko-fi.com/cesaredavidepace"
REPO_URL = "https://github.com/CesareDavidePace/puppetcam"
WINDOW_TITLE = "puppetcam"  # panel.html's <title>: how the open window is found again
# A window polls every 0.6 s, but a minimized one's timers can slow to once a minute.
WINDOW_ALIVE = 90.0
WEB_FILES = {"/": ("panel.html", "text/html; charset=utf-8"),
             "/panel.css": ("panel.css", "text/css; charset=utf-8"),
             "/panel.js": ("panel.js", "text/javascript; charset=utf-8"),
             "/figtree.woff2": ("figtree.woff2", "font/woff2")}

# Settings the panel may change, and whether a change needs a new session.
LIVE = {"theme", "sensitivity", "badge"}
RESTART = {"camera", "webcam", "avatar", "background", "mic", "mic_device", "mic_threshold_db",
           "browser_source", "browser_port", "hotkeys", "size", "fps", "track_fps", "gpu",
           "invert_yaw", "invert_pitch", "invert_roll", "swap_eyes"}


def web_file(name: str) -> bytes:
    return (files("puppetcam") / "web" / name).read_bytes()


class PanelServer:
    """Serves the panel for a ``TrayApp`` (anything with its settings and session methods)."""

    def __init__(self, app, port: int = 0, host: str = "127.0.0.1") -> None:
        self.app = app
        self.token = secrets.token_urlsafe(24)
        self.last_seen = float("-inf")  # when a window last asked for the state
        self._thumbs: dict[tuple, bytes] = {}
        self._thumb_lock = threading.Lock()
        panel = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                log.debug("panel: " + fmt, *args)

            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").split(":")[0]
                return host in ("127.0.0.1", "localhost")

            def _authorized(self) -> bool:
                return secrets.compare_digest(self.headers.get("X-Puppetcam-Token", ""), panel.token)

            def do_GET(self):  # noqa: N802
                if not self._host_ok():
                    return self._send(403, b"forbidden")
                path, _, query = self.path.partition("?")
                if path in WEB_FILES:
                    name, ctype = WEB_FILES[path]
                    return self._send(200, web_file(name), ctype)
                if path == "/favicon.png":
                    return self._send(200, panel.favicon(), "image/png", cache=True)
                if not path.startswith("/api/"):
                    return self._send(404, b"not found")
                if not self._authorized():
                    return self._send(401, b"missing token")
                try:
                    if path == "/api/state":
                        panel.last_seen = time.monotonic()  # the window polls this: it is open
                        return self._json(panel.state())
                    if path == "/api/preview.jpg":
                        jpg = panel.preview_jpeg()
                        return self._send(200, jpg, "image/jpeg") if jpg else self._send(204, b"")
                    if path == "/api/thumb":
                        args = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                        from urllib.parse import unquote

                        png = panel.thumbnail(unquote(args.get("avatar", "")), unquote(args.get("theme", "")))
                        return self._send(200, png, "image/png", cache=True) if png else self._send(204, b"")
                except Exception as exc:
                    log.exception("panel GET %s failed", path)
                    return self._json({"error": str(exc)}, 500)
                return self._send(404, b"not found")

            def do_POST(self):  # noqa: N802
                if not self._host_ok() or not self._authorized():
                    return self._send(403, b"forbidden")
                try:
                    length = min(int(self.headers.get("Content-Length") or 0), 65536)
                    body = json.loads(self.rfile.read(length) or b"{}")
                    result = panel.post(self.path, body)
                    return self._json(result or {"ok": True})
                except (ValueError, KeyError) as exc:
                    return self._json({"error": str(exc)}, 400)
                except Exception as exc:
                    log.exception("panel POST %s failed", self.path)
                    return self._json({"error": str(exc)}, 500)

            def _json(self, data, code=200):
                self._send(code, json.dumps(data).encode(), "application/json")

            def _send(self, code, body, ctype="text/plain", cache=False):
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        try:
            self.server = ThreadingHTTPServer((host, port), Handler)
        except OSError:  # the usual port is busy: any free one will do
            self.server = ThreadingHTTPServer((host, 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/?t={self.token}"
        threading.Thread(target=self.server.serve_forever, name="puppetcam-panel", daemon=True).start()
        log.info("Panel on http://127.0.0.1:%d/", self.port)

    # ------------------------------------------------------------------ state
    def state(self) -> dict:
        from dataclasses import asdict

        from . import autostart
        from .avatars.base import PNG_TARGET, available_avatars
        from .themes import builtin_themes

        app = self.app
        s = app.settings
        session = app.session
        avatars = [{"id": "", "label": "Sprout", "kind": "2D, uses the theme"}]
        targets = available_avatars()
        for name, target in sorted(targets.items()):
            if target.startswith(PNG_TARGET):
                avatars.append({"id": name, "label": name.capitalize(), "kind": "PNG"})
        try:
            import moderngl  # noqa: F401

            has_3d = True
        except ImportError:
            has_3d = False
        needs = None if has_3d else "3d"
        avatars += [{"id": "sprout3d", "label": "Sprout 3D", "kind": "3D cartoon", "needs": needs},
                    {"id": "sprout3d-soft", "label": "Sprout 3D soft", "kind": "3D soft", "needs": needs}]
        if s.avatar and s.avatar not in targets:
            avatars.append({"id": s.avatar, "label": Path(s.avatar).name, "kind": "PNG, your folder"})
        avatar = session.avatar if session is not None else None
        try:
            from .audio import list_mic_devices

            mics = list_mic_devices()
        except Exception:
            mics = []
        try:
            autostart_on = autostart.is_enabled()
        except Exception:
            autostart_on = False
        return {
            "version": __version__,
            "running": app.running,
            "status": app.status(),
            "error": app.error,
            "presence": session.presence.value if session is not None else None,
            "webcam": s.webcam,
            "mic_level": round(session.mic.mouth(), 3) if session is not None and session.mic else None,
            "mic_db": (round(session.mic.db(), 1) if session is not None and session.mic
                       and hasattr(session.mic, "db") else None),
            "settings": asdict(s),
            "avatars": avatars,
            "themes": builtin_themes(),
            "theme_applies": not s.avatar or s.avatar.startswith("sprout"),
            "states": list(avatar.states) if avatar else [],
            "state": avatar.state if avatar else None,
            "keys": avatar.state_keys() if avatar else {},
            "away": bool(session and session.engine.force_away),
            "browser_url": f"http://127.0.0.1:{s.browser_port}/",
            "autostart": autostart_on,
            "mics": mics,
            "kofi": KOFI_URL,
            "repo": REPO_URL,
        }

    # ---------------------------------------------------------------- actions
    def post(self, path: str, body: dict) -> dict | None:
        app = self.app
        if path == "/api/run":
            self._main(app.start if body.get("on") else app.stop)
        elif path == "/api/settings":
            self.change_settings(body)
        elif path == "/api/action":
            name = body["name"]
            session = app.session
            if name == "recalibrate" and session is not None:
                session.recalibrate()
            elif name == "away":
                app.toggle_away()
            elif name == "state":
                app.set_state(body.get("value") or None)
            elif name == "autostart":
                app.toggle_autostart()
            elif name == "open_settings":
                app._open_settings()
            elif name == "open_log":
                from .settings import open_in_editor
                from .tray import log_path

                open_in_editor(log_path())
            elif name == "open_url":
                url = str(body.get("value", ""))
                if not url.startswith(("https://", "http://127.0.0.1:")):
                    raise ValueError("only https links")
                webbrowser.open(url)
            elif name == "setup_vcam":
                app.setup_vcam()
            else:
                raise ValueError(f"unknown action {name!r}")
        elif path == "/api/window":  # puppetcam was launched again
            self.open_window()
        else:
            raise KeyError(f"no endpoint {path}")
        return None

    def change_settings(self, changes: dict) -> None:
        from dataclasses import asdict

        from .settings import settings_from_dict

        unknown = set(changes) - LIVE - RESTART
        if unknown:
            raise ValueError(f"can't change {', '.join(sorted(unknown))} here")
        settings_from_dict({**asdict(self.app.settings), **changes})  # validate before touching anything
        app = self.app
        restart = bool(set(changes) & RESTART)
        live = {k: v for k, v in changes.items() if k in LIVE}
        if restart:
            self._main(lambda: app.change(restart=True, **changes))
            return
        if "theme" in live:
            app.set_theme(live["theme"])
        if "sensitivity" in live:
            app.set_sensitivity(float(live["sensitivity"]))
        if "badge" in live:
            app.set_badge(bool(live["badge"]))

    def _main(self, fn) -> None:
        """Session changes run where the tray runs them (macOS: the main thread, for permissions)."""
        from .tray import _on_main_thread

        _on_main_thread(fn)

    # ---------------------------------------------------------------- images
    def preview_jpeg(self) -> bytes | None:
        session = self.app.session
        if session is None:
            return None
        session.want_preview()
        frame = session.latest_frame
        if frame is None:
            return None
        h, w = frame.shape[:2]
        if w > 960:
            frame = cv2.resize(frame, (960, round(h * 960 / w)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
        return buf.tobytes() if ok else None

    def thumbnail(self, avatar: str, theme: str) -> bytes | None:
        """A smiling portrait of an avatar (in a theme, for Sprout), cached."""
        key = (avatar, theme)
        with self._thumb_lock:
            if key in self._thumbs:
                return self._thumbs[key]
        from .avatars import load_avatar
        from .params import AvatarParams
        from .themes import load_theme

        try:
            av = load_avatar(avatar or None, 320, 240, badge=False, theme=load_theme(theme or None))
            frame = av.render(AvatarParams(smile=0.6), 0.0).copy()
            if hasattr(av, "close"):
                av.close()
        except Exception as exc:  # e.g. 3D without moderngl: the card says so
            log.debug("no thumbnail for %s: %s", avatar, exc)
            return None
        ok, buf = cv2.imencode(".png", frame)
        png = buf.tobytes() if ok else None
        with self._thumb_lock:
            self._thumbs[key] = png
        return png

    def favicon(self) -> bytes:
        if not hasattr(self, "_favicon"):
            import io

            from .tray import avatar_icon

            buf = io.BytesIO()
            avatar_icon(self.app.settings.theme, size=128).save(buf, "PNG")
            self._favicon = buf.getvalue()
        return self._favicon

    # ------------------------------------------------------------------ window
    def window_open(self) -> bool:
        return time.monotonic() - self.last_seen < WINDOW_ALIVE

    def open_window(self) -> None:
        """Bring the open window to the front; open one only if there is none."""
        if self.window_open() and raise_app_window():
            return
        open_app_window(self.url)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _chromium() -> list[str] | None:
    """A Chromium-based browser that can open a chromeless --app window."""
    if sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            exe = Path("/Applications") / f"{app}.app" / "Contents" / "MacOS" / app
            if exe.exists():
                return [str(exe)]
        return None
    if sys.platform == "win32":
        import os

        for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"),
                     os.environ.get("LOCALAPPDATA")):
            if not base:
                continue
            for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                        r"BraveSoftware\Brave-Browser\Application\brave.exe"):
                exe = Path(base) / rel
                if exe.exists():
                    return [str(exe)]
        return None
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                 "brave-browser"):
        exe = shutil.which(name)
        if exe:
            return [exe]
    return None


def allow_foreground() -> None:
    """Windows: let the window we're about to open or raise come to the front.

    Only the app you last clicked may take the foreground; this hands that right on.
    """
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        except Exception:
            log.debug("AllowSetForegroundWindow failed", exc_info=True)


def raise_app_window(title: str = WINDOW_TITLE) -> bool:
    """Windows: bring the puppetcam window to the front, restoring it if minimized.

    It is the browser's app window titled ``title``: Chromium's window class, in the
    browser that ``open_app_window`` starts. False when there's none, or on another OS.
    """
    if sys.platform != "win32":
        return False
    exe = _chromium()
    if not exe:
        return False
    try:
        return _raise_win32(title, os.path.normcase(os.path.abspath(exe[0])))
    except Exception:
        log.debug("could not raise the window", exc_info=True)
        return False


def _raise_win32(title: str, browser: str) -> bool:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    hwnd_t = wintypes.HWND
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, hwnd_t, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
    for name in ("IsWindowVisible", "IsIconic", "SetForegroundWindow"):
        getattr(user32, name).argtypes = [hwnd_t]
    user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = [hwnd_t, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [hwnd_t, ctypes.POINTER(wintypes.DWORD)]
    user32.ShowWindow.argtypes = [hwnd_t, ctypes.c_int]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    def image(pid: int) -> str:
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            return buf.value if ok else ""
        finally:
            kernel32.CloseHandle(handle)

    found: list = []
    text = ctypes.create_unicode_buffer(256)

    @enum_proc
    def each(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        user32.GetWindowTextW(hwnd, text, 256)
        if text.value != title:
            return True
        user32.GetClassNameW(hwnd, text, 256)
        if text.value != "Chrome_WidgetWin_1":
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if os.path.normcase(image(pid.value)) == browser:
            found.append(hwnd)
            return False  # stop
        return True

    user32.EnumWindows(each, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    if not user32.SetForegroundWindow(hwnd):
        log.debug("SetForegroundWindow refused: the window flashes in the taskbar instead")
    return True


def open_app_window(url: str) -> None:
    exe = _chromium()
    allow_foreground()
    if exe:
        try:
            # Its own profile folder: the window opens even when the browser is already running,
            # and stays out of your browsing history and extensions.
            from .settings import config_dir

            profile = config_dir() / "window"
            subprocess.Popen([*exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1120,760",
                              "--no-first-run", "--no-default-browser-check"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            log.debug("could not start %s", exe, exc_info=True)
    webbrowser.open(url)

