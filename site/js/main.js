// puppetcam website: the live hero (3D Sprout or PNG Mochi following the mouse), and small UI bits.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const REPO = "CesareDavidePace/puppetcam";
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

// ------------------------------------------------------------------ UI bits
$("#theme").addEventListener("click", () => {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  localStorage.setItem("theme", t);
});

const nav = $(".nav");
addEventListener("scroll", () => nav.classList.toggle("scrolled", scrollY > 8), { passive: true });

const io = new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
}, { rootMargin: "0px 0px -8% 0px" });
$$(".reveal").forEach((el) => io.observe(el));

$$("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Copied"; }
  catch { b.textContent = "Select it"; }
  setTimeout(() => (b.textContent = "Copy"), 1600);
}));

// Stars and the latest installers, from GitHub's public API (no cookies, no tracking).
fetch(`https://api.github.com/repos/${REPO}`).then((r) => r.ok && r.json()).then((d) => {
  if (d && d.stargazers_count != null) $("#stars").textContent = `★ ${d.stargazers_count}`;
}).catch(() => {});
fetch(`https://api.github.com/repos/${REPO}/releases/latest`).then((r) => r.ok && r.json()).then((rel) => {
  if (!rel) return;
  $("#version").textContent = `Download · ${rel.tag_name}`;
  for (const a of rel.assets || []) {
    const kind = a.name.endsWith(".dmg") ? "macos" : a.name.endsWith(".exe") ? "windows" : null;
    if (kind) $$(`[data-asset="${kind}"]`).forEach((el) => (el.href = a.browser_download_url));
  }
  const ua = navigator.userAgent;
  const mine = /Mac/.test(ua) ? "macos" : /Win/.test(ua) ? "windows" : null;
  if (mine) {
    const asset = $(`[data-asset="${mine}"]`);
    $("#cta-download span").textContent = mine === "macos" ? "Download for Mac" : "Download for Windows";
    $("#cta-download").href = asset.href;
  }
}).catch(() => {});

// Layers of Mochi: apart while in view, together again, like an exploded drawing.
const layers = $("#layers");
if (layers && !reduced) {
  let timer = null;
  new IntersectionObserver(([e]) => {
    clearInterval(timer);
    if (e.isIntersecting) timer = setInterval(() => layers.classList.toggle("apart"), 2600);
  }, { threshold: 0.4 }).observe(layers);
}

// ----------------------------------------------------------- the driver
// Same idea as the app: something produces 11 parameters, the avatar draws them.
// Here the mouse is your head, and idle motion (blinks, breathing, glances) runs on top.
const params = { yaw: 0, pitch: 0, roll: 0, eye_open_l: 1, eye_open_r: 1, gaze_x: 0, gaze_y: 0,
                 mouth_open: 0, smile: 0.15, brow: 0, breath: 0 };
const target = { yaw: 0, pitch: 0, roll: 0, gaze_x: 0, gaze_y: 0 };
let pointerActive = 0;

const stage = $("#stage");
addEventListener("pointermove", (e) => {
  const r = stage.getBoundingClientRect();
  const cx = r.left + r.width / 2, cy = r.top + r.height * 0.42;
  const dx = (e.clientX - cx) / (innerWidth * 0.45), dy = (e.clientY - cy) / (innerHeight * 0.55);
  target.yaw = clamp(dx, -1, 1) * 0.95;
  target.pitch = clamp(-dy, -1, 1) * 0.8;
  target.roll = clamp(dx, -1, 1) * -0.12;
  target.gaze_x = clamp(dx * 1.4, -1, 1);
  target.gaze_y = clamp(-dy * 1.4, -1, 1);
  pointerActive = performance.now();
}, { passive: true });

let happyUntil = 0;
stage.addEventListener("pointerdown", (e) => { if (!e.target.closest("button")) happyUntil = performance.now() + 1400; });

let nextBlink = 1.5, blinkStart = -1, nextChat = 4;
function blinkAt(t) {
  if (t >= nextBlink) { blinkStart = t; nextBlink = t + (Math.random() < 0.15 ? 0.25 : 2.5 + Math.random() * 3.5); }
  const ph = (t - blinkStart) / 0.16;
  return ph >= 0 && ph <= 1 ? Math.abs(1 - 2 * ph) : 1;
}

// A little "hello" now and then when the mic is off: syllables, like the demo clip.
function chatter(t) {
  if (t > nextChat + 2.2) nextChat = t + 5 + Math.random() * 5;
  if (t < nextChat) return 0;
  const k = t - nextChat;
  return Math.max(0, Math.sin(2 * Math.PI * 3.6 * k)) * (0.55 + 0.45 * Math.sin(7.1 * k));
}

// --------------------------------------------------------------- the mic
const mic = { on: false, level: 0, analyser: null, buf: null, above: 0, quiet: 99, talking: false, stream: null };
const micBtn = $("#mic"), micBar = $("#mic-level");
micBtn.addEventListener("click", async () => {
  if (mic.on) {
    mic.stream.getTracks().forEach((tr) => tr.stop());
    mic.on = false; micBtn.setAttribute("aria-pressed", "false"); micBar.style.width = "0";
    return;
  }
  try {
    mic.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    const ac = new (window.AudioContext || window.webkitAudioContext)();
    const src = ac.createMediaStreamSource(mic.stream);
    const band = ac.createBiquadFilter(); // voice band only, like the app
    band.type = "bandpass"; band.frequency.value = 650; band.Q.value = 0.55;
    mic.analyser = ac.createAnalyser(); mic.analyser.fftSize = 1024;
    src.connect(band).connect(mic.analyser);
    mic.buf = new Float32Array(mic.analyser.fftSize);
    mic.on = true; micBtn.setAttribute("aria-pressed", "true");
  } catch {
    micBtn.querySelector("span").textContent = "Mic blocked";
  }
});
function micLevel(dt) {
  mic.analyser.getFloatTimeDomainData(mic.buf);
  let s = 0; for (const v of mic.buf) s += v * v;
  const db = 10 * Math.log10(s / mic.buf.length + 1e-12);
  const lvl = clamp((db + 50) / 30, 0, 1);
  // The app's gate: a sound must last 60 ms (a key click doesn't), short pauses keep talking.
  if (lvl > 0) { mic.above += dt; mic.quiet = 0; } else { mic.above = 0; mic.quiet += dt; }
  if (mic.above >= 0.06) mic.talking = true; else if (mic.quiet >= 0.25) mic.talking = false;
  const tgt = mic.talking ? lvl : 0;
  mic.level += (tgt > mic.level ? 0.5 : 0.15) * (tgt - mic.level);
  micBar.style.width = `${Math.round(mic.level * 100)}%`;
  return mic.level;
}

// ------------------------------------------------------------ PNG Mochi
const MOCHI = {
  size: 0.95, pivot: [0.5, 0.72], turn: 0.06, nod: 0.03, tilt: 1, breath: 0.008, bounce: 0.05, threshold: 0.18,
  layers: [
    { image: "body", follow: "body", depth: 0.3 },
    { image: "head", depth: 1 },
    { image: "eyes", blink: "eyes_closed", depth: 1.4 },
    { image: "mouth", talk_half: "mouth_half", talk: "mouth_open", depth: 1.4 },
  ],
  states: {
    happy: ["eyes", "eyes_closed", "mouth", "mouth_half", "mouth_open"],
    angry: ["head", "eyes", "eyes_closed", "mouth"],
  },
};
const mochiImgs = {};
function img(src) { const i = new Image(); i.decoding = "async"; i.src = src; return i; }
for (const n of ["body", "head", "eyes", "eyes_closed", "mouth", "mouth_half", "mouth_open"]) mochiImgs[n] = img(`assets/mochi/${n}.png`);
for (const [st, files] of Object.entries(MOCHI.states)) for (const f of files) mochiImgs[`${st}/${f}`] = img(`assets/mochi/states/${st}/${f}.png`);
let mochiState = "", mochiTalking = false, hopT = 1, sinceHop = 1;

function drawMochi(canvas, p, dt) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  const sh = MOCHI.size * H * 0.8, sw = sh, x0 = (W - sw) / 2, y0 = H - sh;
  const px = x0 + MOCHI.pivot[0] * sw, py = y0 + MOCHI.pivot[1] * sh, unit = sh;
  const thr = MOCHI.threshold;
  const talking = p.mouth_open > (mochiTalking ? thr * 0.6 : thr);
  sinceHop += dt;
  if (talking && !mochiTalking && sinceHop > 0.3) { hopT = 0; sinceHop = 0; }
  mochiTalking = talking; hopT += dt;
  const hop = hopT < 0.22 ? Math.sin(Math.PI * hopT / 0.22) : 0;
  const half = p.mouth_open < thr + (1 - thr) * 0.4;
  const blinking = Math.min(p.eye_open_l, p.eye_open_r) < 0.4;
  const lift = -(hop * MOCHI.bounce + p.breath * MOCHI.breath) * unit;
  const pick = (name) => {
    const own = mochiState && MOCHI.states[mochiState].includes(name) ? mochiImgs[`${mochiState}/${name}`] : null;
    return own || mochiImgs[name];
  };
  for (const L of MOCHI.layers) {
    let name = L.image;
    if (talking && (L.talk || L.talk_half)) name = half && L.talk_half ? L.talk_half : L.talk || L.talk_half;
    else if (blinking && L.blink) name = L.blink;
    const im = pick(name);
    if (!im.complete || !im.naturalWidth) continue;
    const dx = p.yaw * MOCHI.turn * L.depth * unit, dy = -p.pitch * MOCHI.nod * L.depth * unit + lift;
    const ang = p.roll * MOCHI.tilt * (L.follow === "body" ? 0.15 : 1);
    ctx.save();
    ctx.translate(px + dx, py + dy); ctx.rotate(ang); ctx.translate(-px, -py);
    ctx.drawImage(im, x0, y0, sw, sh);
    if (L.follow === "body") ctx.drawImage(im, 0, im.naturalHeight - 1, im.naturalWidth, 1, x0, y0 + sh - 1, sw, sh * 0.25);
    ctx.restore();
  }
}

// ------------------------------------------------------------------ loop
const threeCanvas = $("#three"), mochiCanvas = $("#mochi");
let avatar = "toon", sprout = null, visible = true, last = performance.now(), t0 = last;

function sizeCanvases() {
  const dpr = Math.min(devicePixelRatio || 1, 2);
  const r = stage.getBoundingClientRect();
  mochiCanvas.width = Math.round(r.width * dpr); mochiCanvas.height = Math.round(r.height * dpr);
  if (sprout) sprout.resize();
}
addEventListener("resize", sizeCanvases);

async function initSprout() {
  try {
    const { Sprout3D } = await import("./sprout3d.js");
    sprout = new Sprout3D(threeCanvas, { style: avatar === "soft" ? "soft" : "toon" });
    sizeCanvases();
  } catch (err) { // no WebGL 2: the PNG avatar still works everywhere
    console.warn("3D avatar unavailable:", err);
    setAvatar("mochi");
    $$('[data-avatar="toon"], [data-avatar="soft"]', $(".seg")).forEach((b) => (b.disabled = true));
  }
}

function setAvatar(name) {
  avatar = name;
  stage.dataset.avatar = name;
  $$(".stage-top .seg button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.avatar === name)));
  if (sprout && name !== "mochi") sprout.setStyle(name === "soft" ? "soft" : "toon");
}
$$(".stage-top .seg button").forEach((b) => b.addEventListener("click", () => setAvatar(b.dataset.avatar)));
$$(".states button").forEach((b) => b.addEventListener("click", () => {
  mochiState = b.dataset.state;
  $$(".states button").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
}));

new IntersectionObserver(([e]) => (visible = e.isIntersecting)).observe(stage);

const chips = $$("[data-p]");
let chipTimer = 0;
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min((now - last) / 1000, 0.1); last = now;
  if (!visible || document.hidden) return;
  const t = (now - t0) / 1000;
  const tau = 2 * Math.PI;
  // Follow the pointer; drift back to a gentle idle sway when it rests.
  const idle = clamp((now - pointerActive) / 1000 - 2.5, 0, 1);
  const sway = { yaw: 0.12 * Math.sin(tau * 0.07 * t) + 0.05 * Math.sin(tau * 0.19 * t + 1.3),
                 pitch: 0.06 * Math.sin(tau * 0.11 * t + 0.4), roll: 0.04 * Math.sin(tau * 0.09 * t + 2.1) };
  const k = 1 - Math.exp(-dt * (reduced ? 3 : 9));
  for (const key of ["yaw", "pitch", "roll"]) {
    const goal = target[key] * (1 - idle) + sway[key] * idle;
    params[key] += (goal - params[key]) * k;
  }
  params.gaze_x += (target.gaze_x * (1 - idle) - params.gaze_x) * k;
  params.gaze_y += (target.gaze_y * (1 - idle) - params.gaze_y) * k;
  const eye = blinkAt(t);
  params.eye_open_l = params.eye_open_r = eye;
  params.breath = 0.5 + 0.5 * Math.sin(tau * 0.23 * t);
  const mouth = mic.on ? micLevel(dt) : chatter(t);
  params.mouth_open += (mouth - params.mouth_open) * (1 - Math.exp(-dt * 18));
  const happy = now < happyUntil ? 1 : 0.15 + 0.2 * (1 - idle);
  params.smile += (happy - params.smile) * k;
  params.brow += ((now < happyUntil ? 0.6 : 0) - params.brow) * k;

  if (avatar === "mochi") drawMochi(mochiCanvas, params, dt);
  else if (sprout) sprout.render(params, dt);

  if ((chipTimer += dt) > 0.1) {
    chipTimer = 0;
    for (const c of chips) c.textContent = params[c.dataset.p].toFixed(2);
  }
}

const wanted = new URLSearchParams(location.search).get("avatar"); // ?avatar=mochi links straight to one
if (["toon", "soft", "mochi"].includes(wanted)) setAvatar(wanted);
sizeCanvases();
initSprout();
requestAnimationFrame(frame);
