// The puppetcam window: polls /api/state, shows the live avatar, sends changes back.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const token = new URLSearchParams(location.search).get("t") || sessionStorage.getItem("t") || "";
sessionStorage.setItem("t", token);
history.replaceState(null, "", "/" + location.hash); // keep the key out of the address bar

const LINKS = {
  help: "https://github.com/CesareDavidePace/puppetcam#readme",
  "avatars-guide": "https://github.com/CesareDavidePace/puppetcam/blob/main/docs/png-avatars.md",
};
const TITLES = { home: "Home", avatar: "Avatar", stream: "Stream", input: "Camera & mic", settings: "Settings" };
let state = null;
let page = "home";
let editing = 0; // a slider being dragged: don't overwrite it with polled values

async function api(path, body) {
  const opts = { headers: { "X-Puppetcam-Token": token } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path, opts);
  if (r.status === 401 || r.status === 403) throw new Error("This window's key has expired: open puppetcam again from its icon.");
  if (path.endsWith(".jpg") || r.status === 204) return r;
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 2200);
}

async function act(path, body, message) {
  try {
    await api(path, body);
    if (message) toast(message);
    setTimeout(refresh, 250);
  } catch (e) { toast(e.message); }
}

// ------------------------------------------------------------- navigation
function show(name) {
  page = name;
  $$(".page").forEach((p) => (p.hidden = p.dataset.page !== name));
  $$(".nav-item").forEach((b) => b.dataset.page === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  $("#title").textContent = TITLES[name];
  if (name === "avatar" && state) renderGallery();
}
$$(".nav-item").forEach((b) => b.addEventListener("click", () => show(b.dataset.page)));

// ---------------------------------------------------------------- controls
$("#run").addEventListener("change", (e) => act("/api/run", { on: e.target.checked }, e.target.checked ? "Starting…" : "Stopped"));
$("#start-big").addEventListener("click", () => act("/api/run", { on: true }, "Starting…"));
$("#autostart").addEventListener("change", () => act("/api/action", { name: "autostart" }));
$("#stream-on").addEventListener("click", () => act("/api/settings", { browser_source: true }, "Browser source on"));
$("#banner-action").addEventListener("click", () => act("/api/action", { name: "setup_vcam" }, "Setting up the virtual camera…"));
$$("[data-action]").forEach((b) => b.addEventListener("click", () => act("/api/action", { name: b.dataset.action })));
$$("[data-open]").forEach((b) => b.addEventListener("click", () => {
  const url = b.dataset.open === "kofi" ? state?.kofi : b.dataset.open === "repo" ? state?.repo : LINKS[b.dataset.open];
  if (url) act("/api/action", { name: "open_url", value: url });
}));
$$("[data-copy-from]").forEach((b) => b.addEventListener("click", async () => {
  const text = $("#" + b.dataset.copyFrom).textContent;
  try { await navigator.clipboard.writeText(text); toast("Copied"); } catch { toast(text); }
}));

function settingValue(el) {
  if (el.type === "checkbox") return el.checked;
  return el.hasAttribute("data-number") ? Number(el.value) : el.value;
}
$$("[data-setting]").forEach((el) => {
  const key = el.dataset.setting;
  const out = el.parentElement.querySelector("output");
  if (el.type === "range") {
    el.addEventListener("input", () => { editing = Date.now(); if (out) out.textContent = format(key, el.value); markThreshold(); });
  }
  el.addEventListener("change", () => {
    editing = 0;
    $$(`[data-setting="${key}"]`).forEach((o) => { if (o !== el) o.checked = el.checked; });
    act("/api/settings", { [key]: settingValue(el) }, "Saved");
  });
});

function format(key, v) {
  if (key === "mic_threshold_db") return `${Number(v).toFixed(0)} dB`;
  if (key === "sensitivity") return `${Number(v).toFixed(1)}×`;
  return v;
}

// The meter shows 0..1 between -60 dB and the top; mark where the threshold sits.
function markThreshold() {
  const el = $('[data-setting="mic_threshold_db"]');
  if (!el) return;
  $("#mark").style.left = `${((Number(el.value) + 60) / 40) * 100}%`;
}

// ------------------------------------------------------------------ render
function render() {
  const s = state.settings;
  $("#version").textContent = `v${state.version}`;
  $("#run").checked = state.running;
  const st = $("#status");
  st.className = "status" + (state.error ? " err" : state.running ? " on" : "");
  st.querySelector("span").textContent = state.status;
  $("#banner").hidden = !state.error;
  $("#banner-text").textContent = state.error || "";
  $("#banner-action").hidden = !(state.error && /virtual camera/i.test(state.status));

  $(".preview").classList.toggle("live", state.running);
  const presence = { tracking: "Following your face", hold: "Holding the pose", away: state.webcam ? "Away: idle and lip-sync" : "Microphone only" };
  $("#presence").textContent = state.running ? (presence[state.presence] || "") : "";
  $("#away").setAttribute("aria-pressed", String(state.away));
  $("#away").disabled = $("[data-action=recalibrate]").disabled = !state.running;

  renderStates($("#home-states"), false);
  renderStates($("#expressions"), true);

  const on = s.browser_source;
  $("#stream-title").textContent = on ? "Transparent, in OBS" : "Want it on a stream?";
  $("#stream-text").textContent = on
    ? "In OBS: Sources → + → Browser, paste this address, and set the size to your video size."
    : "Turn on the OBS browser source: the avatar with a transparent background, no virtual camera needed.";
  $("#stream-copy").hidden = !on;
  $("#stream-on").hidden = on;
  $("#stream-url").textContent = $("#url").textContent = state.browser_url;
  $("#url-row").hidden = !on;

  const level = state.mic_level ?? 0;
  $("#home-mic").style.width = `${Math.round(level * 100)}%`;
  // Loudness on the same -60..-20 dB scale as the threshold slider, so the mark lines up.
  const db = state.mic_db ?? -120;
  $("#input-mic").style.width = `${Math.round(Math.min(Math.max((db + 60) / 40, 0), 1) * 100)}%`;
  $("#mic-hint").textContent = !state.running ? "Turn the avatar camera on to see the level."
    : state.mic_level === null ? "The microphone is off or couldn't be opened."
    : state.webcam ? "Moves the mouth when you step away." : "Moves the mouth: talk and watch it.";

  const mics = $("#mics");
  const wanted = [["", "System default"], ...state.mics.map((m) => [String(m.index), m.name + (m.default ? " (default)" : "")])];
  if (mics.options.length !== wanted.length) {
    mics.innerHTML = "";
    for (const [v, label] of wanted) mics.add(new Option(label, v));
  }

  if (Date.now() - editing > 1500) {
    for (const el of $$("[data-setting]")) {
      const v = s[el.dataset.setting];
      if (el.type === "checkbox") el.checked = Boolean(v);
      else if (el.tagName === "SELECT") {
        const val = String(v);
        if (![...el.options].some((o) => o.value === val)) el.add(new Option(val, val));
        el.value = val;
      } else el.value = v;
      const out = el.parentElement.querySelector("output");
      if (out) out.textContent = format(el.dataset.setting, el.value);
    }
    markThreshold();
  }
  $("#autostart").checked = state.autostart;
  $("#theme-block").hidden = !state.theme_applies;
  if (page === "avatar") renderGallery();
}

function renderStates(box, withKeys) {
  const key = JSON.stringify([state.states, state.state, state.running, withKeys]);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.innerHTML = "";
  if (!state.states.length) {
    if (withKeys) box.innerHTML = state.running
      ? "<p>This avatar has no expressions. PNG avatars can have them: Mochi has two.</p>"
      : "<p>Turn the avatar camera on to switch expressions.</p>";
    return;
  }
  for (const name of [null, ...state.states]) {
    const b = document.createElement("button");
    b.className = "chip";
    b.textContent = name ? name[0].toUpperCase() + name.slice(1) : "Normal";
    if (withKeys && name && state.keys[name]) {
      const k = document.createElement("kbd"); k.textContent = state.keys[name]; b.append(k);
    }
    b.setAttribute("aria-pressed", String(state.state === name));
    b.addEventListener("click", () => act("/api/action", { name: "state", value: name }));
    box.append(b);
  }
}

function tile(label, kind, thumbUrl, selected, onPick, note) {
  const b = document.createElement("button");
  b.className = "tile";
  b.setAttribute("aria-pressed", String(selected));
  const thumb = document.createElement("div");
  thumb.className = "thumb";
  if (note) { const sp = document.createElement("span"); sp.textContent = note; thumb.append(sp); b.disabled = true; }
  else {
    const img = new Image();
    img.alt = "";
    img.loading = "lazy";
    fetch(thumbUrl, { headers: { "X-Puppetcam-Token": token } })
      .then((r) => (r.status === 200 ? r.blob() : null))
      .then((blob) => { if (blob) img.src = URL.createObjectURL(blob); });
    thumb.append(img);
  }
  const meta = document.createElement("div");
  meta.className = "meta";
  meta.innerHTML = "<b></b><small></small>";
  meta.querySelector("b").textContent = label;
  meta.querySelector("small").textContent = kind;
  b.append(thumb, meta);
  b.addEventListener("click", onPick);
  return b;
}

function renderGallery() {
  const s = state.settings;
  const key = JSON.stringify([state.avatars, s.avatar, s.theme]);
  const box = $("#avatars");
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.innerHTML = "";
  for (const a of state.avatars) {
    const url = `/api/thumb?avatar=${encodeURIComponent(a.id)}&theme=${encodeURIComponent(s.theme)}`;
    const note = a.needs === "3d" ? 'Needs: pip install "puppetcam[3d]"' : null;
    box.append(tile(a.label, a.kind, url, s.avatar === a.id, () => act("/api/settings", { avatar: a.id }, `Switching to ${a.label}…`), note));
  }
  const themes = $("#themes");
  themes.innerHTML = "";
  for (const t of state.themes) {
    const url = `/api/thumb?avatar=&theme=${encodeURIComponent(t)}`;
    themes.append(tile(t[0].toUpperCase() + t.slice(1), "theme", url, s.theme === t, () => act("/api/settings", { theme: t }, "Theme changed")));
  }
}

// ----------------------------------------------------------------- loops
async function refresh() {
  try {
    state = await api("/api/state");
    render();
  } catch (e) {
    $("#status").className = "status err";
    $("#status span").textContent = e.message.includes("key") ? e.message : "puppetcam isn't running";
  }
}

// Live preview: one frame at a time, as fast as it arrives (about 10-15 per second).
let previewUrl = null;
async function previewLoop() {
  for (;;) {
    if (page === "home" && state?.running && !document.hidden) {
      try {
        const r = await api("/api/preview.jpg");
        if (r.status === 200) {
          const url = URL.createObjectURL(await r.blob());
          $("#preview").src = url;
          if (previewUrl) URL.revokeObjectURL(previewUrl);
          previewUrl = url;
        }
      } catch { /* the state poll reports it */ }
      await new Promise((ok) => setTimeout(ok, 70));
    } else {
      await new Promise((ok) => setTimeout(ok, 400));
    }
  }
}

if (TITLES[location.hash.slice(1)]) show(location.hash.slice(1));
addEventListener("hashchange", () => TITLES[location.hash.slice(1)] && show(location.hash.slice(1)));
refresh();
setInterval(refresh, 600);
previewLoop();
