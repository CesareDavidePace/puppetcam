"""OBS Browser Source: the avatar with a transparent background, for streams.

A virtual camera has no alpha channel, so on a stream the avatar would sit in
a rectangle. OBS's Browser Source has one: this serves a tiny page on
``http://127.0.0.1:PORT/`` that shows the avatar as transparent PNG frames.

Only listens on localhost. Costs nothing until OBS (or a browser) opens the
page: frames are made transparent and encoded only while someone watches, and
encoding runs in the server's thread, not in the render loop.
"""

from __future__ import annotations

import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

log = logging.getLogger(__name__)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>puppetcam</title>
<style>
html, body { margin: 0; height: 100%; background: transparent; overflow: hidden; }
canvas { width: 100%; height: 100%; object-fit: contain; display: block; }
</style></head>
<body><canvas id="c" width="{width}" height="{height}"></canvas>
<script>
// Long polling: /frame waits until the next frame, so this runs at the avatar's frame rate.
const canvas = document.getElementById("c"), ctx = canvas.getContext("2d");
let seq = 0;
async function loop() {
  for (;;) {
    try {
      const r = await fetch("/frame?after=" + seq, {cache: "no-store"});
      if (r.status === 200) {
        seq = Number(r.headers.get("X-Frame")) || seq + 1;
        const left = Number(r.headers.get("X-Left")) || 0, top = Number(r.headers.get("X-Top")) || 0;
        const img = await createImageBitmap(await r.blob());  // just the visible part
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, left, top);
        img.close();
      } else if (r.status !== 204) {
        await new Promise(ok => setTimeout(ok, 1000));
      }
    } catch (e) {  // puppetcam restarting: keep trying
      await new Promise(ok => setTimeout(ok, 1000));
    }
  }
}
loop();
</script></body></html>
"""

WATCHING_S = 2.0  # a viewer that asked for a frame this recently is still watching


def encode_png(premultiplied_bgra: np.ndarray) -> tuple[bytes, int, int]:
    """The visible part of a frame as a straight-alpha PNG, and where it goes (left, top)."""
    from .avatars.png import unpremultiply

    alpha = premultiplied_bgra[..., 3]
    rows, cols = np.flatnonzero(alpha.any(axis=1)), np.flatnonzero(alpha.any(axis=0))
    if len(rows) == 0:  # nothing visible: one transparent pixel
        return encode_png(np.zeros((1, 1, 4), np.uint8))[0], 0, 0
    top, left = int(rows[0]), int(cols[0])
    crop = premultiplied_bgra[top : rows[-1] + 1, left : cols[-1] + 1]
    ok, buf = cv2.imencode(".png", unpremultiply(crop), [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return buf.tobytes(), left, top


class BrowserSource:
    def __init__(self, width: int, height: int, port: int = 8765, host: str = "127.0.0.1") -> None:
        self.width, self.height = width, height
        self._cond = threading.Condition()
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._png: tuple[int, bytes, int, int] | None = None  # (seq, png, left, top), for all viewers
        self._last_request = float("-inf")
        source = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # quiet: OBS polls 30 times a second
                log.debug("browser source: " + fmt, *args)

            def do_GET(self):  # noqa: N802 - http.server's naming
                path, _, query = self.path.partition("?")
                if path == "/":
                    body = PAGE.replace("{width}", str(source.width)).replace(
                        "{height}", str(source.height)).encode()
                    self._send(200, "text/html; charset=utf-8", body)
                elif path == "/frame":
                    after = 0
                    for part in query.split("&"):
                        if part.startswith("after="):
                            after = int(part[6:]) if part[6:].isdigit() else 0
                    got = source.next_png(after)
                    if got is None:
                        self._send(204, "text/plain", b"")
                    else:
                        seq, png, left, top = got
                        self._send(200, "image/png", png,
                                   {"X-Frame": str(seq), "X-Left": str(left), "X-Top": str(top)})
                else:
                    self._send(404, "text/plain", b"not found")

            def _send(self, code, ctype, body, headers=None):
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Expose-Headers", "X-Frame, X-Left, X-Top")
                    for k, v in (headers or {}).items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        try:
            self.server = ThreadingHTTPServer((host, port), Handler)
        except OSError as exc:
            raise RuntimeError(f"OBS browser source: port {port} is busy ({exc.strerror}). "
                               "Pick another with --browser-port") from None
        self.server.daemon_threads = True
        self.url = f"http://{host}:{self.server.server_address[1]}/"
        self._thread = threading.Thread(target=self.server.serve_forever, name="puppetcam-browser",
                                        daemon=True)
        self._thread.start()
        log.info("OBS browser source: %s  (Sources > + > Browser, size %dx%d)", self.url, width, height)

    def watched(self) -> bool:
        """True while a viewer is polling: only then is it worth making transparent frames."""
        return time.monotonic() - self._last_request < WATCHING_S

    def publish(self, premultiplied_bgra: np.ndarray) -> None:
        """Called by the render loop: keeps a copy, encoding happens when a viewer asks."""
        with self._cond:
            self._frame = premultiplied_bgra.copy()
            self._seq += 1
            self._cond.notify_all()

    def next_png(self, after: int, timeout: float = 1.0) -> tuple[int, bytes, int, int] | None:
        """The first frame newer than ``after`` (seq, png, left, top), waiting up to ``timeout``."""
        self._last_request = time.monotonic()
        with self._cond:
            if after > self._seq:
                after = 0  # the viewer was watching a previous run: start over
            if not self._cond.wait_for(lambda: self._seq > after and self._frame is not None, timeout):
                return None  # no new frame yet: the page asks again
            seq, frame = self._seq, self._frame
            cached = self._png
        if cached is not None and cached[0] == seq:
            return cached
        encoded = (seq, *encode_png(frame))
        with self._cond:
            if self._png is None or self._png[0] < seq:
                self._png = encoded
        return encoded

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
