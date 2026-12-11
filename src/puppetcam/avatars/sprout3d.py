"""Sprout 3D (experimental): the default avatar as a real 3D model.

Same contract as every avatar: ``AvatarParams`` in, BGR frame out. Same theme
files too: colors, head shape, eye size, the sprout and glasses carry over
(beanie and headphones are 2D-only for now).

Rendered offscreen with OpenGL through ``moderngl`` (``pip install
"puppetcam[3d]"``). Any GPU, integrated ones included, is plenty; without one,
Mesa's software renderer works too but costs tens of milliseconds per frame.
Measure it with ``puppetcam bench --avatar sprout3d``.

Two looks, two avatar names:
  sprout3d       cel shading with two tones from the theme and an ink outline
  sprout3d-soft  wrapped diffuse light, specular, rim light and soft shadows
"""

from __future__ import annotations

import logging
import math
import sys

import numpy as np

from ..params import AvatarParams
from ..themes import Theme
from .base import BGR, Avatar, solid
from .sprout import SproutAvatar, draw_badge

log = logging.getLogger(__name__)


def create_context():
    """A headless OpenGL 3.3+ context, or RuntimeError with what to do instead."""
    try:
        import moderngl
    except ImportError as exc:
        raise RuntimeError('The 3D avatar needs moderngl: pip install "puppetcam[3d]" '
                           "(or use the 2D avatar: --avatar sprout)") from exc
    # Linux: EGL works without a display (servers, CI); X11/GLX is the fallback.
    backends = ["egl", None] if sys.platform.startswith("linux") else [None]
    errors = []
    for backend in backends:
        try:
            kwargs = {"backend": backend} if backend else {}
            return moderngl.create_standalone_context(require=330, **kwargs)
        except Exception as exc:  # each backend fails in its own way
            errors.append(f"{backend or 'default'}: {exc}")
    raise RuntimeError("The 3D avatar could not create an OpenGL 3.3 context ("
                       + "; ".join(errors) + "). Use the 2D avatar: --avatar sprout")


def is_software(renderer: str) -> bool:
    r = renderer.lower()
    return any(k in r for k in ("llvmpipe", "softpipe", "swiftshader", "software", "basic render"))


# ---------------------------------------------------------------- math utils


def _rx(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]], np.float32)


def _ry(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]], np.float32)


def _rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], np.float32)


def _t(x, y, z):
    m = np.eye(4, dtype=np.float32)
    m[:3, 3] = (x, y, z)
    return m


def _s(x, y, z):
    return np.diag([x, y, z, 1.0]).astype(np.float32)


def _align_z(n):
    """Rotation taking +Z to the unit vector n (keeps 'up' as up as possible)."""
    z = n / np.linalg.norm(n)
    x = np.cross([0.0, 1.0, 0.0], z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    m = np.eye(4, dtype=np.float32)
    m[:3, 0], m[:3, 1], m[:3, 2] = x, y, z
    return m


def _perspective(fovy, aspect, near, far):
    f = 1.0 / math.tan(fovy / 2)
    return np.array([[f / aspect, 0, 0, 0], [0, f, 0, 0],
                     [0, 0, (far + near) / (near - far), 2 * far * near / (near - far)],
                     [0, 0, -1, 0]], np.float32)


def _look_at(eye, target):
    eye, target = np.asarray(eye, np.float32), np.asarray(target, np.float32)
    f = target - eye
    f /= np.linalg.norm(f)
    r = np.cross(f, [0, 1, 0])
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    m = np.eye(4, dtype=np.float32)
    m[0, :3], m[1, :3], m[2, :3] = r, u, -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


# ---------------------------------------------------------------- meshes


def _grid_mesh(pos):
    """pos: (nv+1, nu, 3) wrapping in u. Returns interleaved pos+normal, indices."""
    nv1, nu, _ = pos.shape
    idx = []
    for i in range(nv1 - 1):
        for j in range(nu):
            a, b = i * nu + j, i * nu + (j + 1) % nu
            c, d = a + nu, b + nu
            idx += [a, c, b, b, c, d]
    idx = np.array(idx, np.int32).reshape(-1, 3)
    p = pos.reshape(-1, 3)
    fn = np.cross(p[idx[:, 1]] - p[idx[:, 0]], p[idx[:, 2]] - p[idx[:, 0]])
    n = np.zeros_like(p)
    for k in range(3):
        np.add.at(n, idx[:, k], fn)
    # Poles: every vertex of the pole row is the same point -> share the normal.
    for row in (0, nv1 - 1):
        sl = slice(row * nu, (row + 1) * nu)
        n[sl] = n[sl].sum(axis=0)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    return np.hstack([p, n]).astype(np.float32), idx.ravel()


def superellipsoid(p=2.0, nu=96, nv=64, leaf=False):
    u = np.linspace(0, 2 * math.pi, nu, endpoint=False)
    v = np.linspace(0, math.pi, nv + 1)
    vv, uu = np.meshgrid(v, u, indexing="ij")
    d = np.stack([np.sin(vv) * np.sin(uu), np.cos(vv), np.sin(vv) * np.cos(uu)], axis=-1)
    pos = np.sign(d) * np.abs(d) ** (2.0 / p)
    if leaf:  # pointed tips along x: a lens / leaf outline
        pos[..., 2] *= np.sqrt(np.clip(1 - pos[..., 0] ** 2, 0, 1))
        pos[..., 1] *= np.sqrt(np.clip(1 - pos[..., 0] ** 2, 0, 1))
    return _grid_mesh(pos)


def cylinder(nu=40, nv=8):
    u = np.linspace(0, 2 * math.pi, nu, endpoint=False)
    v = np.linspace(-1, 1, nv + 1)
    vv, uu = np.meshgrid(v, u, indexing="ij")
    pos = np.stack([np.sin(uu), vv, np.cos(uu)], axis=-1)
    return _grid_mesh(pos)


def torus(r=0.12, nu=64, nv=16):
    u = np.linspace(0, 2 * math.pi, nu, endpoint=False)
    v = np.linspace(0, 2 * math.pi, nv + 1)
    vv, uu = np.meshgrid(v, u, indexing="ij")
    pos = np.stack([(1 + r * np.cos(vv)) * np.cos(uu), (1 + r * np.cos(vv)) * np.sin(uu),
                    r * np.sin(vv)], axis=-1)
    return _grid_mesh(pos)


# ---------------------------------------------------------------- shaders

VS = """
#version 330
uniform mat4 model;
uniform mat4 view_proj;
uniform float bend;      // y += bend * x^2 in local space (smiles, lids, brows)
uniform float inflate;   // push along normal (outline hull)
in vec3 in_pos;
in vec3 in_normal;
out vec3 v_n;
out vec3 v_w;
void main() {
    vec3 p = in_pos;
    vec3 n = in_normal;
    p.y += bend * p.x * p.x;
    n = normalize(vec3(n.x - 2.0 * bend * p.x * n.y, n.y, n.z));
    mat3 nm = transpose(inverse(mat3(model)));
    vec3 wn = normalize(nm * n);
    vec4 w = model * vec4(p, 1.0);
    w.xyz += wn * inflate;
    v_n = wn;
    v_w = w.xyz;
    gl_Position = view_proj * w;
}
"""

FS = """
#version 330
uniform vec3 base;
uniform vec3 shade;
uniform vec3 rim_col;
uniform vec3 eye_pos;
uniform int style;       // 0 toon, 1 soft, 2 flat ink (outline)
uniform float spec;
uniform vec4 ao_sphere;  // xyz center, w radius (0 = off)
in vec3 v_n;
in vec3 v_w;
out vec4 color;
void main() {
    vec3 N = normalize(v_n);
    if (!gl_FrontFacing) N = -N;
    vec3 V = normalize(eye_pos - v_w);
    vec3 L = normalize(vec3(-0.45, 0.65, 0.65));
    float ndl = dot(N, L);
    float ao = 1.0;
    if (ao_sphere.w > 0.0) {
        float d = length(v_w - ao_sphere.xyz) - ao_sphere.w;
        ao = mix(0.55, 1.0, smoothstep(0.0, 0.55, d));
    }
    vec3 c;
    if (style == 2) {
        c = base;
    } else if (style == 0) {
        float lit = smoothstep(0.02, 0.07, ndl * ao - (1.0 - ao) * 0.4);
        c = mix(shade, base, lit);
        float h = pow(max(dot(N, normalize(L + V)), 0.0), 60.0);
        c += step(0.5, h) * spec * 0.6;
        float rim = 1.0 - max(dot(N, V), 0.0);
        c = mix(c, rim_col, step(0.62, rim) * step(0.0, -ndl + 0.6) * 0.35);
    } else {
        float wrap = clamp((ndl + 0.35) / 1.35, 0.0, 1.0);
        vec3 diff = mix(shade, base, wrap);
        vec3 amb = mix(vec3(0.55, 0.5, 0.55), vec3(1.0, 1.0, 1.05), N.y * 0.5 + 0.5);
        c = diff * (0.62 + 0.38 * amb) * ao;
        float h = pow(max(dot(N, normalize(L + V)), 0.0), 40.0);
        c += h * spec;
        float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0);
        c += rim_col * rim * 0.35;
    }
    color = vec4(clamp(c, 0.0, 1.0), 1.0);
}
"""


class Sprout3DAvatar(Avatar):
    name = "sprout3d"
    style = "toon"
    supports_alpha = True

    def __init__(self, width: int, height: int, badge: bool = True, theme: Theme | None = None) -> None:
        super().__init__(width, height, badge, theme)
        self.c = self.theme.colors
        self.s = self.theme.shape
        self.acc = set(self.theme.accessories)
        self._bg = SproutAvatar(width, height, badge=False, theme=self.theme)._bg
        self._leaf_world = 0.0
        self._leaf_vel = 0.0

        self.depth = 0.86
        self.ctx = None  # created on the first frame, in the thread that renders
        self.renderer = ""
        create_context().release()  # fail now, with a clear message, if 3D can't work here

    def _init_gl(self) -> None:
        import moderngl

        self.ctx = create_context()
        self.renderer = self.ctx.info.get("GL_RENDERER", "?")
        if is_software(self.renderer):
            self.renderer += "  (software: no GPU in use, expect tens of ms per frame)"
            log.warning("3D avatar: no GPU, OpenGL runs on the CPU (%s). The 2D avatar is far lighter.",
                        self.renderer)
        else:
            log.debug("3D avatar: OpenGL renderer %s", self.renderer)
        with self.ctx:
            self.ctx.enable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
            self.prog = self.ctx.program(vertex_shader=VS, fragment_shader=FS)
            samples, size = 4, (self.width, self.height)
            self.fbo_ms = self.ctx.framebuffer(
                self.ctx.renderbuffer(size, 4, samples=samples),
                self.ctx.depth_renderbuffer(size, samples=samples))
            self.fbo = self.ctx.framebuffer(self.ctx.renderbuffer(size, 4))

            self.meshes = {}
            for name, (vb, ib) in {
                "head": superellipsoid(self.s["head_roundness"]),
                "sphere": superellipsoid(2.0, 48, 32),
                "leaf": superellipsoid(2.0, 48, 24, leaf=True),
                "cyl": cylinder(),
                "torus": torus(),
            }.items():
                vao = self.ctx.vertex_array(
                    self.prog, [(self.ctx.buffer(vb.tobytes()), "3f 3f", "in_pos", "in_normal")],
                    self.ctx.buffer(ib.astype(np.int32).tobytes()))
                self.meshes[name] = vao

            self.eye = np.array([0.0, 0.35, 9.0], np.float32)
            aspect = self.width / self.height
            self.view_proj = (_perspective(math.radians(20.5), aspect, 1.0, 30.0)
                              @ _look_at(self.eye, (0, 0.03, 0)))
            self.prog["view_proj"].write(self.view_proj.T.copy().tobytes())
            self.prog["eye_pos"].value = tuple(self.eye)

    # ------------------------------------------------------------ helpers
    def _rgb(self, key, k=1.0):
        b, g, r = self.c[key]
        return (min(r * k / 255, 1), min(g * k / 255, 1), min(b * k / 255, 1))

    def _shade_of(self, rgb, key=None):
        if key and key in self.c:
            return self._rgb(key)
        # cool, slightly saturated shadow: reads better than plain darkening
        r, g, b = rgb
        return (r * 0.72, g * 0.70, b * 0.82)

    def _draw(self, mesh, model, color, shade=None, spec=0.15, bend=0.0, outline=0.0, ao=None, rim=True):
        p = self.prog
        p["model"].write(model.T.copy().tobytes())
        p["bend"].value = bend
        p["ao_sphere"].value = ao if ao is not None else (0, 0, 0, 0)
        if outline > 0 and self.style == "toon":
            self.ctx.cull_face = "front"
            p["inflate"].value = outline
            p["style"].value = 2
            ink = tuple(v * 0.28 for v in color)
            p["base"].value = ink
            self.meshes[mesh].render()
            self.ctx.cull_face = "back"
        p["inflate"].value = 0.0
        p["style"].value = 0 if self.style == "toon" else 1
        p["base"].value = color
        p["shade"].value = shade or self._shade_of(color)
        p["spec"].value = spec
        halo = self._rgb("halo")
        p["rim_col"].value = halo if rim else (0, 0, 0)
        self.meshes[mesh].render()

    def _surface(self, x, y):
        """Point and normal on the front of the head superellipsoid (local head units)."""
        pw, a, d = self.s["head_roundness"], self.s["head_aspect"], self.depth
        q = 1 - abs(x) ** pw - abs(y / a) ** pw
        z = d * max(q, 1e-4) ** (1 / pw)
        g = np.array([np.sign(x) * abs(x) ** (pw - 1), np.sign(y) * abs(y / a) ** (pw - 1) / a,
                      (z / d) ** (pw - 1) / d])
        return np.array([x, y, z], np.float32), g / np.linalg.norm(g)

    def _on_face(self, head_m, x, y, lift=0.0, tilt=0.0):
        p, n = self._surface(x, y)
        return head_m @ _t(*(p + n * lift)) @ _align_z(n) @ _rz(tilt)

    def _update_leaf(self, head_angle, dt):
        dt = min(max(dt, 0.0), 0.05)
        k, c = 90.0, 9.0
        for _ in range(2):
            h = dt / 2.0
            acc = k * (head_angle - self._leaf_world) - c * self._leaf_vel
            self._leaf_vel += acc * h
            self._leaf_world += self._leaf_vel * h
        return float(np.clip(self._leaf_world - head_angle, -0.9, 0.9))

    # ------------------------------------------------------------ render
    def render(self, p: AvatarParams, dt: float) -> np.ndarray:
        out = self.compose(self._render_premultiplied(p, dt))
        if self.badge:
            draw_badge(out)
        return out

    def render_rgba(self, p: AvatarParams, dt: float) -> np.ndarray:
        out = self._render_premultiplied(p, dt)  # a fresh array every frame
        if self.badge:
            draw_badge(out)
        return out

    def backdrop(self) -> np.ndarray:
        return self._bg

    def set_background(self, color: BGR) -> None:
        self._bg = solid(self.width, self.height, color)

    def _render_premultiplied(self, p: AvatarParams, dt: float) -> np.ndarray:
        if self.ctx is None:
            self._init_gl()
        with self.ctx:  # current in this thread (matters with several avatars, or a new thread)
            return self._render(p, dt)

    def close(self) -> None:
        if self.ctx is not None:
            self.ctx.release()
            self.ctx = None

    def _render(self, p: AvatarParams, dt: float) -> np.ndarray:
        s = self.s
        a = s["head_aspect"]
        ink = 0.022

        self.fbo_ms.use()
        self.ctx.clear(0, 0, 0, 0)

        yaw, pitch, roll = p.yaw * math.radians(35), -p.pitch * math.radians(18), -p.roll
        breath = p.breath * 0.025

        body = _t(0, breath, 0) @ _rz(roll * 0.25) @ _ry(yaw * 0.18)
        pivot = 0.95
        head = _t(0, breath * 0.5 - pivot, 0) @ _rz(roll) @ _rx(pitch) @ _ry(yaw) @ _t(0, pivot, 0)
        head_center = (head @ np.array([0, 0, 0, 1.0]))[:3]
        ao = (*head_center, 0.95)

        skin, skin_sh = self._rgb("skin"), self._rgb("skin_shade")
        bw = s["body_width"]

        # Body, neck
        sweater = self._rgb("sweater")
        self._draw("sphere", body @ _t(0, -1.80, -0.15) @ _s(1.30 * bw, 0.80, 0.80), sweater,
                   self._rgb("sweater_shade"), spec=0.0, outline=ink, ao=ao)
        self._draw("torus", body @ _t(0, -1.08, -0.08) @ _rx(math.pi / 2) @ _s(0.36, 0.30, 0.9),
                   self._rgb("sweater", 0.92), self._rgb("sweater_shade"), spec=0.05,
                   outline=ink * 0.6, ao=ao)
        self._draw("cyl", body @ _t(0, -0.90, -0.08) @ _s(0.29, 0.25, 0.27), self._rgb("neck"),
                   skin_sh, spec=0.05, ao=ao)

        # Head
        self._draw("head", head @ _s(1.0, a, self.depth), skin, skin_sh, spec=0.18, outline=ink)

        # Ears
        for side in (-1, 1):
            em = head @ _t(side * 1.0, 0.02, -0.02) @ _ry(side * 0.55)
            self._draw("sphere", em @ _s(0.09, 0.22, 0.17), skin, skin_sh, spec=0.1, outline=ink, ao=ao)
            self._draw("sphere", em @ _t(side * 0.03, 0, 0.07) @ _s(0.045, 0.14, 0.10),
                       self._rgb("ear_inner"), spec=0.0)

        # Cheeks
        warmth = 0.35 + 0.5 * max(p.smile, 0.0)
        sk, bl = np.array(skin), np.array(self._rgb("blush"))
        blush = tuple(sk * (1 - warmth) + bl * warmth)
        for side in (-1, 1):
            m = self._on_face(head, side * 0.60, -0.25, lift=-0.012)
            self._draw("sphere", m @ _s(0.14, 0.08, 0.03), blush, spec=0.0, rim=False)

        # Eyes
        es, spacing = s["eye_size"], 0.38 * s["eye_spacing"]
        eye_c, shine_c = self._rgb("eye"), self._rgb("eye_shine")
        for side, open_ in ((-1, p.eye_open_l), (1, p.eye_open_r)):
            ex, ey = side * spacing + p.gaze_x * 0.05, 0.02 + p.gaze_y * 0.04
            m = self._on_face(head, ex, ey, lift=-0.02)
            if open_ < 0.15:
                self._draw("sphere", m @ _s(0.11 * es, 0.022, 0.035), eye_c, spec=0.0, bend=0.9, rim=False)
            else:
                self._draw("sphere", m @ _s(0.11 * es, 0.165 * open_ * es, 0.06), eye_c, spec=0.6, rim=False)
                if open_ > 0.45:
                    sm = self._on_face(head, ex - 0.035 * es, ey + 0.06 * open_ * es, lift=0.035)
                    self._draw("sphere", sm @ _s(0.035 * es, 0.04 * es, 0.02), shine_c, shine_c, spec=0.0,
                               rim=False)
            # Brows
            by = ey + 0.29 * (0.6 + 0.4 * es) + p.brow * 0.07
            inner = -min(p.brow, 0.0) * 0.07 - max(p.brow, 0.0) * 0.03
            tilt = -side * (0.02 - inner) / 0.19
            m = self._on_face(head, side * spacing + side * 0.005, by, lift=-0.005, tilt=tilt)
            self._draw("sphere", m @ _s(0.105, 0.028, 0.035), self._rgb("brow"), spec=0.05, bend=-0.55,
                       rim=False)

        # Mouth
        hw = 0.17 * s["mouth_width"] * (1.0 + 0.25 * p.smile)
        mouth_c = self._rgb("mouth")
        if p.mouth_open < 0.06:
            m = self._on_face(head, 0.0, -0.40, lift=-0.015)
            self._draw("sphere", m @ _s(hw, 0.02, 0.03), mouth_c, spec=0.0, bend=p.smile * 3.5,
                       rim=False)
        else:
            h = 0.21 * p.mouth_open
            m = self._on_face(head, 0.0, -0.40 - h * 0.85, lift=-0.035)
            self._draw("sphere", m @ _s(hw, h + 0.02, 0.06), mouth_c, spec=0.1,
                       bend=p.smile * 0.05 / (h + 0.02), rim=False)
            if p.mouth_open > 0.25:
                tm = self._on_face(head, 0.0, -0.40 - h * 1.3, lift=0.0)
                self._draw("sphere", tm @ _s(hw * 0.5, h * 0.45, 0.05), self._rgb("tongue"), spec=0.1,
                           rim=False)

        # Sprout on top, with the same spring as the 2D avatar
        lag = self._update_leaf(p.roll + p.yaw * 0.5, dt)
        if "sprout" in self.acc:
            top = head @ _t(0, a - 0.05, -0.02) @ _rz(-lag * 0.9)
            self._draw("cyl", top @ _t(0, 0.19, 0) @ _s(0.028, 0.20, 0.028), self._rgb("stem"),
                       spec=0.1, outline=ink * 0.6)
            tip = top @ _t(0, 0.36, 0)
            self._draw("leaf", tip @ _rz(0.45) @ _rx(-0.9) @ _t(0.17, 0, 0) @ _s(0.18, 0.02, 0.08),
                       self._rgb("leaf_light"), self._rgb("leaf_dark"), spec=0.3, outline=ink * 0.6)
            self._draw("leaf", tip @ _rz(math.pi - 0.5) @ _rx(0.9) @ _t(0.15, 0, 0) @ _s(0.15, 0.02, 0.07),
                       self._rgb("leaf_dark"), self._shade_of(self._rgb("leaf_dark")), spec=0.3,
                       outline=ink * 0.6)

        # Glasses
        if "glasses" in self.acc:
            gc = self._rgb("glasses")
            for side in (-1, 1):
                m = self._on_face(head, side * spacing, 0.0, lift=0.08)
                self._draw("torus", m @ _s(0.19 * es, 0.17 * es, 0.12), gc, spec=0.5, rim=False)
            m = self._on_face(head, 0.0, 0.02, lift=0.10)
            bridge = abs(spacing - 0.19 * es)
            self._draw("cyl", m @ _rz(math.pi / 2) @ _s(0.02, bridge, 0.02), gc, spec=0.5, rim=False)

        self.ctx.copy_framebuffer(self.fbo, self.fbo_ms)
        raw = np.frombuffer(self.fbo.read(components=4), np.uint8).reshape(self.height, self.width, 4)[::-1]
        # RGBA -> BGRA, premultiplied (the framebuffer was cleared to 0,0,0,0)
        return np.ascontiguousarray(raw[..., [2, 1, 0, 3]])


class Sprout3DSoftAvatar(Sprout3DAvatar):
    name = "sprout3d-soft"
    style = "soft"
