"""Assemble the website into _site/: the files in site/ plus assets kept elsewhere in the repo.

    python site/build.py            # then: python -m http.server -d _site 8000

Mochi's pictures and the demo GIFs live where the app and the README use them;
copying them here at build time keeps one copy of each in git.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE, OUT = ROOT / "site", ROOT / "_site"

COPIES = {
    ROOT / "src" / "puppetcam" / "pngtubers" / "mochi": OUT / "assets" / "mochi",
    ROOT / "docs" / "demo.gif": OUT / "assets" / "demo.gif",
    ROOT / "docs" / "pngtuber.gif": OUT / "assets" / "pngtuber.gif",
    ROOT / "docs" / "social-preview.png": OUT / "assets" / "social-preview.png",
}


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SITE, OUT, ignore=shutil.ignore_patterns("build.py", "__pycache__", ".DS_Store"))
    for src, dst in COPIES.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("avatar.toml"))
        else:
            shutil.copy2(src, dst)
    (OUT / ".nojekyll").write_text("")  # serve files as they are
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
