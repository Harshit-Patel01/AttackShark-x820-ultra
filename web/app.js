const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  status: null,
  meta: null,
  layout: null,
  keycodes: [],
  keys: null,
  profile: 0,
  layer: 0,
  selected: null,
  image: null,
  rate: null,
  keysRequest: 0,
  keysLoading: false,
  keyWriting: false,
  keyAssignMode: "key",
  capturingKey: false,
  screen: { fit: "cover", rotate: 0, rawFile: null, playing: true, frameIndex: 0 },
  macros: { slot: 0, macro: { repeat: 1, events: [] }, names: {}, recording: false, recordStart: 0, recordLast: 0, recordEvents: [] },
};

const PAGE_META = {
  overview: ["Overview", "Everything that matters about the keyboard, at a glance."],
  lighting: ["Lighting", "Firmware effects, directions and per-key painting."],
  screen: ["Screen", "Upload a 128×128 image or GIF, sync the clock and control playback."],
  keys: ["Keys", "Remap keys, combos or macros and back up your profiles."],
  macros: ["Macros", "Record or edit up to 50 sequences in the keyboard memory."],
  settings: ["Settings", "Performance, profiles, sleep and firmware options."],
};

/* ------------------------------------------------------------------ utils */
function toast(message, type = "ok", title = null) {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast toast--${type}`;
  el.innerHTML = `<div>${title ? `<b>${escapeHtml(title)}</b><br>` : ""}${escapeHtml(message)}</div><button class="close" aria-label="Close">×</button>`;
  box.appendChild(el);
  const close = () => el.remove();
  el.querySelector(".close").addEventListener("click", close);
  setTimeout(close, type === "err" ? 7000 : 4200);
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* Rolling labels: each character gets a duplicate that slides up on hover. */
function initTextRoll() {
  $$("[data-roll]").forEach((el) => {
    if (el.dataset.rollReady) return;
    const text = el.textContent.trim();
    if (!text) return;
    el.dataset.rollReady = "1";
    el.setAttribute("aria-label", text);
    el.textContent = "";
    [...text].forEach((ch, i) => {
      const wrap = document.createElement("span");
      wrap.className = "roll-ch";
      wrap.style.setProperty("--i", String(i));
      wrap.setAttribute("aria-hidden", "true");
      for (let copy = 0; copy < 2; copy++) {
        const glyph = document.createElement("i");
        glyph.textContent = ch === " " ? "\u00a0" : ch;
        wrap.append(glyph);
      }
      el.append(wrap);
    });
  });
}

function setButtonBusy(button, busy, label = "Working…") {
  if (busy) {
    button.dataset.idleLabel = button.textContent;
    button.textContent = label;
  } else if (button.dataset.idleLabel !== undefined) {
    button.textContent = button.dataset.idleLabel;
    delete button.dataset.idleLabel;
  }
  button.disabled = busy;
  button.setAttribute("aria-busy", String(busy));
}

const PRETTY_LABELS = {
  "(space)": "Space",
  "BackSpace": "Backspace",
  "Caps Lock": "Caps Lock",
  "r_Ctrl": "Right Ctrl",
  "r_Shift": "Right Shift",
  "r_Alt": "Right Alt",
  "r_Win": "Right Win",
  "Page\nUp": "PgUp",
  "Page\nDown": "PgDn",
};

function pretty(label) {
  return PRETTY_LABELS[label] || label;
}

async function api(path, options = {}) {
  const opts = { method: options.method || "GET", headers: {} };
  if (options.body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(options.body);
  }
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch { /* ignore */ }
  if (!res.ok) throw new Error(data?.error || `Error HTTP ${res.status}`);
  return data;
}

function rgbIntToHex(n) {
  return "#" + (Number(n) >>> 0).toString(16).padStart(6, "0").slice(-6);
}

function hexToInt(h) {
  const s = String(h || "").replace("#", "").trim();
  return /^[0-9a-f]{6}$/i.test(s) ? parseInt(s, 16) : 0;
}

function minutes(seconds) {
  return Math.max(0, Math.round((Number(seconds) || 0) / 60));
}

function confirmDialog(title, text, okLabel = "Continue", tone = "danger") {
  return new Promise((resolve) => {
    const dlg = $("#confirmDialog");
    $("#confirmTitle").textContent = title;
    $("#confirmText").textContent = text;
    $("#confirmOk").textContent = okLabel;
    $("#confirmOk").className = tone;
    const onClose = () => {
      dlg.removeEventListener("close", onClose);
      resolve(dlg.returnValue === "ok");
    };
    dlg.addEventListener("close", onClose);
    dlg.returnValue = "cancel";
    dlg.showModal();
  });
}

/* -------------------------------------------------------------- navigation */
function setPage(name) {
  $$(".nav-item").forEach((b) => {
    const active = b.dataset.page === name;
    b.classList.toggle("active", active);
    if (active) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${name}`));
  const [title, subtitle] = PAGE_META[name] || ["Harmony", ""];
  $("#pageTitle").textContent = title;
  $("#pageSubtitle").textContent = subtitle;
  if (name === "lighting") {
    const activeTab = $("#lightingTabs .subnav-tab.active")?.dataset.lightTab || "effects";
    if (location.hash !== `#lighting/${activeTab}`) history.replaceState(null, "", `#lighting/${activeTab}`);
  } else if (location.hash !== `#${name}`) {
    history.replaceState(null, "", `#${name}`);
  }
  if (name === "keys" && !state.keys) loadKeys();
  if (name === "macros" && !state.macros.loaded && state.status?.connected) {
    state.macros.loaded = true;
    readMacroFromKeyboard(true);
  }
  scheduleEffectsPoll();
}

$$(".nav-item").forEach((b) => b.addEventListener("click", () => setPage(b.dataset.page)));
$$("[data-goto]").forEach((b) => b.addEventListener("click", () => setPage(b.dataset.goto)));

/* ------------------------------------------------------------------ status */
async function loadStatus(fillForms = true) {
  try {
    const s = await api("/api/status");
    state.status = s;
    try {
      renderStatus(fillForms);
      if (s?.effects) renderEffects(s.effects);
    } catch (err) {
      console.error("renderStatus failed", err);
      toast("Could not render status: " + err.message, "err");
    }
    return s;
  } catch (err) {
    state.status = { connected: false, error: err.message };
    renderStatus(false);
    return state.status;
  }
}

let statusWatcher = null;
let statusWatcherDelay = 800;

function stopStatusWatcher() {
  if (statusWatcher) {
    clearTimeout(statusWatcher);
    statusWatcher = null;
  }
}

/**
 * Keep polling while the keyboard is not detected. The 2.4G dongle can
 * enumerate a few seconds after the app starts, and previously the UI loaded
 * the status once and then sat on "Not detected" until a manual refresh.
 */
function watchForKeyboard() {
  stopStatusWatcher();
  statusWatcherDelay = 800;
  const tick = async () => {
    statusWatcher = null;
    if (state.status?.connected) { statusWatcherDelay = 800; return; }
    await loadStatus(false);
    if (state.status?.connected) { statusWatcherDelay = 800; return; }
    statusWatcherDelay = Math.min(Math.round(statusWatcherDelay * 1.4), 4000);
    statusWatcher = setTimeout(tick, statusWatcherDelay);
  };
  statusWatcher = setTimeout(tick, statusWatcherDelay);
}

function transportLabel(s) {
  const pid = String(s?.pid || "").toLowerCase();
  if (pid === "5052" || pid === "5006") return "2.4G";
  if (pid === "5056" || pid === "5002") return "USB";
  return s?.usbVersion ? "USB" : "connected";
}

// A failed read is not a lost connection: report it once instead of leaving
// silent dashes in the Overview.
let lastReadError = "";

function renderReadErrors(s) {
  const errors = Array.isArray(s?.errors) ? s.errors : [];
  const key = errors.join(" | ");
  if (key && key !== lastReadError) {
    toast(`Could not read the keyboard state: ${errors[0]}`, "warn", "Read");
  }
  lastReadError = key;
}

function renderStatus(fillForms = true) {
  const s = state.status || {};
  const connected = !!s.connected;
  const transport = transportLabel(s);
  const hasBattery = connected && transport === "2.4G"
    && Number.isInteger(s.battery) && s.battery >= 1 && s.battery <= 100;
  $("#statBattery").textContent = hasBattery ? `${s.battery}%` : "—";
  $("#statBatteryFoot").textContent = !connected ? "not connected"
    : transport === "USB" ? "not reported over cable"
    : hasBattery ? "2.4G receiver" : "battery unavailable";
  const connBadge = $("#connBadge");
  connBadge.className = `conn ${connected ? "conn--on" : "conn--off"}`;
  $("#connText").textContent = connected
    ? `${s.product || "X820 Ultra"} · ${transport}`
    : (s.error ? "Not detected" : "Searching…");
  $("#devicePill").textContent = connected ? `${s.product || "X820 Ultra"} · ${transport}` : "Offline";
  $("#devicePill").className = `pill ${connected ? "on" : "off"}`;
  $("#offlineBanner").classList.toggle("hidden", connected);
  const routeEl = $("#kvRoute");
  if (routeEl) {
    routeEl.textContent = connected ? "direct HID" : "not connected";
  }

  if (!connected) {
    $("#statFirmware").textContent = "—";
    $("#statScreen").textContent = "—";
    $("#statLight").textContent = "—";
    $("#statSideLight").textContent = "—";
    lastReadError = "";
    return;
  }

  renderReadErrors(s);

  $("#heroName").textContent = s.product || "X820 Ultra";
  $("#heroConn").textContent = transport;
  $("#heroProfile").textContent = `Profile ${s.profile ?? 0}`;
  $("#heroRate").textContent = s.reportRate ? `${s.reportRate} Hz` : "— Hz";
  $("#heroDebounce").textContent = s.debounce != null ? `Debounce ${s.debounce} ms` : "Debounce —";

  const fw = s.usbVersion;
  const fwText = fw ? `${Math.floor(fw / 100)}.${String(fw % 100).padStart(2, "0")}` : "—";
  // The receiver answers 0xAD with zeros: over 2.4G the keyboard does not report
  // the OLED/flash versions, so say that instead of leaving a dash that looks
  // like a failed read. The panel size is a property of this model.
  const wireless = transport === "2.4G";
  const oled = s.oled?.oled || null;
  const flash = s.oled?.flash || null;
  const unknown = wireless ? "n/a over 2.4G" : "—";
  $("#statFirmware").textContent = fw ? `v${fwText}` : "—";
  $("#statScreen").textContent = "128 × 128";
  $("#statLight").textContent = s.light?.label || "—";
  $("#statSideLight").textContent = s.sideLight?.supported === false
    ? `${s.sideLight.label || s.sideLight.mode} (unsupported)` : (s.sideLight?.label || "—");

  $("#statusStamp").textContent = new Date().toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" });
  $("#kvProduct").textContent = s.product || "—";
  $("#kvVidPid").textContent = s.vid ? `${s.vid.toUpperCase()} / ${s.pid.toUpperCase()}` : "—";
  $("#kvOled").textContent = oled ? `0x${Number(oled).toString(16).toUpperCase()}` : unknown;
  $("#kvOled").title = wireless && !oled ? "The 2.4G receiver answers 0xAD with zeros" : "";
  $("#kvFlash").textContent = flash ? `0x${Number(flash).toString(16).toUpperCase()}` : unknown;
  $("#kvFlash").title = wireless && !flash ? "The 2.4G receiver answers 0xAD with zeros" : "";
  $("#kvSystem").textContent = s.kbOption?.system === "mac" ? "macOS" : "Windows";
  $("#kvPath").textContent = s.path || "—";
  $("#kvPath").title = s.path || "";

  // Settings info panel
  $("#infoProduct").textContent = s.product || "—";
  $("#infoVidPid").textContent = s.vid ? `${s.vid.toUpperCase()} / ${s.pid.toUpperCase()}` : "—";
  $("#infoUsb").textContent = fw ? `v${fwText}` : "—";
  $("#infoOled").textContent = oled ? `0x${Number(oled).toString(16).toUpperCase()}` : unknown;
  $("#infoFlash").textContent = flash ? `0x${Number(flash).toString(16).toUpperCase()}` : unknown;
  $("#infoSystem").textContent = s.kbOption?.system === "mac" ? "macOS" : "Windows";

  // Settings controls
  if (fillForms) {
    $("#debounce").value = s.debounce ?? 1;
    $("#debounceOut").textContent = s.debounce ?? 1;
    $("#profileSelect").value = String(s.profile ?? 0);
    $("#systemSelect").value = s.kbOption?.system === "mac" ? "mac" : "win";
    if (s.sleep) {
      $("#sleepBt").value = minutes(s.sleep.bt);
      $("#sleepWired").value = minutes(s.sleep.wired);
      $("#sleepDeepBt").value = minutes(s.sleep.deepBt);
      $("#sleepDeepWired").value = minutes(s.sleep.deepWired);
    }
    renderRateButtons(s.reportRate);
    setLightForm("main", s.light);
    setLightForm("side", s.sideLight);
  }
}

/* ---------------------------------------------------------------- lighting */
const LIGHT_CATEGORIES = {
  LightOff: "static",
  LightAlwaysOn: "static",
  LightUserColor: "static",
  LightUserPicture: "static",
  LightBreath: "animated",
  LightNeon: "animated",
  LightWave: "animated",
  LightRaindrop: "animated",
  LightSnake: "animated",
  LightConverage: "animated",
  LightSineWave: "animated",
  LightKaleidoscope: "animated",
  LightLineWave: "animated",
  LightCircleWave: "animated",
  LightDazzing: "animated",
  LightRainDown: "animated",
  LightMeteor: "animated",
  LightTrain: "animated",
  LightFireWorks: "animated",
  LightRipple: "reactive",
  LightPressAction: "reactive",
  LightLaser: "reactive",
  LightPressActionOff: "reactive",
  LightMusicFollow3: "special",
  LightMusicFollow2: "special",
  LightScreenColor: "special",
};

let activeEffectCat = "all";

/**
 * Music follow defaults to the "Intersect" pattern (firmware option 2), the
 * left-to-right bar layout used by the official site. When the user moves on to
 * another effect and comes back, they get Intersect again; they can still pick
 * Upright or Separate with the Variant control.
 */
function primeMusicPattern(prefix, previousMode, nextMode) {
  if (!modeIsMusic(nextMode) || modeIsMusic(previousMode)) return;
  const isSide = prefix === "side";
  const option = isSide ? $("#sideOption") : $("#mainOption");
  if (!option || Number(option.value) !== 0) return;
  option.value = "2";
}

function modeIsMusic(mode) {
  return mode === "LightMusicFollow2" || mode === "LightMusicFollow3";
}

/* Vendor option names per effect (0x07 option nibble), in device order. */
const LIGHT_OPTION_LABELS = {
  LightWave: ["Right", "Left", "Down", "Up"],
  LightSnake: ["Z shape", "Loop"],
  LightKaleidoscope: ["Outward", "Inward"],
  LightLineWave: ["Right", "Left"],
  LightCircleWave: ["Counter-clockwise", "Clockwise"],
  LightFireWorks: ["Right", "Left"],
  LightUserPicture: ["Image 1", "Image 2", "Image 3", "Image 4", "Image 5"],
  LightMusicFollow2: ["Upright", "Separate", "Intersect"],
  LightMusicFollow3: ["Upright", "Separate", "Intersect"],
};

/* Each firmware effect maps to one preview family (see style.css). */
const LIGHT_PREVIEW = {
  LightOff: "off",
  LightAlwaysOn: "fixed",
  LightUserColor: "fixed",
  LightUserPicture: "picture",
  LightBreath: "breath",
  LightNeon: "spectrum",
  LightWave: "wave",
  LightRipple: "ripple",
  LightRaindrop: "rain",
  LightSnake: "snake",
  LightPressAction: "press",
  LightConverage: "cover",
  LightSineWave: "sine",
  LightKaleidoscope: "kaleido",
  LightLineWave: "line",
  LightLaser: "press",
  LightCircleWave: "circle",
  LightDazzing: "dazzle",
  LightRainDown: "rain",
  LightMeteor: "meteor",
  LightPressActionOff: "press",
  LightMusicFollow3: "music",
  LightScreenColor: "screen",
  LightMusicFollow2: "music",
  LightTrain: "train",
  LightFireWorks: "fireworks",
};

const PREVIEW_DEFAULT_MESSAGE = "Approximate simulation · does not change the keyboard";
const LIGHT_PREVIEW_NOTES = {
  picture: "The keyboard paints its stored image in cyan; the colour field is ignored.",
  music: "Audio-driven by Harmony · Variant picks Upright, Separate or Intersect.",
  screen: "Mirrors the display while the effect is streaming; otherwise a dim white frame.",
  press: "Simulated flashes; the real effect reacts to the keys you press.",
};

function fillModeSelect(sel, modes) {
  sel.innerHTML = modes.map((m) => `<option value="${escapeHtml(m.name)}">${escapeHtml(m.label)}</option>`).join("");
  if (sel.id === "mainMode") renderEffectGrid();
}

function renderEffectGrid() {
  const grid = $("#mainEffectGrid");
  if (!grid || !state.meta?.lightModes) return;
  const current = $("#mainMode")?.value;
  grid.innerHTML = "";
  for (const mode of state.meta.lightModes) {
    const cat = LIGHT_CATEGORIES[mode.name] || "animated";
    if (activeEffectCat !== "all" && cat !== activeEffectCat) continue;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `effect-chip${mode.name === current ? " active" : ""}`;
    btn.dataset.mode = mode.name;
    btn.setAttribute("role", "option");
    btn.setAttribute("aria-selected", String(mode.name === current));
    btn.innerHTML = `<span>${escapeHtml(mode.label)}</span><i class="effect-dot"></i>`;
    btn.addEventListener("click", () => {
      const previous = $("#mainMode").value;
      $("#mainMode").value = mode.name;
      primeMusicPattern("main", previous, mode.name);
      updateLightPreview("main");
      applyLightNow("main", true);
    });
    grid.appendChild(btn);
  }
}

function bindLightingTabs() {
  const activate = (target) => {
    $$("#lightingTabs .subnav-tab").forEach((b) => {
      const on = b.dataset.lightTab === target;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", String(on));
    });
    $("#lightingPaneEffects")?.classList.toggle("active", target === "effects");
    $("#lightingPanePerKey")?.classList.toggle("active", target === "perkey");
    return target;
  };
  window.setLightingTab = (target) => {
    const next = activate(target);
    if (location.hash !== `#lighting/${next}`) history.replaceState(null, "", `#lighting/${next}`);
  };

  $$("#lightingTabs .subnav-tab").forEach((tab) => {
    tab.addEventListener("click", () => window.setLightingTab(tab.dataset.lightTab));
  });

  $$("#effectCatPills .cat-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      activeEffectCat = pill.dataset.cat || "all";
      $$("#effectCatPills .cat-pill").forEach((p) => p.classList.toggle("active", p === pill));
      renderEffectGrid();
    });
  });

  $$("#mainColorSwatches button").forEach((sw) => {
    sw.addEventListener("click", () => {
      const hex = sw.dataset.hex;
      if (!hex) return;
      $("#mainColor").value = hex.toLowerCase();
      $("#mainColorHex").value = hex.toUpperCase();
      $("#mainDazzle").checked = false;
      updateLightPreview("main");
      applyLightNow("main");
    });
  });
}

function setSideModeValue(select, data) {
  select.querySelectorAll("option[data-unsupported]").forEach((option) => option.remove());
  if (![...select.options].some((option) => option.value === data.mode)) {
    const unsupported = document.createElement("option");
    unsupported.value = data.mode;
    unsupported.textContent = `${data.label || data.mode} (unsupported side mode)`;
    unsupported.disabled = true;
    unsupported.dataset.unsupported = "true";
    select.add(unsupported);
  }
  select.value = data.mode;
}

function setLightForm(prefix, data) {
  if (!data) return;
  const isSide = prefix === "side";
  const modeSel = isSide ? $("#sideMode") : $("#mainMode");
  const color = isSide ? $("#sideColor") : $("#mainColor");
  const hex = isSide ? $("#sideColorHex") : $("#mainColorHex");
  const bright = isSide ? $("#sideBright") : $("#mainBright");
  const speed = isSide ? $("#sideSpeed") : $("#mainSpeed");
  const dazzle = isSide ? $("#sideDazzle") : $("#mainDazzle");
  const option = isSide ? $("#sideOption") : $("#mainOption");
  const brightOut = isSide ? $("#sideBrightOut") : $("#mainBrightOut");
  const speedOut = isSide ? $("#sideSpeedOut") : $("#mainSpeedOut");
  const rawSel = isSide ? "#sideLightRaw" : "#mainLightRaw";

  if (isSide) setSideModeValue(modeSel, data); else modeSel.value = data.mode;
  color.value = rgbIntToHex(data.rgb);
  hex.value = rgbIntToHex(data.rgb).toUpperCase();
  bright.value = data.brightness ?? 4;
  speed.value = data.speed ?? 2;
  dazzle.checked = !!data.dazzle;
  option.value = data.option ?? 0;
  brightOut.textContent = bright.value;
  speedOut.textContent = speed.value;
  if (data.raw != null) $(rawSel).textContent = data.raw;
  updateLightPreview(prefix);
}

function readLightForm(prefix) {
  const isSide = prefix === "side";
  return {
    mode: (isSide ? $("#sideMode") : $("#mainMode")).value,
    brightness: Number((isSide ? $("#sideBright") : $("#mainBright")).value),
    speed: Number((isSide ? $("#sideSpeed") : $("#mainSpeed")).value),
    rgb: hexToInt((isSide ? $("#sideColorHex") : $("#mainColorHex")).value),
    dazzle: (isSide ? $("#sideDazzle") : $("#mainDazzle")).checked,
    option: Number((isSide ? $("#sideOption") : $("#mainOption")).value),
  };
}

const DEFAULT_PREVIEW_SCALE = 2.6;

function updateLightPreview(prefix) {
  const isSide = prefix === "side";
  const color = (isSide ? $("#sideColor") : $("#mainColor")).value;
  const mode = (isSide ? $("#sideMode") : $("#mainMode")).value;
  const brightInput = isSide ? $("#sideBright") : $("#mainBright");
  const speedInput = isSide ? $("#sideSpeed") : $("#mainSpeed");
  const preview = isSide ? $("#sidePreview") : $("#mainPreview");

  const note = $(isSide ? "#sideMusicNote" : "#mainMusicNote");
  const musicMode = modeIsMusic(mode);
  const unsupportedSideSync = isSide && (musicMode || mode === "LightScreenColor");
  if (isSide) {
    note.classList.toggle("hidden", !unsupportedSideSync);
    if (unsupportedSideSync) {
      note.textContent = "The keyboard reports a sync mode, but this model does not support Music flow or Screen color on the side strip. Choose a supported Side mode to restore normal lighting.";
    }
  } else {
    const special = mode === "LightScreenColor"
      ? "Screen color mirrors the display: Harmony captures the screen and streams its average colour; without the stream the keyboard shows a dim white frame."
      : (musicMode
        ? "Music flow reacts to this PC's audio: Harmony captures the system output and streams 42 bands. Variant picks Upright, Separate or Intersect (left-to-right bars); Intersect is the default."
        : null);
    note.classList.toggle("hidden", !special);
    if (special) note.textContent = special;
  }

  const family = unsupportedSideSync ? "fixed" : (LIGHT_PREVIEW[mode] || "fixed");
  preview.dataset.effect = family;
  preview.style.setProperty("--preview", mode === "LightUserPicture" ? "#00c8c8" : color);
  const brightness = Math.max(0, Math.min(4, Number(brightInput.value) || 0));
  preview.style.setProperty("--brightness", String(brightness / 4));

  const scale = Math.max(0.25, Math.min(4, Number($("#previewScale")?.value) || DEFAULT_PREVIEW_SCALE));
  const speed = Math.max(0, Math.min(4, Number(speedInput.value) || 0));
  preview.style.setProperty("--duration", `${Math.max(0.1, (5.5 - speed) / scale)}s`);

  const names = unsupportedSideSync ? undefined : LIGHT_OPTION_LABELS[mode];
  renderVariantButtons(prefix, unsupportedSideSync ? [] : names);

  if (isSide) {
    $("#sideColorField")?.classList.toggle("is-dimmed",
      unsupportedSideSync || ["LightOff", "LightNeon"].includes(mode));
    $("#sideDazzleField")?.classList.toggle("is-dimmed", mode === "LightOff" || unsupportedSideSync);
    $("#sideBrightField")?.classList.toggle("is-dimmed", mode === "LightOff" || unsupportedSideSync);
    $("#sideSpeedField")?.classList.toggle("is-dimmed",
      unsupportedSideSync || ["LightOff", "LightAlwaysOn"].includes(mode));
    $("#sideOptionField")?.classList.toggle("is-dimmed", unsupportedSideSync || !names);
    return;
  }

  $("#previewMessage").textContent = LIGHT_PREVIEW_NOTES[family] || PREVIEW_DEFAULT_MESSAGE;
  // Sync effect chip selection & dim controls that do not apply to this mode
  $$("#mainEffectGrid .effect-chip").forEach((chip) => {
    const on = chip.dataset.mode === mode;
    chip.classList.toggle("active", on);
    chip.setAttribute("aria-selected", String(on));
  });
  const noColor = ["LightOff", "LightUserPicture", "LightScreenColor", "LightNeon"].includes(mode);
  const noSpeed = ["LightOff", "LightAlwaysOn", "LightUserColor", "LightUserPicture", "LightScreenColor"].includes(mode);
  $("#mainColorBox")?.classList.toggle("is-dimmed", noColor);
  $("#mainBrightField")?.classList.toggle("is-dimmed", mode === "LightOff");
  $("#mainSpeedField")?.classList.toggle("is-dimmed", noSpeed);
  $("#mainOptionField")?.classList.toggle("is-dimmed", !names);
}

function renderVariantButtons(prefix, names) {
  const isSide = prefix === "side";
  const box = isSide ? $("#sideOptionButtons") : $("#mainOptionButtons");
  const hidden = isSide ? $("#sideOption") : $("#mainOption");
  if (!box || !hidden) return;
  const labels = names || LIGHT_OPTION_LABELS[(isSide ? $("#sideMode") : $("#mainMode")).value];
  box.replaceChildren();
  if (!labels) {
    const empty = document.createElement("span");
    empty.className = "variant-empty";
    empty.textContent = "No variants";
    box.append(empty);
    return;
  }
  const current = Number(hidden.value) || 0;
  labels.forEach((label, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `variant-btn${current === index ? " active" : ""}`;
    button.textContent = label;
    button.setAttribute("aria-pressed", String(current === index));
    button.addEventListener("click", () => {
      hidden.value = String(index);
      [...box.children].forEach((child) => {
        const on = child === button;
        child.classList.toggle("active", on);
        child.setAttribute("aria-pressed", String(on));
      });
      updateLightPreview(prefix);
      applyLightNow(prefix, true);
    });
    box.append(button);
  });
}

function loadMusicLevel() {
  const input = $("#musicLevel");
  const output = $("#musicLevelOut");
  if (!input || !output) return;
  let value = 100;
  try {
    const saved = Number(localStorage.getItem("harmony.musicLevel.v1"));
    if (Number.isFinite(saved) && saved >= 25 && saved <= 200) value = saved;
  } catch { /* localStorage unavailable */ }
  let timer = null;
  const send = (percent) => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        await api("/api/effects", { method: "POST", body: { level: percent / 100 } });
      } catch (err) {
        toast(err.message, "err", "Music level");
      }
    }, 180);
  };
  input.value = String(value);
  output.textContent = `${value}%`;
  input.addEventListener("input", () => {
    const current = Math.max(25, Math.min(200, Number(input.value) || 100));
    output.textContent = `${current}%`;
    try { localStorage.setItem("harmony.musicLevel.v1", String(current)); } catch { /* ignore */ }
    send(current);
  });
  // Push the remembered value once so a fresh server starts at the same level.
  send(value);
}

function loadPreviewScale() {
  const input = $("#previewScale");
  const output = $("#previewScaleOut");
  if (!input || !output) return;
  let value = DEFAULT_PREVIEW_SCALE;
  try {
    const saved = Number(localStorage.getItem("harmony.previewScale.v1"));
    if (Number.isFinite(saved) && saved >= 0.25 && saved <= 4) value = saved;
  } catch { /* localStorage unavailable */ }
  input.value = String(value);
  output.textContent = `${value.toFixed(2)}×`;
  input.addEventListener("input", () => {
    const current = Math.max(0.25, Math.min(4, Number(input.value) || DEFAULT_PREVIEW_SCALE));
    output.textContent = `${current.toFixed(2)}×`;
    try { localStorage.setItem("harmony.previewScale.v1", String(current)); } catch { /* ignore */ }
    updateLightPreview("main");
  });
  updateLightPreview("main");
}

function buildLightPreview() {
  const preview = $("#mainPreview");
  preview.innerHTML = "";
  const layout = state.layout;
  if (!layout?.keys) return;
  for (const key of layout.keys) {
    if (key.type === "knob-group" || key.type === "knob") continue;
    const element = document.createElement("span");
    element.className = "light-key";
    element.style.left = `${100 * key.x / layout.width}%`;
    element.style.top = `${100 * key.y / layout.height}%`;
    element.style.width = `${100 * key.w / layout.width}%`;
    element.style.height = `${100 * key.h / layout.height}%`;
    const nx = key.x / layout.width;
    const ny = key.y / layout.height;
    const dx = (nx + key.w / layout.width / 2) - 0.5;
    const dy = ((ny + key.h / layout.height / 2) - 0.5) * 0.55;
    const distance = Math.min(1, Math.hypot(dx, dy) * 2);
    element.style.setProperty("--phase", `${-(nx * 4)}s`);
    element.style.setProperty("--x", nx.toFixed(4));
    element.style.setProperty("--y", ny.toFixed(4));
    element.style.setProperty("--d", distance.toFixed(4));
    element.style.setProperty("--rnd", ((Math.sin(nx * 91.7 + ny * 47.3) + 1) / 2).toFixed(4));
    preview.appendChild(element);
  }
  updateLightPreview("main");
}

const SIDE_PREVIEW_CELLS = 18;

function buildSidePreview() {
  const preview = $("#sidePreview");
  if (!preview || preview.children.length) return;
  for (let i = 0; i < SIDE_PREVIEW_CELLS; i++) {
    const cell = document.createElement("span");
    cell.className = "strip-cell";
    cell.style.left = `${(100 * i) / SIDE_PREVIEW_CELLS}%`;
    cell.style.width = `${100 / SIDE_PREVIEW_CELLS}%`;
    cell.style.setProperty("--phase", `${-(i / SIDE_PREVIEW_CELLS) * 4}s`);
    cell.style.setProperty("--rnd", ((Math.sin(i * 12.9898) + 1) / 2).toFixed(4));
    preview.appendChild(cell);
  }
  updateLightPreview("side");
}

function buildHeroKeyboard() {
  const element = $("#heroKeyboard");
  const layout = state.layout;
  if (!element || !layout?.keys) return;
  element.replaceChildren();
  for (const key of layout.keys) {
    if (key.type === "knob") continue;
    const cap = document.createElement("span");
    cap.className = key.type === "knob-group" ? "hero-knob" : "hero-cap";
    if (["Escape", "Enter", "Space"].includes(key.code)) cap.classList.add("hero-cap--accent");
    else if (key.code.startsWith("F") || /^(Control|Shift|Alt|Meta|Backspace|CapsLock|Tab)/.test(key.code)) cap.classList.add("hero-cap--dark");
    cap.style.left = `${100 * key.x / layout.width}%`;
    cap.style.top = `${100 * key.y / layout.height}%`;
    cap.style.width = `${100 * key.w / layout.width}%`;
    cap.style.height = `${100 * key.h / layout.height}%`;
    element.appendChild(cap);
  }
  const light = document.createElement("span");
  light.className = "hero-led";
  const screen = document.createElement("span");
  screen.className = "hero-screen";
  screen.innerHTML = '<i></i><i></i><i></i>';
  element.append(light, screen);
}

function bindLightPreset() {
  const storageKey = "harmony.lightPreset.v1";
  const load = $("#loadLightPreset");
  try { load.disabled = !localStorage.getItem(storageKey); } catch { load.disabled = true; }
  $("#saveLightPreset").addEventListener("click", () => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(readLightForm("main")));
      load.disabled = false;
      toast("Preset saved in this browser.", "ok");
    } catch { toast("Could not save the preset in this browser.", "err"); }
  });
  load.addEventListener("click", () => {
    try {
      const preset = JSON.parse(localStorage.getItem(storageKey));
      if (!preset || !state.meta?.lightModes.some((m) => m.name === preset.mode) ||
          !Number.isInteger(preset.rgb) || preset.rgb < 0 || preset.rgb > 0xffffff ||
          !Number.isInteger(preset.brightness) || preset.brightness < 0 || preset.brightness > 4 ||
          !Number.isInteger(preset.speed) || preset.speed < 0 || preset.speed > 4 ||
          !Number.isInteger(preset.option) || preset.option < 0 || preset.option > 15 ||
          typeof preset.dazzle !== "boolean") throw new Error("Invalid preset");
      setLightForm("main", preset);
      applyLightNow("main");
      toast("Preset loaded and sent to the keyboard.", "ok");
    } catch { toast("Could not load the preset.", "err"); }
  });
}

function bindColorEditor() {
  const surface = $("#colorKeyboard");
  const read = $("#paintRead"), apply = $("#paintApply"), fill = $("#paintFill");
  const status = $("#colorEditorStatus"), empty = $("#colorEditorEmpty");
  let original = null, colors = null, busy = false, erase = false;
  const keys = (state.layout?.keys || []).filter((key) => key.type !== "knob-group" && key.type !== "knob");
  const editable = new Set(keys.filter((key) => Number.isInteger(key.index) && key.index >= 0 && key.index < 126).map((key) => key.index));

  function update() {
    for (const button of $$(".color-key", surface)) {
      const index = Number(button.dataset.index);
      if (colors && editable.has(index)) {
        const offset = index * 3;
        const [r, g, b] = colors.slice(offset, offset + 3);
        button.style.setProperty("--key-color", `rgb(${r}, ${g}, ${b})`);
        const bright = (r * 299 + g * 587 + b * 114) / 1000 > 155;
        button.style.color = bright ? "#171b18" : "#fff";
        button.style.textShadow = bright ? "none" : "0 1px 3px #000";
      }
      button.disabled = busy || !colors || !editable.has(index);
    }
    const dirty = colors && original && colors.some((byte, i) => byte !== original[i]);
    apply.disabled = busy || !dirty;
    fill.disabled = busy || !colors;
    read.disabled = busy;
    $("#paintColor").disabled = busy;
    $("#paintBrush").disabled = busy;
    $("#paintErase").disabled = busy;
    empty.classList.toggle("hidden", !!colors);
    if (!busy) status.textContent = colors ? (dirty ? "Unapplied changes" : "Colors read") : "Not read";
  }

  for (const key of keys) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "key color-key";
    button.dataset.index = Number.isInteger(key.index) ? String(key.index) : "-1";
    button.style.left = `${100 * key.x / state.layout.width}%`;
    button.style.top = `${100 * key.y / state.layout.height}%`;
    button.style.width = `${100 * key.w / state.layout.width}%`;
    button.style.height = `${100 * key.h / state.layout.height}%`;
    button.textContent = pretty(key.label || key.code);
    button.setAttribute("aria-label", `Pintar ${pretty(key.label || key.code)}`);
    surface.appendChild(button);
  }
  function paint(index) {
    if (busy || !colors || !editable.has(index)) return;
    const color = erase ? 0 : hexToInt($("#paintColor").value);
    colors.set([(color >> 16) & 255, (color >> 8) & 255, color & 255], index * 3);
    update();
  }
  surface.addEventListener("click", (event) => {
    const button = event.target.closest(".color-key");
    if (button && !button.disabled) paint(Number(button.dataset.index));
  });
  surface.addEventListener("pointerover", (event) => {
    const button = event.target.closest(".color-key");
    if (event.buttons === 1 && button && !button.disabled) paint(Number(button.dataset.index));
  });
  for (const [id, isErase] of [["paintBrush", false], ["paintErase", true]]) {
    $("#" + id).addEventListener("click", () => {
      erase = isErase;
      for (const [name, selected] of [["paintBrush", !erase], ["paintErase", erase]]) {
        $("#" + name).classList.toggle("active", selected);
        $("#" + name).setAttribute("aria-pressed", String(selected));
      }
    });
  }
  fill.addEventListener("click", () => { for (const index of editable) paint(index); });
  read.addEventListener("click", async () => {
    if (colors && colors.some((byte, i) => byte !== original[i]) && !await confirmDialog("Discard changes", "Colors you have not applied yet will be lost.", "Read from keyboard")) return;
    busy = true; status.textContent = "Reading colors…"; update();
    try {
      const data = await api("/api/key-colors");
      const bytes = Uint8Array.from(atob(data.data), (c) => c.charCodeAt(0));
      if (bytes.length !== 384) throw new Error("The color response is incomplete");
      original = bytes; colors = bytes.slice();
    } catch (err) { toast(err.message, "err", "Could not read the colors"); }
    finally { busy = false; update(); }
  });
  apply.addEventListener("click", async () => {
    if (!colors || !original || busy) return;
    busy = true; status.textContent = "Applying colors…"; update();
    try {
      const data = await api("/api/key-colors", { method: "POST", body: { original: toBase64(original), data: toBase64(colors) } });
      original = colors.slice();
      if (state.status) state.status.light = data.light;
      setLightForm("main", data.light);
      $("#statLight").textContent = data.light?.label || "—";
      toast("Colors applied and verified.", "ok");
    } catch (err) {
      original = null; colors = null;
      toast(err.message + " Read the colors again before continuing.", "err", "Could not confirm the change");
    } finally { busy = false; update(); }
  });
  update();
}

const lightAppliers = {};

function applyLightNow(prefix, keepColor = false) {
  return lightAppliers[prefix]?.(keepColor);
}

function bindLightForm(prefix, resetBtn) {
  const isSide = prefix === "side";
  const color = isSide ? $("#sideColor") : $("#mainColor");
  const hex = isSide ? $("#sideColorHex") : $("#mainColorHex");
  const bright = isSide ? $("#sideBright") : $("#mainBright");
  const speed = isSide ? $("#sideSpeed") : $("#mainSpeed");
  const brightOut = isSide ? $("#sideBrightOut") : $("#mainBrightOut");
  const speedOut = isSide ? $("#sideSpeedOut") : $("#mainSpeedOut");
  const rawOut = isSide ? $("#sideLightRaw") : $("#mainLightRaw");
  const mode = isSide ? $("#sideMode") : $("#mainMode");

  let applying = false;
  let pending = false;
  let pendingKeepColor = false;
  let timer = null;
  let flashTimer = null;
  let sequence = 0;
  let lastMode = mode.value;

  async function apply(keepColor = false) {
    if (applying) {
      pending = true;
      pendingKeepColor = keepColor;
      return;
    }
    applying = true;
    const request = ++sequence;
    try {
      const data = await api(isSide ? "/api/side-light" : "/api/light", {
        method: "POST",
        body: { ...readLightForm(prefix), keepColor },
      });
      const light = isSide ? data.sideLight : data.light;
      // Only mirror the read-back when nothing newer is queued, so a slow reply
      // cannot bounce the form back to the previous effect.
      if (light && request === sequence && !pending) setLightForm(prefix, light);
      if (state.status) {
        if (isSide) state.status.sideLight = light; else state.status.light = light;
        $("#statLight").textContent = state.status.light?.label || "—";
        $("#statSideLight").textContent = state.status.sideLight?.supported === false
          ? `${state.status.sideLight.label || state.status.sideLight.mode} (unsupported)`
          : (state.status.sideLight?.label || "—");
      }
      if (data.effects) renderEffects(data.effects);
      rawOut.dataset.state = "sent";
      clearTimeout(flashTimer);
      flashTimer = setTimeout(() => { delete rawOut.dataset.state; }, 900);
    } catch (err) {
      toast(err.message, "err", "Could not apply");
    } finally {
      applying = false;
      if (pending) {
        const keep = pendingKeepColor;
        pending = false;
        pendingKeepColor = false;
        schedule(60, keep);
      }
    }
  }

  function schedule(delay = 220, keepColor = false) {
    clearTimeout(timer);
    timer = setTimeout(() => apply(keepColor), delay);
  }

  lightAppliers[prefix] = apply;

  // Sliders: preview while dragging, write once the value settles. The colour
  // on the keyboard is kept: moving brightness or speed must not repaint it with
  // whatever the picker happens to show.
  for (const [input, out] of [[bright, brightOut], [speed, speedOut]]) {
    input.addEventListener("input", () => {
      out.textContent = input.value;
      updateLightPreview(prefix);
    });
    input.addEventListener("change", () => schedule(60, true));
  }

  // Effect and toggles: apply as soon as they are picked, keeping the keyboard's
  // own colour (keepColor) instead of the one selected in the picker.
  mode.addEventListener("change", () => {
    primeMusicPattern(prefix, lastMode, mode.value);
    lastMode = mode.value;
    updateLightPreview(prefix);
    apply(true);
  });
  (isSide ? $("#sideDazzle") : $("#mainDazzle")).addEventListener("change", () => {
    updateLightPreview(prefix);
    apply(true);
  });

  // Colour pickers fire continuously while dragging, so debounce those.
  color.addEventListener("input", () => {
    hex.value = color.value.toUpperCase();
    updateLightPreview(prefix);
    schedule(320);
  });
  hex.addEventListener("change", () => {
    if (/^#[0-9a-f]{6}$/i.test(hex.value)) {
      color.value = hex.value;
      updateLightPreview(prefix);
      apply();
    } else {
      hex.value = color.value.toUpperCase();
    }
  });

  resetBtn.addEventListener("click", async () => {
    setButtonBusy(resetBtn, true, "Reading…");
    try {
      const status = await loadStatus(true);
      if (!status.connected) throw new Error(status.error || "Could not connect to the keyboard.");
      toast("Values read from the keyboard.", "ok");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      setButtonBusy(resetBtn, false);
    }
  });
}

/* ---------------------------------------------------- dynamic effect stream */
let lastEffectsError = "";

function effectsSummary(status) {
  const s = status || {};
  const message = s.error || "";
  let text;
  let bad = false;
  if (s.recovering) {
    text = `${s.mode || "effects"} · reconnecting automatically${message ? ` · ${message}` : ""}`;
    bad = true;
  } else if (message) {
    text = message;
    bad = true;
  } else if (s.mode) {
    const fps = s.fps ? ` · ${s.fps} fps` : "";
    text = `${s.mode} · ${s.suspended ? "paused" : `streaming${fps}`}`;
  } else {
    text = s.enabled === false ? "disabled" : "ready";
  }
  return { text, bad, message };
}

function renderEffects(data) {
  const status = data || {};
  if (state.status) state.status.effects = status;
  const { text, bad, message } = effectsSummary(status);
  const el = $("#kvEffects");
  if (el) {
    el.textContent = text;
    el.title = message || text;
    el.classList.toggle("err", bad);
  }
  // Harmony captures the screen and the audio itself, so an error here means a
  // capture source could not be opened; it is worth showing once.
  if (message && message !== lastEffectsError) {
    toast(message, "err", "Dynamic effects");
  }
  lastEffectsError = message;
}

async function refreshEffects() {
  try {
    const status = await api("/api/effects");
    if (status) renderEffects(status);
    return status;
  } catch {
    return null;
  }
}

/**
 * Keep the Dynamic effects row current while the Overview is open.
 * /api/effects is answered from the engine's own counters (no HID traffic),
 * so polling it every couple of seconds is free. This used to be a call to a
 * function that no longer existed, which threw out of setPage and left a
 * reloaded page (anything with a #section in the URL) stuck on its
 * placeholders: no status, no handlers, looking disconnected.
 */
let effectsPoll = null;
const EFFECTS_POLL_MS = 2000;

function scheduleEffectsPoll() {
  if (effectsPoll) {
    clearTimeout(effectsPoll);
    effectsPoll = null;
  }
  if (document.visibilityState === "hidden") return;
  if (!$("#page-overview")?.classList.contains("active")) return;
  effectsPoll = setTimeout(async () => {
    effectsPoll = null;
    await refreshEffects();
    scheduleEffectsPoll();
  }, EFFECTS_POLL_MS);
}

document.addEventListener("visibilitychange", scheduleEffectsPoll);

/* ------------------------------------------------------------------ screen */
const screenCanvas = $("#screenCanvas");
const screenCtx = screenCanvas.getContext("2d", { willReadFrequently: true });
let uploadTimer = null;
let previewTimer = null;

const MAX_GIF_FRAMES = 60;
const MAX_GIF_BYTES = 2 * 1024 * 1024;
const GIF_COMPRESS_BYTES = 1.5 * 1024 * 1024;

function stopPreview() {
  if (previewTimer) {
    clearTimeout(previewTimer);
    previewTimer = null;
  }
}

function pixelsBounds(px) {
  let left = 128, top = 128, right = 0, bottom = 0, found = false;
  for (let y = 0; y < 128; y++) {
    for (let x = 0; x < 128; x++) {
      const i = (y * 128 + x) * 4;
      if (px[i] || px[i + 1] || px[i + 2]) {
        found = true;
        if (x < left) left = x;
        if (y < top) top = y;
        if (x + 1 > right) right = x + 1;
        if (y + 1 > bottom) bottom = y + 1;
      }
    }
  }
  return found
    ? { left, top, right, bottom, found: true }
    : { left: 0, top: 0, right: 128, bottom: 128, found: false };
}

function cropToRgb565(px, left, top, right, bottom) {
  const data = new Uint8Array((right - left) * (bottom - top) * 2);
  let p = 0;
  for (let x = left; x < right; x++) {
    for (let y = top; y < bottom; y++) {
      const i = (y * 128 + x) * 4;
      const v = ((px[i] >> 3) << 11) | ((px[i + 1] >> 2) << 5) | (px[i + 2] >> 3);
      data[p++] = (v >> 8) & 0xFF;
      data[p++] = v & 0xFF;
    }
  }
  return data;
}

function drawCover(ctx, image, width, height) {
  const fit = state.screen?.fit || "cover";
  const rotate = ((Number(state.screen?.rotate) || 0) % 360 + 360) % 360;
  const swap = rotate === 90 || rotate === 270;
  const srcW = swap ? height : width;
  const srcH = swap ? width : height;

  ctx.save();
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, 128, 128);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";

  let w = 128;
  let h = 128;
  if (fit !== "stretch") {
    const scale = fit === "contain"
      ? Math.min(128 / srcW, 128 / srcH)
      : Math.max(128 / srcW, 128 / srcH);
    w = Math.max(1, Math.round(srcW * scale));
    h = Math.max(1, Math.round(srcH * scale));
  }

  ctx.translate(64, 64);
  if (rotate) ctx.rotate((rotate * Math.PI) / 180);
  const drawW = swap ? h : w;
  const drawH = swap ? w : h;
  ctx.drawImage(image, -drawW / 2, -drawH / 2, drawW, drawH);
  ctx.restore();
}

function updatePlaybackControls() {
  const img = state.image;
  const animated = !!(img?.preview?.length > 1);
  const prevBtn = $("#screenPrevFrame");
  const playBtn = $("#screenTogglePlay");
  const nextBtn = $("#screenNextFrame");
  if (!prevBtn || !playBtn || !nextBtn) return;
  prevBtn.disabled = !animated;
  playBtn.disabled = !animated;
  nextBtn.disabled = !animated;
  if (!img) {
    playBtn.textContent = "No image";
  } else if (!animated) {
    playBtn.textContent = "Still · 1/1";
  } else {
    const idx = ((state.screen.frameIndex || 0) % img.preview.length) + 1;
    playBtn.textContent = `${state.screen.playing ? "⏸" : "▶"} ${idx}/${img.preview.length}`;
  }
}

function updateScreenMeta(img) {
  const total = img.frames.reduce((sum, frame) => sum + frame.length, 0);
  $("#imgArea").textContent = `${img.right - img.left} × ${img.bottom - img.top} px`;
  $("#imgBytes").textContent = `${(total / 1024).toFixed(1)} KB`;
  $("#imgName").textContent = img.name;
  $("#imgFrames").textContent = String(img.count);
  $("#imgDuration").textContent = img.count > 1 ? `${(img.totalDuration / 1000).toFixed(1)} s` : "—";
  updatePlaybackControls();
}

function startPreview() {
  stopPreview();
  const img = state.image;
  if (!img?.preview?.length) {
    updatePlaybackControls();
    return;
  }
  const draw = () => {
    if (state.image !== img) return;
    const total = img.preview.length;
    const index = ((state.screen.frameIndex || 0) % total + total) % total;
    state.screen.frameIndex = index;
    const px = img.preview[index];
    screenCtx.putImageData(new ImageData(new Uint8ClampedArray(px), 128, 128), 0, 0);
    updatePlaybackControls();
    if (total > 1 && state.screen.playing) {
      const delay = img.previewDelays?.[index] ?? img.delay ?? 100;
      state.screen.frameIndex = (index + 1) % total;
      previewTimer = setTimeout(draw, Math.max(20, delay));
    }
  };
  draw();
}

function framesDiffer(a, b) {
  // Keep frames with any meaningful pixel change; exact/near-identical
  // intermediate frames are the ones we can safely discard.
  for (let i = 0; i < a.length; i += 4) {
    const delta = Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]);
    if (delta > 18) return true;
  }
  return false;
}

function chooseGifStrategy(count) {
  return new Promise((resolve) => {
    const dialog = $("#gifLimitDialog");
    $("#gifLimitTitle").textContent = `GIF with ${count} frames`;
    $("#gifLimitText").textContent =
      `The limit is ${MAX_GIF_FRAMES} frames. Compressing keeps the whole animation, ` +
      `dropping intermediate frames and adjusting the duration; using the first ${MAX_GIF_FRAMES} ` +
      `keeps only the beginning and discards the rest.`;
    const onClose = () => {
      dialog.removeEventListener("close", onClose);
      resolve(dialog.returnValue || "cancel");
    };
    dialog.addEventListener("close", onClose);
    dialog.returnValue = "cancel";
    dialog.showModal();
  });
}

function formatDuration(seconds) {
  const total = Math.max(1, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return minutes ? `${minutes} min ${rest} s` : `${rest} s`;
}

function chooseGifSize(gif) {
  return new Promise((resolve) => {
    const dialog = $("#gifSizeDialog");
    const megabytes = (gif.totalBytes / 1024 / 1024).toFixed(2);
    const seconds = gif.totalBytes / 12000;
    $("#gifSizeTitle").textContent = `GIF of ${megabytes} MB`;
    $("#gifSizeText").textContent =
      `The GIF has ${gif.count} frames and is ${megabytes} MB. Uploading it in full may take ` +
      `~${formatDuration(seconds)}. Compressing to 1.5 MB drops intermediate frames but keeps the animation.`;
    $("#gifSizeFull").disabled = gif.totalBytes > MAX_GIF_BYTES;
    const onClose = () => {
      dialog.removeEventListener("close", onClose);
      resolve(dialog.returnValue || "cancel");
    };
    dialog.addEventListener("close", onClose);
    dialog.returnValue = "cancel";
    dialog.showModal();
  });
}

function compressGifToBytes(gif, maxBytes) {
  const frameBytes = gif.frames[0]?.length || 0;
  if (!frameBytes || gif.count <= 1) return gif;
  const maxFrames = Math.max(1, Math.min(gif.count, Math.floor(maxBytes / frameBytes)));
  if (maxFrames >= gif.count) return gif;
  const frames = [];
  const preview = [];
  for (let i = 0; i < maxFrames; i++) {
    const index = maxFrames === 1 ? 0 : Math.round(i * (gif.count - 1) / (maxFrames - 1));
    frames.push(gif.frames[index]);
    preview.push(gif.preview[index]);
  }
  const sourceDuration = gif.originalDuration ?? gif.totalDuration;
  const delay = Math.max(20, Math.min(255, Math.round(sourceDuration / maxFrames)));
  const totalBytes = frames.reduce((sum, frame) => sum + frame.length, 0);
  return {
    ...gif,
    frames,
    preview,
    previewDelays: frames.map(() => delay),
    count: maxFrames,
    delay,
    totalDuration: delay * maxFrames,
    totalBytes,
    sizeCompressed: true,
  };
}

async function decodeGif(file, options = {}) {
  if (typeof ImageDecoder === "undefined" || typeof ImageDecoder.isTypeSupported !== "function") return null;
  if (!(await ImageDecoder.isTypeSupported("image/gif"))) return null;
  const decoder = new ImageDecoder({ data: await file.arrayBuffer(), type: "image/gif" });
  try {
    await decoder.tracks.ready;
    await decoder.completed;
    const track = decoder.tracks.selectedTrack;
    const totalFrames = track?.frameCount || 0;
    if (totalFrames <= 1) return null;
    const strategy = options.strategy;
    if (totalFrames > MAX_GIF_FRAMES && !strategy) {
      return { needsChoice: true, frameCount: totalFrames };
    }

    const useFirst = strategy === "first";
    const decodeCount = useFirst ? Math.min(totalFrames, MAX_GIF_FRAMES) : totalFrames;
    const canvas = document.createElement("canvas");
    canvas.width = 128;
    canvas.height = 128;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    const decoded = [];
    let sourceDuration = 0;
    for (let i = 0; i < decodeCount; i++) {
      const { image } = await decoder.decode({ frameIndex: i });
      try {
        drawCover(ctx, image, image.displayWidth || image.codedWidth, image.displayHeight || image.codedHeight);
        const px = ctx.getImageData(0, 0, 128, 128).data;
        const duration = Math.max(20, Math.min(255, Math.round((image.duration || 100000) / 1000)));
        sourceDuration += duration;
        decoded.push({ px, duration });
      } finally {
        image.close();
      }
    }

    let selected = decoded;
    let compressed = false;
    let truncated = false;
    if (strategy === "compress" && totalFrames > MAX_GIF_FRAMES) {
      const kept = [];
      for (const frame of decoded) {
        if (!kept.length || framesDiffer(kept[kept.length - 1].px, frame.px)) {
          kept.push(frame);
        }
      }
      if (kept.length > MAX_GIF_FRAMES) {
        selected = [];
        for (let i = 0; i < MAX_GIF_FRAMES; i++) {
          const index = Math.round(i * (kept.length - 1) / (MAX_GIF_FRAMES - 1));
          selected.push(kept[index]);
        }
      } else {
        selected = kept;
      }
      compressed = true;
    } else if (useFirst && totalFrames > MAX_GIF_FRAMES) {
      truncated = true;
    }
    if (!selected.length) selected = decoded.slice(0, 1);

    let union = { left: 128, top: 128, right: 0, bottom: 0, found: false };
    for (const frame of selected) {
      const bounds = pixelsBounds(frame.px);
      if (!bounds.found) continue;
      union.left = Math.min(union.left, bounds.left);
      union.top = Math.min(union.top, bounds.top);
      union.right = Math.max(union.right, bounds.right);
      union.bottom = Math.max(union.bottom, bounds.bottom);
      union.found = true;
    }
    if (!union.found) union = { left: 0, top: 0, right: 128, bottom: 128 };
    const frames = selected.map((frame) => cropToRgb565(frame.px, union.left, union.top, union.right, union.bottom));
    const totalBytes = frames.reduce((sum, frame) => sum + frame.length, 0);
    const delay = Math.max(20, Math.min(255, Math.round(sourceDuration / selected.length)));
    return {
      frames,
      left: union.left,
      top: union.top,
      right: union.right,
      bottom: union.bottom,
      delay,
      name: file.name,
      preview: selected.map((frame) => frame.px),
      previewDelays: selected.map(() => delay),
      count: frames.length,
      totalBytes,
      totalDuration: delay * selected.length,
      originalDuration: sourceDuration,
      compressed,
      truncated,
    };
  } finally {
    decoder.close();
  }
}

function clearScreenPreview() {
  stopPreview();
  screenCtx.fillStyle = "#000";
  screenCtx.fillRect(0, 0, 128, 128);
  state.image = null;
  state.screen.rawFile = null;
  state.screen.frameIndex = 0;
  $("#uploadImage").disabled = true;
  $("#imgArea").textContent = "—";
  $("#imgBytes").textContent = "—";
  $("#imgName").textContent = "—";
  $("#imgFrames").textContent = "—";
  $("#imgDuration").textContent = "—";
  updatePlaybackControls();
}

function loadTestPattern() {
  stopPreview();
  state.screen.rawFile = null;
  state.screen.frameIndex = 0;
  state.screen.playing = false;
  const ctx = screenCtx;
  const grad = ctx.createLinearGradient(0, 0, 128, 128);
  grad.addColorStop(0, "#1f2b37");
  grad.addColorStop(0.5, "#2b3d34");
  grad.addColorStop(1, "#3b341f");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 128, 128);
  ctx.strokeStyle = "#ffcf18";
  ctx.lineWidth = 2;
  ctx.strokeRect(5, 5, 118, 118);
  ctx.fillStyle = "#f2f2ef";
  ctx.textAlign = "center";
  ctx.font = "bold 15px 'Segoe UI', sans-serif";
  ctx.fillText("Harmony", 64, 52);
  ctx.fillStyle = "#ffcf18";
  ctx.font = "bold 10px Consolas, monospace";
  ctx.fillText("X820 ULTRA · 128×128", 64, 72);
  ctx.fillStyle = "#9cc7a4";
  ctx.font = "10px Consolas, monospace";
  ctx.fillText(new Date().toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" }), 64, 94);
  const px = ctx.getImageData(0, 0, 128, 128).data;
  const img = {
    frames: [cropToRgb565(px, 0, 0, 128, 128)],
    left: 0,
    top: 0,
    right: 128,
    bottom: 128,
    delay: 0,
    name: "patron-prueba.png",
    preview: [px],
    previewDelays: [0],
    count: 1,
    totalDuration: 0,
  };
  state.image = img;
  updateScreenMeta(img);
  startPreview();
  $("#uploadImage").disabled = false;
  toast("Test pattern ready to upload.", "ok");
}

async function handleFile(file, options = {}) {
  if (!file) return;
  if (!file.type.startsWith("image/")) {
    toast("Select an image file.", "err");
    return;
  }
  state.screen.rawFile = file;
  state.screen.frameIndex = 0;
  state.screen.playing = true;
  stopPreview();
  state.image = null;
  $("#uploadImage").disabled = true;
  $("#imgArea").textContent = "—";
  $("#imgBytes").textContent = "—";
  $("#imgName").textContent = "Reading…";
  $("#imgFrames").textContent = "—";
  $("#imgDuration").textContent = "—";
  try {
    if (file.type === "image/gif") {
      let gif = await decodeGif(file, options.strategy ? { strategy: options.strategy } : {});
      if (gif?.needsChoice) {
        const choice = await chooseGifStrategy(gif.frameCount);
        if (choice === "cancel") {
          clearScreenPreview();
          return;
        }
        state.screen.lastGifStrategy = choice;
        gif = await decodeGif(file, { strategy: choice });
      }
      if (gif) {
        if (gif.totalBytes > GIF_COMPRESS_BYTES && !options.skipSizePrompt) {
          const sizeChoice = await chooseGifSize(gif);
          if (sizeChoice === "cancel") {
            clearScreenPreview();
            return;
          }
          state.screen.lastGifSizeChoice = sizeChoice;
          if (sizeChoice === "compress") {
            gif = compressGifToBytes(gif, GIF_COMPRESS_BYTES);
          }
        } else if (gif.totalBytes > GIF_COMPRESS_BYTES && state.screen.lastGifSizeChoice === "compress") {
          gif = compressGifToBytes(gif, GIF_COMPRESS_BYTES);
        }
        state.image = gif;
        updateScreenMeta(gif);
        startPreview();
        $("#uploadImage").disabled = false;
        if (!options.silentToast) {
          if (gif.sizeCompressed) toast(`GIF compressed to ${gif.count} frames to reduce size.`, "ok");
          else if (gif.compressed) toast(`GIF compressed to ${gif.count} frames.`, "ok");
          else if (gif.truncated) toast(`The first ${gif.count} frames will be used.`, "ok");
        }
        return;
      }
      toast("This browser cannot animate GIFs; the first frame will be used.", "err");
    }
    const bmp = await createImageBitmap(file);
    try {
      drawCover(screenCtx, bmp, bmp.width, bmp.height);
    } finally {
      bmp.close?.();
    }
    const px = screenCtx.getImageData(0, 0, 128, 128).data;
    const bounds = pixelsBounds(px);
    const img = {
      frames: [cropToRgb565(px, bounds.left, bounds.top, bounds.right, bounds.bottom)],
      left: bounds.left,
      top: bounds.top,
      right: bounds.right,
      bottom: bounds.bottom,
      delay: 0,
      name: file.name,
      preview: [px],
      previewDelays: [0],
      count: 1,
      totalDuration: 0,
    };
    state.image = img;
    updateScreenMeta(img);
    startPreview();
    $("#uploadImage").disabled = false;
  } catch (err) {
    stopPreview();
    state.image = null;
    screenCtx.fillStyle = "#000";
    screenCtx.fillRect(0, 0, 128, 128);
    $("#imgName").textContent = "—";
    $("#imgFrames").textContent = "—";
    $("#imgDuration").textContent = "—";
    toast("Could not read that image: " + err.message, "err");
  }
}

function toBase64(u8) {
  let s = "";
  const chunk = 0x8000;
  for (let i = 0; i < u8.length; i += chunk) {
    s += String.fromCharCode(...u8.subarray(i, i + chunk));
  }
  return btoa(s);
}

async function confirmWirelessUpload() {
  let link = "unknown";
  try {
    link = (await api("/api/connection"))?.link || "unknown";
  } catch { /* never block an upload because the link could not be read */ }
  if (link !== "wireless") return link;
  const ok = await confirmDialog(
    "Wireless upload is slow",
    "Over the 2.4G receiver a 128×128 frame takes about 30 seconds, so an animation can take several minutes. The USB cable uploads the same image in a few seconds. Upload over the 2.4G receiver anyway?",
    "Upload anyway",
    "primary",
  );
  return ok ? link : null;
}

async function uploadImage() {
  if (!state.image) return;
  const img = state.image;
  const link = await confirmWirelessUpload();
  if (!link) return;
  const btn = $("#uploadImage");
  const bar = $("#uploadProgress");
  const fill = bar.querySelector("span");
  const totalBytes = img.frames.reduce((sum, frame) => sum + frame.length, 0);
  // The receiver relays a report at a time, so it is an order of magnitude
  // slower than the cable; keep the progress bar honest for both.
  const bytesPerSecond = link === "wireless" ? 1000 : 12000;
  const estimated = Math.max(3, totalBytes / bytesPerSecond);
  const started = performance.now();
  if (uploadTimer) clearInterval(uploadTimer);
  btn.disabled = true;
  $("#clearImage").disabled = true;
  $("#fileInput").disabled = true;
  if ($("#testScreen")) $("#testScreen").disabled = true;
  const transformButtons = $$("#screenFitGroup button, #screenRotateGroup button");
  transformButtons.forEach((b) => { b.disabled = true; });
  bar.classList.remove("hidden");
  fill.style.width = "4%";
  uploadTimer = setInterval(() => {
    const pct = Math.min(92, 4 + ((performance.now() - started) / 1000 / estimated) * 88);
    fill.style.width = `${pct}%`;
  }, 200);
  try {
    const result = await api("/api/screen/image", {
      method: "POST",
      body: {
        left: img.left,
        top: img.top,
        right: img.right,
        bottom: img.bottom,
        delay: img.delay,
        pin: $("#screenPinPage")?.checked !== false,
        frames: img.frames.map(toBase64),
      },
    });
    fill.style.width = "100%";
    toast(img.count > 1
      ? `Animation sent (${img.count} frames).`
      : "Image sent to the screen.", "ok");
    if (result?.pinned) {
      toast("Page pinned: the screen will not fall back to the previous image on its own.", "ok");
    } else if (result?.pinError) {
      toast("The image was uploaded but the page could not be pinned. Use “Keep page”.", "err");
    }
  } catch (err) {
    fill.style.width = "0%";
    toast(err.message, "err", "Could not upload");
  } finally {
    clearInterval(uploadTimer);
    uploadTimer = null;
    setTimeout(() => { bar.classList.add("hidden"); fill.style.width = "0%"; }, 900);
    btn.disabled = !state.image;
    $("#clearImage").disabled = false;
    $("#fileInput").disabled = false;
    if ($("#testScreen")) $("#testScreen").disabled = false;
    transformButtons.forEach((b) => { b.disabled = false; });
  }
}

function bindScreen() {
  const input = $("#fileInput");
  const drop = $("#dropZone");
  input.addEventListener("change", async () => {
    const file = input.files?.[0];
    input.value = "";
    await handleFile(file);
  });
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("drag"); }));
  drop.addEventListener("drop", (e) => handleFile(e.dataTransfer?.files?.[0]));
  $("#uploadImage").addEventListener("click", uploadImage);
  $("#clearImage").addEventListener("click", clearScreenPreview);
  $("#testScreen")?.addEventListener("click", loadTestPattern);

  $$("#screenFitGroup button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.screen.fit = btn.dataset.fit || "cover";
      $$("#screenFitGroup button").forEach((b) => b.classList.toggle("active", b === btn));
      if (state.screen.rawFile) {
        handleFile(state.screen.rawFile, {
          strategy: state.screen.lastGifStrategy,
          skipSizePrompt: true,
          silentToast: true,
        });
      }
    });
  });

  $$("#screenRotateGroup button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.screen.rotate = Number(btn.dataset.rotate) || 0;
      $$("#screenRotateGroup button").forEach((b) => b.classList.toggle("active", b === btn));
      if (state.screen.rawFile) {
        handleFile(state.screen.rawFile, {
          strategy: state.screen.lastGifStrategy,
          skipSizePrompt: true,
          silentToast: true,
        });
      }
    });
  });

  $("#screenTogglePlay")?.addEventListener("click", () => {
    if (!state.image || state.image.preview.length <= 1) return;
    state.screen.playing = !state.screen.playing;
    if (state.screen.playing) startPreview();
    else { stopPreview(); updatePlaybackControls(); }
  });
  $("#screenPrevFrame")?.addEventListener("click", () => {
    if (!state.image || state.image.preview.length <= 1) return;
    state.screen.playing = false;
    stopPreview();
    const total = state.image.preview.length;
    state.screen.frameIndex = ((state.screen.frameIndex || 0) - 1 + total) % total;
    startPreview();
  });
  $("#screenNextFrame")?.addEventListener("click", () => {
    if (!state.image || state.image.preview.length <= 1) return;
    state.screen.playing = false;
    stopPreview();
    const total = state.image.preview.length;
    state.screen.frameIndex = ((state.screen.frameIndex || 0) + 1) % total;
    startPreview();
  });
  $("#syncClock").addEventListener("click", async () => {
    try { await api("/api/screen/clock", { method: "POST", body: {} }); toast("Clock synchronized.", "ok"); }
    catch (err) { toast(err.message, "err"); }
  });

  $("#menuSeconds").addEventListener("input", () => { $("#menuSecondsOut").textContent = $("#menuSeconds").value; });

  let playbackMode = "stay";
  try {
    playbackMode = localStorage.getItem("harmony.screenPlayback.v1") === "cycle" ? "cycle" : "stay";
    const savedSeconds = Number(localStorage.getItem("harmony.screenPlaybackSeconds.v1"));
    if (Number.isFinite(savedSeconds) && savedSeconds >= 2 && savedSeconds <= 60) {
      $("#menuSeconds").value = String(savedSeconds);
      $("#menuSecondsOut").textContent = String(savedSeconds);
    }
  } catch { /* localStorage unavailable */ }
  const refreshPlaybackMode = () => {
    $$("#screenPlaybackMode button").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.playback === playbackMode);
    });
    $("#screenCycleField").style.display = playbackMode === "cycle" ? "" : "none";
  };
  $$("#screenPlaybackMode button").forEach((btn) => {
    btn.addEventListener("click", () => {
      playbackMode = btn.dataset.playback === "cycle" ? "cycle" : "stay";
      refreshPlaybackMode();
    });
  });
  refreshPlaybackMode();

  const applyPlayback = async (autoCycle) => {
    const btn = autoCycle ? $("#applyPlayback") : $("#stayOnPage");
    setButtonBusy(btn, true, "Applying…");
    try {
      const seconds = Number($("#menuSeconds").value) || 10;
      await api("/api/screen/menu", {
        method: "POST",
        body: { autoCycle, seconds },
      });
      playbackMode = autoCycle ? "cycle" : "stay";
      refreshPlaybackMode();
      try {
        localStorage.setItem("harmony.screenPlayback.v1", playbackMode);
        localStorage.setItem("harmony.screenPlaybackSeconds.v1", String(seconds));
      } catch { /* ignore */ }
      toast(
        autoCycle ? `Auto rotate every ${seconds} s.` : "Page pinned: the screen no longer changes on its own.",
        "ok",
      );
    } catch (err) {
      toast(err.message, "err", "Could not change the playback mode");
    } finally {
      setButtonBusy(btn, false);
    }
  };
  $("#applyPlayback").addEventListener("click", () => applyPlayback(playbackMode === "cycle"));
  $("#stayOnPage").addEventListener("click", () => applyPlayback(false));

  clearScreenPreview();
}

/* -------------------------------------------------------------------- keys */
async function loadKeys() {
  if (!state.status?.connected) return;
  const request = ++state.keysRequest;
  const profile = Number($("#keyProfile").value);
  const layer = Number($("#keyLayer").value);
  state.keysLoading = true;
  $("#keyboardLoading").classList.remove("hidden");
  $("#keyboard").setAttribute("aria-busy", "true");
  $("#reloadKeys").disabled = true;
  $("#keyDetails").classList.add("hidden");
  try {
    const data = await api(`/api/keys?profile=${profile}&layer=${layer}`);
    if (request !== state.keysRequest) return;
    state.profile = profile;
    state.layer = layer;
    state.keys = data.keys;
    renderKeyboard();
    if (state.selected) {
      const again = state.keys.find((k) => k.index === state.selected.index && k.code === state.selected.code);
      if (again) selectKey(again, false, true);
      else { state.selected = null; $("#keyEmpty").classList.remove("hidden"); }
    }
  } catch (err) {
    if (request !== state.keysRequest) return;
    state.keys = null;
    state.selected = null;
    $("#keyboard").innerHTML = "";
    $("#keyEmpty").classList.remove("hidden");
    toast(err.message, "err", "Could not read the matrix");
  } finally {
    if (request === state.keysRequest) {
      state.keysLoading = false;
      $("#keyboardLoading").classList.add("hidden");
      $("#keyboard").setAttribute("aria-busy", "false");
      $("#reloadKeys").disabled = false;
      updateKeyActions();
    }
  }
}

function renderKeyboard() {
  const kb = $("#keyboard");
  kb.innerHTML = "";
  if (!state.keys) return;
  const W = state.layout?.width || 773;
  const H = state.layout?.height || 299;
  for (const key of state.keys) {
    if (key.type === "knob") continue;
    if (key.type === "knob-group") {
      const wheel = document.createElement("button");
      wheel.type = "button";
      wheel.className = "key knob-wheel";
      wheel.style.left = `${(key.x / W) * 100}%`;
      wheel.style.top = `${(key.y / H) * 100}%`;
      wheel.style.width = `${(key.w / W) * 100}%`;
      wheel.style.height = `${(key.h / H) * 100}%`;
      wheel.setAttribute("aria-label", "Wheel: select turn or press");
      wheel.title = "Wheel: turn left, press and turn right";
      wheel.innerHTML = '<span aria-hidden="true">●</span>';
      wheel.addEventListener("click", () => {
        const parts = state.keys.filter((item) => item.type === "knob");
        const chosen = parts.find((item) => item.code === state.selected?.code) || parts.find((item) => item.code === "AudioVolumeMute") || parts[0];
        if (chosen) selectKey(chosen);
      });
      kb.appendChild(wheel);
      continue;
    }
    const el = document.createElement("button");
    el.type = "button";
    el.className = "key";
    el.style.left = `${(key.x / W) * 100}%`;
    el.style.top = `${(key.y / H) * 100}%`;
    el.style.width = `${(key.w / W) * 100}%`;
    el.style.height = `${(key.h / H) * 100}%`;
    el.dataset.index = key.index ?? "";
    el.dataset.code = key.code;
    const current = key.current || { type: "none", label: "—" };
    el.title = `${pretty(key.label)} → ${pretty(current.label || "—")}`;

    if (key.type === "knob") el.classList.add("key--knob");
    if (current.type === "macro") el.classList.add("key--macro");
    if (current.type === "disabled") el.classList.add("key--off");
    if (current.type === "fn") el.classList.add("key--fn");
    if (current.label && key.defaultLabel && current.label !== key.defaultLabel && current.type !== "disabled" && current.type !== "fn") {
      el.classList.add("key--changed");
    }
    if ((key.label || "").length > 5) el.classList.add("key--wide-label");
    el.textContent = pretty(current.label || key.label);
    el.addEventListener("click", () => selectKey(key));
    kb.appendChild(el);
  }
}

// Visual feedback only: keyboard events are never stored or sent to the server.
window.addEventListener("keydown", (event) => {
  if (!$("#page-keys").classList.contains("active") || event.repeat || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName)) return;
  const key = $$(".key", $("#keyboard")).find((element) => element.dataset.code === event.code);
  if (!key) return;
  key.classList.add("input-pulse");
  clearTimeout(key.pulseTimer);
  key.pulseTimer = setTimeout(() => key.classList.remove("input-pulse"), 300);
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const keyboard = $("#keyboard");
  const ripple = document.createElement("span");
  ripple.className = "key-ripple";
  ripple.style.left = `${key.offsetLeft + key.offsetWidth / 2}px`;
  ripple.style.top = `${key.offsetTop + key.offsetHeight / 2}px`;
  keyboard.appendChild(ripple);
  setTimeout(() => ripple.remove(), 650);
});

const CODE_TO_HID = {
  KeyA: 4, KeyB: 5, KeyC: 6, KeyD: 7, KeyE: 8, KeyF: 9, KeyG: 10, KeyH: 11, KeyI: 12,
  KeyJ: 13, KeyK: 14, KeyL: 15, KeyM: 16, KeyN: 17, KeyO: 18, KeyP: 19, KeyQ: 20, KeyR: 21,
  KeyS: 22, KeyT: 23, KeyU: 24, KeyV: 25, KeyW: 26, KeyX: 27, KeyY: 28, KeyZ: 29,
  Digit1: 30, Digit2: 31, Digit3: 32, Digit4: 33, Digit5: 34,
  Digit6: 35, Digit7: 36, Digit8: 37, Digit9: 38, Digit0: 39,
  Enter: 40, Escape: 41, Backspace: 42, Tab: 43, Space: 44,
  Minus: 45, Equal: 46, BracketLeft: 47, BracketRight: 48, Backslash: 49,
  Semicolon: 51, Quote: 52, Backquote: 53, Comma: 54, Period: 55, Slash: 56, CapsLock: 57,
  F1: 58, F2: 59, F3: 60, F4: 61, F5: 62, F6: 63, F7: 64, F8: 65, F9: 66, F10: 67, F11: 68, F12: 69,
  PrintScreen: 70, ScrollLock: 71, Pause: 72, Insert: 73, Home: 74, PageUp: 75,
  Delete: 76, End: 77, PageDown: 78, ArrowRight: 79, ArrowLeft: 80, ArrowDown: 81, ArrowUp: 82,
  ControlLeft: 224, ShiftLeft: 225, AltLeft: 226, MetaLeft: 227,
  ControlRight: 228, ShiftRight: 229, AltRight: 230, MetaRight: 231,
};

function hidLabelFromKeycodes(hid) {
  for (const group of state.keycodes || []) {
    for (const item of group.keys || []) {
      if (item.hid === hid) return item.label;
    }
  }
  return `HID ${hid}`;
}

function setKeyAssignMode(mode) {
  state.keyAssignMode = mode;
  $$("#keyAssignModeGroup button").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.assignMode === mode);
  });
  $("#keyAssignPaneKey")?.classList.toggle("hidden", mode !== "key");
  $("#keyAssignPaneCombo")?.classList.toggle("hidden", mode !== "combo");
  $("#keyAssignPaneMacro")?.classList.toggle("hidden", mode !== "macro");
  updateKeyActions();
}

function populateComboAndMacroSelects() {
  const comboMain = $("#comboMainKey");
  if (comboMain && !comboMain.options.length) {
    const basic = [];
    for (const group of state.keycodes || []) {
      for (const k of group.keys || []) {
        if (k.hid >= 4 && k.hid <= 231) basic.push(k);
      }
    }
    comboMain.innerHTML = basic.map((k) => `<option value="${k.hid}">${escapeHtml(k.label)}</option>`).join("");
  }
  const macroSel = $("#keyMacroSlot");
  if (macroSel) {
    const cur = macroSel.value || "0";
    macroSel.innerHTML = Array.from({ length: 50 }, (_, i) => {
      const custom = state.macros.names?.[i];
      const label = custom ? `Slot ${i + 1} · ${custom}` : `Slot ${i + 1}`;
      return `<option value="${i}">${escapeHtml(label)}</option>`;
    }).join("");
    macroSel.value = cur;
  }
}

function selectKey(key, scroll = true, restoring = false) {
  if (!restoring && (state.keysLoading || state.keyWriting)) return;
  state.selected = key;
  $$(".key", $("#keyboard")).forEach((el) => el.classList.toggle("selected", el.classList.contains("knob-wheel") ? key.type === "knob" : el.dataset.index === String(key.index)));
  $("#keyEmpty").classList.add("hidden");
  $("#keyDetails").classList.remove("hidden");
  const knobLabels = { AudioVolumeDown: "Turn left", AudioVolumeMute: "Press", AudioVolumeUp: "Turn right" };
  const knob = key.type === "knob";
  $("#knobOptions").classList.toggle("hidden", !knob);
  if (knob) {
    const actions = $("#knobActions");
    actions.innerHTML = "";
    for (const code of ["AudioVolumeDown", "AudioVolumeMute", "AudioVolumeUp"]) {
      const part = state.keys.find((item) => item.type === "knob" && item.code === code);
      if (!part) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "ghost small";
      button.classList.toggle("active", part.code === key.code);
      button.setAttribute("aria-pressed", String(part.code === key.code));
      button.textContent = knobLabels[code];
      button.title = `Actual: ${pretty(part.current?.label || "—")}`;
      button.addEventListener("click", () => selectKey(part, false));
      actions.appendChild(button);
    }
  }
  $("#selKeyName").textContent = knob ? `Wheel · ${knobLabels[key.code] || pretty(key.label)}` : pretty(key.label || key.code);
  $("#selKeySlot").textContent = key.index != null ? `Slot ${key.index}` : "—";
  $("#selCurrent").textContent = pretty(key.current?.label || "—");
  $("#selDefault").textContent = pretty(key.defaultLabel || "—");
  const type = key.current?.type || "none";
  const typeLabels = { key: "Key", combo: "Combo", macro: "Macro", mouse: "Mouse", fn: "Fn", disabled: "Disabled", function: "Function", none: "—" };
  $("#selType").textContent = typeLabels[type] || type;

  populateComboAndMacroSelects();
  if (type === "macro") {
    $("#keyMacroSlot").value = String(key.current?.macroIndex ?? 0);
    $("#keyMacroMode").value = String(key.current?.macroMode ?? 0);
    setKeyAssignMode("macro");
  } else if (type === "combo" && Array.isArray(key.group)) {
    $("#comboMod1").value = String(key.group[1] || 224);
    $("#comboMainKey").value = String(key.group[2] || 4);
    $("#comboMod2").value = String(key.group[3] || 0);
    setKeyAssignMode("combo");
  } else {
    setKeyAssignMode("key");
  }

  $("#keySearch").value = "";
  renderKeyTargets(key.current?.hid);
  updateKeyActions();
  if (scroll && window.innerWidth < 960) {
    $("#keyPanel").scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function renderKeyTargets(selected = $("#keyTarget").value) {
  const key = state.selected;
  if (!key) return;
  const target = $("#keyTarget");
  const query = $("#keySearch").value.trim().normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  target.innerHTML = "";
  const currentHid = key.current?.hid;
  let count = 0;
  for (const group of state.keycodes) {
    const og = document.createElement("optgroup");
    og.label = group.group;
    for (const k of group.keys) {
      const searchable = `${group.group} ${k.label}`.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
      if (query && !searchable.includes(query)) continue;
      const opt = document.createElement("option");
      opt.value = String(k.hid);
      opt.textContent = k.label;
      og.appendChild(opt);
      count++;
    }
    if (og.children.length) target.appendChild(og);
  }
  if (!query && currentHid != null) {
    const exists = [...target.options].some((o) => o.value === String(currentHid));
    if (!exists) {
      const opt = document.createElement("option");
      opt.value = String(currentHid);
      opt.textContent = `Actual: ${pretty(key.current.label)}`;
      target.prepend(opt);
    }
  }
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = count ? "Select a function" : "No results";
  target.prepend(placeholder);
  target.value = selected != null && [...target.options].some((o) => o.value === String(selected)) ? String(selected) : "";
  $("#keySearchHelp").textContent = query ? `${count} ${count === 1 ? "resultado" : "resultados"}` : "Search by name or category.";
  updateKeyActions();
}

function updateKeyActions() {
  const key = state.selected;
  const busy = state.keysLoading || state.keyWriting;
  const blocked = !key || key.remappable === false || key.index == null;
  const mode = state.keyAssignMode || "key";
  const canApply = mode === "key" ? $("#keyTarget").value !== "" : true;
  $("#applyKey").disabled = busy || blocked || !canApply;
  $("#resetKey").disabled = busy || blocked;
  $("#disableKey").disabled = busy || blocked;
  $("#keySearch").disabled = busy || blocked;
  $("#keyTarget").disabled = busy || blocked || $("#keyTarget").options.length <= 1;
  if ($("#captureKeyBtn")) $("#captureKeyBtn").disabled = busy || blocked;
  $("#applyKey").title = blocked && key ? "This key cannot be reassigned." : "";
}

async function applyKey(hid, reset = false, button = $("#applyKey"), customGroup = null) {
  const key = state.selected;
  if (!key || key.index == null || key.remappable === false || state.keysLoading || state.keyWriting) return;
  if (!reset && !customGroup && (hid === "" || hid == null)) return;
  state.keyWriting = true;
  const originalLabel = button.textContent;
  button.textContent = "Saving…";
  $("#keyProfile").disabled = $("#keyLayer").disabled = true;
  $("#reloadKeys").disabled = true;
  updateKeyActions();
  try {
    const body = { profile: state.profile, layer: state.layer, index: key.index };
    if (reset) body.reset = true;
    else if (customGroup) body.group = customGroup;
    else body.hid = Number(hid);
    await api("/api/keys", { method: "POST", body });
    toast(reset ? "Key reset." : "Key updated.", "ok");
    state.keyWriting = false;
    await loadKeys();
  } catch (err) {
    toast(err.message, "err", "Could not change");
  } finally {
    state.keyWriting = false;
    button.textContent = originalLabel;
    $("#keyProfile").disabled = $("#keyLayer").disabled = false;
    $("#reloadKeys").disabled = false;
    updateKeyActions();
  }
}

async function exportKeysBackup() {
  const btn = $("#exportKeysBtn");
  setButtonBusy(btn, true, "Exporting…");
  try {
    const data = await api("/api/keys/backup");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "harmony-keys-backup.json";
    a.click();
    URL.revokeObjectURL(url);
    toast("JSON backup exported (profiles 0 and 1, base and Fn layers).", "ok");
  } catch (err) {
    toast(err.message, "err", "Could not export");
  } finally {
    setButtonBusy(btn, false);
  }
}

async function importKeysBackup(file) {
  if (!file) return;
  const btn = $("#importKeysBtn");
  try {
    const text = await file.text();
    const parsed = JSON.parse(text);
    if (!parsed?.profiles || typeof parsed.profiles !== "object") {
      throw new Error("The JSON file does not contain valid key profiles.");
    }
    const ok = await confirmDialog(
      "Restore key backup",
      "The profiles and layers in the file will be written straight to the keyboard and read back for verification. The Fn key is protected automatically.",
      "Restore now",
    );
    if (!ok) return;
    setButtonBusy(btn, true, "Restoring…");
    const res = await api("/api/keys/restore", { method: "POST", body: { profiles: parsed.profiles } });
    toast(`Restored and verified ${res.restoredLayers} key layers.`, "ok");
    await loadKeys();
  } catch (err) {
    toast(err.message, "err", "Could not restore the backup");
  } finally {
    setButtonBusy(btn, false);
  }
}

function bindKeys() {
  $("#reloadKeys").addEventListener("click", loadKeys);
  $("#keyProfile").addEventListener("change", loadKeys);
  $("#keyLayer").addEventListener("change", loadKeys);
  $("#keySearch").addEventListener("input", () => renderKeyTargets());
  $("#keyTarget").addEventListener("change", updateKeyActions);

  $$("#keyAssignModeGroup button").forEach((btn) => {
    btn.addEventListener("click", () => setKeyAssignMode(btn.dataset.assignMode));
  });

  $("#captureKeyBtn")?.addEventListener("click", () => {
    const btn = $("#captureKeyBtn");
    state.capturingKey = !state.capturingKey;
    btn.classList.toggle("capturing", state.capturingKey);
    btn.textContent = state.capturingKey
      ? "Press any key now… (Esc cancels)"
      : "Press a physical key to capture…";
  });

  window.addEventListener("keydown", (event) => {
    if (!state.capturingKey) return;
    event.preventDefault();
    event.stopPropagation();
    const btn = $("#captureKeyBtn");
    state.capturingKey = false;
    if (btn) {
      btn.classList.remove("capturing");
      btn.textContent = "Press a physical key to capture…";
    }
    const hid = CODE_TO_HID[event.code];
    if (!hid) {
      toast("That physical key was not recognized.", "err");
      return;
    }
    $("#keySearch").value = "";
    renderKeyTargets(hid);
    toast(`Key captured: ${hidLabelFromKeycodes(hid)}. Press “Apply change” to save it.`, "ok");
  }, true);

  $("#applyKey").addEventListener("click", () => {
    const mode = state.keyAssignMode || "key";
    if (mode === "combo") {
      const mod1 = Number($("#comboMod1").value) & 0xFF;
      const main = Number($("#comboMainKey").value) & 0xFF;
      const mod2 = Number($("#comboMod2").value) & 0xFF;
      applyKey(null, false, $("#applyKey"), [0, mod1, main, mod2]);
    } else if (mode === "macro") {
      const slot = Math.max(0, Math.min(49, Number($("#keyMacroSlot").value) || 0));
      const macroMode = Math.max(0, Math.min(2, Number($("#keyMacroMode").value) || 0));
      applyKey(null, false, $("#applyKey"), [9, macroMode, slot, 0]);
    } else {
      applyKey($("#keyTarget").value);
    }
  });
  $("#resetKey").addEventListener("click", () => applyKey(null, true, $("#resetKey")));
  $("#disableKey").addEventListener("click", () => applyKey(0, false, $("#disableKey")));

  $("#exportKeysBtn")?.addEventListener("click", exportKeysBackup);
  $("#importKeysBtn")?.addEventListener("click", () => $("#importKeysInput")?.click());
  $("#importKeysInput")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    importKeysBackup(file);
  });
}

/* ------------------------------------------------------------------ macros */
const MACRO_NAMES_KEY = "harmony.macroNames.v1";

function loadMacroNames() {
  try {
    state.macros.names = JSON.parse(localStorage.getItem(MACRO_NAMES_KEY) || "{}") || {};
  } catch {
    state.macros.names = {};
  }
}

function saveMacroNames() {
  try {
    localStorage.setItem(MACRO_NAMES_KEY, JSON.stringify(state.macros.names));
  } catch { /* ignore */ }
}

function macroEventByteLen(ev) {
  const delay = Math.max(0, Math.min(65535, Number(ev.delayMs) || 0));
  if (ev.kind === "mouseMove") return delay >= 1 && delay <= 127 ? 4 : 6;
  return delay >= 1 && delay <= 127 ? 2 : 4;
}

function calcMacroBytes(macro) {
  const events = macro?.events || [];
  return 2 + events.reduce((sum, ev) => sum + macroEventByteLen(ev), 0) + 4;
}

function renderMacroSlotList() {
  const list = $("#macroSlotList");
  if (!list) return;
  const names = state.macros.names || {};
  const namedCount = Object.keys(names).filter((k) => names[k]?.trim()).length;
  $("#macroNamedCount").textContent = `${namedCount} named`;
  list.innerHTML = "";
  for (let slot = 0; slot < 50; slot++) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `macro-slot-item${state.macros.slot === slot ? " active" : ""}`;
    const custom = names[slot]?.trim();
    btn.innerHTML = `
      <span class="macro-slot-num">#${String(slot + 1).padStart(2, "0")}</span>
      <span class="ellipsis" style="flex:1">${escapeHtml(custom || `Macro ${slot + 1}`)}</span>
    `;
    btn.addEventListener("click", () => selectMacroSlot(slot));
    list.appendChild(btn);
  }
  populateComboAndMacroSelects();
}

function renderMacroEditor() {
  const slot = state.macros.slot;
  const macro = state.macros.macro || { repeat: 1, events: [] };
  const custom = state.macros.names?.[slot] || "";
  $("#macroTitle").textContent = custom ? `Slot ${slot + 1} · ${custom}` : `Slot ${slot + 1}`;
  $("#macroName").value = custom;
  $("#macroRepeat").value = String(macro.repeat || 1);

  const bytes = calcMacroBytes(macro);
  const over = bytes > 256;
  $("#macroSubtitle").textContent = state.macros.recording
    ? `Recording sequence… (${state.macros.recordEvents.length} events)`
    : `${macro.events.length} ${macro.events.length === 1 ? "event" : "events"} · ${bytes} / 256 bytes`;
  const badge = $("#macroBytesBadge");
  badge.textContent = `${bytes} / 256 B`;
  badge.className = `pill ${over ? "off" : "on"}`;
  $("#macroSaveBtn").disabled = over || state.macros.recording;

  const box = $("#macroEventsList");
  box.innerHTML = "";
  if (!macro.events.length) {
    box.innerHTML = '<div class="key-empty" style="min-height:160px"><strong>No events in this slot</strong><p>Press “Record sequence” and type on your keyboard, or add steps manually.</p></div>';
    return;
  }

  const basicKeys = [];
  for (const group of state.keycodes || []) {
    for (const k of group.keys || []) {
      if (k.hid >= 4 && k.hid <= 231) basicKeys.push(k);
    }
  }

  macro.events.forEach((ev, idx) => {
    const row = document.createElement("div");
    row.className = "macro-event-row";

    const num = document.createElement("span");
    num.className = "mono muted";
    num.textContent = String(idx + 1).padStart(2, "0");

    const kindSel = document.createElement("select");
    kindSel.innerHTML = `
      <option value="key">Key</option>
      <option value="mouseButton">Mouse click</option>
      <option value="mouseMove">Mouse move</option>
    `;
    kindSel.value = ev.kind || "key";
    kindSel.addEventListener("change", () => {
      const nextKind = kindSel.value;
      if (nextKind === "key") macro.events[idx] = { kind: "key", usage: 4, pressed: true, delayMs: ev.delayMs ?? 25 };
      else if (nextKind === "mouseButton") macro.events[idx] = { kind: "mouseButton", button: 0, pressed: true, delayMs: ev.delayMs ?? 25 };
      else macro.events[idx] = { kind: "mouseMove", dx: 10, dy: 0, delayMs: ev.delayMs ?? 20 };
      renderMacroEditor();
    });

    const targetWrap = document.createElement("div");
    const actionWrap = document.createElement("div");

    if (ev.kind === "mouseMove") {
      targetWrap.innerHTML = `<input type="number" min="-127" max="127" value="${Number(ev.dx) || 0}" title="X offset">`;
      actionWrap.innerHTML = `<input type="number" min="-127" max="127" value="${Number(ev.dy) || 0}" title="Y offset">`;
      targetWrap.querySelector("input").addEventListener("change", (e) => { ev.dx = Number(e.target.value) || 0; });
      actionWrap.querySelector("input").addEventListener("change", (e) => { ev.dy = Number(e.target.value) || 0; });
    } else {
      if (ev.kind === "mouseButton") {
        const bSel = document.createElement("select");
        bSel.innerHTML = [
          [0, "Left button"],
          [1, "Right button"],
          [2, "Middle button"],
          [3, "Back"],
          [4, "Forward"],
        ].map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
        bSel.value = String(ev.button ?? 0);
        bSel.addEventListener("change", () => { ev.button = Number(bSel.value) || 0; });
        targetWrap.appendChild(bSel);
      } else {
        const kSel = document.createElement("select");
        kSel.innerHTML = basicKeys.map((k) => `<option value="${k.hid}">${escapeHtml(k.label)}</option>`).join("");
        kSel.value = String(ev.usage || 4);
        kSel.addEventListener("change", () => { ev.usage = Number(kSel.value) || 4; });
        targetWrap.appendChild(kSel);
      }

      const dirSel = document.createElement("select");
      dirSel.innerHTML = `<option value="down">Press ↓</option><option value="up">Release ↑</option>`;
      dirSel.value = ev.pressed ? "down" : "up";
      dirSel.addEventListener("change", () => { ev.pressed = dirSel.value === "down"; });
      actionWrap.appendChild(dirSel);
    }

    const delayInput = document.createElement("input");
    delayInput.type = "number";
    delayInput.min = "0";
    delayInput.max = "65535";
    delayInput.value = String(ev.delayMs ?? 25);
    delayInput.title = "Delay in milliseconds";
    delayInput.addEventListener("change", () => {
      ev.delayMs = Math.max(0, Math.min(65535, Number(delayInput.value) || 0));
      renderMacroEditor();
    });

    const actions = document.createElement("div");
    actions.className = "macro-event-actions";
    actions.innerHTML = `
      <button type="button" class="ghost small" data-act="up" title="Move up">↑</button>
      <button type="button" class="ghost small" data-act="down" title="Move down">↓</button>
      <button type="button" class="ghost small danger-text" data-act="del" title="Delete">×</button>
    `;
    actions.querySelector('[data-act="up"]').disabled = idx === 0;
    actions.querySelector('[data-act="down"]').disabled = idx === macro.events.length - 1;
    actions.querySelector('[data-act="up"]').addEventListener("click", () => {
      [macro.events[idx - 1], macro.events[idx]] = [macro.events[idx], macro.events[idx - 1]];
      renderMacroEditor();
    });
    actions.querySelector('[data-act="down"]').addEventListener("click", () => {
      [macro.events[idx + 1], macro.events[idx]] = [macro.events[idx], macro.events[idx + 1]];
      renderMacroEditor();
    });
    actions.querySelector('[data-act="del"]').addEventListener("click", () => {
      macro.events.splice(idx, 1);
      renderMacroEditor();
    });

    row.append(num, kindSel, targetWrap, actionWrap, delayInput, actions);
    box.appendChild(row);
  });
}

async function selectMacroSlot(slot, readFromHw = true) {
  state.macros.slot = slot;
  renderMacroSlotList();
  renderMacroEditor();
  if (readFromHw && state.status?.connected) {
    await readMacroFromKeyboard(true);
  }
}

async function readMacroFromKeyboard(silent = false) {
  const btn = $("#macroReadBtn");
  setButtonBusy(btn, true, "Reading…");
  try {
    const data = await api(`/api/macros?slot=${state.macros.slot}`);
    state.macros.macro = data.macro || { repeat: 1, events: [] };
    renderMacroEditor();
    if (!silent) toast(`Slot ${state.macros.slot + 1} read from the keyboard.`, "ok");
  } catch (err) {
    if (!silent) toast(err.message, "err", "Could not read the macro");
  } finally {
    setButtonBusy(btn, false);
  }
}

async function saveMacroToKeyboard() {
  const btn = $("#macroSaveBtn");
  setButtonBusy(btn, true, "Saving…");
  try {
    const slot = state.macros.slot;
    const name = $("#macroName").value.trim();
    if (name) state.macros.names[slot] = name;
    else delete state.macros.names[slot];
    saveMacroNames();
    state.macros.macro.repeat = Math.max(1, Math.min(65535, Number($("#macroRepeat").value) || 1));
    const data = await api("/api/macros", {
      method: "POST",
      body: { slot, macro: state.macros.macro },
    });
    state.macros.macro = data.macro || state.macros.macro;
    renderMacroSlotList();
    renderMacroEditor();
    toast(`Macro saved to slot ${slot + 1}.`, "ok");
  } catch (err) {
    toast(err.message, "err", "Could not save the macro");
  } finally {
    setButtonBusy(btn, false);
  }
}

function bindMacros() {
  loadMacroNames();
  renderMacroSlotList();
  renderMacroEditor();

  $("#macroName").addEventListener("input", () => {
    const slot = state.macros.slot;
    const val = $("#macroName").value.trim();
    if (val) state.macros.names[slot] = val;
    else delete state.macros.names[slot];
    saveMacroNames();
    renderMacroSlotList();
    $("#macroTitle").textContent = val ? `Slot ${slot + 1} · ${val}` : `Slot ${slot + 1}`;
  });

  $("#macroRepeat").addEventListener("change", () => {
    state.macros.macro.repeat = Math.max(1, Math.min(65535, Number($("#macroRepeat").value) || 1));
  });

  $("#macroAddKeyBtn").addEventListener("click", () => {
    state.macros.macro.events.push(
      { kind: "key", usage: 4, pressed: true, delayMs: 25 },
      { kind: "key", usage: 4, pressed: false, delayMs: 25 },
    );
    renderMacroEditor();
  });

  $("#macroAddClickBtn").addEventListener("click", () => {
    state.macros.macro.events.push(
      { kind: "mouseButton", button: 0, pressed: true, delayMs: 25 },
      { kind: "mouseButton", button: 0, pressed: false, delayMs: 25 },
    );
    renderMacroEditor();
  });

  $("#macroAddMoveBtn").addEventListener("click", () => {
    state.macros.macro.events.push({ kind: "mouseMove", dx: 15, dy: 0, delayMs: 20 });
    renderMacroEditor();
  });

  $("#macroClearBtn").addEventListener("click", () => {
    state.macros.macro.events = [];
    renderMacroEditor();
  });

  $("#macroRecordBtn").addEventListener("click", () => {
    const btn = $("#macroRecordBtn");
    if (!state.macros.recording) {
      state.macros.recording = true;
      state.macros.recordLast = performance.now();
      state.macros.recordEvents = [];
      btn.textContent = "■ Stop recording";
      btn.className = "danger small";
      renderMacroEditor();
      toast("Recording: press the key sequence, then “Stop recording”.", "ok");
    } else {
      state.macros.recording = false;
      btn.textContent = "● Record sequence";
      btn.className = "primary small";
      if (state.macros.recordEvents.length) {
        state.macros.macro.events = state.macros.recordEvents.slice();
        toast(`Captured ${state.macros.recordEvents.length} events.`, "ok");
      }
      renderMacroEditor();
    }
  });

  window.addEventListener("keydown", (event) => {
    if (!state.macros.recording || event.repeat) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(event.target?.tagName || "")) return;
    const usage = CODE_TO_HID[event.code];
    if (!usage) return;
    event.preventDefault();
    const now = performance.now();
    const delay = Math.max(5, Math.min(65535, Math.round(now - state.macros.recordLast)));
    state.macros.recordLast = now;
    state.macros.recordEvents.push({ kind: "key", usage, pressed: true, delayMs: delay });
    renderMacroEditor();
  }, true);

  window.addEventListener("keyup", (event) => {
    if (!state.macros.recording) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(event.target?.tagName || "")) return;
    const usage = CODE_TO_HID[event.code];
    if (!usage) return;
    event.preventDefault();
    const now = performance.now();
    const delay = Math.max(5, Math.min(65535, Math.round(now - state.macros.recordLast)));
    state.macros.recordLast = now;
    state.macros.recordEvents.push({ kind: "key", usage, pressed: false, delayMs: delay });
    renderMacroEditor();
  }, true);

  $("#macroSaveBtn").addEventListener("click", saveMacroToKeyboard);
  $("#macroReadBtn").addEventListener("click", () => readMacroFromKeyboard(false));
}

/* ---------------------------------------------------------------- settings */
function renderRateButtons(current) {
  const box = $("#rateButtons");
  box.innerHTML = "";
  for (const rate of state.meta?.reportRates || [8000, 4000, 2000, 1000, 500, 250, 125]) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = `${rate} Hz`;
    b.dataset.rate = rate;
    b.classList.toggle("active", rate === current);
    b.addEventListener("click", () => {
      state.rate = rate;
      $$("button", box).forEach((x) => x.classList.toggle("active", x === b));
    });
    box.appendChild(b);
  }
  state.rate = current;
}

function bindSettings() {
  $("#debounce").addEventListener("input", () => { $("#debounceOut").textContent = $("#debounce").value; });

  // Startup: a toggle button (aria-pressed) over a per-user Run value, so
  // Windows lists it in Task Manager → Startup apps and turning it off removes
  // the entry completely.
  async function refreshStartup() {
    const btn = $("#startupBtn");
    const out = $("#startupState");
    const label = $("#startupLabel");
    if (!btn || !out) return;
    try {
      const s = await api("/api/startup");
      btn.disabled = false;
      btn.setAttribute("aria-pressed", s.enabled ? "true" : "false");
      if (label) label.textContent = s.enabled ? "Starting with Windows" : "Start with Windows";
      out.classList.toggle("err", !!s.error || !!s.stale);
      if (s.error) out.textContent = "Unavailable";
      else if (!s.enabled) out.textContent = "Off";
      else out.textContent = s.stale ? "Entry points to an older copy" : "On";
      btn.title = s.enabled ? s.current : (s.command || "");
    } catch (err) {
      out.textContent = "Unavailable";
      out.classList.add("err");
      out.title = err.message;
    }
  }

  $("#startupBtn")?.addEventListener("click", async () => {
    const btn = $("#startupBtn");
    const wanted = btn.getAttribute("aria-pressed") !== "true";
    btn.disabled = true;
    try {
      await api("/api/startup", { method: "POST", body: { enabled: wanted } });
      toast(wanted ? "Harmony will start with Windows." : "Startup entry removed.", "ok");
    } catch (err) {
      toast(err.message, "err", "Could not change startup");
    } finally {
      refreshStartup();
    }
  });
  refreshStartup();

  $("#applyPerf").addEventListener("click", async () => {
    const btn = $("#applyPerf");
    setButtonBusy(btn, true, "Applying…");
    try {
      const rate = state.rate || Number($(".segmented button.active")?.dataset.rate || 1000);
      const data = await api("/api/settings", { method: "POST", body: { reportRate: rate, debounce: Number($("#debounce").value) } });
      state.status = data.status;
      renderStatus(true);
      toast("Performance updated.", "ok");
    } catch (err) {
      toast(err.message, "err", "Could not apply");
    } finally { setButtonBusy(btn, false); }
  });

  $("#applyProfile").addEventListener("click", async () => {
    const btn = $("#applyProfile");
    setButtonBusy(btn, true, "Applying…");
    try {
      const data = await api("/api/settings", {
        method: "POST",
        body: { profile: Number($("#profileSelect").value), system: $("#systemSelect").value },
      });
      state.status = data.status;
      renderStatus(true);
      toast("Profile and system updated.", "ok");
    } catch (err) {
      toast(err.message, "err", "Could not apply");
    } finally { setButtonBusy(btn, false); }
  });

  $("#applySleep").addEventListener("click", async () => {
    const btn = $("#applySleep");
    setButtonBusy(btn, true, "Applying…");
    try {
      const body = { sleep: {
        bt: Number($("#sleepBt").value) * 60,
        wired: Number($("#sleepWired").value) * 60,
        deepBt: Number($("#sleepDeepBt").value) * 60,
        deepWired: Number($("#sleepDeepWired").value) * 60,
      }};
      const data = await api("/api/settings", { method: "POST", body });
      state.status = data.status;
      renderStatus(true);
      toast("Sleep settings updated.", "ok");
    } catch (err) {
      toast(err.message, "err", "Could not apply");
    } finally { setButtonBusy(btn, false); }
  });

  $("#factoryReset").addEventListener("click", async () => {
    const ok = await confirmDialog(
      "Factory reset",
      "Profiles, macros, lighting and the screen image will be erased. The keyboard will restart and may disappear for a few seconds.",
      "Yes, reset",
    );
    if (!ok) return;
    const btn = $("#factoryReset");
    btn.disabled = true;
    try {
      await api("/api/reset", { method: "POST", body: {} });
      toast("Keyboard reset. Reconnecting…", "ok");
      setTimeout(() => loadStatus(true), 2500);
    } catch (err) {
      toast(err.message, "err", "Could not reset");
    } finally { btn.disabled = false; }
  });
}

/* -------------------------------------------------------------------- boot */
async function boot() {
  initTextRoll();
  try {
    const [meta, layout, keycodes] = await Promise.all([
      api("/api/meta"),
      api("/api/layout"),
      api("/api/keycodes"),
    ]);
    state.meta = meta;
    state.layout = layout;
    state.keycodes = keycodes;
    const version = meta.version ? `v${meta.version}` : "v—";
    if ($("#appVersion")) $("#appVersion").textContent = version;
    if ($("#infoVersion")) $("#infoVersion").textContent = version;
    buildLightPreview();
    buildHeroKeyboard();
    fillModeSelect($("#mainMode"), meta.lightModes);
    fillModeSelect($("#sideMode"), meta.sideLightModes);
    buildSidePreview();
    loadPreviewScale();
  loadMusicLevel();
  } catch (err) {
    toast("Could not load interface data: " + err.message, "err");
  }

  bindLightingTabs();
  bindLightForm("main", $("#mainReset"));
  bindLightForm("side", $("#sideReset"));
  bindLightPreset();
  bindColorEditor();
  refreshEffects();
  bindScreen();
  bindKeys();
  bindMacros();
  bindSettings();

  $("#refreshBtn").addEventListener("click", async () => {
    const btn = $("#refreshBtn");
    setButtonBusy(btn, true, "…");
    try {
      const status = await loadStatus(true);
      if (!status.connected) throw new Error(status.error || "Could not connect to the keyboard.");
      if (state.keys) await loadKeys();
      toast("Status updated.", "ok");
    } catch (err) { toast(err.message, "err"); }
    finally { setButtonBusy(btn, false); }
  });
  async function reconnect() {
    const buttons = [$("#reconnectBtn"), $("#bannerReconnect")];
    buttons.forEach((button) => setButtonBusy(button, true, "Connecting…"));
    try {
      state.status = await api("/api/reconnect", { method: "POST", body: {} });
      renderStatus(true);
      if (!state.status.connected) throw new Error(state.status.error || "Could not connect to the keyboard.");
      stopStatusWatcher();
      if ($("#page-keys").classList.contains("active")) await loadKeys();
    } catch (err) { toast(err.message, "err"); watchForKeyboard(); }
    finally { buttons.forEach((button) => setButtonBusy(button, false)); }
  }
  $("#reconnectBtn").addEventListener("click", reconnect);
  $("#bannerReconnect").addEventListener("click", reconnect);

  try {
    const conn = await api("/api/connection");
    if ($("#connMode") && conn?.mode) $("#connMode").value = conn.mode;
  } catch {
    // Older server without /api/connection; leave Auto.
  }
  $("#connMode")?.addEventListener("change", async (ev) => {
    const mode = ev.target.value;
    try {
      const res = await api("/api/connection", { method: "POST", body: { mode } });
      state.status = res.status || state.status;
      renderStatus(true);
      if (state.status?.connected) {
        toast("Connected over direct HID", "ok");
      } else {
        toast("Not connected yet — retrying…", "warn");
        watchForKeyboard();
      }
    } catch (err) {
      toast(err.message, "err", "Connection");
    }
  });

  $("#shutdownBtn").addEventListener("click", async () => {
    const ok = await confirmDialog(
      "Close Harmony",
      "The local server will stop. Keyboard settings are unchanged.",
      "Close",
    );
    if (!ok) return;
    try {
      await api("/api/shutdown", { method: "POST", body: {} });
    } catch {
      // The server may close the connection while shutting down.
    }
    document.body.innerHTML = '<div class="closed-screen"><h2>Harmony has stopped</h2><p>You can close this window.</p></div>';
  });

  await loadStatus(true);
  if (!state.status?.connected) watchForKeyboard();
  if (state.status?.connected && $("#page-keys").classList.contains("active")) await loadKeys();
  if (state.status?.connected && $("#page-macros").classList.contains("active") && !state.macros.loaded) {
    state.macros.loaded = true;
    await readMacroFromKeyboard(true);
  }

  // Restore the section from the URL last. It ran before the status read, so a
  // single error in it aborted the whole boot and a reload with #overview (or
  // any section) came back looking disconnected.
  try {
    restorePageFromHash();
  } catch (err) {
    console.error("Could not restore the section from the URL", err);
  }
  scheduleEffectsPoll();
}

function restorePageFromHash() {
  const [page, tab] = location.hash.replace("#", "").split("/");
  if (!PAGE_META[page]) return;
  setPage(page);
  if (page === "lighting" && ["effects", "perkey"].includes(tab)) {
    window.setLightingTab?.(tab);
  }
}

boot().catch((err) => {
  console.error("Harmony could not finish loading", err);
  toast("Harmony could not finish loading: " + err.message, "err");
});
