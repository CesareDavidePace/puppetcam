"""The camera is puppetcam's own virtual camera: noticed, whatever the vcam does to the frame."""

from __future__ import annotations

import cv2
import numpy as np

from puppetcam.capture import LoopbackDetector


def avatar_like(seed: int = 1, size=(960, 540)) -> np.ndarray:
    """A stand-in for our output: smooth background, a few bold shapes."""
    w, h = size
    rng = np.random.default_rng(seed)
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = np.linspace(40, 120, h, dtype=np.uint8)[:, None, None]
    for _ in range(6):
        center = (int(rng.integers(0, w)), int(rng.integers(0, h)))
        color = tuple(int(c) for c in rng.integers(0, 255, 3))
        cv2.circle(img, center, int(rng.integers(30, 160)), color, -1)
    return img


def letterbox(img: np.ndarray, size=(640, 480)) -> np.ndarray:
    w, h = size
    scale = min(w / img.shape[1], h / img.shape[0])
    inner = cv2.resize(img, (round(img.shape[1] * scale), round(img.shape[0] * scale)))
    out = np.zeros((h, w, 3), np.uint8)
    y, x = (h - inner.shape[0]) // 2, (w - inner.shape[1]) // 2
    out[y:y + inner.shape[0], x:x + inner.shape[1]] = inner
    return out


def crop(img: np.ndarray, size=(640, 480)) -> np.ndarray:
    h = img.shape[0]
    cw = round(h * size[0] / size[1])
    x = (img.shape[1] - cw) // 2
    return cv2.resize(img[:, x:x + cw], size)


def run(detector: LoopbackDetector, outputs, camera_view, checks: int = 12) -> bool:
    t = 0.0
    looped = False
    for i in range(checks):
        out = outputs[i % len(outputs)]
        detector.note_output(out)
        noisy = camera_view(out).astype(np.int16) + np.random.default_rng(i).integers(-6, 7, (480, 640, 3))
        t += LoopbackDetector.INTERVAL
        looped = detector.check(np.clip(noisy, 0, 255).astype(np.uint8), t)
        if looped:
            return True
    return looped


def test_our_own_output_is_noticed_stretched_letterboxed_or_cropped():
    outputs = [avatar_like(1), avatar_like(2)]
    for view in (lambda o: cv2.resize(o, (640, 480)), letterbox, crop):
        assert run(LoopbackDetector(), outputs, view)


def test_not_before_two_seconds():
    stretched = lambda o: cv2.resize(o, (640, 480))  # noqa: E731
    assert not run(LoopbackDetector(), [avatar_like(1)], stretched, checks=LoopbackDetector.NEEDED - 1)


def test_a_real_camera_is_not_a_loop():
    det = LoopbackDetector()
    other = avatar_like(99, size=(640, 480))  # some other picture, e.g. a webcam
    assert not run(det, [avatar_like(1)], lambda o: other, checks=40)


def test_checks_are_spaced_out():
    det = LoopbackDetector()
    frame = avatar_like(1)
    det.note_output(frame)
    cam = cv2.resize(frame, (640, 480))
    for _ in range(50):  # same instant: only the first counts
        det.check(cam, 1.0)
    assert det.hits == 1
