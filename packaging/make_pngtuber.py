"""Draw Mochi, the example PNG avatar that ships with puppetcam (MIT, like the code).

    python packaging/make_pngtuber.py

Writes src/puppetcam/pngtubers/mochi/: layered pictures, two expressions and
avatar.toml. Drawn at 4x and scaled down, so the edges are smooth.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "src" / "puppetcam" / "pngtubers" / "mochi"
SIZE = 600
SS = 4  # supersampling

INK = (59, 47, 58, 255)
FUR = (255, 246, 236, 255)
FUR_SHADE = (242, 226, 214, 255)
EAR_IN = (247, 178, 183, 255)
BLUSH = (250, 150, 160, 150)
HOODIE = (127, 167, 217, 255)
HOODIE_SHADE = (104, 143, 196, 255)
MOUTH = (110, 45, 70, 255)
TONGUE = (238, 112, 135, 255)
WHITE = (255, 255, 255, 255)
ANGER = (226, 70, 80, 255)
OUTLINE = 7  # pixels at final size


def s(v: float) -> int:
    return round(v * SS)


def box(cx: float, cy: float, rx: float, ry: float) -> list[int]:
    return [s(cx - rx), s(cy - ry), s(cx + rx), s(cy + ry)]


def canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (SIZE * SS, SIZE * SS), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def save(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.resize((SIZE, SIZE), Image.LANCZOS).save(path, optimize=True)


def outlined_ellipse(d, cx, cy, rx, ry, fill, width=OUTLINE):
    d.ellipse(box(cx, cy, rx + width, ry + width), fill=INK)
    d.ellipse(box(cx, cy, rx, ry), fill=fill)


def outlined_polygon(d, pts, fill, width=OUTLINE):
    d.line([(s(x), s(y)) for x, y in [*pts, pts[0]]], fill=INK, width=s(width * 2), joint="curve")
    d.polygon([(s(x), s(y)) for x, y in pts], fill=fill)


def arc(d, cx, cy, rx, ry, start, end, width, fill=INK):
    d.arc(box(cx, cy, rx, ry), start, end, fill=fill, width=s(width))
    # round caps
    import math

    for a in (start, end):
        x = cx + rx * math.cos(math.radians(a))
        y = cy + ry * math.sin(math.radians(a))
        d.ellipse(box(x, y, width / 2, width / 2), fill=fill)


def body() -> Image.Image:
    img, d = canvas()
    outlined_ellipse(d, 300, 660, 215, 175, HOODIE)
    d.ellipse(box(300, 700, 170, 150), fill=HOODIE_SHADE)  # front pocket shade
    d.ellipse(box(300, 690, 185, 150), fill=HOODIE)
    for x in (262, 338):  # hood strings
        d.line([(s(x), s(505)), (s(x - 4 if x < 300 else x + 4), s(560))], fill=WHITE, width=s(6))
        d.ellipse(box(x - 4 if x < 300 else x + 4, 563, 6, 6), fill=WHITE)
    return img


def head(angry: bool = False) -> Image.Image:
    img, d = canvas()
    for side in (-1, 1):  # ears, behind the head
        outer = [(300 + side * 95, 200), (300 + side * 150, 95), (300 + side * 172, 250)]
        outlined_polygon(d, outer, FUR)
        inner = [(300 + side * 115, 205), (300 + side * 148, 130), (300 + side * 158, 235)]
        d.polygon([(s(x), s(y)) for x, y in inner], fill=EAR_IN)
    outlined_ellipse(d, 300, 310, 178, 152, FUR)
    d.ellipse(box(300, 330, 160, 128), fill=FUR_SHADE)
    d.ellipse(box(296, 318, 164, 136), fill=FUR)
    blush = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(blush)
    for x in (205, 395):
        bd.ellipse(box(x, 352, 32, 17), fill=BLUSH)
    img.alpha_composite(blush)
    if angry:  # anger mark, top right: four arcs bulging toward the middle
        import math

        cx, cy = 388, 222
        for dx, dy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            toward = math.degrees(math.atan2(-dy, -dx))
            arc(d, cx + dx * 19, cy + dy * 19, 13, 13, toward - 70, toward + 70, 7, ANGER)
    return img


def eyes(kind: str) -> Image.Image:
    img, d = canvas()
    for side in (-1, 1):
        cx, cy = 300 + side * 62, 300
        if kind == "open":
            d.ellipse(box(cx, cy, 21, 29), fill=INK)
            d.ellipse(box(cx - 7, cy - 11, 8, 9), fill=WHITE)
            d.ellipse(box(cx + 7, cy + 10, 3.5, 3.5), fill=WHITE)
        elif kind == "closed":
            arc(d, cx, cy - 6, 22, 16, 20, 160, 7)
        elif kind == "happy":
            arc(d, cx, cy + 8, 22, 20, 200, 340, 8)
        elif kind == "angry":
            d.ellipse(box(cx, cy + 4, 19, 22), fill=INK)
            d.ellipse(box(cx - 6, cy - 4, 6, 7), fill=WHITE)
            # brow slanting down toward the nose (the inner end is lower)
            inner, outer = (cx - side * 24, cy - 26), (cx + side * 26, cy - 44)
            d.line([(s(inner[0]), s(inner[1])), (s(outer[0]), s(outer[1]))], fill=INK, width=s(8))
            for x, y in (inner, outer):
                d.ellipse(box(x, y, 4, 4), fill=INK)
        elif kind == "angry_closed":
            arc(d, cx, cy - 2, 20, 12, 20, 160, 7)
            inner, outer = (cx - side * 24, cy - 26), (cx + side * 26, cy - 44)
            d.line([(s(inner[0]), s(inner[1])), (s(outer[0]), s(outer[1]))], fill=INK, width=s(8))
    return img


def mouth(kind: str) -> Image.Image:
    img, d = canvas()
    cx, cy = 300, 362
    if kind == "closed":  # a little cat "w"
        arc(d, cx - 13, cy, 13, 11, 10, 170, 6)
        arc(d, cx + 13, cy, 13, 11, 10, 170, 6)
    elif kind in ("half", "open"):
        h = 16 if kind == "half" else 30
        w = 22 if kind == "half" else 30
        d.ellipse(box(cx, cy + h * 0.5, w + 6, h + 6), fill=INK)
        d.ellipse(box(cx, cy + h * 0.5, w, h), fill=MOUTH)
        d.ellipse(box(cx, cy + h * 1.0, w * 0.6, h * 0.45), fill=TONGUE)
        d.ellipse(box(cx, cy + h * 0.5, w + 6, h + 6), outline=INK, width=s(6))
    elif kind == "smile":
        arc(d, cx, cy - 8, 30, 20, 20, 160, 7)
    elif kind == "grin":  # happy talking: a wide D
        d.chord(box(cx, cy - 8, 40, 40), 0, 180, fill=INK)
        d.chord(box(cx, cy - 8, 34, 34), 0, 180, fill=MOUTH)
        d.ellipse(box(cx, cy + 18, 18, 9), fill=TONGUE)
    elif kind == "frown":
        arc(d, cx, cy + 14, 22, 14, 200, 340, 7)
    return img


TOML = """\
# Mochi: the example PNG avatar of puppetcam. Drawn by packaging/make_pngtuber.py (MIT).
# Copy the folder to start your own: every picture is a layer you can repaint.

name = "Mochi"
size = 0.95
pivot = [0.5, 0.72]   # the head tilts around the neck

[[layers]]
image = "body.png"
follow = "body"

[[layers]]
image = "head.png"

[[layers]]
image = "eyes.png"
blink = "eyes_closed.png"
depth = 1.4

[[layers]]
image = "mouth.png"
talk_half = "mouth_half.png"
talk = "mouth_open.png"
depth = 1.4

[motion]
turn = 0.06
bounce = 0.05

[background]
top = "#2B3A55"
bottom = "#5B7FA6"

[states.happy]
key = "ctrl+alt+1"

[states.angry]
key = "ctrl+alt+2"
"""


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    save(body(), OUT / "body.png")
    save(head(), OUT / "head.png")
    save(eyes("open"), OUT / "eyes.png")
    save(eyes("closed"), OUT / "eyes_closed.png")
    save(mouth("closed"), OUT / "mouth.png")
    save(mouth("half"), OUT / "mouth_half.png")
    save(mouth("open"), OUT / "mouth_open.png")
    happy = OUT / "states" / "happy"
    save(eyes("happy"), happy / "eyes.png")
    save(eyes("happy"), happy / "eyes_closed.png")
    save(mouth("smile"), happy / "mouth.png")
    save(mouth("grin"), happy / "mouth_half.png")
    save(mouth("grin"), happy / "mouth_open.png")
    angry = OUT / "states" / "angry"
    save(head(angry=True), angry / "head.png")
    save(eyes("angry"), angry / "eyes.png")
    save(eyes("angry_closed"), angry / "eyes_closed.png")
    save(mouth("frown"), angry / "mouth.png")
    (OUT / "avatar.toml").write_text(TOML, encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
