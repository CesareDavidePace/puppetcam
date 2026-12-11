"""PNG avatars: your own drawings, no code. The PNGtuber way.

The smallest avatar is a folder with two pictures of the same size::

    my-avatar/
      idle.png        mouth closed (required)
      talk.png        mouth open
      blink.png       eyes closed               (optional)
      blink_talk.png  eyes closed, mouth open   (optional)

An ``avatar.toml`` in the folder adds layers that move on their own (the head
turns and tilts over the body, eyes and mouth slide a bit more than the head,
which reads as depth), expressions switched with hotkeys, and motion
settings. ``puppetcam avatars --new FOLDER`` writes a commented one.

Expressions are subfolders of ``states/``: ``states/happy/idle.png`` replaces
``idle.png`` while "happy" is on. Files a state doesn't have come from the
base folder, so a state can change just the eyes.

Pictures are scaled once at start; a frame is a few small warps and blends,
1-3 milliseconds on one CPU core.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..params import AvatarParams
from ..themes import DEFAULT_COLORS, Theme, parse_color
from .base import BGR, Avatar, solid
from .sprout import draw_badge

#: Pictures a layer can have; only ``image`` is required.
VARIANTS = ("image", "talk", "talk_half", "blink", "blink_talk")
#: The file names of the shorthand format (no layers in avatar.toml).
SHORTHAND = {"image": "idle.png", "talk": "talk.png", "talk_half": "talk_half.png",
             "blink": "blink.png", "blink_talk": "blink_talk.png"}

MOTION_DEFAULTS = {
    "turn": 0.05,  # sideways shift at a full head turn, fraction of the avatar's height
    "nod": 0.03,  # up/down shift at a full nod
    "tilt": 1.0,  # how much of your head tilt the avatar copies (0 = none)
    "breath": 0.008,  # idle rise and fall
    "bounce": 0.04,  # hop when you start talking (0 = off)
    "talk_threshold": 0.18,  # mouth openness (or mic level) that counts as talking
    "blink_threshold": 0.4,  # eye openness below this shows the blink pictures
}
MOTION_LIMITS = {
    "turn": (0.0, 0.5), "nod": (0.0, 0.5), "tilt": (0.0, 2.0), "breath": (0.0, 0.1),
    "bounce": (0.0, 0.3), "talk_threshold": (0.01, 0.95), "blink_threshold": (0.0, 0.95),
}
HOP_S = 0.22  # how long a talking hop lasts
BLEED = 0.25  # how far below the picture a body cut by its bottom edge is continued


@dataclass
class LayerSpec:
    files: dict[str, str]  # variant -> file name, relative to the folder
    follow: str = "head"  # head | body
    depth: float = 1.0  # how far it slides when you turn: features > head > body


@dataclass
class AvatarSpec:
    folder: Path
    name: str
    layers: list[LayerSpec]
    size: float = 0.9  # avatar height / output height
    anchor: str = "bottom"  # bottom | center
    pivot: tuple[float, float] = (0.5, 0.62)  # head rotation center, fraction of the picture
    motion: dict[str, float] = field(default_factory=lambda: dict(MOTION_DEFAULTS))
    background: dict = field(default_factory=dict)
    states: dict[str, str] = field(default_factory=dict)  # name -> hotkey ("" = menu only)


def _check_keys(section: str, given: dict, allowed) -> None:
    unknown = set(given) - set(allowed)
    if unknown:
        raise ValueError(f"[{section}] unknown key(s): {', '.join(sorted(unknown))}. "
                         f"Valid: {', '.join(sorted(allowed))}")


def _number(section: str, key: str, value, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"[{section}] {key}: expected a number, got {value!r}")
    if not lo <= value <= hi:
        raise ValueError(f"[{section}] {key}: must be between {lo:g} and {hi:g}, got {value}")
    return float(value)


def load_spec(folder: Path) -> AvatarSpec:
    """Read and validate a PNG avatar folder (without loading the pictures)."""
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise ValueError(f"PNG avatar folder not found: {folder}")
    toml_path = folder / "avatar.toml"
    data: dict = {}
    if toml_path.exists():
        try:
            with toml_path.open("rb") as fh:
                data = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{toml_path}: {exc}") from None
    try:
        return _spec_from_dict(folder, data)
    except ValueError as exc:
        where = toml_path if toml_path.exists() else folder
        raise ValueError(f"{where}: {exc}") from None


def _spec_from_dict(folder: Path, data: dict) -> AvatarSpec:
    _check_keys("avatar", data, {"name", "size", "anchor", "pivot", "motion", "background",
                                 "layers", "states"})
    spec = AvatarSpec(folder=folder, name=str(data.get("name", folder.name)), layers=[])
    if "size" in data:
        spec.size = _number("avatar", "size", data["size"], 0.1, 2.0)
    spec.anchor = str(data.get("anchor", "bottom"))
    if spec.anchor not in ("bottom", "center"):
        raise ValueError(f'anchor: "bottom" or "center", got {spec.anchor!r}')
    if "pivot" in data:
        pv = data["pivot"]
        if not (isinstance(pv, list) and len(pv) == 2):
            raise ValueError(f"pivot: expected [x, y] fractions of the picture, got {pv!r}")
        spec.pivot = (_number("avatar", "pivot", pv[0], -1, 2), _number("avatar", "pivot", pv[1], -1, 2))

    motion = data.get("motion", {})
    _check_keys("motion", motion, MOTION_DEFAULTS)
    for k, v in motion.items():
        spec.motion[k] = _number("motion", k, v, *MOTION_LIMITS[k])

    bg = data.get("background", {})
    _check_keys("background", bg, {"color", "top", "bottom", "image"})
    spec.background = dict(bg)

    raw_layers = data.get("layers")
    if raw_layers is None:  # shorthand: idle.png, talk.png...
        files = {v: f for v, f in SHORTHAND.items() if (folder / f).exists()}
        if "image" not in files:
            raise ValueError("no idle.png, and no [[layers]] in avatar.toml")
        spec.layers = [LayerSpec(files)]
    else:
        if not isinstance(raw_layers, list) or not raw_layers:
            raise ValueError("[[layers]]: expected at least one layer")
        for i, raw in enumerate(raw_layers, 1):
            section = f"layers #{i}"
            _check_keys(section, raw, {*VARIANTS, "follow", "depth"})
            if "image" not in raw:
                raise ValueError(f"[{section}] image: required")
            follow = str(raw.get("follow", "head"))
            if follow not in ("head", "body"):
                raise ValueError(f'[{section}] follow: "head" or "body", got {follow!r}')
            depth = _number(section, "depth", raw.get("depth", 1.0 if follow == "head" else 0.3), -3, 3)
            spec.layers.append(LayerSpec({v: str(raw[v]) for v in VARIANTS if v in raw}, follow, depth))
    for layer in spec.layers:
        for f in layer.files.values():
            if not (folder / f).exists():
                raise ValueError(f"picture not found: {f}")

    states_dir = folder / "states"
    found = sorted(p.name for p in states_dir.iterdir() if p.is_dir()) if states_dir.is_dir() else []
    raw_states = data.get("states", {})
    for name, raw in raw_states.items():
        _check_keys(f"states.{name}", raw, {"key"})
        if name not in found:
            raise ValueError(f"[states.{name}]: no folder states/{name}/")
    for name in found:
        key = str(raw_states.get(name, {}).get("key", ""))
        if key:
            from ..hotkeys import parse_hotkey

            try:
                parse_hotkey(key)
            except ValueError as exc:
                raise ValueError(f"[states.{name}] key: {exc}") from None
        spec.states[name] = key
    return spec


# ------------------------------------------------------------------ pictures


def read_bgra(path: Path) -> np.ndarray:
    """Any PNG (or JPEG...) as 8-bit straight-alpha BGRA."""
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"cannot read picture: {path}")
    if img.dtype == np.uint16:
        img = (img >> 8).astype(np.uint8)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    return img


def premultiply(bgra: np.ndarray) -> np.ndarray:
    out = bgra.copy()
    a = bgra[..., 3:4].astype(np.uint16)
    out[..., :3] = (bgra[..., :3].astype(np.uint16) * a + 127) // 255
    return out


def unpremultiply(bgra: np.ndarray) -> np.ndarray:
    """Premultiplied -> straight alpha, as PNG files and browsers want it."""
    out = bgra.copy()
    # Opaque and fully transparent pixels are already right: only edges need dividing.
    edge = (bgra[..., 3] > 0) & (bgra[..., 3] < 255)
    px = bgra[edge].astype(np.uint32)
    a = px[:, 3:4]
    px[:, :3] = np.minimum((px[:, :3] * 255 + a // 2) // a, 255)
    out[edge] = px
    return out


@dataclass
class Sprite:
    """A scaled, premultiplied picture cropped to what's visible."""
    pixels: np.ndarray  # h x w x 4 uint8, premultiplied
    x: int  # top-left in scaled-picture coordinates
    y: int


def make_sprite(bgra: np.ndarray, scale: float) -> Sprite | None:
    pm = premultiply(bgra)
    if scale != 1.0:
        w = max(1, round(pm.shape[1] * scale))
        h = max(1, round(pm.shape[0] * scale))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        pm = cv2.resize(pm, (w, h), interpolation=interp)
    ys, xs = np.nonzero(pm[..., 3])
    if len(ys) == 0:
        return None  # fully transparent: nothing to draw
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    # One transparent pixel of margin keeps the edges smooth when warped.
    y0, x0 = max(y0 - 1, 0), max(x0 - 1, 0)
    touches_bottom = y1 >= pm.shape[0]
    y1, x1 = min(y1 + 1, pm.shape[0]), min(x1 + 1, pm.shape[1])
    pixels = pm[y0:y1, x0:x1]
    if touches_bottom:
        # A body cut by the picture's bottom edge goes on below it: repeat the last row, so
        # hops, nods and tilts never show where the drawing ends.
        bleed = max(1, round(pm.shape[0] * BLEED))
        pixels = np.concatenate([pixels, np.repeat(pixels[-1:], bleed, axis=0)])
    return Sprite(np.ascontiguousarray(pixels), int(x0), int(y0))


def blend(dst: np.ndarray, src: np.ndarray) -> None:
    """Premultiplied ``src`` over ``dst`` in place: dst is BGR, or premultiplied BGRA."""
    a = src[..., 3:4].astype(np.uint16)
    inv = 255 - a
    channels = dst.shape[2]
    color = src[..., :channels].astype(np.uint16) + (dst.astype(np.uint16) * inv + 127) // 255
    dst[:] = np.minimum(color, 255)


# -------------------------------------------------------------------- avatar


class PngAvatar(Avatar):
    name = "png"
    supports_alpha = True

    def __init__(self, width: int, height: int, badge: bool = True, theme: Theme | None = None,
                 folder: Path | None = None) -> None:
        super().__init__(width, height, badge, theme)
        if folder is None:
            raise ValueError("PngAvatar needs the folder of its pictures")
        self.spec = spec = load_spec(folder)
        self.name = spec.name
        self.motion = spec.motion

        first = read_bgra(spec.folder / spec.layers[0].files["image"])
        self.art_h, self.art_w = first.shape[:2]
        self.scale = spec.size * height / self.art_h
        sw, sh = self.art_w * self.scale, self.art_h * self.scale
        self.origin = ((width - sw) / 2.0,
                       height - sh if spec.anchor == "bottom" else (height - sh) / 2.0)
        self.pivot = (self.origin[0] + spec.pivot[0] * sw, self.origin[1] + spec.pivot[1] * sh)
        self.unit = sh  # motion amounts are fractions of the avatar's height

        # sprites[state][layer][variant]; state "" is the normal one.
        cache: dict[Path, Sprite | None] = {}
        self._sprites: dict[str, list[dict[str, Sprite | None]]] = {}
        for state in ("", *spec.states):
            per_layer = []
            for layer in spec.layers:
                variants = {}
                for variant, fname in layer.files.items():
                    path = spec.folder / "states" / state / fname if state else spec.folder / fname
                    if state and not path.exists():
                        path = spec.folder / fname
                    if path not in cache:
                        bgra = read_bgra(path)
                        if bgra.shape[:2] != (self.art_h, self.art_w):
                            raise ValueError(
                                f"{path}: {bgra.shape[1]}x{bgra.shape[0]}, but every picture must be "
                                f"the size of the first one ({self.art_w}x{self.art_h})")
                        cache[path] = make_sprite(bgra, self.scale)
                    variants[variant] = cache[path]
                per_layer.append(variants)
            self._sprites[state] = per_layer

        self._bg = self._make_background()
        self._out = np.empty((height, width, 3), np.uint8)
        self._rgba = np.empty((height, width, 4), np.uint8)
        self._talking = False
        self._hop = HOP_S  # time since the last hop started; >= HOP_S: not hopping
        self._since_hop = 1.0

    # ------------------------------------------------------------ background
    def _make_background(self) -> np.ndarray:
        bg, w, h = self.spec.background, self.width, self.height
        if bg.get("image"):
            path = Path(bg["image"]).expanduser()
            if not path.is_absolute():
                path = self.spec.folder / path
            img = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"Cannot read background image: {path}")
            scale = max(w / img.shape[1], h / img.shape[0])  # cover, then center-crop
            img = cv2.resize(img, (math.ceil(img.shape[1] * scale), math.ceil(img.shape[0] * scale)),
                             interpolation=cv2.INTER_AREA)
            y0, x0 = (img.shape[0] - h) // 2, (img.shape[1] - w) // 2
            return np.ascontiguousarray(img[y0 : y0 + h, x0 : x0 + w])
        if bg.get("color"):
            return solid(w, h, parse_color(bg["color"], "background.color"))
        top = np.array(parse_color(bg.get("top", DEFAULT_COLORS["background_top"]), "top"), np.float32)
        bottom = np.array(parse_color(bg.get("bottom", DEFAULT_COLORS["background_bottom"]), "bottom"),
                          np.float32)
        y = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
        return np.ascontiguousarray(np.broadcast_to(top * (1.0 - y) + bottom * y, (h, w, 3)), np.uint8)

    def backdrop(self) -> np.ndarray:
        return self._bg

    def set_background(self, color: BGR) -> None:
        self._bg = solid(self.width, self.height, color)

    # ---------------------------------------------------------------- states
    @property
    def states(self) -> tuple[str, ...]:
        return tuple(self.spec.states)

    def state_keys(self) -> dict[str, str]:
        return {name: key for name, key in self.spec.states.items() if key}

    # ---------------------------------------------------------------- render
    def render(self, p: AvatarParams, dt: float) -> np.ndarray:
        np.copyto(self._out, self._bg)
        self._draw(self._out, p, dt)
        if self.badge:
            draw_badge(self._out)
        return self._out

    def render_rgba(self, p: AvatarParams, dt: float) -> np.ndarray:
        self._rgba.fill(0)
        self._draw(self._rgba, p, dt)
        if self.badge:
            draw_badge(self._rgba)
        return self._rgba

    def _pick(self, variants: dict[str, Sprite | None], talking: bool, half: bool,
              blinking: bool) -> Sprite | None:
        talk = ("talk_half", "talk") if half else ("talk", "talk_half")
        if talking and blinking:
            order = ("blink_talk", *talk, "blink")
        elif talking:
            order = talk
        elif blinking:
            order = ("blink",)
        else:
            order = ()
        for v in order:
            if v in variants:
                return variants[v]
        return variants["image"]

    def _draw(self, dst: np.ndarray, p: AvatarParams, dt: float) -> None:
        m, unit = self.motion, self.unit
        threshold = m["talk_threshold"]
        # Hysteresis: start talking above the threshold, stop well below it (no flicker).
        talking = p.mouth_open > (threshold * 0.6 if self._talking else threshold)
        dt = min(max(dt, 0.0), 0.1)
        self._since_hop += dt
        if talking and not self._talking and self._since_hop > 0.3 and m["bounce"] > 0:
            self._hop, self._since_hop = 0.0, 0.0
        self._talking = talking
        self._hop += dt
        hop = math.sin(math.pi * self._hop / HOP_S) if self._hop < HOP_S else 0.0
        half = p.mouth_open < threshold + (1.0 - threshold) * 0.4
        blinking = min(p.eye_open_l, p.eye_open_r) < m["blink_threshold"]

        lift = -(hop * m["bounce"] + p.breath * m["breath"]) * unit
        state = self.state if self.state in self._sprites else ""
        for layer, variants in zip(self.spec.layers, self._sprites[state], strict=True):
            sprite = self._pick(variants, talking, half, blinking)
            if sprite is None:
                continue
            shift_x = p.yaw * m["turn"] * layer.depth * unit
            shift_y = -p.pitch * m["nod"] * layer.depth * unit + lift
            angle = p.roll * m["tilt"] * (1.0 if layer.follow == "head" else 0.15)
            self._blit(dst, sprite, shift_x, shift_y, angle)

    def _blit(self, dst: np.ndarray, sprite: Sprite, dx: float, dy: float, angle: float) -> None:
        h, w = sprite.pixels.shape[:2]
        c, s = math.cos(angle), math.sin(angle)
        px, py = self.pivot
        # sprite pixel (u, v) -> picture position q -> rotate around the pivot -> shift
        qx, qy = self.origin[0] + sprite.x - px, self.origin[1] + sprite.y - py
        tx = c * qx - s * qy + px + dx
        ty = s * qx + c * qy + py + dy
        corners = np.array([[0, 0], [w, 0], [0, h], [w, h]], np.float64)
        xs = c * corners[:, 0] - s * corners[:, 1] + tx
        ys = s * corners[:, 0] + c * corners[:, 1] + ty
        x0, y0 = max(math.floor(xs.min()), 0), max(math.floor(ys.min()), 0)
        x1, y1 = min(math.ceil(xs.max()) + 1, self.width), min(math.ceil(ys.max()) + 1, self.height)
        if x1 <= x0 or y1 <= y0:
            return  # off screen
        warp = np.array([[c, -s, tx - x0], [s, c, ty - y0]], np.float64)
        patch = cv2.warpAffine(sprite.pixels, warp, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        blend(dst[y0:y1, x0:x1], patch)


# ----------------------------------------------------------------- template

TEMPLATE_TOML = """\
# A PNG avatar for puppetcam. Every key is optional: delete what you don't need.
# Check it with:  puppetcam avatars --check {folder}
# Use it with:    puppetcam --avatar {folder}

name = "{name}"
size = 0.9            # avatar height as a fraction of the video height
anchor = "bottom"     # "bottom" (sits on the bottom edge) or "center"
pivot = [0.5, 0.62]   # where the head tilts around, as fractions of the picture (x, y)

# Pictures: with no [[layers]] below, puppetcam uses idle.png (mouth closed), talk.png
# (mouth open) and, if they exist, blink.png, blink_talk.png and talk_half.png.
# All pictures must have the same size; transparent PNGs work best.

# Layers instead of whole pictures: drawn in this order, each one can have the same
# variants (image, talk, talk_half, blink, blink_talk). Layers that follow the head
# turn and tilt with it; a bigger depth slides further, which looks like 3D.
#
# [[layers]]
# image = "body.png"
# follow = "body"
#
# [[layers]]
# image = "head.png"
#
# [[layers]]
# image = "eyes.png"
# blink = "eyes_closed.png"
# depth = 1.3
#
# [[layers]]
# image = "mouth.png"
# talk = "mouth_open.png"
# depth = 1.3

[motion]
turn = 0.05             # sideways shift when you turn your head (0 = none)
nod = 0.03              # up/down shift when you nod
tilt = 1.0              # how much of your head tilt it copies (0 = none)
breath = 0.008          # idle rise and fall
bounce = 0.04           # little hop when you start talking (0 = off)
talk_threshold = 0.18   # raise it if the mouth opens on background noise
blink_threshold = 0.4

[background]            # what's behind the avatar in the virtual camera
top = "#24344A"         # a gradient...
bottom = "#3A5C78"
# color = "#00FF00"     # ...or one color (green for OBS's chroma key)...
# image = "room.jpg"    # ...or a picture

# Expressions: put replacement pictures in states/NAME/ (only the ones that change).
# A global hotkey switches it on, and off again. Keys: ctrl, alt, shift, cmd + a letter,
# a digit or f1-f24, e.g. "ctrl+alt+1".
#
# [states.happy]
# key = "ctrl+alt+1"
"""


def write_template(folder: Path, size: int = 640) -> list[Path]:
    """A ready-to-run PNG avatar to paint over: the Sprout drawn into idle/talk/blink pictures."""
    from .sprout import SproutAvatar

    folder = Path(folder).expanduser()
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"{folder} is not empty: pick a new folder")
    folder.mkdir(parents=True, exist_ok=True)
    sprout = SproutAvatar(size, size, badge=False)
    poses = {
        "idle.png": AvatarParams(smile=0.3),
        "talk.png": AvatarParams(smile=0.3, mouth_open=0.7),
        "blink.png": AvatarParams(smile=0.3, eye_open_l=0.0, eye_open_r=0.0),
        "blink_talk.png": AvatarParams(smile=0.3, mouth_open=0.7, eye_open_l=0.0, eye_open_r=0.0),
    }
    written = []
    for fname, params in poses.items():
        path = folder / fname
        cv2.imwrite(str(path), unpremultiply(sprout.render_rgba(params, 0.0)))
        written.append(path)
    toml = folder / "avatar.toml"
    toml.write_text(TEMPLATE_TOML.format(folder=folder, name=folder.name), encoding="utf-8")
    written.append(toml)
    return written


def describe(folder: Path) -> str:
    """One line for ``puppetcam avatars --check``: loads every picture, so errors show now."""
    av = PngAvatar(320, 180, badge=False, folder=folder)
    spec = av.spec
    variants = sorted({v for layer in spec.layers for v in layer.files})
    states = ", ".join(f"{n} ({k})" if k else n for n, k in spec.states.items()) or "none"
    return (f"ok: {spec.name}  {av.art_w}x{av.art_h}  layers={len(spec.layers)}  "
            f"pictures={'/'.join(variants)}  expressions: {states}")
