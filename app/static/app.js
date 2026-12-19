"use strict";

const $ = (id) => document.getElementById(id);
const form = $("form");
const STORE = "coverwall-settings";
const FIELDS = ["user", "period", "limit", "width", "height", "tile", "weighting", "brightness", "gap", "max_size", "gray", "seed", "date_from", "date_to"];
let presets = [];
let phones = [];
let sources = [];
let source = "listenbrainz";
let users = {}; // last used user name per source
let folders = []; // collections in data/local/
let histories = []; // collections in data/history/

const periodLabel = (p) => form.period.querySelector(`option[value="${p}"]`)?.textContent ?? p;

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(body.detail)
      ? body.detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join(", ")
      : body.detail;
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return body;
}

// ---- form state ------------------------------------------------------------

function setValues(values) {
  if (values.source) selectSource(values.source);
  for (const k of FIELDS) {
    if (!(k in values) || !form[k]) continue;
    const el = form[k];
    if (el.type === "checkbox") el.checked = !!values[k];
    else el.value = values[k] ?? "";
  }
  refreshDerived();
}

function getValues() {
  const v = { source };
  for (const k of FIELDS) {
    const el = form[k];
    if (el.type === "checkbox") v[k] = el.checked;
    else if (el.type === "number" || el.type === "range" || k === "max_size") v[k] = el.value === "" ? null : Number(el.value);
    else v[k] = el.value.trim();
  }
  for (const k of ["date_from", "date_to"]) if (!v[k] || source !== "history") v[k] = null;
  return v;
}

function save() {
  users[source] = form.user.value.trim();
  localStorage.setItem(STORE, JSON.stringify({ ...getValues(), users }));
}

function selectSource(key) {
  const src = sources.find((s) => s.key === key) ?? sources[0];
  if (!src) return;
  if (sources.length && form.user.value.trim()) users[source] = form.user.value.trim();
  source = src.key;
  for (const btn of $("sources").children) btn.setAttribute("aria-checked", String(btn.dataset.key === source));
  $("userLabel").textContent = src.user_label;
  $("sourceHint").textContent = src.hint;
  $("keyWarning").hidden = src.available;
  form.period.disabled = !src.has_periods;
  form.weighting.disabled = !src.has_playcounts;
  const options = { local: folders, history: histories }[src.key] ?? [];
  $("userOptions").replaceChildren(...options.map((f) => {
    const o = document.createElement("option");
    o.value = f.name;
    o.label = f.count != null ? `${f.count} images` : f.plays != null ? `${f.plays.toLocaleString()} plays` : "";
    return o;
  }));
  form.user.value = users[source] || options[0]?.name || "";
  if (src.key === "local" && !folders.length) {
    $("sourceHint").textContent += " No folders with images found yet.";
  }
  $("historyBox").hidden = src.key !== "history";
  showHistoryInfo();
}

const fmtDate = (uts) => new Date(uts * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

function showHistoryInfo() {
  const h = histories.find((x) => x.name === form.user.value.trim());
  let text;
  if (!histories.length) text = "No history yet: add an export file below.";
  else if (!h) text = `A new collection called “${form.user.value.trim()}” is made when you add a file.`;
  else if (h.plays != null) text = `${h.plays.toLocaleString()} plays from ${fmtDate(h.first)} to ${fmtDate(h.last)} · ${h.files.length} file(s)`;
  else text = `${h.files.length} file(s), read on first use`;
  if (form.date_from.value || form.date_to.value) text += " · the dates replace the period";
  $("historyInfo").textContent = text;
}

async function uploadHistory(file) {
  const name = (form.user.value.trim() || "history").replace(/[^A-Za-z0-9_-]/g, "-").slice(0, 40);
  form.user.value = name;
  const btn = $("uploadBtn");
  btn.disabled = true;
  $("uploadStatus").textContent = `Uploading and reading ${file.name}… (large files take a while)`;
  try {
    const res = await api(`/api/history/${encodeURIComponent(name)}/${encodeURIComponent(file.name)}`, {
      method: "PUT", body: file,
    });
    $("uploadStatus").textContent = `Added: ${res.plays.toLocaleString()} plays in “${name}”`;
    histories = (await api("/api/config")).histories ?? [];
    selectSource("history");
    form.user.value = name;
    showHistoryInfo();
    save();
  } catch (err) {
    $("uploadStatus").textContent = err.message;
  } finally {
    btn.disabled = false;
    $("historyFile").value = "";
  }
}

$("uploadBtn").addEventListener("click", () => $("historyFile").click());
$("historyFile").addEventListener("change", () => {
  const file = $("historyFile").files[0];
  if (file) uploadHistory(file);
});
form.user.addEventListener("input", () => { if (source === "history") showHistoryInfo(); });
form.date_from.addEventListener("input", showHistoryInfo);
form.date_to.addEventListener("input", showHistoryInfo);

function renderSources() {
  $("sources").replaceChildren(...sources.map((s) => {
    const b = document.createElement("button");
    b.type = "button";
    b.role = "radio";
    b.dataset.key = s.key;
    b.textContent = s.name;
    b.addEventListener("click", () => { selectSource(s.key); refreshDerived(); save(); });
    return b;
  }));
}

// Same as grid_size() in app/collage.py: columns and rows that fill the screen exactly
// with cells close to the tile size and as square as possible.
function gridSize(w, h, tile) {
  const base = Math.max(1, pyRound(w / Math.max(1, tile)));
  let best = null;
  for (let cols = Math.max(1, base - 1); cols <= base + 1; cols++) {
    const cw = w / cols;
    const rows = Math.max(1, pyRound(h / cw));
    const ch = h / rows;
    const score = [Math.abs(cw - ch) / cw, Math.abs(cw - tile)];
    if (!best || score[0] < best[0][0] || (score[0] === best[0][0] && score[1] < best[0][1])) {
      best = [score, cols, rows];
    }
  }
  return [best[1], best[2]];
}

// Python rounds halves to even; match it so both sides pick the same grid.
function pyRound(x) {
  const r = Math.round(x);
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}

function refreshDerived() {
  const w = Number(form.width.value) || 1;
  const h = Number(form.height.value) || 1;
  const t = Number(form.tile.value) || 1;
  $("tileOut").textContent = `${t}px`;
  $("brightnessOut").textContent = `${Math.round(form.brightness.value * 100)}%`;
  $("gapOut").textContent = `${form.gap.value}px`;

  const [cols, rows] = gridSize(w, h, t);
  const cw = w / cols, ch = h / rows;
  const fmt = (n) => (Number.isInteger(n) ? n : n.toFixed(1));
  const exact = Number.isInteger(cw) && cw === ch;
  $("gridInfo").textContent = `${cols} × ${rows} tiles of ${exact ? "" : "about "}${fmt(cw)} × ${fmt(ch)} px · fills the screen exactly`;

  queuePreview();

  // keep the phone list in step with the size (several models share a resolution)
  const chosen = phones[$("phone").value];
  if (!chosen || chosen.width !== w || chosen.height !== h) {
    const i = phones.findIndex((p) => p.width === w && p.height === h);
    $("phone").value = i >= 0 ? String(i) : "";
  }
  for (const btn of $("presets").children) {
    const p = presets[btn.dataset.i];
    btn.setAttribute("aria-checked", String(p && p.width === w && p.height === h));
  }
}

function renderPhones() {
  const select = $("phone");
  const groups = {};
  phones.forEach((p, i) => {
    if (!groups[p.brand]) {
      groups[p.brand] = document.createElement("optgroup");
      groups[p.brand].label = p.brand;
      select.append(groups[p.brand]);
    }
    const o = document.createElement("option");
    o.value = String(i);
    o.textContent = `${p.model} · ${p.width}×${p.height}`;
    groups[p.brand].append(o);
  });
  select.addEventListener("change", () => {
    const p = phones[select.value];
    if (!p) return;
    form.width.value = p.width;
    form.height.value = p.height;
    // phones are narrow: pick a tile size that gives about 12 columns
    form.tile.value = Math.max(40, Math.round(p.width / 12 / 5) * 5);
    refreshDerived();
    save();
  });
  $("thisDevice").addEventListener("click", () => {
    const dpr = window.devicePixelRatio || 1;
    const a = Math.round(screen.width * dpr), b = Math.round(screen.height * dpr);
    const portrait = window.matchMedia("(pointer: coarse)").matches;  // phones and tablets: portrait
    form.width.value = portrait ? Math.min(a, b) : Math.max(a, b);
    form.height.value = portrait ? Math.max(a, b) : Math.min(a, b);
    refreshDerived();
    save();
  });
}

function renderPresets() {
  const box = $("presets");
  box.replaceChildren(...presets.map((p, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.role = "radio";
    b.dataset.i = i;
    b.textContent = p.name;
    b.title = `${p.width} × ${p.height}`;
    b.addEventListener("click", () => {
      form.width.value = p.width;
      form.height.value = p.height;
      refreshDerived();
      save();
    });
    return b;
  }));
  const swap = document.createElement("button");
  swap.type = "button";
  swap.textContent = "⇄ Rotate";
  swap.title = "Swap width and height";
  swap.addEventListener("click", () => {
    [form.width.value, form.height.value] = [form.height.value, form.width.value];
    refreshDerived();
    save();
  });
  box.append(swap);
}

form.addEventListener("input", (e) => {
  // the phone picker sets the size itself on "change"; reacting here first would reset it
  if (e.target.id === "phone") return;
  refreshDerived();
  save();
});

// ---- live preview ----------------------------------------------------------
// Draws the wallpaper in the browser with sample covers, using the same grid, layout rules,
// gap, brightness and black-and-white as the server, so every slider shows its effect at once.

let samples = []; // loaded <img> elements; coloured squares until they arrive
let previewSeed = Math.floor(Math.random() * 2 ** 31);
let previewMode = "whole";
let previewQueued = false;
let layoutCache = { key: "", tiles: null, enough: true };

function mulberry32(a) {
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Same rules as layout() in app/collage.py (the random numbers differ, so the arrangement does too).
const FLAT_WEIGHTS = [0.1, 0.4, 0.5];
const SIZE_BIAS = [0, 0.5, 1, 2, 4, 8, 16];
function sizeWeights(q) {
  return [0.05 + 2 * (1 - q) ** 2, 0.5 + 0.5 * (1 - Math.abs(2 * q - 1)), 0.02 + 3 * q ** 3];
}

function fillGrid(cols, rows, albums, weighting, maxSize, bias, rand, repeat) {
  const occupied = new Uint8Array(cols * rows);
  const shuffled = () => {
    const a = Array.from({ length: albums }, (_, i) => i);
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(rand() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  };
  let pool = shuffled();
  const tiles = [];
  for (let y = 0; y < rows; y++) {
    for (let x = 0; x < cols; x++) {
      if (occupied[y * cols + x]) continue;
      if (!pool.length) {
        if (!repeat) return null;
        pool = shuffled();
      }
      const album = pool.pop();
      let fits = 0;
      for (let size = 1; size <= maxSize; size++) {
        if (y + size > rows || x + size > cols) break;
        let free = true;
        for (let yy = y; yy < y + size && free; yy++) if (occupied[yy * cols + x + size - 1]) free = false;
        for (let xx = x; xx < x + size - 1 && free; xx++) if (occupied[(y + size - 1) * cols + xx]) free = false;
        if (!free) break;
        fits = size;
      }
      const q = albums === 1 ? 1 : 1 - album / (albums - 1); // album 0 is the most played
      const weights = (weighting ? sizeWeights(q) : FLAT_WEIGHTS).slice(0, fits).map((w, i) => w * ((i + 1) ** 2) ** bias);
      let r = rand() * weights.reduce((a, b) => a + b, 0);
      let size = 1;
      while (size < fits && (r -= weights[size - 1]) > 0) size++;
      for (let yy = y; yy < y + size; yy++) for (let xx = x; xx < x + size; xx++) occupied[yy * cols + xx] = 1;
      tiles.push({ x, y, size, album });
    }
  }
  return tiles;
}

function previewLayout(cols, rows, albums, weighting, maxSize) {
  const key = [cols, rows, albums, weighting, maxSize, previewSeed].join("/");
  if (layoutCache.key === key) return layoutCache;
  let tiles = null;
  if (albums * maxSize * maxSize >= cols * rows) {
    for (const bias of SIZE_BIAS) {
      tiles = fillGrid(cols, rows, albums, weighting, maxSize, bias, mulberry32(previewSeed + bias * 1000), false);
      if (tiles) break;
    }
  }
  const enough = !!tiles;
  if (!tiles) tiles = fillGrid(cols, rows, albums, weighting, maxSize, 0, mulberry32(previewSeed), true);
  layoutCache = { key, tiles, enough };
  return layoutCache;
}

function queuePreview() {
  if (previewQueued) return;
  previewQueued = true;
  requestAnimationFrame(drawPreview);
}

function drawPreview() {
  previewQueued = false;
  const w = Math.max(1, Number(form.width.value) || 1);
  const h = Math.max(1, Number(form.height.value) || 1);
  const t = Math.max(1, Number(form.tile.value) || 1);
  const gap = Number(form.gap.value) || 0;
  const maxSize = Number(form.max_size.value) || 1;
  const albums = Math.max(1, Number(form.limit.value) || 1);
  const src = sources.find((x) => x.key === source);
  const weighting = form.weighting.checked && src?.has_playcounts !== false;
  const [cols, rows] = gridSize(w, h, t);
  const { tiles, enough } = previewLayout(cols, rows, albums, weighting, maxSize);

  const box = $("previewBox");
  const canvas = $("preview");
  const dpr = window.devicePixelRatio || 1;
  const pad = parseFloat(getComputedStyle(box).paddingLeft) * 2;
  const room = box.clientWidth - pad;
  // on a narrow screen the preview is pinned above the settings, so keep it short
  const maxH = window.matchMedia("(max-width: 860px)").matches
    ? window.innerHeight * 0.3 : Math.min(480, window.innerHeight * 0.55);
  let cssW, cssH;
  if (previewMode === "whole") {
    const k = Math.min(room / w, maxH / h);
    cssW = w * k;
    cssH = h * k;
  } else { // top-left corner, one wallpaper pixel per CSS pixel
    cssW = Math.min(room, w);
    cssH = Math.min(maxH, h);
  }
  canvas.width = Math.max(1, Math.round(cssW * dpr));
  canvas.height = Math.max(1, Math.round(cssH * dpr));
  canvas.style.width = `${canvas.width / dpr}px`;
  canvas.style.height = `${canvas.height / dpr}px`;
  const s = canvas.width / (previewMode === "whole" ? w : cssW); // canvas pixels per wallpaper pixel

  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.imageSmoothingQuality = "high";
  const xs = Array.from({ length: cols + 1 }, (_, i) => pyRound((i * w) / cols));
  const ys = Array.from({ length: rows + 1 }, (_, j) => pyRound((j * h) / rows));
  const smuggle = gap > 0 ? 2 : 0; // as MAX_SMUGGLE in collage.py
  for (const tile of tiles) {
    const left = xs[tile.x], right = xs[tile.x + tile.size];
    const top = ys[tile.y], bottom = ys[tile.y + tile.size];
    if (left * s > canvas.width || top * s > canvas.height) continue;
    let cw = Math.max(1, right - left - 2 * gap), ch = Math.max(1, bottom - top - 2 * gap);
    if (cw > ch) cw -= Math.min(cw - ch, smuggle);
    else if (ch > cw) ch -= Math.min(ch - cw, smuggle);
    const dx = (left + Math.floor((right - left - cw) / 2)) * s;
    const dy = (top + Math.floor((bottom - top - ch) / 2)) * s;
    const img = samples.length ? samples[tile.album % samples.length] : null;
    if (img) {
      const side = Math.min(img.naturalWidth, img.naturalHeight);
      const sw = cw >= ch ? side : (side * cw) / ch;
      const sh = cw >= ch ? (side * ch) / cw : side;
      ctx.drawImage(img, (img.naturalWidth - sw) / 2, (img.naturalHeight - sh) / 2, sw, sh, dx, dy, cw * s, ch * s);
    } else {
      ctx.fillStyle = `hsl(${(tile.album * 137.5) % 360} 35% ${30 + (tile.album % 5) * 6}%)`;
      ctx.fillRect(dx, dy, cw * s, ch * s);
    }
  }
  // brightness and black-and-white are filters on top, so those sliders cost nothing
  canvas.style.filter = `brightness(${form.brightness.value})${form.gray.checked ? " grayscale(1)" : ""}`;

  const note = $("previewNote");
  note.classList.toggle("warn-text", !enough);
  if (!enough) {
    note.textContent = `${albums} albums cannot fill ${cols} × ${rows} cells without repeating one, so generating will fail. Choose more albums, a bigger largest tile or bigger tiles.`;
  } else if (previewMode === "whole") {
    note.textContent = `${samples.length ? "Sample covers from your cache" : "Coloured squares stand in for covers"}. The real wallpaper uses the albums from your source and its own random layout.`;
  } else {
    note.textContent = "The top-left corner at actual size: this is how big the tiles and gaps really are.";
  }
}

async function loadSamples() {
  let names = [];
  try { names = await api("/api/samples"); } catch { return; }
  const loaded = await Promise.all(names.map((n) => new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = `/samples/${n}`;
  })));
  samples = loaded.filter(Boolean);
  queuePreview();
}

for (const btn of $("previewMode").children) {
  btn.addEventListener("click", () => {
    previewMode = btn.dataset.mode;
    for (const b of $("previewMode").children) b.setAttribute("aria-checked", String(b === btn));
    queuePreview();
  });
}
$("shuffle").addEventListener("click", () => {
  previewSeed = Math.floor(Math.random() * 2 ** 31);
  queuePreview();
});
new ResizeObserver(queuePreview).observe($("previewBox"));
window.addEventListener("resize", queuePreview);

// ---- generating ------------------------------------------------------------

function showStatus(text, frac, error = false) {
  const s = $("status");
  s.hidden = false;
  s.classList.toggle("error", error);
  $("statusText").textContent = text;
  $("barFill").style.width = `${Math.round((frac ?? 0) * 100)}%`;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const go = $("go");
  go.disabled = true;
  showStatus("Starting…", 0);
  try {
    const body = { ...getValues(), refresh: $("refresh").checked };
    const { id } = await api("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    for (;;) {
      await sleep(600);
      const job = await api(`/api/jobs/${id}`);
      if (job.status === "running") showStatus(`${job.step}…`, job.progress);
      else if (job.status === "error") throw new Error(job.error);
      else {
        showStatus("Done. Save or download it to keep it in the gallery.", 1);
        $("refresh").checked = false;
        showResult(job.wallpaper);
        $("latest").scrollIntoView({ behavior: "smooth", block: "nearest" });
        break;
      }
    }
  } catch (err) {
    showStatus(err.message, 0, true);
  } finally {
    go.disabled = false;
  }
});

// ---- gallery ---------------------------------------------------------------

function describe(w) {
  const parts = [];
  const src = sources.find((s) => s.key === (w.source ?? "lastfm"));
  if (w.width) parts.push(`${w.width}×${w.height}`);
  if (src) parts.push(src.name);
  if (w.date_from || w.date_to) parts.push(`${w.date_from ?? "…"} – ${w.date_to ?? "…"}`);
  else if (w.period && src?.has_periods !== false) parts.push(periodLabel(w.period).toLowerCase());
  if (w.user) parts.push(w.user);
  return parts.join(" · ");
}

let current = null; // the wallpaper shown under Result

function showResult(w) {
  current = w;
  if (!w) {
    $("latest").hidden = true;
    return;
  }
  $("latest").hidden = false;
  $("latestTitle").textContent = w.saved ? "Latest" : "Result";
  $("latestState").textContent = w.saved ? "" : "Not saved yet: save or download it to keep it, otherwise it is gone after an hour.";
  $("saveBtn").hidden = !!w.saved;
  $("latestImg").src = `/wallpapers/${w.file}`;
  $("latestLink").href = `/wallpapers/${w.file}`;
  $("latestDownload").href = `/wallpapers/${w.file}?download=true`;
  $("latestGray").href = `/wallpapers/${w.file}?download=true&gray=true`;
  $("latestGray").hidden = !!w.gray;
  const extra = w.albums ? ` · ${w.albums} albums · seed ${w.seed}` : "";
  $("latestMeta").textContent = describe(w) + extra;
}

async function saveCurrent() {
  if (!current || current.saved) return;
  try {
    showResult(await api(`/api/wallpapers/${current.file}/save`, { method: "POST" }));
    await loadGallery();
  } catch (err) {
    $("latestState").textContent = `${err.message}. Unsaved wallpapers are removed after an hour; generate it again with seed ${current.seed}.`;
  }
}

$("saveBtn").addEventListener("click", saveCurrent);
// Downloading keeps it too. Save first, then let the link do the download.
for (const id of ["latestDownload", "latestGray"]) {
  $(id).addEventListener("click", async (e) => {
    if (!current || current.saved) return;
    e.preventDefault();
    const href = e.currentTarget.href;
    await saveCurrent();
    if (!current.saved) return;
    const a = document.createElement("a");
    a.href = href;
    a.download = "";
    a.click();
  });
}

async function loadGallery() {
  const items = await api("/api/wallpapers");
  const tpl = $("cardTpl");
  $("emptyGallery").hidden = items.length > 0;
  $("gallery").replaceChildren(...items.map((w) => {
    const card = tpl.content.firstElementChild.cloneNode(true);
    card.querySelector("img").src = `/thumbs/${w.file}`;
    card.querySelector(".open").href = `/wallpapers/${w.file}`;
    card.querySelector(".dl").href = `/wallpapers/${w.file}?download=true`;
    card.querySelector(".dlgray").href = `/wallpapers/${w.file}?download=true&gray=true`;
    card.querySelector(".meta").textContent = describe(w);
    if (w.width && w.height) card.querySelector("img").style.aspectRatio = `${w.width} / ${w.height}`;
    card.querySelector(".again").addEventListener("click", () => {
      setValues(w);
      save();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
    card.querySelector(".dlgray").hidden = !!w.gray;
    card.querySelector(".del").addEventListener("click", async () => {
      if (!confirm("Delete this wallpaper?")) return;
      await api(`/api/wallpapers/${w.file}`, { method: "DELETE" });
      if (current?.file === w.file) current = null;
      loadGallery();
    });
    return card;
  }));
  if (!current || current.saved) showResult(items.find((w) => w.file === current?.file) ?? items[0] ?? null);
}

// ---- start -----------------------------------------------------------------

(async () => {
  const cfg = await api("/api/config");
  presets = cfg.presets;
  phones = cfg.phones ?? [];
  renderPhones();
  sources = cfg.sources;
  folders = cfg.folders ?? [];
  histories = cfg.histories ?? [];
  renderPresets();
  renderSources();
  let stored = {};
  try { stored = JSON.parse(localStorage.getItem(STORE)) || {}; } catch { /* ignore */ }
  users = { ...cfg.defaults.users };
  for (const [k, v] of Object.entries(stored.users ?? {})) if (v) users[k] = v;
  const { user: _ignored, ...rest } = stored;
  setValues({ ...cfg.defaults, ...rest });
  loadGallery();
  loadSamples();
})();
