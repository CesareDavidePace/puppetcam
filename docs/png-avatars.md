# PNG avatars: reference

A PNG avatar is a folder of pictures, with an optional `avatar.toml`. No code.
`puppetcam avatars --new my-avatar` writes a working one, with every option in comments.

```bash
puppetcam --avatar path/to/my-avatar        # use it (add --save to keep it)
puppetcam avatars --check path/to/my-avatar # load every picture and report problems
puppetcam demo clip.mp4 --avatar path/to/my-avatar   # a 10-second clip, no webcam
```

## Pictures

- PNG with transparency works best. JPEG and other formats load too (opaque).
- **Every picture of an avatar has the same size**, the size of the whole drawing ("canvas"),
  even a small layer like the mouth: the empty part is transparent. This is how most drawing apps
  export layers, and it keeps everything lined up. puppetcam crops the empty part away on load,
  so it costs nothing.
- A drawing cut by the bottom edge of the canvas (a body, shoulders) is continued below it,
  so hops and nods never show where it ends.
- Any resolution: pictures are scaled once at start to fit the video. 600 to 1500 pixels high is
  plenty.

## The smallest avatar

```
my-avatar/
  idle.png          mouth closed, eyes open     (required)
  talk.png          mouth open
  blink.png         eyes closed                 (optional)
  blink_talk.png    eyes closed, mouth open     (optional)
  talk_half.png     mouth half open             (optional)
```

No `avatar.toml` needed. The whole picture moves a little with your head (or on its own without
the webcam) and hops when you start talking.

## avatar.toml

Every key is optional.

```toml
name = "My avatar"
size = 0.9              # avatar height / video height (0.1 to 2)
anchor = "bottom"       # "bottom": sits on the bottom edge. "center": in the middle
pivot = [0.5, 0.62]     # where the head tilts around: fractions of the canvas (x, y)
```

### Layers

Instead of whole pictures, layers drawn in order, bottom first:

```toml
[[layers]]
image = "body.png"
follow = "body"          # stays put, rises with breathing; "head" (default) turns and tilts

[[layers]]
image = "head.png"

[[layers]]
image = "eyes.png"
blink = "eyes_closed.png"
depth = 1.4              # slides further than the head when you turn: looks like 3D

[[layers]]
image = "mouth.png"
talk_half = "mouth_half.png"
talk = "mouth_open.png"
depth = 1.4
```

Each layer can have the same five pictures as the small avatar: `image` (required), `talk`,
`talk_half`, `blink`, `blink_talk`. Which one shows:

| You are | Picture (the first one the layer has) |
| --- | --- |
| quiet, eyes open | `image` |
| talking | `talk_half` while the mouth is a bit open, then `talk`; or just `talk` |
| blinking | `blink` |
| talking and blinking | `blink_talk`, else the talking one, else `blink` |

`depth`: how far the layer slides when you turn or nod. Defaults: 1 for head layers, 0.3 for body
layers. Use more than 1 for features on the front of the face, less for things behind the head
(hair at the back, ears), even negative to slide the other way.

### Motion

```toml
[motion]
turn = 0.05             # sideways shift at a full head turn, fraction of the avatar height
nod = 0.03              # up/down shift at a full nod
tilt = 1.0              # how much of your head tilt it copies (0 = none, 2 = double)
breath = 0.008          # idle rise and fall
bounce = 0.04           # hop when you start talking (0 = off)
talk_threshold = 0.18   # mouth openness that counts as talking (0 to 1)
blink_threshold = 0.4   # eye openness below this shows the blink pictures
```

Without the webcam, `talk_threshold` applies to the microphone level. If noise opens the mouth,
raise it, or raise `--mic-threshold-db` (that one applies to every avatar).

### Background

What's behind the avatar in the virtual camera and the preview. The OBS browser source is always
transparent, and `--background green` (or any color) overrides this for a chroma key.

```toml
[background]
top = "#24344A"          # a vertical gradient (the default)
bottom = "#3A5C78"
# color = "#00FF00"      # or one color
# image = "room.jpg"     # or a picture, relative to the folder, cropped to fill
```

### Expressions

An expression is a subfolder of `states/` with the pictures it changes, under the same file
names. Everything else comes from the main folder, so "happy" can change just the eyes:

```
my-avatar/
  eyes.png
  mouth.png
  ...
  states/
    happy/
      eyes.png
    angry/
      eyes.png
      mouth.png
```

Every folder in `states/` is an expression; it shows in the tray menu (**Expression**), and in
the preview window as `1`, `2`... in alphabetical order (`0` = normal). To give one a global hotkey:

```toml
[states.happy]
key = "ctrl+alt+1"
```

Hotkeys: any of `ctrl`, `alt` (option on a Mac), `shift`, `cmd` (the Windows/Super key), then a
letter, a digit or `f1` to `f24`. Pressing it turns the expression on, pressing it again goes back
to normal. They work while another app has the focus. On macOS they need permission in System
Settings → Privacy & Security → Accessibility (and Input Monitoring); on Linux they need an X11
session (not Wayland, yet) and `pip install "puppetcam[hotkeys]"`. Stream decks that send `f13`-`f24` work well, since no app uses those.

## Tips

- Draw at the final proportions: the avatar is scaled as a whole, never stretched.
- For the hop to look right, leave some empty canvas above the head.
- Small eyes and mouth layers with `depth` 1.3-1.5 give a lot of life for little work.
- Check with `--no-webcam` too: that's how most PNGtubers use it.

The example avatar, [Mochi](../src/puppetcam/pngtubers/mochi), uses layers, two expressions and
hotkeys. Its pictures are drawn by [`packaging/make_pngtuber.py`](../packaging/make_pngtuber.py).
