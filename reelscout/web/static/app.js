const state = {
  sort: "score",
  category: "",
  label: "",
  dateFrom: "",
  dateTo: "",
  minScore: 0,
  nsfwFilter: "hide",
  groupByFile: false,
  q: "",
  days: [],
  stats: null,
  items: [],
  total: 0,
  counts: null,
  offset: 0,
  limit: 40,
  selectedId: null,
  loading: false,
  requestId: 0,
  highlight: null,
};

const $ = (id) => document.getElementById(id);
const grid = $("grid");
const inspector = $("inspector");
const statusEl = $("status");
const searchEl = $("search");
const filterDrawer = $("filterDrawer");
const sortEl = $("sort");
const categoryEl = $("category");
const labelEl = $("label");
const dateFromEl = $("dateFrom");
const dateToEl = $("dateTo");
const groupByFileEl = $("groupByFile");
const nsfwFilterEl = $("nsfwFilter");
const minScoreEl = $("minScore");
const minScoreValueEl = $("minScoreValue");
const loadMoreEl = $("loadMore");
const quickFiltersEl = $("quickFilters");
const reviewTabsEl = $("reviewTabs");

let highlightDialog = null;
let shortcutsDialog = null;

const CATEGORIES = {
  landmark: "Scenery",
  interaction: "People",
  food_shop: "Food / shop",
};
const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_LONG = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ESCAPES[char]);
}

function catName(value) {
  return CATEGORIES[value] || "Moment";
}

function title(item) {
  const text = item.best_prompt || "Untitled moment";
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function fileName(item) {
  return String(item.relpath || "").split("/").pop() || "Untitled";
}

function fmt(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`
    : `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function fmtRange(item) {
  return `${fmt(item.start_s)}–${fmt(item.end_s)}`;
}

function fmtStamp(item) {
  if (!item.recorded_at) return "Undated";
  const [date, time = ""] = String(item.recorded_at).split(" ");
  const [, month, day] = date.split("-");
  return `${MONTHS[Number(month) - 1] || month} ${day} · ${time.slice(0, 5)}`;
}

function fmtScore(item) {
  return String(Math.round(Number(item.score || 0) * 100));
}

function fmtDuration(item) {
  return `${Math.round(Number(item.end_s || 0) - Number(item.start_s || 0))}s`;
}

function mediaVersion(item) {
  return encodeURIComponent(`${item.media_key || item.id}-${item.media_version || "1"}`);
}

function thumbURL(item) {
  return `/api/media/${item.id}/thumb.jpg?v=${mediaVersion(item)}`;
}

function clipURL(item) {
  return `/api/media/${item.id}/clip.mp4?v=${mediaVersion(item)}`;
}

function setStatus(message, isError = false) {
  statusEl.textContent = message;
  statusEl.classList.toggle("error", isError);
}

async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch (error) {
      void error;
    }
    throw new Error(`${response.status} ${detail}`);
  }
  return response.json();
}

function selectedItem() {
  return state.items.find((item) => item.id === state.selectedId) || null;
}

function updateTabs() {
  let values = state.counts;
  if (!values) {
    const stats = state.stats || { windows: 0, nsfw: 0, good: 0, bad: 0 };
    const all =
      state.nsfwFilter === "hide"
        ? Math.max(0, stats.windows - stats.nsfw)
        : state.nsfwFilter === "only"
          ? stats.nsfw
          : stats.windows;
    values = {
      all,
      none: Math.max(0, all - stats.good - stats.bad),
      good: stats.good,
      bad: stats.bad,
    };
  }
  for (const name of ["all", "none", "good", "bad"]) {
    document.querySelectorAll(`[data-tab-${name}]`).forEach((el) => {
      el.textContent = values[name] ?? 0;
    });
  }
}

function updateHeaderCounts() {
  document.querySelectorAll("[data-stat-total]").forEach((el) => {
    el.textContent = state.total;
  });
  const libraryTotal = state.counts ? state.counts.all : state.total;
  document.querySelectorAll("[data-nav-all]").forEach((el) => {
    el.textContent = libraryTotal;
  });
  $("shown").textContent = state.items.length;
  $("shownTotal").textContent = `${state.items.length} / ${state.total}`;
  loadMoreEl.hidden = state.items.length >= state.total;
}

function activeFilterCount() {
  let count = 0;
  if (state.category) count += 1;
  if (state.label) count += 1;
  if (state.dateFrom || state.dateTo) count += 1;
  if (state.minScore > 0) count += 1;
  if (state.nsfwFilter !== "hide") count += 1;
  if (state.groupByFile) count += 1;
  if (state.q) count += 1;
  if (state.sort !== "score") count += 1;
  return count;
}

function updateFilterCount() {
  $("filterCount").textContent = activeFilterCount();
}

function syncQuickFilters() {
  quickFiltersEl.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.cat === state.category);
  });
}

function syncReviewTabs() {
  reviewTabsEl.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.view === state.label);
  });
}

function syncControls() {
  sortEl.value = state.sort;
  categoryEl.value = state.category;
  labelEl.value = state.label;
  groupByFileEl.checked = state.groupByFile;
  nsfwFilterEl.value = state.nsfwFilter;
  minScoreEl.value = String(state.minScore);
  minScoreValueEl.textContent = state.minScore.toFixed(2);
  dateFromEl.value = state.dateFrom;
  dateToEl.value = state.dateTo;
  searchEl.value = state.q;
  syncQuickFilters();
  syncReviewTabs();
  updateFilterCount();
}

function periodLabel(days) {
  if (!days.length) return "Library";
  const sorted = days.map((day) => day.day).sort();
  const first = sorted[0].split("-");
  const last = sorted[sorted.length - 1].split("-");
  if (first[0] === last[0] && first[1] === last[1]) {
    return `${MONTHS_LONG[Number(first[1]) - 1]} ${first[0]}`;
  }
  if (first[0] === last[0]) {
    return `${MONTHS_LONG[Number(first[1]) - 1]}–${MONTHS_LONG[Number(last[1]) - 1]} ${first[0]}`;
  }
  return `${MONTHS_LONG[Number(first[1]) - 1]} ${first[0]}–${MONTHS_LONG[Number(last[1]) - 1]} ${last[0]}`;
}

function populateDates() {
  const days = state.days.map((day) => day.day);
  if (state.dateFrom && !days.includes(state.dateFrom)) state.dateFrom = "";
  if (state.dateTo && !days.includes(state.dateTo)) state.dateTo = "";
  const options = state.days
    .map((day) => `<option value="${esc(day.day)}">${esc(day.day)} (${day.n})</option>`)
    .join("");
  for (const [select, value] of [
    [dateFromEl, state.dateFrom],
    [dateToEl, state.dateTo],
  ]) {
    select.innerHTML = `<option value="">Any</option>${options}`;
    select.value = value;
  }
}

async function loadStats() {
  try {
    const data = await api("/api/stats");
    state.stats = data;
    state.days = data.days || [];
    document.querySelectorAll("[data-stat-windows]").forEach((el) => {
      el.textContent = data.windows;
    });
    document.querySelectorAll("[data-stat-hours]").forEach((el) => {
      el.textContent = data.hours;
    });
    document.querySelectorAll("[data-stat-sources]").forEach((el) => {
      el.textContent = data.sources;
    });
    document.querySelectorAll("[data-stat-nsfw]").forEach((el) => {
      el.textContent = `${data.nsfw || 0} NSFW`;
    });
    const reviewed = data.good + data.bad;
    document.querySelectorAll("[data-reviewed]").forEach((el) => {
      el.textContent = reviewed;
    });
    const progress = data.windows ? Math.min(100, (reviewed / data.windows) * 100) : 0;
    document.querySelector(".f-progress i").style.width = `${progress}%`;
    $("libraryPeriod").textContent = periodLabel(state.days);
    populateDates();
    syncControls();
    updateTabs();
  } catch (error) {
    setStatus(`Failed to load stats: ${error.message}`, true);
  }
}

function filterSummary() {
  const bits = [];
  if (state.category) bits.push(catName(state.category));
  if (state.label) bits.push(`review: ${state.label}`);
  if (state.q) bits.push(`“${state.q}”`);
  if (state.dateFrom || state.dateTo) bits.push(`${state.dateFrom || "…"} → ${state.dateTo || "…"}`);
  if (state.minScore > 0) bits.push(`score ≥ ${state.minScore.toFixed(2)}`);
  if (state.nsfwFilter === "hide") bits.push("NSFW hidden");
  else if (state.nsfwFilter === "only") bits.push("only NSFW");
  if (state.groupByFile) bits.push("grouped by file");
  return bits.length ? ` · ${bits.join(" · ")}` : "";
}

async function loadWindows(reset = true) {
  if (!reset && (state.loading || state.items.length >= state.total)) return;
  const requestId = ++state.requestId;
  state.loading = true;
  if (reset) {
    state.offset = 0;
    state.items = [];
  }
  const params = new URLSearchParams({
    sort: state.sort,
    limit: String(state.limit),
    offset: String(state.offset),
    min_score: String(state.minScore),
    nsfw_filter: state.nsfwFilter,
    group_by_file: state.groupByFile ? "1" : "0",
  });
  if (state.category) params.set("category", state.category);
  if (state.label) params.set("label", state.label);
  if (state.dateFrom) params.set("date_from", state.dateFrom);
  if (state.dateTo) params.set("date_to", state.dateTo);
  if (state.q) params.set("q", state.q);

  try {
    const data = await api(`/api/windows?${params}`);
    if (requestId !== state.requestId) return;
    state.total = data.total;
    state.counts = data.counts || null;
    state.items = reset ? data.items : state.items.concat(data.items);
    state.offset = state.items.length;
    updateTabs();
    if (!state.items.some((item) => item.id === state.selectedId)) {
      state.selectedId = state.items.length ? state.items[0].id : null;
    }
    render();
    updateHeaderCounts();
    updateFilterCount();
    setStatus(
      state.total
        ? `Showing ${state.items.length} of ${state.total} windows${filterSummary()}`
        : `No windows match the filters${filterSummary()}`,
    );
  } catch (error) {
    if (requestId === state.requestId) {
      setStatus(`Failed to load windows: ${error.message}`, true);
    }
  } finally {
    if (requestId === state.requestId) state.loading = false;
  }
}

function rowHTML(item, index) {
  const classes = ["f-row"];
  if (item.id === state.selectedId) classes.push("is-active");
  if (item.feedback === 1) classes.push("is-approved");
  if (item.feedback === -1) classes.push("is-rejected");
  if (item.nsfw) classes.push("is-nsfw");
  return `<button class="${classes.join(" ")}" type="button" data-id="${item.id}">
    <span class="f-num">${String(index + 1).padStart(2, "0")}</span>
    <span class="f-thumb"><img src="${thumbURL(item)}" alt="" loading="lazy"></span>
    <span class="f-row-main"><strong>${esc(title(item))}</strong><small>${esc(fileName(item))}</small></span>
    <span class="f-clock">${fmtRange(item)}</span>
    <span class="f-type">${esc(catName(item.top_category))}</span>
    <span class="f-row-score">${fmtScore(item)}</span>
  </button>`;
}

function renderRows() {
  if (!state.items.length) {
    grid.innerHTML = `<p class="f-empty">No windows match this view.</p>`;
    return;
  }
  const counts = new Map();
  for (const item of state.items) {
    counts.set(item.source_id, (counts.get(item.source_id) || 0) + 1);
  }
  const parts = [];
  let lastSource = null;
  for (const [index, item] of state.items.entries()) {
    if (state.groupByFile && item.source_id !== lastSource) {
      parts.push(`<div class="f-group">
        <span>${esc((item.recorded_at || "").slice(0, 10) || "unknown date")}</span>
        <strong>${esc(item.relpath)}</strong>
        <span>${counts.get(item.source_id)} windows</span>
      </div>`);
    }
    lastSource = item.source_id;
    parts.push(rowHTML(item, index));
  }
  grid.innerHTML = parts.join("");
}

function renderInspector() {
  const item = selectedItem();
  if (!item) {
    inspector.innerHTML = `<p class="f-empty">Select a moment to inspect it.</p>`;
    return;
  }
  const override = item.nsfw_label;
  const nsfwState =
    override === 1 ? "confirmed" : override === -1 ? "marked safe" : item.nsfw ? "flagged by review" : "not flagged";
  const reason = item.nsfw_reason
    ? `<p>${esc(item.nsfw_reason)}</p>`
    : "";
  const goodActive = item.feedback === 1 ? " is-active" : "";
  const badActive = item.feedback === -1 ? " is-active" : "";
  const nsfwActive = override === 1 ? " is-active" : "";
  const safeActive = override === -1 ? " is-active" : "";
  const signals = [
    ["Dwell", item.dwell],
    ["Novelty", item.novelty],
    ["Audio", item.audio],
  ]
    .map(
      ([label, value]) =>
        `<span class="f-signal"><span>${label}</span><i><b style="width:${Math.round(Number(value || 0) * 100)}%"></b></i><em>${Number(value || 0).toFixed(2)}</em></span>`,
    )
    .join("");

  inspector.innerHTML = `<div class="f-inspector-inner">
    <figure class="f-figure">
      <video class="f-video" id="inspectorVideo" controls playsinline preload="metadata" poster="${thumbURL(item)}" src="${clipURL(item)}"></video>
      <span class="f-figure-id">#${item.id}</span>
      <span class="${item.nsfw ? "f-flag" : "f-safe"}">${item.nsfw ? "NSFW" : "Not flagged"}</span>
      <span class="f-figure-score">${fmtScore(item)}</span>
    </figure>

    <div class="f-inspector-copy">
      <p class="f-label">${esc(catName(item.top_category))} / ${esc(fmtStamp(item))}</p>
      <h2>${esc(title(item))}</h2>
      <p class="f-file">${esc(fileName(item))} <span>·</span> ${fmtRange(item)}</p>
    </div>

    <div class="f-score-row">
      <span class="f-score">${fmtScore(item)}</span>
      <span class="f-score-caption">score<br><b>/ 100</b></span>
      <span class="f-score-meter"><i style="width:${fmtScore(item)}%"></i></span>
    </div>

    <div class="f-signals">${signals}</div>

    <dl class="f-meta">
      <div><dt>Window</dt><dd>${fmtDuration(item)}</dd></div>
      <div><dt>Cuts</dt><dd>${item.subclip_count || 0} ready</dd></div>
      <div><dt>Category</dt><dd>${esc(item.top_category)}</dd></div>
      <div><dt>Blur</dt><dd>${Number(item.blur_ratio || 0).toFixed(2)}</dd></div>
    </dl>

    <div class="f-inspector-actions">
      <button class="f-approve${goodActive}" type="button" data-action="good">Approve <span>✓</span></button>
      <button class="${badActive.trim()}" type="button" data-action="bad">Reject</button>
      <button class="${(item.feedback === null ? "is-active" : "").trim()}" type="button" data-action="clear">Clear</button>
      <button class="f-highlight" type="button" data-highlights="${item.id}">Open highlights <span>↗</span></button>
    </div>

    <div class="f-nsfw">
      <div class="f-nsfw-head">
        <span>NSFW check</span>
        <span class="f-nsfw-state ${item.nsfw ? "is-flagged" : ""}">${nsfwState}</span>
      </div>
      ${reason}
      <div class="f-nsfw-actions">
        <button class="${nsfwActive.trim()}" type="button" data-nsfw="yes">NSFW</button>
        <button class="${safeActive.trim()}" type="button" data-nsfw="safe">Safe</button>
        <button type="button" data-nsfw="clear">Clear NSFW</button>
      </div>
    </div>
    <p class="f-hint">a approve · r reject · c clear · space play/pause</p>
  </div>`;
}

function render() {
  renderRows();
  renderInspector();
}

function selectItem(id, scroll = false) {
  if (!state.items.some((item) => item.id === id)) return;
  state.selectedId = id;
  grid.querySelectorAll(".f-row").forEach((row) => {
    row.classList.toggle("is-active", Number(row.dataset.id) === id);
  });
  renderInspector();
  if (scroll) {
    grid.querySelector(`.f-row[data-id="${id}"]`)?.scrollIntoView({ block: "nearest" });
  }
}

function togglePlay() {
  const video = $("inspectorVideo");
  if (!video) return;
  if (video.paused) {
    video.play().catch((error) => setStatus(`Cannot play clip: ${error.message}`, true));
  } else {
    video.pause();
  }
}

async function sendFeedback(id, label) {
  try {
    await api(`/api/windows/${id}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ label }),
    });
  } catch (error) {
    setStatus(`Feedback not saved: ${error.message}`, true);
    return;
  }
  const item = state.items.find((entry) => entry.id === id);
  if (item) {
    const previous = item.feedback;
    const next = label === "good" ? 1 : label === "bad" ? -1 : null;
    if (state.counts && previous !== next) {
      const before = previous === 1 ? "good" : previous === -1 ? "bad" : "none";
      const after = next === 1 ? "good" : next === -1 ? "bad" : "none";
      state.counts[before] = Math.max(0, (state.counts[before] || 0) - 1);
      state.counts[after] = (state.counts[after] || 0) + 1;
    }
    item.feedback = next;
  }
  await loadStats();
  if (state.label) {
    await loadWindows(true);
  } else {
    updateTabs();
    renderRows();
    renderInspector();
  }
  setStatus(`Feedback saved for #${id}.`);
}

async function sendNsfw(id, label) {
  try {
    await api(`/api/windows/${id}/nsfw`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ label }),
    });
  } catch (error) {
    setStatus(`NSFW label not saved: ${error.message}`, true);
    return;
  }
  await loadStats();
  await loadWindows(true);
  setStatus(`NSFW decision saved for #${id}.`);
}

async function retrain() {
  setStatus("Training the ranker…");
  try {
    const data = await api("/api/retrain", { method: "POST" });
    if (data.trained) {
      state.sort = "learned";
      syncControls();
      await loadStats();
      await loadWindows(true);
      setStatus(`Ranker trained on ${data.n} windows (accuracy ${(data.accuracy * 100).toFixed(0)}%).`);
    } else {
      setStatus(data.message);
    }
  } catch (error) {
    setStatus(`Retrain failed: ${error.message}`, true);
  }
}

function ensureHighlightDialog() {
  if (highlightDialog) return highlightDialog;
  highlightDialog = document.createElement("dialog");
  highlightDialog.className = "hl";
  highlightDialog.innerHTML = `
    <div class="hl-head">
      <div class="hl-heading">
        <p class="hl-kicker">Highlights</p>
        <h2 class="hl-title"></h2>
        <p class="hl-sub"></p>
      </div>
      <button class="hl-close" type="button" aria-label="Close">×</button>
    </div>
    <div class="hl-body">
      <div class="hl-timeline"></div>
      <div class="hl-player">
        <video class="hl-video" controls playsinline preload="none"></video>
        <p class="hl-hint"></p>
      </div>
    </div>`;
  document.body.append(highlightDialog);
  highlightDialog.querySelector(".hl-close").addEventListener("click", () => highlightDialog.close());
  highlightDialog.addEventListener("click", (event) => {
    if (event.target === highlightDialog) highlightDialog.close();
  });
  highlightDialog.addEventListener("close", () => {
    const video = highlightDialog.querySelector(".hl-video");
    video.pause();
    video.removeAttribute("src");
    video.removeAttribute("poster");
    video.load();
    state.highlight = null;
  });
  return highlightDialog;
}

function renderHighlightDialog(parent, data) {
  const dialog = ensureHighlightDialog();
  const start = Number(data.window_start_s);
  const end = Number(data.window_end_s);
  const span = Math.max(1, end - start);
  const cuts = [...data.items];
  cuts.push({
    id: null,
    label: "Full window",
    duration: end - start,
    offset_s: 0,
    variant: "full",
    kind: "full window",
    media_version: parent.media_version,
  });
  dialog.querySelector(".hl-title").textContent = title(parent);
  dialog.querySelector(".hl-sub").textContent = `${catName(parent.top_category)} · ${fmtStamp(parent)} · ${fmtRange(parent)}`;
  const timeline = dialog.querySelector(".hl-timeline");
  timeline.innerHTML = cuts
    .map((cut) => {
      const cutStart = start + Number(cut.offset_s || 0);
      const cutEnd = Math.min(end, cutStart + Number(cut.duration || 0));
      const left = ((cutStart - start) / span) * 100;
      const width = Math.max(2, ((cutEnd - cutStart) / span) * 100);
      return `<button class="hl-row" type="button" data-cut="${cut.id ?? "full"}">
        <span class="hl-row-top">
          <span class="hl-row-label">${esc(cut.label)}</span>
          <span class="hl-row-dur">${Math.round(Number(cut.duration) || 0)}s</span>
        </span>
        <span class="hl-track"><span class="hl-bar" style="left:${left}%;width:${width}%"></span></span>
        <span class="hl-row-time">${fmt(cutStart)}–${fmt(cutEnd)}</span>
      </button>`;
    })
    .join("");
  timeline.onclick = (event) => {
    const row = event.target.closest(".hl-row");
    if (row) selectHighlight(row.dataset.cut, true);
  };
}

function selectHighlight(key, autoplay) {
  const context = state.highlight;
  if (!context || !highlightDialog) return;
  const { parent, data } = context;
  const cut =
    key === "full" ? null : data.items.find((entry) => String(entry.id) === String(key));
  if (key !== "full" && !cut) return;
  const selected = highlightDialog.querySelector(`.hl-row[data-cut="${key}"]`);
  if (!selected) return;
  highlightDialog.querySelectorAll(".hl-row").forEach((row) => {
    row.classList.toggle("is-active", row === selected);
  });
  const video = highlightDialog.querySelector(".hl-video");
  const hint = highlightDialog.querySelector(".hl-hint");
  const base = cut ? `/api/subclips/${cut.id}` : `/api/media/${parent.id}`;
  const version = encodeURIComponent(
    `${cut ? cut.media_key : parent.media_key || parent.id}-${cut ? cut.media_version : parent.media_version || "1"}`,
  );
  video.poster = `${base}/thumb.jpg?v=${version}`;
  video.src = `${base}/clip.mp4?v=${version}`;
  video.load();
  hint.textContent = cut
    ? `${cut.label} · ${Math.round(cut.duration)}s · ${fmt(Number(data.window_start_s) + Number(cut.offset_s || 0))}–${fmt(Number(data.window_start_s) + Number(cut.offset_s || 0) + Number(cut.duration))} · ${cut.kind}`
    : `Full ${Math.round(parent.end_s - parent.start_s)}s window`;
  if (autoplay) {
    video.play().catch((error) => setStatus(`Cannot play highlight: ${error.message}`, true));
  }
}

async function openHighlights(item) {
  const parent = item || selectedItem();
  if (!parent) return;
  setStatus("Loading highlights…");
  try {
    const data = await api(`/api/windows/${parent.id}/subclips`);
    state.highlight = { parent, data };
    const dialog = ensureHighlightDialog();
    renderHighlightDialog(parent, data);
    if (!dialog.open) dialog.showModal();
    if (data.items.length) selectHighlight(String(data.items[0].id), false);
    else selectHighlight("full", false);
    setStatus(
      data.items.length
        ? `Showing ${data.items.length} cuts for #${parent.id}.`
        : `Showing the full window for #${parent.id}.`,
    );
  } catch (error) {
    setStatus(`Highlights failed: ${error.message}`, true);
  }
}

function openFilterDrawer() {
  filterDrawer.showModal();
}

function openShortcuts() {
  if (!shortcutsDialog) {
    shortcutsDialog = document.createElement("dialog");
    shortcutsDialog.className = "f-shortcuts";
    shortcutsDialog.innerHTML = `
      <div class="f-shortcuts-head">
        <div><p class="f-label">Reference</p><h2>Keyboard shortcuts</h2></div>
        <button type="button" aria-label="Close">×</button>
      </div>
      <div class="f-shortcuts-body">
        <p><kbd>j</kbd><kbd>k</kbd><span>Move through the shortlist</span></p>
        <p><kbd>a</kbd><span>Approve the selected moment</span></p>
        <p><kbd>r</kbd><span>Reject the selected moment</span></p>
        <p><kbd>c</kbd><span>Clear the review decision</span></p>
        <p><kbd>space</kbd><span>Play or pause the inspector</span></p>
        <p><kbd>h</kbd><span>Open highlights</span></p>
        <p><kbd>f</kbd><span>Open filters</span></p>
        <p><kbd>esc</kbd><span>Close the current panel</span></p>
      </div>`;
    document.body.append(shortcutsDialog);
    shortcutsDialog.querySelector("button").addEventListener("click", () => shortcutsDialog.close());
    shortcutsDialog.addEventListener("click", (event) => {
      if (event.target === shortcutsDialog) shortcutsDialog.close();
    });
  }
  shortcutsDialog.showModal();
}

function applyFilters() {
  state.sort = sortEl.value;
  state.category = categoryEl.value;
  state.label = labelEl.value;
  state.dateFrom = dateFromEl.value;
  state.dateTo = dateToEl.value;
  if (state.dateFrom && state.dateTo && state.dateFrom > state.dateTo) {
    [state.dateFrom, state.dateTo] = [state.dateTo, state.dateFrom];
  }
  state.minScore = Number(minScoreEl.value);
  state.nsfwFilter = nsfwFilterEl.value;
  state.groupByFile = groupByFileEl.checked;
  state.q = searchEl.value.trim();
  syncControls();
  filterDrawer.close();
  loadWindows(true);
}

function resetFilters() {
  state.sort = "score";
  state.category = "";
  state.label = "";
  state.dateFrom = "";
  state.dateTo = "";
  state.minScore = 0;
  state.nsfwFilter = "hide";
  state.groupByFile = false;
  state.q = "";
  syncControls();
  filterDrawer.close();
  loadWindows(true);
}

grid.addEventListener("click", (event) => {
  const row = event.target.closest(".f-row");
  if (!row) return;
  selectItem(Number(row.dataset.id), false);
});

inspector.addEventListener("click", (event) => {
  const item = selectedItem();
  if (!item) return;
  const action = event.target.closest("[data-action]");
  if (action) {
    sendFeedback(item.id, action.dataset.action);
    return;
  }
  const nsfwButton = event.target.closest("[data-nsfw]");
  if (nsfwButton) {
    sendNsfw(item.id, nsfwButton.dataset.nsfw);
    return;
  }
  const highlightButton = event.target.closest("[data-highlights]");
  if (highlightButton) openHighlights(item);
});

quickFiltersEl.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  state.category = button.dataset.cat;
  categoryEl.value = state.category;
  syncQuickFilters();
  updateFilterCount();
  loadWindows(true);
});

reviewTabsEl.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  state.label = button.dataset.view;
  labelEl.value = state.label;
  syncReviewTabs();
  updateFilterCount();
  loadWindows(true);
});

let searchTimer = null;
searchEl.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = searchEl.value.trim();
    updateFilterCount();
    loadWindows(true);
  }, 260);
});

minScoreEl.addEventListener("input", () => {
  minScoreValueEl.textContent = Number(minScoreEl.value).toFixed(2);
});

loadMoreEl.addEventListener("click", () => loadWindows(false));

for (const button of document.querySelectorAll("[data-retrain]")) {
  button.addEventListener("click", retrain);
}
$("openFilters").addEventListener("click", openFilterDrawer);
$("openFiltersTop").addEventListener("click", openFilterDrawer);
$("closeFilters").addEventListener("click", () => filterDrawer.close());
$("applyFilters").addEventListener("click", applyFilters);
$("resetFilters").addEventListener("click", resetFilters);
document.querySelector(".f-icon[title='Keyboard shortcuts']").addEventListener("click", openShortcuts);
document.querySelector(".f-side-foot button").addEventListener("click", openShortcuts);
filterDrawer.addEventListener("click", (event) => {
  if (event.target === filterDrawer) filterDrawer.close();
});
$("navHighlights").addEventListener("click", () => openHighlights(selectedItem()));
$("openSelectedHighlights").addEventListener("click", () => openHighlights(selectedItem()));

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (
    filterDrawer.open
    || (highlightDialog && highlightDialog.open)
    || (shortcutsDialog && shortcutsDialog.open)
  ) return;
  if (["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName)) return;
  const key = event.key.toLowerCase();
  if (key === "f") {
    openFilterDrawer();
    event.preventDefault();
    return;
  }
  if (key === "j" || key === "k") {
    if (!state.items.length) return;
    const currentIndex = state.items.findIndex((item) => item.id === state.selectedId);
    const nextIndex = Math.max(0, Math.min(state.items.length - 1, currentIndex + (key === "j" ? 1 : -1)));
    if (nextIndex !== currentIndex || currentIndex < 0) selectItem(state.items[nextIndex].id, true);
    event.preventDefault();
    return;
  }
  if (key === " " && selectedItem() && !event.target.closest?.("button, a")) {
    togglePlay();
    event.preventDefault();
    return;
  }
  if (key === "h" && selectedItem()) {
    openHighlights(selectedItem());
    event.preventDefault();
    return;
  }
  const item = selectedItem();
  if (!item) return;
  if (key === "a") sendFeedback(item.id, "good");
  else if (key === "r") sendFeedback(item.id, "bad");
  else if (key === "c") sendFeedback(item.id, "clear");
  else return;
  event.preventDefault();
});

syncControls();
loadStats();
loadWindows(true);
