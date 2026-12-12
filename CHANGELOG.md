# Changelog

## Unreleased

- **One puppetcam window:** **Open puppetcam…** and launching puppetcam again bring the open
  window back to the front (restoring it if minimized) instead of opening another one (Windows;
  on macOS and Linux a new window still opens).
- **No more avatar following itself:** with no webcam connected, the only camera Windows lists
  can be OBS Virtual Camera, puppetcam's own output. puppetcam now notices it in about two
  seconds and stops with a clear message, instead of tracking its own avatar.

## 0.4.0

**The puppetcam window, and a website.**

- **The puppetcam window:** a control panel with a live preview, an avatar gallery with
  thumbnails, expressions, stream options, camera and microphone settings (with a live level meter
  for the mouth threshold), and app settings. Opens on first launch, from **Open puppetcam…** in
  the icon's menu, or with `puppetcam app`; launching puppetcam again while it runs opens it too.
  Served on `127.0.0.1` only, with a random key and a Host check.
- **Website** at https://cesaredavidepace.github.io/puppetcam/, with the 3D avatar following
  your mouse (the same model, ported to three.js) and Mochi talking with your microphone, in the
  page only. Published from `site/` by GitHub Actions.
- **Support on Ko-fi:** links in the README, the website, the window and the tray menu, and a
  Sponsor button on GitHub.

## 0.3.0

**PNGtuber mode: a lightweight avatar for streams too.**

- **PNG avatars, no code:** a folder with `idle.png` and `talk.png` is an avatar
  (`puppetcam --avatar my-folder`). An `avatar.toml` adds layers that turn and tilt with your head
  with parallax depth, blink and half-open-mouth pictures, motion settings (turn, nod, tilt,
  breathing, a hop when you start talking) and a background. `puppetcam avatars --new FOLDER`
  writes a working one to paint over, `puppetcam avatars --check FOLDER` validates it.
  Reference: [docs/png-avatars.md](docs/png-avatars.md).
- **Mochi**, an example layered PNG avatar with two expressions, ships with puppetcam
  (`--avatar mochi`).
- **No-webcam mode:** `--no-webcam` (setting `webcam = false`) runs without the camera and
  without MediaPipe: the microphone moves the mouth, the avatar blinks and sways on its own.
- **OBS browser source:** `--browser-source` serves the avatar with a transparent background at
  `http://127.0.0.1:8765/` (localhost only). Frames are made transparent and encoded only while
  OBS shows the source. Works with every built-in avatar, 3D included.
- **Chroma backgrounds:** `--background green` (or `magenta`, or `#RRGGBB`) replaces the
  avatar's background with one color, for OBS's Chroma Key filter.
- **Expressions:** `states/NAME/` folders in a PNG avatar, switched with global hotkeys
  (`[states.NAME] key = "ctrl+alt+1"`, matched by physical key, so option+1 works on a Mac), the
  tray's **Expression** menu, or `1`-`9` in the preview window. `--no-hotkeys` turns them off.
- **Microphone options:** `puppetcam mics` lists microphones; `--mic-device` picks one and
  `--mic-threshold-db` ignores background noise. The preview window shows the live level.
- **Typing no longer opens the mouth:** the microphone level counts only the voice band, and a
  sound must last 60 ms before the mouth opens (a key click is over in 10-30 ms). The default
  threshold goes from -48 to -42 dB: the mouth opened all the way too easily.
- Tray: new **Avatar** and **Expression** menus, **Use the webcam** and **OBS browser source**.
- `puppetcam doctor` checks the avatar, skips the camera checks without the webcam (the microphone
  becomes required) and checks the browser source port.
- New dependency on macOS and Windows: `pynput` (global hotkeys; pure Python). On Linux it's
  optional, `pip install "puppetcam[hotkeys]"`, because it compiles `evdev`.
- **3D avatar (experimental):** `sprout3d` (cartoon) and `sprout3d-soft`, the default avatar as a
  real 3D model rendered with OpenGL. Same themes (colors, head shape, eyes, sprout, glasses).
  Install with `pip install "puppetcam[3d]"`, then `puppetcam --avatar sprout3d`.
- `puppetcam bench` takes several avatars (`--avatar sprout sprout3d sprout3d-soft`) and starts
  with a line describing the machine, so results can be pasted as is.
- New issue form to share 3D benchmark results.

## 0.2.1

Fixes from the first Linux report ([#1](https://github.com/cesaredavidepace/puppetcam/issues/1)),
and Linux without the fiddly parts.

- **Up/down head movement is no longer reversed.** MediaPipe's head pitch is positive when the chin
  goes down; the avatar's is positive when you look up. This affected every OS. If you saved
  `invert_pitch = true` as a workaround, remove it: `puppetcam --no-invert-pitch --save`.
- **`puppetcam setup` (Linux):** one command, one password prompt. Installs `v4l2loopback` if it's
  missing (apt-based distros; others get the exact command), keeps the virtual camera after reboots
  and adds Puppetcam to the applications menu. `--dry-run` shows the root commands.
- Linux: Qt dialogs of the preview window show their text again. Some OpenCV wheels (4.13, 5.0)
  ship Qt without fonts; puppetcam now points Qt at the system fonts. The preview window also
  drops Qt's toolbar and status bar.
- Closing the preview window with its close button quits, like `q` (on Linux, Qt reopened it).
- The tray app is installed on Linux too (no more `[tray]` extra); when the virtual camera is
  missing, its first menu line offers to set it up.
- `puppetcam doctor` warns when the Linux virtual camera won't survive a reboot.

## 0.2.0

No terminal needed.

- **Menu bar app (macOS) and tray app (Windows):** turn the avatar camera on and off, pick the
  theme, sensitivity and camera, show or hide the AVATAR badge, recalibrate, switch to away mode,
  and start at login. Start it with `puppetcam tray` (or `puppetcam-tray`); on Linux it needs
  `pip install "puppetcam[tray]"`.
- **Saved settings:** theme, camera, sensitivity, badge, size and the other run options live in
  `settings.toml` in your user config folder. Flags still override it; add `--save` to keep them
  (`puppetcam --theme winter --sensitivity 2 --save`). `puppetcam settings` shows the file,
  `--edit` opens it, `--reset` removes it. The tray reads and writes the same file.
- **Installers:** `Puppetcam-0.2.0-macos-arm64.dmg` and `Puppetcam-0.2.0-windows-setup.exe`,
  built by CI on every release, with the face model included: no download on first run.
  The Windows installer needs no admin rights and can add the app to startup.
- Boolean flags now have both forms, so they can override a saved setting: `--badge`/`--no-badge`,
  `--mic`/`--no-mic`, `--gpu`/`--no-gpu`, `--invert-yaw`/`--no-invert-yaw` and so on.
- `puppetcam doctor` shows where the settings file is and uses the saved camera.

## 0.1.1

- Eyes no longer shrink when you turn your head: MediaPipe reads the far eye as half closed
  (blink score up to ~0.25) while it's open, so small blink scores are now ignored.
- Gentler 3D narrowing of the far eye (25% at full turn, was 40%).
- Windows 11: when Smart App Control blocks MediaPipe (`WinError 4551`), puppetcam explains how
  to fix it instead of crashing with a traceback.
- `puppetcam doctor` now actually loads the face tracker, so it catches that block too.
- Windows with Python 3.11/3.12: installs MediaPipe 0.10.21, which Smart App Control allows
  (tested on Windows 11 with Smart App Control on). Newer MediaPipe is still used elsewhere.

## 0.1.0

First public release.

- Cartoon avatar driven by your webcam (head, eyes, brows, mouth), exposed as a virtual camera:
  works in Google Meet, Microsoft Teams, Zoom and anything else that takes a webcam.
- Runs on CPU, 100% locally. The only network access is a one-time download of the face model.
- Away mode: the avatar keeps blinking, breathing and lip-syncing to your microphone.
- Themes in TOML: colors, proportions, accessories, background.
- Small head and face movements are exaggerated by default (`--sensitivity`, default 1.5).
- `puppetcam doctor` to check your setup in one command.
- Avatars as Python plugins.
