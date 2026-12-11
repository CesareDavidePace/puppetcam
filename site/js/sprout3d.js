// Sprout 3D in the browser: a port of src/puppetcam/avatars/sprout3d.py to three.js.
// Same meshes, same shaders (toon with ink outline, or soft), same proportions, so the
// character on the website is the one the app draws. Driven by the same 11 parameters.

import * as THREE from "../vendor/three.module.min.js";

// ----------------------------------------------------------------- theme
export const SPROUT = {
  colors: {
    halo: "#547A96", skin: "#F5CDAA", skin_shade: "#DEAA8A", neck: "#D4A082",
    ear_inner: "#ECA096", sweater: "#D7963C", sweater_shade: "#B67A30", eye: "#282837",
    eye_shine: "#FAFAFA", brow: "#6E463C", mouth: "#5F283C", tongue: "#EB6E82",
    blush: "#FA9696", stem: "#509646", leaf_light: "#6EC85A", leaf_dark: "#55A546",
    glasses: "#2A2A33",
  },
  shape: { head_roundness: 2.6, head_aspect: 0.93, eye_size: 1.0, eye_spacing: 1.0,
           mouth_width: 1.0, body_width: 1.0 },
  accessories: ["sprout"],
};

const rgb = (hex, k = 1) => {
  const n = parseInt(hex.slice(1), 16);
  return [Math.min(((n >> 16) & 255) * k / 255, 1), Math.min(((n >> 8) & 255) * k / 255, 1),
          Math.min((n & 255) * k / 255, 1)];
};

// ----------------------------------------------------------------- math
const M = () => new THREE.Matrix4();
const T = (x, y, z) => M().makeTranslation(x, y, z);
const S = (x, y, z) => M().makeScale(x, y, z);
const RX = (a) => M().makeRotationX(a);
const RY = (a) => M().makeRotationY(a);
const RZ = (a) => M().makeRotationZ(a);
const mul = (...ms) => ms.reduce((a, b) => a.clone().multiply(b));

function alignZ(n) { // rotation taking +Z to n, keeping "up" up
  const z = new THREE.Vector3(...n).normalize();
  const x = new THREE.Vector3(0, 1, 0).cross(z).normalize();
  const y = z.clone().cross(x);
  return M().makeBasis(x, y, z);
}

// ----------------------------------------------------------------- meshes
function gridMesh(rows, nu) { // rows: array of nv+1 rows of nu [x,y,z], wrapping in u
  const nv1 = rows.length;
  const pos = new Float32Array(nv1 * nu * 3);
  rows.forEach((row, i) => row.forEach((p, j) => pos.set(p, (i * nu + j) * 3)));
  const idx = [];
  for (let i = 0; i < nv1 - 1; i++) {
    for (let j = 0; j < nu; j++) {
      const a = i * nu + j, b = i * nu + (j + 1) % nu, c = a + nu, d = b + nu;
      idx.push(a, c, b, b, c, d);
    }
  }
  const nrm = new Float32Array(pos.length);
  const v = (k) => new THREE.Vector3(pos[k * 3], pos[k * 3 + 1], pos[k * 3 + 2]);
  for (let f = 0; f < idx.length; f += 3) {
    const [a, b, c] = [idx[f], idx[f + 1], idx[f + 2]];
    const fn = v(b).sub(v(a)).cross(v(c).sub(v(a)));
    for (const k of [a, b, c]) { nrm[k * 3] += fn.x; nrm[k * 3 + 1] += fn.y; nrm[k * 3 + 2] += fn.z; }
  }
  for (const row of [0, nv1 - 1]) { // poles share one normal
    const s = [0, 0, 0];
    for (let j = 0; j < nu; j++) for (let c = 0; c < 3; c++) s[c] += nrm[(row * nu + j) * 3 + c];
    for (let j = 0; j < nu; j++) nrm.set(s, (row * nu + j) * 3);
  }
  for (let k = 0; k < nrm.length; k += 3) {
    const l = Math.hypot(nrm[k], nrm[k + 1], nrm[k + 2]) || 1;
    nrm[k] /= l; nrm[k + 1] /= l; nrm[k + 2] /= l;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("normal", new THREE.BufferAttribute(nrm, 3));
  g.setIndex(idx);
  return g;
}

const sgnpow = (x, e) => Math.sign(x) * Math.abs(x) ** e;

function superellipsoid(p = 2, nu = 96, nv = 64, leaf = false) {
  const rows = [];
  for (let i = 0; i <= nv; i++) {
    const vv = Math.PI * i / nv, row = [];
    for (let j = 0; j < nu; j++) {
      const uu = 2 * Math.PI * j / nu;
      let x = sgnpow(Math.sin(vv) * Math.sin(uu), 2 / p);
      let y = sgnpow(Math.cos(vv), 2 / p);
      let z = sgnpow(Math.sin(vv) * Math.cos(uu), 2 / p);
      if (leaf) { const k = Math.sqrt(Math.max(1 - x * x, 0)); z *= k; y *= k; }
      row.push([x, y, z]);
    }
    rows.push(row);
  }
  return gridMesh(rows, nu);
}

function cylinder(nu = 40, nv = 8) {
  const rows = [];
  for (let i = 0; i <= nv; i++) {
    const vv = -1 + 2 * i / nv, row = [];
    for (let j = 0; j < nu; j++) { const uu = 2 * Math.PI * j / nu; row.push([Math.sin(uu), vv, Math.cos(uu)]); }
    rows.push(row);
  }
  return gridMesh(rows, nu);
}

function torus(r = 0.12, nu = 64, nv = 16) {
  const rows = [];
  for (let i = 0; i <= nv; i++) {
    const vv = 2 * Math.PI * i / nv, row = [];
    for (let j = 0; j < nu; j++) {
      const uu = 2 * Math.PI * j / nu;
      row.push([(1 + r * Math.cos(vv)) * Math.cos(uu), (1 + r * Math.cos(vv)) * Math.sin(uu), r * Math.sin(vv)]);
    }
    rows.push(row);
  }
  return gridMesh(rows, nu);
}

// ----------------------------------------------------------------- shaders
const VS = `
uniform float bend;
uniform float inflate;
out vec3 v_n;
out vec3 v_w;
void main() {
  vec3 p = position;
  vec3 n = normal;
  p.y += bend * p.x * p.x;
  n = normalize(vec3(n.x - 2.0 * bend * p.x * n.y, n.y, n.z));
  mat3 nm = transpose(inverse(mat3(modelMatrix)));
  vec3 wn = normalize(nm * n);
  vec4 w = modelMatrix * vec4(p, 1.0);
  w.xyz += wn * inflate;
  v_n = wn;
  v_w = w.xyz;
  gl_Position = projectionMatrix * viewMatrix * w;
}`;

const FS = `
uniform vec3 base;
uniform vec3 shade;
uniform vec3 rim_col;
uniform int style;
uniform float spec;
uniform vec4 ao_sphere;
in vec3 v_n;
in vec3 v_w;
layout(location = 0) out highp vec4 fragColor;
void main() {
  vec3 N = normalize(v_n);
  if (!gl_FrontFacing) N = -N;
  vec3 V = normalize(cameraPosition - v_w);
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
  fragColor = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;

function makeMaterial(side) {
  return new THREE.ShaderMaterial({
    glslVersion: THREE.GLSL3,
    vertexShader: VS,
    fragmentShader: FS,
    side,
    uniforms: {
      bend: { value: 0 }, inflate: { value: 0 }, base: { value: new THREE.Vector3() },
      shade: { value: new THREE.Vector3() }, rim_col: { value: new THREE.Vector3() },
      style: { value: 0 }, spec: { value: 0 }, ao_sphere: { value: new THREE.Vector4() },
    },
  });
}

// ----------------------------------------------------------------- avatar
export class Sprout3D {
  constructor(canvas, { style = "toon", theme = SPROUT } = {}) {
    this.canvas = canvas;
    this.style = style;
    this.c = theme.colors;
    this.s = theme.shape;
    this.acc = new Set(theme.accessories);
    this.depth = 0.86;
    this.leafWorld = 0;
    this.leafVel = 0;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, premultipliedAlpha: true });
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(24, 1, 1, 30);
    this.camera.position.set(0, 0.35, 9);
    this.camera.lookAt(0, 0.12, 0);
    this.geo = {
      head: superellipsoid(this.s.head_roundness),
      sphere: superellipsoid(2, 48, 32),
      leaf: superellipsoid(2, 48, 24, true),
      cyl: cylinder(),
      torus: torus(),
    };
    this.pool = [];
    this.used = 0;
    this.resize();
  }

  resize() {
    const w = this.canvas.clientWidth || 600, h = this.canvas.clientHeight || 600;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  setStyle(style) { this.style = style; }

  rgbk(key, k = 1) { return rgb(this.c[key], k); }

  shadeOf(c, key) {
    if (key && this.c[key]) return this.rgbk(key);
    return [c[0] * 0.72, c[1] * 0.70, c[2] * 0.82];
  }

  mesh(side) {
    if (this.used >= this.pool.length) {
      const m = new THREE.Mesh(this.geo.sphere, makeMaterial(THREE.FrontSide));
      m.matrixAutoUpdate = false;
      m.frustumCulled = false;
      this.scene.add(m);
      this.pool.push(m);
    }
    const m = this.pool[this.used++];
    m.visible = true;
    m.material.side = side;
    m.renderOrder = this.used;
    return m;
  }

  draw(name, model, color, { shade = null, spec = 0.15, bend = 0, outline = 0, ao = null, rim = true } = {}) {
    if (outline > 0 && this.style === "toon") {
      const o = this.mesh(THREE.BackSide);
      o.geometry = this.geo[name];
      o.matrix.copy(model);
      const u = o.material.uniforms;
      u.inflate.value = outline; u.style.value = 2; u.bend.value = bend;
      u.base.value.set(color[0] * 0.28, color[1] * 0.28, color[2] * 0.28);
      u.ao_sphere.value.set(0, 0, 0, 0);
    }
    const m = this.mesh(THREE.DoubleSide);
    m.geometry = this.geo[name];
    m.matrix.copy(model);
    const u = m.material.uniforms;
    u.inflate.value = 0; u.style.value = this.style === "toon" ? 0 : 1; u.bend.value = bend;
    u.base.value.set(...color);
    u.shade.value.set(...(shade || this.shadeOf(color)));
    u.spec.value = spec;
    const halo = this.rgbk("halo");
    u.rim_col.value.set(...(rim ? halo : [0, 0, 0]));
    u.ao_sphere.value.set(...(ao || [0, 0, 0, 0]));
  }

  surface(x, y) {
    const pw = this.s.head_roundness, a = this.s.head_aspect, d = this.depth;
    const q = 1 - Math.abs(x) ** pw - Math.abs(y / a) ** pw;
    const z = d * Math.max(q, 1e-4) ** (1 / pw);
    const g = [Math.sign(x) * Math.abs(x) ** (pw - 1), Math.sign(y) * Math.abs(y / a) ** (pw - 1) / a,
               (z / d) ** (pw - 1) / d];
    const l = Math.hypot(...g);
    return [[x, y, z], g.map((v) => v / l)];
  }

  onFace(head, x, y, lift = 0, tilt = 0) {
    const [p, n] = this.surface(x, y);
    return mul(head, T(p[0] + n[0] * lift, p[1] + n[1] * lift, p[2] + n[2] * lift), alignZ(n), RZ(tilt));
  }

  updateLeaf(angle, dt) {
    dt = Math.min(Math.max(dt, 0), 0.05);
    for (let i = 0; i < 2; i++) {
      const h = dt / 2, acc = 90 * (angle - this.leafWorld) - 9 * this.leafVel;
      this.leafVel += acc * h;
      this.leafWorld += this.leafVel * h;
    }
    return Math.max(-0.9, Math.min(0.9, this.leafWorld - angle));
  }

  // p: {yaw, pitch, roll, eye_open_l, eye_open_r, gaze_x, gaze_y, mouth_open, smile, brow, breath}
  render(p, dt) {
    this.used = 0;
    const s = this.s, a = s.head_aspect, ink = 0.022, deg = Math.PI / 180;
    const yaw = p.yaw * 35 * deg, pitch = -p.pitch * 18 * deg, roll = -p.roll;
    const breath = p.breath * 0.025;
    const body = mul(T(0, breath, 0), RZ(roll * 0.25), RY(yaw * 0.18));
    const pivot = 0.95;
    const head = mul(T(0, breath * 0.5 - pivot, 0), RZ(roll), RX(pitch), RY(yaw), T(0, pivot, 0));
    const hc = new THREE.Vector3().setFromMatrixPosition(head);
    const ao = [hc.x, hc.y, hc.z, 0.95];
    const skin = this.rgbk("skin"), skinSh = this.rgbk("skin_shade"), bw = s.body_width;

    const sweater = this.rgbk("sweater");
    this.draw("sphere", mul(body, T(0, -1.80, -0.15), S(1.30 * bw, 0.80, 0.80)), sweater,
              { shade: this.rgbk("sweater_shade"), spec: 0, outline: ink, ao });
    this.draw("torus", mul(body, T(0, -1.08, -0.08), RX(Math.PI / 2), S(0.36, 0.30, 0.9)),
              this.rgbk("sweater", 0.92), { shade: this.rgbk("sweater_shade"), spec: 0.05, outline: ink * 0.6, ao });
    this.draw("cyl", mul(body, T(0, -0.90, -0.08), S(0.29, 0.25, 0.27)), this.rgbk("neck"),
              { shade: skinSh, spec: 0.05, ao });

    this.draw("head", mul(head, S(1.0, a, this.depth)), skin, { shade: skinSh, spec: 0.18, outline: ink });

    for (const side of [-1, 1]) {
      const em = mul(head, T(side * 1.0, 0.02, -0.02), RY(side * 0.55));
      this.draw("sphere", mul(em, S(0.09, 0.22, 0.17)), skin, { shade: skinSh, spec: 0.1, outline: ink, ao });
      this.draw("sphere", mul(em, T(side * 0.03, 0, 0.07), S(0.045, 0.14, 0.10)), this.rgbk("ear_inner"), { spec: 0 });
    }

    const warmth = 0.35 + 0.5 * Math.max(p.smile, 0), bl = this.rgbk("blush");
    const blush = skin.map((v, i) => v * (1 - warmth) + bl[i] * warmth);
    for (const side of [-1, 1]) {
      const m = this.onFace(head, side * 0.60, -0.25, -0.012);
      this.draw("sphere", mul(m, S(0.14, 0.08, 0.03)), blush, { spec: 0, rim: false });
    }

    const es = s.eye_size, spacing = 0.38 * s.eye_spacing;
    const eyeC = this.rgbk("eye"), shineC = this.rgbk("eye_shine");
    for (const [side, open] of [[-1, p.eye_open_l], [1, p.eye_open_r]]) {
      const ex = side * spacing + p.gaze_x * 0.05, ey = 0.02 + p.gaze_y * 0.04;
      const m = this.onFace(head, ex, ey, -0.02);
      if (open < 0.15) {
        this.draw("sphere", mul(m, S(0.11 * es, 0.022, 0.035)), eyeC, { spec: 0, bend: 0.9, rim: false });
      } else {
        this.draw("sphere", mul(m, S(0.11 * es, 0.165 * open * es, 0.06)), eyeC, { spec: 0.6, rim: false });
        if (open > 0.45) {
          const sm = this.onFace(head, ex - 0.035 * es, ey + 0.06 * open * es, 0.035);
          this.draw("sphere", mul(sm, S(0.035 * es, 0.04 * es, 0.02)), shineC, { shade: shineC, spec: 0, rim: false });
        }
      }
      const by = ey + 0.29 * (0.6 + 0.4 * es) + p.brow * 0.07;
      const inner = -Math.min(p.brow, 0) * 0.07 - Math.max(p.brow, 0) * 0.03;
      const tilt = -side * (0.02 - inner) / 0.19;
      const bm = this.onFace(head, side * spacing + side * 0.005, by, -0.005, tilt);
      this.draw("sphere", mul(bm, S(0.105, 0.028, 0.035)), this.rgbk("brow"), { spec: 0.05, bend: -0.55, rim: false });
    }

    const hw = 0.17 * s.mouth_width * (1 + 0.25 * p.smile), mouthC = this.rgbk("mouth");
    if (p.mouth_open < 0.06) {
      const m = this.onFace(head, 0, -0.40, -0.015);
      this.draw("sphere", mul(m, S(hw, 0.02, 0.03)), mouthC, { spec: 0, bend: p.smile * 3.5, rim: false });
    } else {
      const h = 0.21 * p.mouth_open;
      const m = this.onFace(head, 0, -0.40 - h * 0.85, -0.035);
      this.draw("sphere", mul(m, S(hw, h + 0.02, 0.06)), mouthC, { spec: 0.1, bend: p.smile * 0.05 / (h + 0.02), rim: false });
      if (p.mouth_open > 0.25) {
        const tm = this.onFace(head, 0, -0.40 - h * 1.3, 0);
        this.draw("sphere", mul(tm, S(hw * 0.5, h * 0.45, 0.05)), this.rgbk("tongue"), { spec: 0.1, rim: false });
      }
    }

    const lag = this.updateLeaf(p.roll + p.yaw * 0.5, dt);
    if (this.acc.has("sprout")) {
      const top = mul(head, T(0, a - 0.05, -0.02), RZ(-lag * 0.9));
      this.draw("cyl", mul(top, T(0, 0.19, 0), S(0.028, 0.20, 0.028)), this.rgbk("stem"), { spec: 0.1, outline: ink * 0.6 });
      const tip = mul(top, T(0, 0.36, 0));
      this.draw("leaf", mul(tip, RZ(0.45), RX(-0.9), T(0.17, 0, 0), S(0.18, 0.02, 0.08)), this.rgbk("leaf_light"),
                { shade: this.rgbk("leaf_dark"), spec: 0.3, outline: ink * 0.6 });
      const dark = this.rgbk("leaf_dark");
      this.draw("leaf", mul(tip, RZ(Math.PI - 0.5), RX(0.9), T(0.15, 0, 0), S(0.15, 0.02, 0.07)), dark,
                { shade: this.shadeOf(dark), spec: 0.3, outline: ink * 0.6 });
    }

    if (this.acc.has("glasses")) {
      const gc = this.rgbk("glasses");
      for (const side of [-1, 1]) {
        const m = this.onFace(head, side * spacing, 0, 0.08);
        this.draw("torus", mul(m, S(0.19 * es, 0.17 * es, 0.12)), gc, { spec: 0.5, rim: false });
      }
      const m = this.onFace(head, 0, 0.02, 0.10);
      const bridge = Math.abs(spacing - 0.19 * es);
      this.draw("cyl", mul(m, RZ(Math.PI / 2), S(0.02, bridge, 0.02)), gc, { spec: 0.5, rim: false });
    }

    for (let i = this.used; i < this.pool.length; i++) this.pool[i].visible = false;
    this.renderer.render(this.scene, this.camera);
  }
}
