"""Camera + tracking in a background thread.

The render loop never waits for the camera: it always reads the most recent
observation. Frames we don't track are only ``grab()``-ed (dequeued, not
decoded), which is where most of the capture cost would otherwise go.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections import deque

import cv2
import numpy as np

from .platform_tweaks import set_current_thread_efficiency
from .tracker import FaceObservation, FaceTracker

log = logging.getLogger(__name__)


def default_backend() -> int:
    if sys.platform.startswith("win"):
        return cv2.CAP_DSHOW  # opens much faster than MSMF on most webcams
    if sys.platform == "darwin":
        return cv2.CAP_AVFOUNDATION
    return cv2.CAP_V4L2


def open_camera(index: int, width: int, height: int, fps: int) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(index, default_backend())
    if not cap.isOpened():
        cap = cv2.VideoCapture(index)  # let OpenCV pick
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open camera {index}")
    # MJPG lets USB webcams deliver 30 fps at 640x480+ without saturating USB.
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # avoid reading stale frames
    log.info(
        "Camera %d: %dx%d @ %.0f fps",
        index,
        cap.get(cv2.CAP_PROP_FRAME_WIDTH),
        cap.get(cv2.CAP_PROP_FRAME_HEIGHT),
        cap.get(cv2.CAP_PROP_FPS),
    )
    return cap


def _signature(img: np.ndarray) -> np.ndarray:
    small = cv2.resize(img, LoopbackDetector.SIZE, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)


def _fits(img: np.ndarray, aspect: float) -> tuple[np.ndarray, ...]:
    """``img`` as a camera of another aspect ratio may show it: stretched, letterboxed, cropped."""
    h, w = img.shape[:2]
    if abs(w / h - aspect) < 0.01:
        return (img,)
    if w / h > aspect:  # wider than the camera: bars above and below, or cut the sides
        pad = int(round((w / aspect - h) / 2))
        boxed = cv2.copyMakeBorder(img, pad, pad, 0, 0, cv2.BORDER_CONSTANT)
        cw = int(round(h * aspect))
        cropped = img[:, (w - cw) // 2:(w - cw) // 2 + cw]
    else:  # taller: bars left and right, or cut top and bottom
        pad = int(round((h * aspect - w) / 2))
        boxed = cv2.copyMakeBorder(img, 0, 0, pad, pad, cv2.BORDER_CONSTANT)
        ch = int(round(w / aspect))
        cropped = img[(h - ch) // 2:(h - ch) // 2 + ch]
    return img, boxed, cropped


class CameraLoopError(RuntimeError):
    pass


class LoopbackDetector:
    """Notices when the "webcam" is puppetcam's own virtual camera.

    With no webcam connected, the only camera Windows lists can be OBS Virtual
    Camera: our own output. Tracking it, the avatar would follow itself. The
    render loop hands every frame it sends to ``note_output``; the sensor thread
    compares camera frames with them a few times per second, in tiny greyscale
    copies. A virtual camera may stretch, letterbox or crop our frame to its own
    size, so each is compared all three ways.
    """

    SIZE = (32, 24)
    THRESHOLD = 8.0  # mean absolute difference (0-255) of the tiny copies
    NEEDED = 8  # matching checks in a row: about 2 s
    INTERVAL = 0.25  # seconds between checks

    def __init__(self) -> None:
        self._outputs: deque[np.ndarray] = deque(maxlen=15)  # half a second: the loop lags a little
        self._last_check = 0.0
        self.hits = 0

    def note_output(self, frame: np.ndarray) -> None:
        h, w = frame.shape[:2]
        small = (128, max(1, round(128 * h / w)))
        self._outputs.append(cv2.resize(frame, small, interpolation=cv2.INTER_AREA))

    def check(self, cam_frame: np.ndarray, now: float) -> bool:
        """True once the camera has shown our own output for a while."""
        if now - self._last_check < self.INTERVAL:
            return False
        self._last_check = now
        outputs = tuple(self._outputs)  # appended to from the render thread
        if not outputs:
            return False
        h, w = cam_frame.shape[:2]
        cam = _signature(cam_frame)
        best = min(float(np.abs(_signature(v) - cam).mean()) for o in outputs for v in _fits(o, w / h))
        self.hits = self.hits + 1 if best < self.THRESHOLD else 0
        return self.hits >= self.NEEDED


class SensorThread(threading.Thread):
    def __init__(
        self,
        tracker: FaceTracker,
        camera: int = 0,
        width: int = 640,
        height: int = 480,
        camera_fps: int = 30,
        track_fps: float = 30.0,
        away_track_fps: float = 4.0,
        keep_frame: bool = False,
        loopback: LoopbackDetector | None = None,
    ) -> None:
        super().__init__(name="puppetcam-sensor", daemon=True)
        self.tracker = tracker
        self.camera = camera
        self.loopback = loopback
        self.cap = open_camera(camera, width, height, camera_fps)
        self.active_interval = 1.0 / track_fps
        self.away_interval = 1.0 / max(min(away_track_fps, track_fps), 0.5)
        self.keep_frame = keep_frame
        self._away = False
        self._lock = threading.Lock()
        self._obs: FaceObservation | None = None
        self._frame: np.ndarray | None = None
        self._stop_event = threading.Event()
        self.track_ms: deque[float] = deque(maxlen=120)
        self.error: BaseException | None = None

    def set_away(self, away: bool) -> None:
        """While away, only check a few times per second whether you're back."""
        self._away = away

    def run(self) -> None:
        last_track = 0.0
        efficient = False
        try:
            while not self._stop_event.is_set():
                away = self._away
                if away != efficient:  # must be called from this thread
                    set_current_thread_efficiency(away)
                    efficient = away
                interval = self.away_interval if away else self.active_interval
                now = time.monotonic()
                if now - last_track < interval:
                    self.cap.grab()  # keep the driver queue fresh, skip decode
                    continue
                ok, frame = self.cap.read()
                if not ok:
                    time.sleep(0.01)
                    continue
                last_track = now
                if self.loopback is not None and self.loopback.check(frame, now):
                    raise CameraLoopError(
                        f"Camera {self.camera} shows puppetcam's own output: it's a virtual camera "
                        "(like OBS Virtual Camera), not a webcam. Connect a webcam, pick another camera, "
                        "or turn the webcam off to move the mouth with the microphone.")
                t0 = time.perf_counter()
                obs = self.tracker.process(frame, now)
                self.track_ms.append((time.perf_counter() - t0) * 1000.0)
                with self._lock:
                    if obs is not None:
                        self._obs = obs
                    if self.keep_frame:
                        self._frame = frame
        except BaseException as exc:  # surface to the main thread
            self.error = exc
        finally:
            self.cap.release()

    def latest(self) -> tuple[FaceObservation | None, np.ndarray | None]:
        with self._lock:
            return self._obs, self._frame

    def stop(self) -> None:
        self._stop_event.set()
