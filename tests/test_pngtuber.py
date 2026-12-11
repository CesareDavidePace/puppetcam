"""PNG avatars, transparency, chroma background, hotkeys, OBS browser source, no-webcam mode."""

from __future__ import annotations

import threading
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from puppetcam.avatars import available_avatars, load_avatar
from puppetcam.avatars.png import (
    describe,
    load_spec,
    make_sprite,
    premultiply,
    unpremultiply,
    write_template,
)
from puppetcam.engine import Engine
from puppetcam.hotkeys import HotkeyMatcher, parse_hotkey
from puppetcam.params import AvatarParams
from puppetcam.themes import parse_background


def picture(path: Path, color, size=(120, 100), box=(30, 20, 90, 90)) -> None:
    """A transparent picture with one colored rectangle."""
    img = np.zeros((size[1], size[0], 4), np.uint8)
    x0, y0, x1, y1 = box
    img[y0:y1, x0:x1] = (*color, 255)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)


@pytest.fixture
def shorthand(tmp_path) -> Path:
    folder = tmp_path / "blob"
    picture(folder / "idle.png", (0, 0, 255))
    picture(folder / "talk.png", (0, 255, 0))
    return folder


# ---------------------------------------------------------------- loading
def test_mochi_ships_and_renders():
    assert "mochi" in available_avatars()
    av = load_avatar("mochi", 320, 180)
    assert av.states == ("angry", "happy")
    assert av.state_keys() == {"angry": "ctrl+alt+2", "happy": "ctrl+alt+1"}
    for p in (AvatarParams(), AvatarParams(yaw=1, pitch=-1, roll=0.8, mouth_open=1, breath=1),
              AvatarParams(yaw=-1, pitch=1, roll=-0.8, eye_open_l=0, eye_open_r=0)):
        frame = av.render(p, 1 / 30)
        assert frame.shape == (180, 320, 3) and frame.dtype == np.uint8
    av.set_state("happy")
    happy = av.render(AvatarParams(), 0).copy()
    av.set_state(None)
    assert np.abs(happy.astype(int) - av.render(AvatarParams(), 0)).sum() > 0
    with pytest.raises(ValueError, match="Unknown expression"):
        av.set_state("sleepy")


def test_shorthand_folder_by_path_talks(shorthand):
    av = load_avatar(str(shorthand), 160, 90, badge=False)
    quiet = av.render(AvatarParams(), 1 / 30).copy()
    talking = av.render(AvatarParams(mouth_open=0.8), 1 / 30).copy()
    assert quiet[..., 2].max() == 255 and talking[..., 1].max() == 255  # red idle, green talk
    assert talking[..., 2].max() < 255
    # hysteresis: a bit below the threshold keeps talking, well below stops
    assert av.render(AvatarParams(mouth_open=0.15), 1 / 30)[..., 1].max() == 255
    assert av.render(AvatarParams(mouth_open=0.05), 1 / 30)[..., 2].max() == 255


def test_not_an_avatar_folder(tmp_path):
    with pytest.raises(ValueError, match="not a PNG avatar"):
        load_avatar(str(tmp_path), 64, 36)
    with pytest.raises(ValueError, match="Unknown avatar"):
        load_avatar("nope", 64, 36)


def test_spec_errors(tmp_path, shorthand):
    (shorthand / "avatar.toml").write_text('sise = 1\n', encoding="utf-8")
    with pytest.raises(ValueError, match="sise"):
        load_spec(shorthand)
    (shorthand / "avatar.toml").write_text('[[layers]]\nimage = "missing.png"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="missing.png"):
        load_spec(shorthand)
    (shorthand / "avatar.toml").write_text('[states.happy]\nkey = "ctrl+1"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="states/happy"):
        load_spec(shorthand)
    picture(shorthand / "states" / "happy" / "idle.png", (255, 0, 0))
    (shorthand / "avatar.toml").write_text('[states.happy]\nkey = "ctrl+banana"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="key"):
        load_spec(shorthand)
    (shorthand / "avatar.toml").write_text('[motion]\nbounce = 5\n', encoding="utf-8")
    with pytest.raises(ValueError, match="bounce"):
        load_spec(shorthand)
    (shorthand / "avatar.toml").unlink()
    picture(shorthand / "blink.png", (9, 9, 9), size=(50, 50), box=(0, 0, 10, 10))
    with pytest.raises(ValueError, match="same size|size of the first"):
        load_avatar(str(shorthand), 64, 36)


def test_states_fall_back_to_base_pictures(shorthand):
    picture(shorthand / "states" / "happy" / "talk.png", (255, 0, 0))  # only talking changes
    av = load_avatar(str(shorthand), 160, 90, badge=False)
    av.set_state("happy")
    assert av.render(AvatarParams(), 0)[..., 2].max() == 255  # idle from the base folder
    assert av.render(AvatarParams(mouth_open=1), 0)[..., 0].max() == 255  # talk from the state


def test_template_runs_and_checks(tmp_path):
    folder = tmp_path / "mine"
    written = write_template(folder, size=200)
    assert {p.name for p in written} >= {"idle.png", "talk.png", "avatar.toml"}
    assert describe(folder).startswith("ok: mine")
    with pytest.raises(ValueError, match="not empty"):
        write_template(folder)


def test_body_cut_by_the_bottom_edge_continues_below():
    img = np.zeros((100, 100, 4), np.uint8)
    img[60:, 20:80] = 255  # touches the bottom
    assert make_sprite(img, 1.0).pixels.shape[0] > 41
    img2 = np.zeros((100, 100, 4), np.uint8)
    img2[10:50, 20:80] = 255
    assert make_sprite(img2, 1.0).pixels.shape[0] == 42  # just the 1 px margins


# ------------------------------------------------------ alpha and background
def test_premultiply_roundtrip():
    rng = np.random.default_rng(0)
    x = rng.integers(0, 256, (40, 40, 4), dtype=np.uint8)
    back = unpremultiply(premultiply(x))
    visible = x[..., 3] > 64
    assert np.abs(back.astype(int) - x)[visible].max() <= 2
    assert (back[x[..., 3] == 0][:, :3] == 0).all()


@pytest.mark.parametrize("name", ["sprout", "mochi"])
def test_rgba_composes_back_to_the_normal_frame(name):
    av = load_avatar(name, 320, 180, badge=True)
    p = AvatarParams(yaw=0.4, mouth_open=0.5, roll=0.2)
    normal = av.render(p, 0.0).copy()
    rgba = av.render_rgba(p, 0.0)
    assert rgba.shape == (180, 320, 4)
    assert rgba[0, -1, 3] == 0  # top-right corner: transparent
    assert rgba[-5, 30, 3] == 255  # the AVATAR badge: opaque
    # Rounding on anti-aliased edges only: a few levels out of 255.
    assert np.abs(av.compose(rgba).astype(int) - normal).max() <= 6


@pytest.mark.parametrize("name", ["sprout", "mochi"])
def test_chroma_background(name):
    green = parse_background("green")
    assert green == (0, 255, 0)
    frame = load_avatar(name, 320, 180, badge=False, background=green).render(AvatarParams(), 0)
    assert tuple(frame[0, 0]) == green and tuple(frame[0, -1]) == green


def test_parse_background():
    assert parse_background("") is None
    assert parse_background("#FF00FF") == (255, 0, 255)
    with pytest.raises(ValueError):
        parse_background("chartreuse-ish")


# ----------------------------------------------------------------- hotkeys
def test_parse_hotkey():
    hk = parse_hotkey("<ctrl>+Alt+1")
    assert hk.modifiers == {"ctrl", "alt"} and hk.key == "1" and str(hk) == "ctrl+alt+1"
    assert parse_hotkey("f13").modifiers == frozenset()
    for bad in ("ctrl+", "hyper+1", "ctrl+alt+enter", "ctrl+è"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def key(name=None, char=None, vk=None):
    return SimpleNamespace(name=name, char=char, vk=vk) if name else SimpleNamespace(char=char, vk=vk)


def test_matcher_uses_the_physical_key_on_macos():
    fired = []
    m = HotkeyMatcher({"ctrl+alt+1": lambda: fired.append(1)}, platform="darwin")
    m.press(key("ctrl_l"))
    m.press(key("alt"))
    m.press(key(char="¡", vk=18))  # what option+1 types on a Mac
    m.press(key(char="¡", vk=18))  # auto-repeat: no second call
    m.release(key(char="¡", vk=18))
    m.press(key(char="¡", vk=18))
    assert fired == [1, 1]
    m.release(key("alt"))
    m.press(key(char="1", vk=18))  # ctrl+1 only: not this hotkey
    assert fired == [1, 1]


def test_matcher_function_keys_and_chars():
    fired = []
    m = HotkeyMatcher({"f13": lambda: fired.append("f13"), "shift+a": lambda: fired.append("A")},
                      platform="linux")
    m.press(key("f13"))
    m.press(key("shift"))
    m.press(key(char="A", vk=None))
    assert fired == ["f13", "A"]


# ------------------------------------------------------------ browser source
def test_browser_source_serves_transparent_frames():
    from puppetcam.browser_source import BrowserSource

    src = BrowserSource(320, 180, port=0)
    try:
        assert not src.watched()
        page = urllib.request.urlopen(src.url, timeout=5).read().decode()
        assert "<canvas" in page and 'width="320"' in page
        av = load_avatar("mochi", 320, 180)

        def publisher():
            while not src.watched():
                time.sleep(0.01)
            src.publish(av.render_rgba(AvatarParams(), 0.0))

        threading.Thread(target=publisher, daemon=True).start()
        r = urllib.request.urlopen(src.url + "frame?after=0", timeout=5)
        assert r.status == 200 and r.headers["Content-Type"] == "image/png"
        assert int(r.headers["X-Frame"]) == 1 and int(r.headers["X-Top"]) > 0
        img = cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_UNCHANGED)
        assert img.shape[2] == 4 and img[..., 3].min() == 0 and img[..., 3].max() == 255
        assert src.watched()
        # Nothing newer within the timeout: 204, and the page asks again.
        assert urllib.request.urlopen(src.url + "frame?after=1", timeout=5).status == 204
    finally:
        src.close()


def test_engine_steps_rgba():
    eng = Engine(load_avatar("mochi", 160, 90), seed=0)
    assert eng.step(None, 0.0, rgba=True).shape == (90, 160, 4)
    assert eng.step(None, 0.1).shape == (90, 160, 3)


# ------------------------------------------------------------- no webcam
class FakeMic:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs

    def mouth(self) -> float:
        return 0.9

    def stop(self) -> None:
        pass


def test_session_without_webcam(monkeypatch):
    import puppetcam.app as app

    opened = []

    def fake_mic(**kwargs):
        opened.append(kwargs)
        return FakeMic(**kwargs)

    monkeypatch.setattr(app, "try_open_mic", fake_mic)
    monkeypatch.setattr(app, "FaceTracker", lambda *a, **k: pytest.fail("no tracker without webcam"))
    cfg = app.RunConfig(webcam=False, mic=False, avatar="mochi", vcam=False, preview=False,
                        width=320, height=180, mic_device="2", mic_threshold_db=-40.0)
    session = app.Session(cfg)
    try:
        assert session.sensor is None and session.tracker is None
        assert opened == [{"device": 2, "floor_db": -40.0}]  # mic forced on: it's the only input
        stop = threading.Event()
        t = threading.Thread(target=session.run, args=(stop,))
        t.start()
        time.sleep(0.3)
        session.toggle_state("happy")
        assert session.avatar.state == "happy"
        session.toggle_state("happy")
        assert session.avatar.state is None
        stop.set()
        t.join(timeout=5)
        assert not t.is_alive()
        assert session.engine.state.params.mouth_open > 0.5  # the mic drove the mouth
    finally:
        session.close()


def test_settings_and_cli_for_streams(tmp_path, monkeypatch):
    from puppetcam.cli import build_parser, settings_with_args
    from puppetcam.settings import Settings, settings_from_dict

    s = settings_from_dict({"webcam": False, "background": "green", "browser_source": True})
    assert not s.webcam and s.browser_source
    with pytest.raises(ValueError, match="background"):
        settings_from_dict({"background": "not a color"})
    with pytest.raises(ValueError, match="mic_threshold_db"):
        settings_from_dict({"mic_threshold_db": 10})
    folder = tmp_path / "me"
    picture(folder / "idle.png", (0, 0, 255))
    monkeypatch.chdir(tmp_path)
    a = build_parser().parse_args(["run", "--avatar", "me", "--no-webcam", "--browser-source"])
    merged = settings_with_args(Settings(), a)
    assert merged.avatar == str(folder.resolve()) and not merged.webcam and merged.browser_source
    a = build_parser().parse_args(["run", "--avatar", "mochi"])
    assert settings_with_args(Settings(), a).avatar == "mochi"


# -------------------------------------------------------------- microphone
def _meter_run(signal: np.ndarray) -> np.ndarray:
    from puppetcam.audio import VoiceMeter

    meter = VoiceMeter(floor_db=-40.0)
    return np.array([meter.feed(signal[i:i + 320]) for i in range(0, len(signal) - 319, 320)])


def test_voice_opens_the_mouth_key_clicks_dont():
    sr, rng = 16000, np.random.default_rng(0)
    t = np.arange(2 * sr) / sr
    noise = rng.normal(0, 1e-3, len(t))  # -60 dB room
    voice = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 15))
    voice *= np.clip(np.sin(2 * np.pi * 4 * t), 0, 1) ** 0.7  # four syllables a second
    voice *= 0.1 / np.sqrt(np.mean(voice**2))  # -20 dB
    typing = noise.copy()
    for start in np.arange(0.05, 2.0, 0.1):  # loud clicks, ten a second
        i, n = int(start * sr), int(0.02 * sr)
        click = rng.normal(0, 1, n) * np.exp(-np.arange(n) / (0.005 * sr))
        typing[i:i + n] += click * 0.3
    assert _meter_run(voice + noise).mean() > 0.3
    assert _meter_run(typing).max() == 0.0
    assert _meter_run(noise).max() == 0.0


def test_mic_level_feeds_its_meter(monkeypatch):
    import sounddevice

    from puppetcam.audio import MicLevel

    class FakeStream:
        def __init__(self, callback, **kwargs):
            self.callback = callback

    monkeypatch.setattr(sounddevice, "InputStream", FakeStream)
    mic = MicLevel(floor_db=-40.0)
    t = np.arange(320) / 16000
    block = (0.1 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)[:, None]
    for _ in range(10):
        mic._stream.callback(block, 320, None, None)
    assert mic.mouth() > 0.3
