"""Avatar interface and plugin registry.

An avatar is anything that turns ``AvatarParams`` into a BGR frame.
Third-party packages can add avatars without touching this repo by
declaring an entry point::

    [project.entry-points."puppetcam.avatars"]
    robot = "my_package.robot:RobotAvatar"

PNG avatars need no code at all: a folder of pictures (see ``png.py``) is
loaded by passing its path as the avatar name. The ones that ship with
puppetcam live in ``puppetcam/pngtubers/`` and are listed by name.
"""

from __future__ import annotations

import importlib
import logging
from abc import ABC, abstractmethod
from importlib.metadata import entry_points
from importlib.resources import files
from pathlib import Path

import numpy as np

from ..params import AvatarParams
from ..themes import Theme, load_theme

log = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "puppetcam.avatars"
BUILTIN = {
    "sprout": "puppetcam.avatars.sprout:SproutAvatar",
    # Experimental, need pip install "puppetcam[3d]":
    "sprout3d": "puppetcam.avatars.sprout3d:Sprout3DAvatar",
    "sprout3d-soft": "puppetcam.avatars.sprout3d:Sprout3DSoftAvatar",
}
PNG_TARGET = "png:"  # available_avatars() value prefix for a folder of pictures

BGR = tuple[int, int, int]


class Avatar(ABC):
    name = "base"
    #: Can draw on a transparent background (``render_rgba``), for the OBS browser source.
    supports_alpha = False

    def __init__(self, width: int, height: int, badge: bool = True, theme: Theme | None = None) -> None:
        self.width = width
        self.height = height
        self.badge = badge
        self.theme = theme or load_theme(None)
        self.state: str | None = None  # current expression, None = the normal one

    @abstractmethod
    def render(self, params: AvatarParams, dt: float) -> np.ndarray:
        """Return an HxWx3 uint8 BGR frame.

        ``dt`` is the time since the previous frame, for avatars with their own
        secondary motion. Implementations may return the same buffer every
        call: the caller must not keep references across frames.
        """

    # -- optional: transparency (OBS browser source) and a plain background (chroma key)
    def render_rgba(self, params: AvatarParams, dt: float) -> np.ndarray:
        """HxWx4 uint8 BGRA, *premultiplied* alpha, without the background.

        Avatars that can't separate themselves from their background return an
        opaque frame: the default here.
        """
        bgr = self.render(params, dt)
        out = np.empty((self.height, self.width, 4), np.uint8)
        out[..., :3] = bgr
        out[..., 3] = 255
        return out

    def backdrop(self) -> np.ndarray:
        """The HxWx3 background ``render`` draws on; ``compose`` puts ``render_rgba`` over it."""
        return np.zeros((self.height, self.width, 3), np.uint8)

    def compose(self, rgba: np.ndarray) -> np.ndarray:
        """A ``render_rgba`` frame over ``backdrop()``: what ``render`` would have drawn."""
        return over(rgba, self.backdrop())

    def set_background(self, color: BGR) -> None:
        """Replace the background with a plain color (green for a chroma key filter).

        Avatars that keep their own background log it and carry on.
        """
        log.warning("The %s avatar can't change its background", self.name)

    # -- optional: expressions, switched with hotkeys or the menu
    @property
    def states(self) -> tuple[str, ...]:
        """Names of the expressions besides the normal one, e.g. ("happy", "angry")."""
        return ()

    def state_keys(self) -> dict[str, str]:
        """Global hotkey per expression, e.g. {"happy": "ctrl+alt+1"}."""
        return {}

    def set_state(self, state: str | None) -> None:
        if state is not None and state not in self.states:
            raise ValueError(f"Unknown expression {state!r}. Available: {', '.join(self.states) or 'none'}")
        self.state = state


def over(rgba: np.ndarray, bg: np.ndarray) -> np.ndarray:
    """Premultiplied BGRA over an opaque BGR image."""
    alpha = rgba[..., 3:4].astype(np.uint16)
    out = rgba[..., :3].astype(np.uint16) + (bg.astype(np.uint16) * (255 - alpha) + 127) // 255
    return np.minimum(out, 255).astype(np.uint8)


def solid(width: int, height: int, color: BGR) -> np.ndarray:
    out = np.empty((height, width, 3), np.uint8)
    out[:] = color
    return out


def png_avatar_dirs() -> dict[str, Path]:
    """The PNG avatars that ship with puppetcam, by name."""
    try:
        folder = files("puppetcam") / "pngtubers"
        return {p.name: Path(str(p)) for p in sorted(folder.iterdir(), key=lambda p: p.name)
                if p.is_dir() and not p.name.startswith((".", "_"))}
    except (FileNotFoundError, NotADirectoryError):
        return {}


def available_avatars() -> dict[str, str]:
    found = dict(BUILTIN)
    for name, path in png_avatar_dirs().items():
        found.setdefault(name, PNG_TARGET + str(path))
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        found.setdefault(ep.name, ep.value)
    return found


def is_png_avatar_dir(path: Path) -> bool:
    return path.is_dir() and ((path / "avatar.toml").exists() or (path / "idle.png").exists())


def load_avatar(
    name: str | None, width: int, height: int, badge: bool = True, theme: Theme | None = None,
    background: BGR | None = None,
) -> Avatar:
    """``name`` is an avatar name, or the path of a PNG avatar folder.
    ``name=None`` uses the avatar the theme was made for."""
    name = name or (theme.avatar if theme else "sprout")
    targets = available_avatars()
    if name not in targets:
        path = Path(name).expanduser()
        if is_png_avatar_dir(path):
            targets[name] = PNG_TARGET + str(path)
        elif path.exists() or "/" in name or "\\" in name:
            raise ValueError(f"{path} is not a PNG avatar: a folder with avatar.toml or idle.png "
                             "(make one with: puppetcam avatars --new FOLDER)")
        else:
            raise ValueError(f"Unknown avatar {name!r}. Available: {', '.join(sorted(targets))}, "
                             "or the path of a PNG avatar folder")
    target = targets[name]
    if target.startswith(PNG_TARGET):
        from .png import PngAvatar

        avatar: Avatar = PngAvatar(width, height, badge=badge, theme=theme,
                                   folder=Path(target[len(PNG_TARGET):]))
    else:
        module_name, _, attr = target.partition(":")
        cls = getattr(importlib.import_module(module_name), attr)
        avatar = cls(width, height, badge=badge, theme=theme)
    if background is not None:
        avatar.set_background(background)
    return avatar
