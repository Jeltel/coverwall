"use strict";

const $ = (id) => document.getElementById(id);
const form = $("form");
const STORE = "coverwall-settings";
const FIELDS = ["user", "period", "limit", "width", "height", "tile", "weighting", "brightness", "gap", "max_size", "seed", "date_from", "date_to"];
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

function refreshDerived() {
  const w = Number(form.width.value) || 1;
  const h = Number(form.height.value) || 1;
  const t = Number(form.tile.value) || 1;
  $("tileOut").textContent = `${t}px`;
  $("brightnessOut").textContent = `${Math.round(form.brightness.value * 100)}%`;
  $("gapOut").textContent = `${form.gap.value}px`;

  const cols = Math.max(1, Math.floor(w / t));
  const rows = Math.max(1, Math.floor(h / t));
  $("gridInfo").textContent = `${cols} × ${rows} cells · ${cols * rows} small tiles max`;

  // Little outline of the screen with the grid drawn in.
  const scale = Math.min(300 / w, 120 / h);
  const shape = $("shape");
  shape.style.width = `${w * scale}px`;
  shape.style.height = `${h * scale}px`;
  const cell = t * scale;
  shape.style.backgroundImage = cell >= 3
    ? "linear-gradient(to right, #ffffff22 1px, transparent 1px), linear-gradient(to bottom, #ffffff22 1px, transparent 1px)"
    : "none";
  shape.style.backgroundSize = `${cell}px ${cell}px`;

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

form.addEventListener("input", () => { refreshDerived(); save(); });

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
        showStatus("Done", 1);
        $("refresh").checked = false;
        await loadGallery(job.file);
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

function showLatest(w) {
  $("latest").hidden = false;
  $("latestImg").src = `/wallpapers/${w.file}`;
  $("latestLink").href = `/wallpapers/${w.file}`;
  $("latestDownload").href = `/wallpapers/${w.file}?download=true`;
  $("latestGray").href = `/wallpapers/${w.file}?download=true&gray=true`;
  const extra = w.albums ? ` · ${w.albums} albums · seed ${w.seed}` : "";
  $("latestMeta").textContent = describe(w) + extra;
}

async function loadGallery(highlight) {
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
    card.querySelector(".del").addEventListener("click", async () => {
      if (!confirm("Delete this wallpaper?")) return;
      await api(`/api/wallpapers/${w.file}`, { method: "DELETE" });
      loadGallery();
    });
    return card;
  }));
  const latest = items.find((w) => w.file === highlight) ?? items[0];
  if (latest) showLatest(latest);
  else $("latest").hidden = true;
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
})();
