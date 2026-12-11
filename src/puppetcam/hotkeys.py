"""Global hotkeys: switch expressions while another app (a game, OBS) has the focus.

Hotkeys are written like ``ctrl+alt+1``: any of ctrl, alt (option), shift and
cmd (Windows/Super key), then one letter, digit or f1-f24. pynput's
``<ctrl>+<alt>+1`` spelling works too.

Keys are matched by the physical key, not by the character it types: on
macOS, option+1 types "¡", and on many layouts ctrl+alt is AltGr.

Needs permission on macOS (System Settings > Privacy & Security >
Accessibility, or Input Monitoring). On Linux it needs an X11 session and
``pip install "puppetcam[hotkeys]"`` (pynput brings evdev, which compiles).
Without them the hotkeys just don't fire; the menu and preview keys still work.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

MODIFIERS = {
    "ctrl": "ctrl", "control": "ctrl",
    "alt": "alt", "option": "alt", "opt": "alt",
    "shift": "shift",
    "cmd": "cmd", "command": "cmd", "win": "cmd", "super": "cmd", "meta": "cmd",
}
# pynput Key names -> our modifier names
_KEY_MODIFIERS = {
    "ctrl": "ctrl", "ctrl_l": "ctrl", "ctrl_r": "ctrl",
    "alt": "alt", "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt",
    "shift": "shift", "shift_l": "shift", "shift_r": "shift",
    "cmd": "cmd", "cmd_l": "cmd", "cmd_r": "cmd",
}
FUNCTION_KEYS = {f"f{i}" for i in range(1, 25)}
# macOS virtual key codes (ANSI layout position) for letters and digits.
_MAC_VK = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11,
    "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21,
    "6": 22, "5": 23, "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32, "i": 34, "p": 35,
    "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
}


@dataclass(frozen=True)
class Hotkey:
    modifiers: frozenset[str]
    key: str  # "a".."z", "0".."9" or "f1".."f24"

    def __str__(self) -> str:
        order = [m for m in ("ctrl", "alt", "shift", "cmd") if m in self.modifiers]
        return "+".join([*order, self.key])


def parse_hotkey(text: str) -> Hotkey:
    parts = [p.strip().strip("<>").lower() for p in text.split("+")]
    if not parts or not all(parts):
        raise ValueError(f"empty hotkey part in {text!r}")
    *mods, key = parts
    unknown = [m for m in mods if m not in MODIFIERS]
    if unknown:
        raise ValueError(f"unknown modifier {unknown[0]!r} in {text!r} (use ctrl, alt, shift, cmd)")
    if not (key in FUNCTION_KEYS or (len(key) == 1 and key.isascii() and key.isalnum())):
        raise ValueError(f"{text!r}: the last key must be a letter, a digit or f1-f24")
    return Hotkey(frozenset(MODIFIERS[m] for m in mods), key)


def _key_vk(key: str, platform: str) -> int | None:
    if len(key) != 1:
        return None
    if platform == "darwin":
        return _MAC_VK.get(key)
    if platform == "win32":
        return ord(key.upper())  # VK_0..VK_9, VK_A..VK_Z
    return ord(key)  # X11 keysym of the unshifted key


class HotkeyMatcher:
    """Turns key presses and releases into hotkey callbacks. No pynput needed: testable."""

    def __init__(self, bindings: dict[str, Callable[[], None]], platform: str = sys.platform) -> None:
        self.platform = platform
        self.bindings = [(parse_hotkey(k), fn) for k, fn in bindings.items()]
        self._mods: set[str] = set()
        self._down: set[object] = set()

    def _id(self, key) -> object:
        name = getattr(key, "name", None)
        if name:
            return name
        vk = getattr(key, "vk", None)
        return vk if vk is not None else getattr(key, "char", None)

    def _matches(self, hk: Hotkey, key) -> bool:
        name = getattr(key, "name", None)
        if name:
            return name == hk.key
        vk = getattr(key, "vk", None)
        if vk is not None and vk == _key_vk(hk.key, self.platform):
            return True
        char = getattr(key, "char", None)
        return bool(char) and char.lower() == hk.key

    def press(self, key) -> None:
        name = getattr(key, "name", None)
        if name in _KEY_MODIFIERS:
            self._mods.add(_KEY_MODIFIERS[name])
            return
        kid = self._id(key)
        if kid in self._down:
            return  # auto-repeat while held
        self._down.add(kid)
        for hk, fn in self.bindings:
            if hk.modifiers == self._mods and self._matches(hk, key):
                try:
                    fn()
                except Exception:
                    log.exception("hotkey %s failed", hk)

    def release(self, key) -> None:
        name = getattr(key, "name", None)
        if name in _KEY_MODIFIERS:
            self._mods.discard(_KEY_MODIFIERS[name])
        self._down.discard(self._id(key))


class GlobalHotkeys:
    """A pynput keyboard listener running ``HotkeyMatcher``. ``start()`` never raises."""

    def __init__(self, bindings: dict[str, Callable[[], None]]) -> None:
        self.matcher = HotkeyMatcher(bindings)
        self._listener = None

    def start(self) -> GlobalHotkeys:
        if not self.matcher.bindings:
            return self
        try:
            try:
                from pynput import keyboard
            except ImportError:
                raise RuntimeError('install them with: pip install "puppetcam[hotkeys]"') from None

            self._listener = keyboard.Listener(on_press=self.matcher.press,
                                               on_release=self.matcher.release)
            self._listener.daemon = True
            self._listener.start()
            keys = ", ".join(str(hk) for hk, _ in self.matcher.bindings)
            log.info("Hotkeys: %s", keys)
            if sys.platform == "darwin" and not getattr(self._listener, "IS_TRUSTED", True):
                log.warning("Hotkeys need permission: System Settings > Privacy & Security > "
                            "Accessibility (and Input Monitoring), add this app, then restart it")
        except Exception as exc:  # no pynput, Wayland, no display...
            log.warning("Global hotkeys disabled: %s", exc)
            self._listener = None
        return self

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
