# Contributing

Thanks for helping! Avatars, performance work and platform testing are the most
valuable contributions right now.

## Setup

```bash
git clone https://github.com/cesaredavidepace/puppetcam && cd puppetcam
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest && ruff check .
```

Tests don't need a webcam, the face model or a virtual camera. Please keep it that way:
hardware-free logic lives in `engine.py`, `mapping.py`, `filters.py`, `presence.py`, `idle.py`.

## Project layout

```
src/puppetcam/
  params.py      the 11-number contract between tracking and avatars
  tracker.py     MediaPipe wrapper -> FaceObservation
  mapping.py     blendshapes + head pose -> AvatarParams, calibration
  filters.py     One Euro smoothing
  presence.py    tracking / hold / away state machine
  idle.py        procedural blinking, breathing, gaze
  audio.py       microphone loudness -> mouth
  engine.py      fuses all of the above, no hardware
  capture.py     camera + tracker thread
  sinks.py       virtual camera, preview window, frame pacing
  themes.py      theme files: colors, proportions, accessories, background
  themes/        built-in themes (.toml), sprout.toml documents every option
  platform_tweaks.py  App Nap (macOS), EcoQoS (Windows); best-effort, never raises
  app.py         wires everything for the live app (Session: start, stop, live changes)
  settings.py    the saved settings file (settings.toml) shared by the CLI and the tray
  tray.py        menu bar / tray app (pystray)
  panel.py       the puppetcam window: a JSON API on 127.0.0.1 (token + Host check) for web/
  web/           the window's page (HTML, CSS, JS), shown in an app-style browser window
  autostart.py   start at login: LaunchAgent, HKCU Run key, XDG autostart
  avatars/       Avatar base class, registry, "sprout" (2D), "sprout3d" (OpenGL), png.py (PNG avatars)
  pngtubers/     PNG avatars that ship with puppetcam (mochi, drawn by packaging/make_pngtuber.py)
  hotkeys.py     global hotkeys for expressions (pynput), physical-key matching
  browser_source.py  local HTTP page for OBS's Browser Source: transparent PNG frames
  tools.py       benchmark and demo rendering
```

## Writing an avatar

1. Subclass `puppetcam.avatars.Avatar` and implement `render(params, dt)`, returning an
   HxWx3 uint8 BGR image. Reusing one buffer between calls is encouraged.
2. Read colors and options from `self.theme` (set by the base class) instead of hard-coding them,
   so users can restyle your avatar with a theme file.
3. Stay cheap: aim for under 5 ms at 1280x720 (`puppetcam bench --avatar yourname`).
4. Keep the `badge` behaviour: draw a visible "AVATAR" label when `self.badge` is true.
5. Use original designs only. No characters, logos or likenesses you don't own.
6. Optional: `supports_alpha = True` with `render_rgba` (premultiplied BGRA, no background) for the
   OBS browser source, `backdrop`/`set_background` for chroma keys, and `states`/`set_state` for
   expressions. The base class has working defaults for all of them.
7. Ship it in this repo under `avatars/` (add it to `BUILTIN`) or as your own package via
   the `puppetcam.avatars` entry point.

## Sharing a PNG avatar

A PNG avatar needs no code (see [docs/png-avatars.md](docs/png-avatars.md)). To ship one with
puppetcam, add its folder to `src/puppetcam/pngtubers/`, check it with `puppetcam avatars --check`,
keep it small (a few hundred KB), and say in the PR that you drew it and license it under MIT.
The same rule as above: original characters only.

## Sharing a theme

Themes are plain TOML. Add yours to `src/puppetcam/themes/` with a short name, check it with
`puppetcam themes --check`, and include a screenshot in the PR. The tests render every built-in
theme automatically.

## The website

`site/` is the website (plain HTML, CSS and JS, three.js vendored in `site/vendor/`).
`site/js/sprout3d.js` is a port of `avatars/sprout3d.py`: keep the two in step when the model
changes. Preview it with:

```bash
python site/build.py && python -m http.server -d _site 8000
```

GitHub Actions publishes it to Pages on every push to `main` that touches it.

## Building the installers

CI builds them on every tag (`.github/workflows/installers.yml`). To build one locally
(on the OS you're targeting):

```bash
pip install -e . pyinstaller
python packaging/download_model.py     # bundles the face model inside the package
python packaging/make_icons.py         # renders the app icon from the avatar
pyinstaller --noconfirm packaging/puppetcam.spec
packaging/macos/build_dmg.sh           # macOS: dist/Puppetcam-<version>-macos-arm64.dmg
iscc packaging\windows\puppetcam.iss    # Windows: needs Inno Setup 6
```

The frozen app runs the CLI when given arguments, e.g.
`dist/Puppetcam.app/Contents/MacOS/puppetcam doctor`.

## Pull requests

- One topic per PR, with a short description of *why*.
- Add or update tests for logic changes.
- For performance PRs, include `puppetcam bench` numbers before and after.
- Run `ruff check .` and `pytest` before pushing; CI runs both on Linux, macOS and Windows.

## Code of conduct

Be kind, assume good faith, keep feedback about the code.
