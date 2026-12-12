"""The live app: webcam -> tracker -> engine -> virtual camera (+ preview)."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import cv2

from .audio import mic_device, try_open_mic
from .avatars.base import Avatar, load_avatar
from .capture import LoopbackDetector, SensorThread
from .engine import Engine
from .mapping import MappingConfig
from .platform_tweaks import disable_app_nap
from .presence import Presence
from .settings import Settings
from .sinks import Pacer, PreviewWindow, VirtualCamSink
from .themes import load_theme, parse_background
from .tracker import FaceTracker

log = logging.getLogger(__name__)


@dataclass
class RunConfig:
    camera: int = 0
    webcam: bool = True  # False: no camera and no tracker, the microphone drives the mouth
    cam_width: int = 640
    cam_height: int = 480
    track_fps: float = 30.0
    away_track_fps: float = 4.0  # while away: just check if you're back
    gpu: bool = False
    track_width: int | None = None  # downscale before tracking (None = as captured)
    width: int = 960
    height: int = 540
    fps: int = 30
    avatar: str | None = None  # None = the avatar the theme was made for; or a PNG avatar folder
    theme: str | None = None  # built-in theme name or path to a .toml
    background: str = ""  # "" = the avatar's own, or a color for a chroma key
    badge: bool = True
    vcam: bool = True
    vcam_device: str | None = None
    vcam_backend: str | None = None
    preview: bool = True
    mic: bool = True
    mic_device: str = ""
    mic_threshold_db: float = -42.0
    browser_source: bool = False
    browser_port: int = 8765
    hotkeys: bool = True
    model: Path | None = None
    stats: bool = False
    mapping: MappingConfig = field(default_factory=MappingConfig)

    @classmethod
    def from_settings(cls, s: Settings, **overrides) -> RunConfig:
        width, height = s.width_height
        cfg = cls(
            camera=s.camera, webcam=s.webcam, track_fps=s.track_fps, gpu=s.gpu,
            width=width, height=height, fps=s.fps,
            avatar=s.avatar or None, theme=s.theme, background=s.background, badge=s.badge,
            mic=s.mic, mic_device=s.mic_device, mic_threshold_db=s.mic_threshold_db,
            browser_source=s.browser_source, browser_port=s.browser_port, hotkeys=s.hotkeys,
            mapping=MappingConfig(invert_yaw=s.invert_yaw, invert_pitch=s.invert_pitch,
                                  invert_roll=s.invert_roll, swap_eyes=s.swap_eyes,
                                  sensitivity=s.sensitivity),
        )
        for k, v in overrides.items():
            setattr(cfg, k, v)
        return cfg


class Session:
    """Everything that runs while the avatar camera is on.

    Built on the calling thread (on macOS the camera permission prompt needs the
    main thread), then ``run()`` loops until ``stop`` is set or the preview is closed.
    The setters may be called from another thread while it runs.
    """

    def __init__(self, cfg: RunConfig) -> None:
        cv2.setNumThreads(1)  # our OpenCV work is tiny; leave cores to MediaPipe
        disable_app_nap()  # macOS: we run behind the meeting app, don't get throttled
        self.cfg = cfg
        self.avatar = self._make_avatar(cfg.theme, cfg.badge)
        self.mic = None
        self.tracker = None
        self.sensor = None
        self.vcam = None
        self.preview = None
        self.browser = None
        self.hotkeys = None
        self.latest_frame = None  # a copy of the last frame, kept only while the panel shows it
        self._preview_until = 0.0
        try:
            if cfg.mic or not cfg.webcam:  # without the webcam the microphone is the only input
                self.mic = try_open_mic(device=mic_device(cfg.mic_device), floor_db=cfg.mic_threshold_db)
            self.engine = Engine(self.avatar, cfg.mapping, mic=self.mic)
            if cfg.webcam:
                self.tracker = FaceTracker(cfg.model, input_width=cfg.track_width, gpu=cfg.gpu)
                self.sensor = SensorThread(
                    self.tracker, cfg.camera, cfg.cam_width, cfg.cam_height,
                    track_fps=cfg.track_fps, away_track_fps=cfg.away_track_fps, keep_frame=cfg.preview,
                    loopback=LoopbackDetector() if cfg.vcam else None,  # only our vcam can loop back
                )
            else:
                log.info("No webcam: the microphone moves the mouth%s",
                         "" if self.mic else " (but it could not be opened: the avatar only idles)")
            if cfg.browser_source:
                from .browser_source import BrowserSource

                self.browser = BrowserSource(cfg.width, cfg.height, cfg.browser_port)
            if cfg.vcam:
                self.vcam = VirtualCamSink(cfg.width, cfg.height, cfg.fps,
                                           cfg.vcam_device, cfg.vcam_backend)
            keys = self.avatar.state_keys()
            if cfg.hotkeys and keys:
                from .hotkeys import GlobalHotkeys

                self.hotkeys = GlobalHotkeys(
                    {key: (lambda name=name: self.toggle_state(name)) for name, key in keys.items()}
                ).start()
        except BaseException:
            self.close()
            raise

    def _make_avatar(self, theme: str | None, badge: bool) -> Avatar:
        cfg = self.cfg
        return load_avatar(cfg.avatar, cfg.width, cfg.height, badge=badge, theme=load_theme(theme),
                           background=parse_background(cfg.background))

    # -- live controls
    def recalibrate(self) -> None:
        self.engine.recalibrate()

    def set_away(self, away: bool) -> None:
        self.engine.force_away = away

    def set_badge(self, badge: bool) -> None:
        self.avatar.badge = badge

    def set_sensitivity(self, sensitivity: float) -> None:
        self.engine.mapping.sensitivity = sensitivity

    def set_theme(self, spec: str | None) -> None:
        """Swap the theme between two frames (themes are applied when the avatar is built)."""
        avatar = self._make_avatar(spec, self.avatar.badge)
        avatar.state = self.avatar.state if self.avatar.state in avatar.states else None
        self.avatar = avatar
        self.engine.avatar = avatar

    def set_state(self, state: str | None) -> None:
        """Switch the expression (None = the normal one)."""
        self.avatar.set_state(state)
        log.info("Expression: %s", state or "normal")

    def toggle_state(self, state: str) -> None:
        """A hotkey turns its expression on, and pressed again back off."""
        self.set_state(None if self.avatar.state == state else state)

    def want_preview(self) -> None:
        """The panel is showing the avatar: keep ``latest_frame`` fresh for two more seconds."""
        self._preview_until = time.monotonic() + 2.0

    @property
    def presence(self) -> Presence:
        return self.engine.state.presence

    def run(self, stop: threading.Event | None = None) -> None:
        cfg, engine, sensor, vcam, browser = self.cfg, self.engine, self.sensor, self.vcam, self.browser
        pacer = vcam or Pacer(cfg.fps)
        if cfg.preview and self.preview is None:
            self.preview = PreviewWindow()
        preview = self.preview

        render_ms: deque[float] = deque(maxlen=120)
        frame_times: deque[float] = deque(maxlen=120)
        last_report = time.monotonic()
        if sensor:
            sensor.start()
            log.info("Running. Look at the camera for a moment to calibrate.")
        else:
            log.info("Running, driven by the microphone.")
        while stop is None or not stop.is_set():
            if sensor and sensor.error:
                raise sensor.error
            t = time.monotonic()
            obs, cam_frame = sensor.latest() if sensor else (None, None)
            t0 = time.perf_counter()
            if browser is not None and browser.watched():
                rgba = engine.step(obs, t, rgba=True)
                browser.publish(rgba)
                frame = self.avatar.compose(rgba) if (vcam or preview) else None
            else:
                frame = engine.step(obs, t)
            render_ms.append((time.perf_counter() - t0) * 1000.0)
            st = engine.state
            if sensor:
                sensor.set_away(st.calibrated and st.presence is Presence.AWAY)
            frame_times.append(t)
            if vcam:
                vcam.send(frame)
                if sensor and sensor.loopback is not None:
                    sensor.loopback.note_output(frame)
            if t < self._preview_until:
                self.latest_frame = (frame if frame is not None else self.avatar.compose(rgba)).copy()

            fps = (len(frame_times) - 1) / (frame_times[-1] - frame_times[0]) if len(frame_times) > 1 else 0.0
            track = sum(sensor.track_ms) / len(sensor.track_ms) if sensor and sensor.track_ms else 0.0
            render = sum(render_ms) / len(render_ms)
            if preview:
                if sensor:
                    status = f"{st.presence.value}{'' if st.calibrated else ' (calibrating)'}"
                else:
                    status = "microphone only"
                if self.mic:
                    status += f" | mic {self.mic.mouth():.2f}"
                if self.avatar.states:
                    status += f" | expression: {self.avatar.state or 'normal'} [0-9]"
                lines = [status, f"out {fps:4.1f} fps | track {track:4.1f} ms | render {render:4.1f} ms"]
                key = preview.show(frame, cam_frame, lines)
                if key in (ord("q"), 27):
                    break
                if key == ord("c"):
                    self.recalibrate()
                if key == ord("a"):
                    self.set_away(not engine.force_away)
                if key == ord("b"):
                    self.set_badge(not self.avatar.badge)
                if ord("0") <= key <= ord("9"):
                    i = key - ord("0")
                    states = self.avatar.states
                    if i == 0:
                        self.set_state(None)
                    elif i <= len(states):
                        self.toggle_state(states[i - 1])
            if cfg.stats and t - last_report > 5.0:
                last_report = t
                log.info("out %.1f fps | track %.1f ms | render %.1f ms | %s",
                         fps, track, render, engine.state.presence.value)
            pacer.wait()

    def close(self) -> None:
        if self.hotkeys:
            self.hotkeys.stop()
        if self.browser:
            self.browser.close()
        if self.sensor:
            self.sensor.stop()
            if self.sensor.is_alive():
                self.sensor.join(timeout=2.0)
            else:
                self.sensor.cap.release()  # never started: run() would have released it
        if self.tracker:
            self.tracker.close()
        if self.vcam:
            self.vcam.close()
        if self.preview:
            self.preview.close()
        if self.mic:
            self.mic.stop()
        self.sensor = self.tracker = self.vcam = self.preview = self.mic = None
        self.browser = self.hotkeys = None


def run(cfg: RunConfig) -> None:
    session = Session(cfg)
    try:
        session.run()
    except KeyboardInterrupt:
        pass
    finally:
        session.close()
