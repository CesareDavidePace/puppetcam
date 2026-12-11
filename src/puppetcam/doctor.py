"""``puppetcam doctor``: one line per thing that must work, with a hint when it doesn't.

Meant to be pasted into bug reports, so it prints versions too.
"""

from __future__ import annotations

import platform
import sys
from collections.abc import Callable

from . import __version__

OK, WARN, FAIL = "ok  ", "warn", "FAIL"


def _check_python() -> tuple[str, str]:
    if sys.platform == "darwin" and platform.machine() == "x86_64":
        import subprocess

        translated = subprocess.run(["sysctl", "-n", "sysctl.proc_translated"],
                                    capture_output=True, text=True).stdout.strip()
        if translated == "1":
            return WARN, "x86 Python under Rosetta: install a native arm64 Python, it's much faster"
    return OK, f"Python {platform.python_version()} ({platform.machine()})"


def _check_settings() -> tuple[str, str]:
    from .settings import load_settings, settings_path

    load_settings()
    path = settings_path()
    return OK, f"settings in {path}" if path.exists() else f"settings: defaults (no {path} yet)"


def _check_model() -> tuple[str, str]:
    from .tracker import ensure_model

    return OK, f"face model at {ensure_model()}"


def _check_tracker() -> tuple[str, str]:
    from .tracker import FaceTracker

    FaceTracker().close()  # loads MediaPipe's native library, which Windows may block
    return OK, "face tracker (MediaPipe) loads"


def _check_camera(index: int) -> Callable[[], tuple[str, str]]:
    def check() -> tuple[str, str]:
        from .capture import open_camera

        cap = open_camera(index, 640, 480, 30)
        try:
            for _ in range(10):  # some webcams return a few empty frames while starting
                ok, frame = cap.read()
                if ok and frame is not None:
                    h, w = frame.shape[:2]
                    return OK, f"camera {index} delivers {w}x{h} frames"
        finally:
            cap.release()
        hint = " (allow camera access for this terminal app)" if sys.platform == "darwin" else ""
        return FAIL, f"camera {index} opened but sent no frames{hint}"
    return check


def _check_mic(device: str = "", webcam: bool = True) -> Callable[[], tuple[str, str]]:
    def check() -> tuple[str, str]:
        from .audio import MicLevel, mic_device

        MicLevel(device=mic_device(device)).start().stop()
        use = "for lip-sync in away mode" if webcam else "moves the mouth (no webcam mode)"
        return OK, f"microphone {device or '(default)'}: {use}"
    return check


def _check_avatar(settings) -> Callable[[], tuple[str, str]]:
    def check() -> tuple[str, str]:
        from .avatars import load_avatar
        from .themes import load_theme, parse_background

        av = load_avatar(settings.avatar or None, 320, 180, theme=load_theme(settings.theme),
                         background=parse_background(settings.background))
        keys = av.state_keys()
        if hasattr(av, "close"):
            av.close()
        msg = f"avatar {av.name}"
        if av.states:
            msg += f", expressions: {', '.join(av.states)}"
        if keys and settings.hotkeys and sys.platform == "darwin":
            return WARN, (msg + "\n       hotkeys need permission: System Settings > Privacy & Security >"
                          "\n       Accessibility and Input Monitoring, add your terminal or puppetcam")
        return OK, msg
    return check


def _check_port(port: int) -> Callable[[], tuple[str, str]]:
    def check() -> tuple[str, str]:
        import socket

        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                return FAIL, f"OBS browser source: port {port} is busy (is puppetcam already running?)"
        return OK, f"OBS browser source on http://127.0.0.1:{port}/"
    return check


def _check_vcam() -> tuple[str, str]:
    from .sinks import VirtualCamSink

    sink = VirtualCamSink(640, 360, 30)
    name = sink.cam.device
    sink.close()
    if sys.platform.startswith("linux"):
        from .linux_setup import status

        if not status().persistent:
            return WARN, (f"virtual camera: {name}, but it won't come back after a reboot\n"
                          "       -> run: puppetcam setup")
    return OK, f"virtual camera: {name}"


_HINTS = {
    "camera": "check that no other app is using the webcam, or try --camera 1",
    "microphone": ("list them with: puppetcam mics, pick one with: puppetcam --mic-device N --save\n"
                   "          (with the webcam on it's optional: away mode just won't lip-sync)"),
    "avatar": "check a PNG avatar folder with: puppetcam avatars --check FOLDER",
    "virtual camera": ("on Linux run: puppetcam setup\n          on macOS/Windows quit OBS "
                       "(its own Virtual Camera must be stopped) and retry"),
}


def run_checks(camera: int = 0, vcam: bool = True, webcam: bool = True, settings=None) -> bool:
    from .settings import Settings

    settings = settings or Settings()
    print(f"puppetcam {__version__} on {platform.platform()}")
    checks: list[tuple[str, Callable[[], tuple[str, str]], bool]] = [
        ("python", _check_python, True),
        ("settings", _check_settings, True),
        ("avatar", _check_avatar(settings), True),
    ]
    if webcam:
        checks += [
            ("face model", _check_model, True),
            ("face tracker", _check_tracker, True),
            ("camera", _check_camera(camera), True),
        ]
    checks.append(("microphone", _check_mic(settings.mic_device, webcam), not webcam))
    if settings.browser_source:
        checks.append(("browser source", _check_port(settings.browser_port), True))
    if vcam:
        checks.append(("virtual camera", _check_vcam, True))
    healthy = True
    for name, check, required in checks:
        try:
            status, msg = check()
        except Exception as exc:  # report everything, stop at nothing
            status = FAIL if required else WARN
            lines = str(exc).strip().splitlines()
            msg = f"{name}: {lines[0]}" + "".join(f"\n       {line}" for line in lines[1:])
            if name in _HINTS:
                msg += f"\n       -> {_HINTS[name]}"
        print(f"[{status}] {msg}")
        healthy &= status != FAIL
    return healthy
