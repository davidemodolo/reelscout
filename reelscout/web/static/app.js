const state = {
  sort: "score",
  sortOrder: "desc",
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
const sortOrderEl = $("sortOrder");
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

function fmtOffset(seconds) {
  return `+${fmt(seconds)}`;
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

function subclipVersion(piece) {
  return encodeURIComponent(`${piece.media_key || piece.id}-${piece.media_version || "1"}`);
}

function subclipThumbURL(piece) {
  return `/api/subclips/${piece.id}/thumb.jpg?v=${subclipVersion(piece)}`;
}

function subclipClipURL(piece) {
  return `/api/subclips/${piece.id}/clip.mp4?v=${subclipVersion(piece)}`;
}

const statusActionEl = $("statusAction");
let statusActionHandler = null;

function setStatus(message, isError = false, action = null) {
  statusEl.textContent = message;
  statusEl.classList.toggle("error", isError);
  statusActionHandler = action ? action.run : null;
  statusActionEl.hidden = !action;
  statusActionEl.textContent = action ? action.label : "";
}

statusActionEl.addEventListener("click", () => {
  const run = statusActionHandler;
  statusActionEl.hidden = true;
  statusActionHandler = null;
  if (run) run();
});

// Filters, tab, search and selection live in the URL so a refresh or a
// bookmark brings back the same view.
const URL_DEFAULTS = {
  sort: "score",
  sortOrder: "desc",
  category: "",
  label: "",
  dateFrom: "",
  dateTo: "",
  minScore: 0,
  nsfwFilter: "hide",
  groupByFile: false,
  q: "",
};
const URL_KEYS = {
  sort: "sort",
  sortOrder: "order",
  category: "cat",
  label: "review",
  dateFrom: "from",
  dateTo: "to",
  minScore: "min",
  nsfwFilter: "nsfw",
  groupByFile: "group",
  q: "q",
};
const URL_CHOICES = {
  sort: ["score", "recent", "learned"],
  sortOrder: ["asc", "desc"],
  category: ["", "landmark", "interaction", "food_shop"],
  label: ["", "none", "good", "bad"],
  nsfwFilter: ["hide", "show", "only"],
};

function readURLState() {
  const params = new URLSearchParams(window.location.search);
  for (const [key, name] of Object.entries(URL_KEYS)) {
    if (!params.has(name)) continue;
    const raw = params.get(name);
    if (key === "minScore") {
      const value = Number(raw);
      if (Number.isFinite(value)) state.minScore = Math.max(0, Math.min(1, value));
    } else if (key === "groupByFile") {
      state.groupByFile = raw === "1";
    } else if (URL_CHOICES[key]) {
      if (URL_CHOICES[key].includes(raw)) state[key] = raw;
    } else {
      state[key] = raw;
    }
  }
  const id = Number(params.get("id"));
  return Number.isInteger(id) && id > 0 ? id : null;
}

function writeURLState() {
  const params = new URLSearchParams();
  for (const [key, name] of Object.entries(URL_KEYS)) {
    if (state[key] === URL_DEFAULTS[key]) continue;
    params.set(name, key === "groupByFile" ? "1" : String(state[key]));
  }
  if (state.selectedId) params.set("id", String(state.selectedId));
  const query = params.toString();
  const next = `${window.location.pathname}${query ? `?${query}` : ""}`;
  if (next !== `${window.location.pathname}${window.location.search}`) {
    history.replaceState(null, "", next);
  }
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
  if (state.sortOrder !== "desc") count += 1;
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
  sortOrderEl.value = state.sortOrder;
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
  if (state.sortOrder !== "desc") bits.push("ascending");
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
    order: state.sortOrder,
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
    writeURLState();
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
  writeURLState();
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

function feedbackBucket(value) {
  return value === 1 ? "good" : value === -1 ? "bad" : "none";
}

function matchesReviewTab(item) {
  if (!state.label) return true;
  return feedbackBucket(item.feedback) === state.label;
}

function matchesNsfwFilter(item) {
  if (state.nsfwFilter === "hide") return !item.nsfw;
  if (state.nsfwFilter === "only") return Boolean(item.nsfw);
  return true;
}

// Drop an item that no longer belongs to the current view without reloading:
// the list keeps its loaded pages and scroll position, and the selection
// moves to the row that took its place (the "next" one).
function removeFromView(id) {
  const index = state.items.findIndex((entry) => entry.id === id);
  if (index < 0) return;
  state.items.splice(index, 1);
  state.total = Math.max(0, state.total - 1);
  state.offset = state.items.length;
  if (state.selectedId === id) {
    const next = state.items[Math.min(index, state.items.length - 1)];
    state.selectedId = next ? next.id : null;
  }
  render();
  updateHeaderCounts();
  writeURLState();
  if (state.selectedId) {
    grid.querySelector(`.f-row[data-id="${state.selectedId}"]`)?.scrollIntoView({ block: "nearest" });
  }
  // Keep a little runway below the selection when rows disappear.
  const selectedIndex = state.items.findIndex((entry) => entry.id === state.selectedId);
  if (state.items.length < state.total && selectedIndex >= state.items.length - 3) {
    void loadMoreKeepingSelection();
  }
}

async function loadMoreKeepingSelection() {
  const selected = state.selectedId;
  await loadWindows(false);
  if (selected && state.items.some((item) => item.id === selected)) selectItem(selected, false);
}

// Apply a feedback change to the loaded list and the tab counts.
function applyFeedbackLocally(id, next) {
  const item = state.items.find((entry) => entry.id === id);
  if (!item) return;
  const previous = item.feedback ?? null;
  if (state.counts && previous !== next) {
    const before = feedbackBucket(previous);
    const after = feedbackBucket(next);
    state.counts[before] = Math.max(0, (state.counts[before] || 0) - 1);
    state.counts[after] = (state.counts[after] || 0) + 1;
  }
  item.feedback = next;
  updateTabs();
  if (!matchesReviewTab(item)) {
    removeFromView(id);
  } else {
    renderRows();
    renderInspector();
  }
  renderHighlightActions();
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
  const next = label === "good" ? 1 : label === "bad" ? -1 : null;
  applyFeedbackLocally(id, next);
  void loadStats();
  setStatus(`Feedback saved for #${id}.`);
}

async function sendNsfw(id, label) {
  let result;
  try {
    result = await api(`/api/windows/${id}/nsfw`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ label }),
    });
  } catch (error) {
    setStatus(`NSFW label not saved: ${error.message}`, true);
    return;
  }
  const item = state.items.find((entry) => entry.id === id);
  if (item) {
    item.nsfw = Boolean(result.nsfw);
    item.nsfw_label = result.nsfw_label ?? null;
    if (!matchesNsfwFilter(item)) {
      if (state.counts) {
        state.counts.all = Math.max(0, (state.counts.all || 0) - 1);
        const bucket = feedbackBucket(item.feedback);
        state.counts[bucket] = Math.max(0, (state.counts[bucket] || 0) - 1);
      }
      updateTabs();
      removeFromView(id);
    } else {
      renderRows();
      renderInspector();
    }
  }
  void loadStats();
  setStatus(
    item && !matchesNsfwFilter(item)
      ? `NSFW decision saved for #${id}; it is hidden by the current NSFW filter.`
      : `NSFW decision saved for #${id}.`,
  );
}

async function retrain() {
  setStatus("Training the ranker…");
  try {
    const data = await api("/api/retrain", { method: "POST" });
    if (data.trained) {
      const summary = `Ranker trained on ${data.n} windows (accuracy ${(data.accuracy * 100).toFixed(0)}%).`;
      await loadStats();
      if (state.sort === "learned") {
        await loadWindows(true);
        setStatus(`${summary} Learned rank updated.`);
      } else {
        setStatus(summary, false, {
          label: "Sort by learned rank",
          run: () => {
            state.sort = "learned";
            syncControls();
            void loadWindows(true);
          },
        });
      }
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
    <div class="hl-bar-actions">
      <button type="button" data-hl-step="-1" title="Previous window (k)">← Prev</button>
      <span class="hl-position"></span>
      <div class="hl-review">
        <button type="button" data-hl-feedback="good" title="Approve (a)">Approve ✓</button>
        <button type="button" data-hl-feedback="bad" title="Reject (r)">Reject</button>
        <button type="button" data-hl-feedback="clear" title="Clear (c)">Clear</button>
      </div>
      <button type="button" data-hl-step="1" title="Next window (j)">Next →</button>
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
    if (event.target === highlightDialog) {
      highlightDialog.close();
      return;
    }
    const step = event.target.closest("[data-hl-step]");
    if (step) {
      void highlightStep(Number(step.dataset.hlStep));
      return;
    }
    const feedback = event.target.closest("[data-hl-feedback]");
    if (feedback && state.highlight) {
      void sendFeedback(state.highlight.parent.id, feedback.dataset.hlFeedback);
    }
  });
  highlightDialog.addEventListener("keydown", (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target.closest?.("input, select, textarea")) return;
    const key = event.key.toLowerCase();
    if (key === "j" || key === "k") {
      void highlightStep(key === "j" ? 1 : -1);
    } else if (state.highlight && (key === "a" || key === "r" || key === "c")) {
      const label = { a: "good", r: "bad", c: "clear" }[key];
      void sendFeedback(state.highlight.parent.id, label);
    } else if (key === " " && !event.target.closest?.("button, a, video")) {
      const video = highlightDialog.querySelector(".hl-video");
      if (video.paused) video.play().catch(() => {});
      else video.pause();
    } else if (key === "?") {
      openShortcuts();
    } else {
      return;
    }
    event.preventDefault();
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
    const index = state.items.findIndex((entry) => entry.id === parent.id);
    state.highlight = { parent, data, index: index >= 0 ? index : 0 };
    const dialog = ensureHighlightDialog();
    renderHighlightDialog(parent, data);
    if (!dialog.open) dialog.showModal();
    if (data.items.length) selectHighlight(String(data.items[0].id), false);
    else selectHighlight("full", false);
    renderHighlightActions();
    setStatus(
      data.items.length
        ? `Showing ${data.items.length} cuts for #${parent.id}.`
        : `Showing the full window for #${parent.id}.`,
    );
  } catch (error) {
    setStatus(`Highlights failed: ${error.message}`, true);
  }
}

function renderHighlightActions() {
  if (!highlightDialog || !state.highlight) return;
  const { parent } = state.highlight;
  const current = state.items.find((entry) => entry.id === parent.id) || parent;
  highlightDialog.querySelectorAll("[data-hl-feedback]").forEach((button) => {
    const value = button.dataset.hlFeedback;
    const active =
      (value === "good" && current.feedback === 1)
      || (value === "bad" && current.feedback === -1)
      || (value === "clear" && (current.feedback ?? null) === null);
    button.classList.toggle("is-active", active);
  });
  const index = state.items.findIndex((entry) => entry.id === parent.id);
  const position = highlightDialog.querySelector(".hl-position");
  position.textContent = index >= 0
    ? `${index + 1} of ${state.total}`
    : "Removed from this view";
  const base = index >= 0 ? index : state.highlight.index;
  highlightDialog.querySelector('[data-hl-step="-1"]').disabled = base <= 0;
  highlightDialog.querySelector('[data-hl-step="1"]').disabled =
    (index >= 0 ? index + 1 : base) >= state.total;
}

// Move the highlights modal to the previous/next window of the shortlist.
// If the current window just left the view (e.g. approved in the Unreviewed
// tab), the row now at its old position counts as "next".
async function highlightStep(delta) {
  const context = state.highlight;
  if (!context) return;
  const index = state.items.findIndex((entry) => entry.id === context.parent.id);
  let target = index >= 0 ? index + delta : delta > 0 ? context.index : context.index - 1;
  if (target < 0) return;
  if (target >= state.items.length && state.items.length < state.total) {
    await loadWindows(false);
  }
  const next = state.items[target];
  if (!next) return;
  selectItem(next.id, true);
  await openHighlights(next);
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
        <h3>Library</h3>
        <p><kbd>j</kbd><kbd>k</kbd><span>Move through the shortlist</span></p>
        <p><kbd>a</kbd><span>Approve the selected moment</span></p>
        <p><kbd>r</kbd><span>Reject the selected moment</span></p>
        <p><kbd>c</kbd><span>Clear the review decision</span></p>
        <p><kbd>space</kbd><span>Play or pause the inspector</span></p>
        <p><kbd>h</kbd><span>Open highlights</span></p>
        <p><kbd>f</kbd><span>Open filters</span></p>
        <p><kbd>?</kbd><span>Show this list</span></p>
        <h3>Highlights</h3>
        <p><kbd>j</kbd><kbd>k</kbd><span>Next / previous window</span></p>
        <p><kbd>a</kbd><kbd>r</kbd><kbd>c</kbd><span>Approve, reject, clear</span></p>
        <p><kbd>space</kbd><span>Play or pause</span></p>
        <h3>Rough cut</h3>
        <p><kbd>d</kbd><kbd>←</kbd><span>Discard the clip</span></p>
        <p><kbd>f</kbd><kbd>→</kbd><span>Keep the complete clip</span></p>
        <p><kbd>s</kbd><span>Keep the selected cuts</span></p>
        <p><kbd>j</kbd><kbd>k</kbd><kbd>↓</kbd><kbd>↑</kbd><span>Next / previous clip</span></p>
        <p><kbd>space</kbd><span>Play or pause the clip</span></p>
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
  state.sortOrder = sortOrderEl.value;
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
  onFiltersChanged();
}

function resetFilters() {
  state.sort = "score";
  state.sortOrder = "desc";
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
  onFiltersChanged();
}

function onFiltersChanged() {
  if (roughDialog.open && !rcSetup.hidden) {
    renderRoughFilterChips();
    void refreshRoughCandidateSummary();
  }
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
  onFiltersChanged();
});

reviewTabsEl.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  state.label = button.dataset.view;
  labelEl.value = state.label;
  syncReviewTabs();
  updateFilterCount();
  loadWindows(true);
  onFiltersChanged();
});

let searchTimer = null;
searchEl.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = searchEl.value.trim();
    updateFilterCount();
    loadWindows(true);
    onFiltersChanged();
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
// Closing without "Show results" discards unapplied edits, so the next open
// shows the filters that are actually in effect.
filterDrawer.addEventListener("close", syncControls);
function openSelectedHighlights() {
  const item = selectedItem();
  if (!item) {
    setStatus("Select a moment first to open its highlights.", true);
    return;
  }
  void openHighlights(item);
}
$("navHighlights").addEventListener("click", openSelectedHighlights);
$("openSelectedHighlights").addEventListener("click", openSelectedHighlights);
$("navLibrary").addEventListener("click", () => {
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  grid.scrollTo({ top: 0, behavior: "smooth" });
  if (state.selectedId) grid.querySelector(`.f-row[data-id="${state.selectedId}"]`)?.focus();
});
$("navExports").addEventListener("click", () => void openExports());

let exportsDialog = null;

async function openExports() {
  if (!exportsDialog) {
    exportsDialog = document.createElement("dialog");
    exportsDialog.className = "f-shortcuts f-exports";
    exportsDialog.innerHTML = `
      <div class="f-shortcuts-head">
        <div><p class="f-label">Downloads</p><h2>Exports</h2></div>
        <button type="button" aria-label="Close">×</button>
      </div>
      <div class="f-shortcuts-body" id="exportsBody"></div>`;
    document.body.append(exportsDialog);
    exportsDialog.querySelector("button").addEventListener("click", () => exportsDialog.close());
    exportsDialog.addEventListener("click", (event) => {
      if (event.target === exportsDialog) exportsDialog.close();
    });
  }
  const body = exportsDialog.querySelector("#exportsBody");
  const approved = state.stats ? state.stats.good : "—";
  body.innerHTML = `
    <h3>Library</h3>
    <p><span class="f-export-name">Approved clips (CSV)<small>${approved} approved windows</small></span>
      <a href="/api/export.csv?label=good" download="highlights.csv">Download ↓</a></p>
    <h3>Rough cuts (Kdenlive)</h3>
    <p class="f-export-loading"><span>Loading…</span></p>`;
  if (!exportsDialog.open) exportsDialog.showModal();
  try {
    const data = await api("/api/roughcuts");
    const rows = data.items.map((project) => {
      const pieces = project.counts?.items || 0;
      const meta = `${pieces} piece${pieces === 1 ? "" : "s"} · ${fmt(project.counts?.duration_s || 0)} · ${project.counts?.pending || 0} pending`;
      const link = pieces
        ? `<a href="/api/roughcuts/${project.id}/export.kdenlive" download>Download ↓</a>`
        : `<em>No pieces yet</em>`;
      return `<p><span class="f-export-name">${esc(project.name)}<small>${meta}</small></span>${link}</p>`;
    });
    body.querySelector(".f-export-loading").outerHTML = rows.join("")
      || `<p><span>No rough cuts yet. Start one from Rough cuts in the sidebar.</span></p>`;
  } catch (error) {
    body.querySelector(".f-export-loading").outerHTML = `<p><span>Could not load rough cuts: ${esc(error.message)}</span></p>`;
  }
}

const roughDialog = $("roughCutDialog");
const rcTitle = $("rcTitle");
const rcSub = $("rcSub");
const rcStatus = $("rcStatus");
const rcSetup = $("rcSetup");
const rcReview = $("rcReview");
const rcDone = $("rcDone");
const rcSide = $("rcSide");
const rcCard = $("rcCard");
const rcActions = $("rcActions");
const rcCounts = $("rcCounts");
const rcItemList = $("rcItemList");
const rcItemCount = $("rcItemCount");
const rcEditor = $("rcEditor");
const rcEditName = $("rcEditName");
const rcEditThumb = $("rcEditThumb");
const rcRotation = $("rcRotation");
const rcZoom = $("rcZoom");
const rcZoomValue = $("rcZoomValue");
const rcCropLeft = $("rcCropLeft");
const rcCropRight = $("rcCropRight");
const rcCropTop = $("rcCropTop");
const rcCropBottom = $("rcCropBottom");
const rcCropLeftValue = $("rcCropLeftValue");
const rcCropRightValue = $("rcCropRightValue");
const rcCropTopValue = $("rcCropTopValue");
const rcCropBottomValue = $("rcCropBottomValue");
const rcExport = $("rcExport");
const rcDoneExport = $("rcDoneExport");
const rcStart = $("rcStart");
const rcCandidateCount = $("rcCandidateCount");
const rcCandidateSort = $("rcCandidateSort");
const rcCandidatePreview = $("rcCandidatePreview");
const rcProgressText = $("rcProgressText");
const rcProgressBar = $("rcProgressBar");
const rcPrev = $("rcPrev");
const rcNext = $("rcNext");
const rcName = $("rcName");
const rcSetupHint = $("rcSetupHint");
const rcApprovedOnly = $("rcApprovedOnly");
const rcFilterChips = $("rcFilterChips");
const rcProjects = $("rcProjects");
const rcProjectList = $("rcProjectList");
const rcProjectCount = $("rcProjectCount");

const roughCut = {
  project: null,
  queue: [],
  items: [],
  index: 0,
  mode: "setup",
  selectedPieces: new Set(),
  selectedItemId: null,
  previewPieceId: null,
  busy: false,
  audit: false,
  candidateRequest: 0,
  saveTimer: null,
  pendingEdits: new Map(),
  saveRun: null,
  // Unsaved cut ticks per window, so moving away and back keeps them.
  drafts: new Map(),
  // Windows approved in the library as a side effect of keeping them here.
  approvedIds: new Set(),
  projects: [],
};

const ROUGH_DECISIONS = {
  pending: "Pending",
  discard: "Discarded",
  full: "Full clip kept",
  subclips: "Subpieces kept",
};

function rcSetStatus(message, isError = false) {
  rcStatus.textContent = message;
  rcStatus.classList.toggle("error", isError);
}

function roughDefaultName() {
  const now = new Date();
  return `Rough cut · ${now.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
}

function roughSortName() {
  const field = { score: "Score", recent: "Most recent", learned: "Learned rank" }[state.sort] || state.sort;
  return `${field}, ${state.sortOrder === "asc" ? "ascending" : "descending"}`;
}

function updateRoughBadge(projects) {
  document.querySelectorAll("[data-nav-roughcut]").forEach((el) => {
    el.textContent = projects.length;
    el.title = `${projects.length} rough cut project${projects.length === 1 ? "" : "s"}`;
  });
}

async function refreshRoughCutBadge() {
  try {
    const data = await api("/api/roughcuts");
    roughCut.projects = data.items;
    updateRoughBadge(data.items);
    return data.items;
  } catch (error) {
    void error;
    return roughCut.projects;
  }
}

function pauseRoughVideo() {
  const video = $("rcVideo");
  if (video) video.pause();
}

function showRoughSetup() {
  if (roughCut.busy) return;
  void flushRoughEdits();
  pauseRoughVideo();
  roughCut.project = null;
  roughCut.queue = [];
  roughCut.items = [];
  roughCut.mode = "setup";
  roughCut.audit = false;
  roughCut.drafts = new Map();
  roughCut.selectedPieces = new Set();
  roughCut.selectedItemId = null;
  roughCut.previewPieceId = null;
  rcSetup.hidden = false;
  rcReview.hidden = true;
  rcDone.hidden = true;
  rcSide.hidden = true;
  rcEditor.hidden = true;
  rcTitle.textContent = "Build a rough cut";
  rcSub.textContent = "Keep complete clips or pick the strongest subpieces.";
  rcName.value = roughDefaultName();
  renderRoughFilterChips();
  void renderRoughProjects();
  rcCandidateCount.textContent = "—";
  rcCandidateSort.textContent = "Reading current filters…";
  rcCandidatePreview.innerHTML = "";
  rcStart.disabled = true;
  rcSetupHint.textContent = "Candidates use the library filters shown above.";
  void refreshRoughCandidateSummary();
  rcExport.href = "#";
  rcExport.classList.add("is-disabled");
  rcDoneExport.href = "#";
  rcDoneExport.classList.add("is-disabled");
  rcSetStatus("");
  setTimeout(() => rcName.focus(), 30);
}

function roughFilterBits() {
  const bits = [];
  if (rcApprovedOnly.checked) bits.push("Approved only");
  else if (state.label) bits.push({ none: "Unreviewed", good: "Approved", bad: "Rejected" }[state.label]);
  else bits.push("Any review state");
  if (state.category) bits.push(catName(state.category));
  if (state.q) bits.push(`“${state.q}”`);
  if (state.dateFrom || state.dateTo) bits.push(`${state.dateFrom || "…"} → ${state.dateTo || "…"}`);
  if (state.minScore > 0) bits.push(`Score ≥ ${state.minScore.toFixed(2)}`);
  bits.push(state.nsfwFilter === "hide" ? "NSFW hidden" : state.nsfwFilter === "only" ? "Only NSFW" : "NSFW shown");
  bits.push(roughSortName());
  return bits;
}

function renderRoughFilterChips() {
  rcFilterChips.innerHTML = roughFilterBits().map((bit) => `<span>${esc(bit)}</span>`).join("");
}

function roughProjectMeta(project) {
  const counts = project.counts || {};
  const pieces = counts.items || 0;
  return `${counts.decided || 0}/${counts.total || 0} reviewed · ${pieces} piece${pieces === 1 ? "" : "s"} · ${fmt(counts.duration_s || 0)}`;
}

async function renderRoughProjects() {
  const projects = await refreshRoughCutBadge();
  rcProjects.hidden = !projects.length;
  rcProjectCount.textContent = projects.length;
  rcProjectList.innerHTML = projects
    .map(
      (project) => `<div class="rc-project" data-project="${project.id}">
        <button class="rc-project-open" type="button" data-project-open="${project.id}">
          <strong>${esc(project.name)}</strong>
          <small>${esc(roughProjectMeta(project))} · updated ${esc(String(project.updated_at || "").slice(0, 16))}</small>
        </button>
        <button type="button" data-project-rename="${project.id}">Rename</button>
        <button type="button" class="rc-project-delete" data-project-delete="${project.id}">Delete</button>
      </div>`,
    )
    .join("");
}

function startRenameProject(id) {
  const row = rcProjectList.querySelector(`[data-project="${id}"]`);
  const project = roughCut.projects.find((entry) => entry.id === id);
  if (!row || !project) return;
  const open = row.querySelector(".rc-project-open");
  const input = document.createElement("input");
  input.type = "text";
  input.maxLength = 120;
  input.value = project.name;
  input.className = "rc-project-input";
  input.setAttribute("aria-label", "Rough cut name");
  open.replaceWith(input);
  input.focus();
  input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const name = input.value.trim();
    if (save && name && name !== project.name) {
      try {
        await api(`/api/roughcuts/${id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name }),
        });
        rcSetStatus(`Renamed to ${name}.`);
      } catch (error) {
        rcSetStatus(`Could not rename: ${error.message}`, true);
      }
    }
    await renderRoughProjects();
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      void finish(true);
    } else if (event.key === "Escape") {
      // Cancel the rename, not the whole dialog.
      event.preventDefault();
      event.stopPropagation();
      void finish(false);
    }
  });
  input.addEventListener("blur", () => void finish(true));
}

async function deleteProject(id) {
  const project = roughCut.projects.find((entry) => entry.id === id);
  if (!project) return;
  if (!window.confirm(`Delete “${project.name}”? Its decisions and edits are removed; library reviews stay.`)) return;
  try {
    await api(`/api/roughcuts/${id}`, { method: "DELETE" });
    rcSetStatus(`Deleted ${project.name}.`);
  } catch (error) {
    rcSetStatus(`Could not delete: ${error.message}`, true);
  }
  await renderRoughProjects();
}

rcProjectList.addEventListener("click", async (event) => {
  const open = event.target.closest("[data-project-open]");
  if (open) {
    try {
      await loadRoughCut(Number(open.dataset.projectOpen));
      rcSetStatus("");
    } catch (error) {
      rcSetStatus(`Could not open rough cut: ${error.message}`, true);
    }
    return;
  }
  const rename = event.target.closest("[data-project-rename]");
  if (rename) {
    startRenameProject(Number(rename.dataset.projectRename));
    return;
  }
  const remove = event.target.closest("[data-project-delete]");
  if (remove) void deleteProject(Number(remove.dataset.projectDelete));
});

rcApprovedOnly.addEventListener("change", () => {
  renderRoughFilterChips();
  void refreshRoughCandidateSummary();
});

$("rcEditFilters").addEventListener("click", openFilterDrawer);

function roughCandidateParams() {
  const params = new URLSearchParams({
    sort: state.sort,
    order: state.sortOrder,
    min_score: String(state.minScore),
    nsfw_filter: state.nsfwFilter,
    group_by_file: state.groupByFile ? "1" : "0",
  });
  if (state.category) params.set("category", state.category);
  const label = rcApprovedOnly.checked ? "good" : state.label;
  if (label) params.set("label", label);
  if (state.dateFrom) params.set("date_from", state.dateFrom);
  if (state.dateTo) params.set("date_to", state.dateTo);
  if (state.q) params.set("q", state.q);
  return params;
}

async function refreshRoughCandidateSummary() {
  const request = ++roughCut.candidateRequest;
  const params = roughCandidateParams();
  params.set("limit", "3");
  params.set("offset", "0");
  try {
    const data = await api(`/api/windows?${params}`);
    if (request !== roughCut.candidateRequest || roughCut.project) return;
    rcCandidateCount.textContent = `${data.total} clip${data.total === 1 ? "" : "s"}`;
    rcCandidateSort.textContent = roughSortName();
    rcCandidatePreview.innerHTML = data.items.length
      ? data.items
          .map(
            (item) => `<span><b>${esc(title(item))}</b><em>${fmtScore(item)} · ${esc(fmtStamp(item))}</em></span>`,
          )
          .join("")
      : `<span><b>${rcApprovedOnly.checked ? "No approved windows match. Approve some clips first, or untick “Approved clips only”." : "No windows match these filters."}</b></span>`;
    rcStart.disabled = !data.total;
    rcSetupHint.textContent = `All ${data.total} matching window${data.total === 1 ? "" : "s"} will be reviewed, in this order.`;
  } catch (error) {
    if (request !== roughCut.candidateRequest) return;
    rcCandidateCount.textContent = "—";
    rcCandidateSort.textContent = "Could not read the current filters.";
    rcCandidatePreview.innerHTML = "";
    rcStart.disabled = true;
    rcSetupHint.textContent = error.message;
  }
}

async function fetchRoughCandidateIds() {
  const params = roughCandidateParams();
  const ids = [];
  let total = 0;
  let offset = 0;
  do {
    params.set("limit", "2000");
    params.set("offset", String(offset));
    const data = await api(`/api/windows?${params}`);
    total = Number(data.total) || 0;
    ids.push(...data.items.map((item) => item.id));
    offset += data.items.length;
    if (!data.items.length) break;
  } while (ids.length < total);
  return ids;
}

async function startRoughCut() {
  if (roughCut.busy) return;
  const name = rcName.value.trim() || roughDefaultName();
  roughCut.busy = true;
  rcStart.disabled = true;
  rcSetStatus("Loading all matching candidates…");
  try {
    const ids = await fetchRoughCandidateIds();
    if (!ids.length) {
      rcSetStatus("No windows match those candidates.", true);
      return;
    }
    rcSetStatus(`Creating project with ${ids.length} clips…`);
    const project = await api("/api/roughcuts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, window_ids: ids }),
    });
    await loadRoughCut(project.id);
    void refreshRoughCutBadge();
    rcSetStatus(`Created ${project.name} with ${ids.length} clips.`);
  } catch (error) {
    rcSetStatus(`Could not create rough cut: ${error.message}`, true);
  } finally {
    roughCut.busy = false;
    rcStart.disabled = false;
  }
}

async function openRoughCut() {
  if (!roughDialog.open) roughDialog.showModal();
  rcSetStatus("Loading rough cuts…");
  try {
    const projects = await refreshRoughCutBadge();
    if (projects.length) {
      await loadRoughCut(projects[0].id);
      rcSetStatus("");
    } else {
      showRoughSetup();
    }
  } catch (error) {
    rcSetStatus(`Could not load rough cuts: ${error.message}`, true);
  }
}

function nextPendingIndex(from) {
  const queue = roughCut.queue;
  for (let step = 1; step <= queue.length; step += 1) {
    const index = (from + step) % queue.length;
    if (queue[index].decision === "pending") return index;
  }
  return -1;
}

// The queue always holds every clip of the project, so Previous/Next can
// reach decided clips too. A normal pass starts at the first pending clip and
// jumps to the next pending one after each decision; "Review decisions"
// (audit) walks the clips in order instead.
async function loadRoughCut(id, audit = false) {
  const [queue, project] = await Promise.all([
    api(`/api/roughcuts/${id}/queue`),
    api(`/api/roughcuts/${id}`),
  ]);
  if (roughCut.project?.id !== id) roughCut.drafts = new Map();
  roughCut.project = project;
  roughCut.queue = queue.items;
  roughCut.items = project.items || [];
  roughCut.audit = audit;
  roughCut.selectedItemId = null;
  roughCut.previewPieceId = null;
  const firstPending = roughCut.queue.findIndex((entry) => entry.decision === "pending");
  if (roughCut.queue.length && (audit || firstPending >= 0)) {
    roughCut.mode = "review";
    roughCut.index = audit ? 0 : firstPending;
  } else {
    roughCut.mode = "done";
    roughCut.index = 0;
  }
  renderRoughCut();
}

function renderRoughCut() {
  const project = roughCut.project;
  if (!project) {
    showRoughSetup();
    return;
  }
  const counts = project.counts;
  rcSetup.hidden = true;
  rcReview.hidden = roughCut.mode !== "review";
  rcDone.hidden = roughCut.mode !== "done";
  if (roughCut.mode !== "review") pauseRoughVideo();
  rcSide.hidden = false;
  rcTitle.textContent = project.name;
  rcSub.textContent = `${counts.decided} of ${counts.total} reviewed · ${counts.items} selected pieces · ${fmt(counts.duration_s)}`;
  rcExport.href = `/api/roughcuts/${project.id}/export.kdenlive`;
  rcDoneExport.href = rcExport.href;
  const canExport = counts.items > 0;
  rcExport.classList.toggle("is-disabled", !canExport);
  rcDoneExport.classList.toggle("is-disabled", !canExport);
  if (!canExport) {
    rcExport.href = "#";
    rcDoneExport.href = "#";
  }
  rcCounts.innerHTML = `
    <span><b>${counts.pending}</b>pending</span>
    <span><b class="lime">${counts.items}</b>pieces</span>
    <span><b class="coral">${counts.discard}</b>discarded</span>`;
  if (roughCut.mode === "review") {
    renderRoughCard();
  } else if (roughCut.mode === "done") {
    $("rcDoneTitle").textContent = counts.total
      ? "Every clip has a decision."
      : counts.items
        ? "The review windows are no longer available."
        : "No clips in this rough cut.";
    $("rcDoneCopy").textContent = canExport
      ? `${counts.items} piece${counts.items === 1 ? "" : "s"} · ${fmt(counts.duration_s)}. Export the project and continue editing in Kdenlive.`
      : "No pieces were kept. Review the decisions and keep at least one clip or subpiece.";
    renderRoughSide();
  }
  rcProgressText.textContent = `${counts.decided} of ${counts.total} reviewed`;
  rcProgressBar.style.width = `${counts.total ? (counts.decided / counts.total) * 100 : 0}%`;
  // Hiding the setup view drops focus to <body>, outside the dialog, where its shortcuts don't fire.
  if (roughDialog.open && !roughDialog.contains(document.activeElement)) {
    roughDialog.focus({ preventScroll: true });
  }
}

function renderRoughCard() {
  const current = roughCut.queue[roughCut.index];
  if (!current) {
    roughCut.mode = "done";
    renderRoughCut();
    return;
  }
  const window = current.window;
  roughCut.selectedPieces =
    roughCut.drafts.get(window.id) || new Set(current.selected_subwindow_ids || []);
  roughCut.previewPieceId = null;
  const pieces = current.subclips || [];
  const span = Math.max(1, Number(window.end_s) - Number(window.start_s));
  const lanes = [];
  const cards = [];
  for (const piece of pieces) {
    const picked = roughCut.selectedPieces.has(piece.id);
    const offset = Math.max(
      0,
      Number(piece.offset_s ?? Number(piece.start_s) - Number(window.start_s)),
    );
    const duration = Math.max(
      0.1,
      Number(piece.duration ?? Number(piece.end_s) - Number(piece.start_s)),
    );
    const left = Math.min(100, Math.max(0, (offset / span) * 100));
    const width = Math.max(2, Math.min(100 - left, (duration / span) * 100));
    const relativeEnd = Math.min(span, offset + duration);
    lanes.push(`<div class="rc-timeline-lane">
      <span>${esc(piece.label)}</span>
      <div class="rc-timeline-track">
        <button class="rc-timeline-band" type="button" data-preview-piece="${piece.id}" style="left:${left}%;width:${width}%" title="Preview ${esc(piece.label)} · ${fmtOffset(offset)} to ${fmtOffset(relativeEnd)} in the window">${esc(piece.label)} · ${Math.round(duration)}s</button>
      </div>
    </div>`);
    cards.push(`<div class="rc-cut${picked ? " is-picked" : ""}">
      <label class="rc-cut-check" title="Select this cut">
        <input type="checkbox" data-piece-id="${piece.id}"${picked ? " checked" : ""} aria-label="Select ${esc(piece.label)}">
      </label>
      <button class="rc-cut-open" type="button" data-preview-piece="${piece.id}">
        <img src="${subclipThumbURL(piece)}" alt="" loading="lazy">
        <span class="rc-cut-text">
          <strong>${esc(piece.label)}</strong>
          <small>In window ${fmtOffset(offset)}–${fmtOffset(relativeEnd)} · ${Math.round(duration)}s</small>
          <small class="rc-cut-source">Source ${fmt(piece.start_s)}–${fmt(piece.end_s)}</small>
        </span>
      </button>
    </div>`);
  }

  rcCard.innerHTML = `
    <div class="rc-video-wrap">
      <video class="rc-video" id="rcVideo" controls playsinline preload="metadata" poster="${thumbURL(window)}" src="${clipURL(window)}"></video>
      <span class="rc-badge">${esc(ROUGH_DECISIONS[current.decision] || "Pending")}</span>
      <span class="rc-score">${fmtScore(window)}</span>
    </div>
    <div class="rc-copy">
      <p class="f-label">${esc(catName(window.top_category))} / ${esc(fmtStamp(window))}</p>
      <h3>${esc(title(window))}</h3>
      <p class="rc-file">${esc(fileName(window))} · ${fmtRange(window)}</p>
      <div class="rc-meta">
        <span>Window ${Math.round(window.end_s - window.start_s)}s</span>
        <span>${pieces.length} cuts</span>
        <span>#${window.id}</span>
      </div>
      <p class="rc-cut-hint" id="rcCutHint">Click a cut to preview it here while the full window stays visible.</p>
      <div class="rc-cut-preview" id="rcCutPreview" hidden>
        <div class="rc-cut-preview-head">
          <span>Cut preview</span>
          <b id="rcCutPreviewTitle"></b>
          <button type="button" data-close-cut aria-label="Close cut preview">×</button>
        </div>
        <video id="rcCutVideo" controls playsinline preload="metadata"></video>
        <p id="rcCutPreviewMeta"></p>
      </div>
    </div>
    <div class="rc-cuts">
      <div class="rc-timeline">
        <div class="rc-timeline-head"><span>Window timeline</span><span>0:00–${fmt(span)}</span></div>
        ${lanes.join("") || `<p class="rc-piece-empty">No algorithm cuts for this window. Keep the complete clip or discard it.</p>`}
      </div>
      ${cards.length ? `<div class="rc-cut-grid">${cards.join("")}</div>` : ""}
    </div>`;

  const selectedCount = roughCut.selectedPieces.size;
  rcActions.innerHTML = `
    <button class="rc-discard${current.decision === "discard" ? " is-active" : ""}" type="button" data-rough-action="discard">Discard clip</button>
    <button class="rc-full${current.decision === "full" ? " is-active" : ""}" type="button" data-rough-action="full">Keep complete</button>
    <button class="rc-selected${current.decision === "subclips" ? " is-active" : ""}" type="button" data-rough-action="subclips"${selectedCount ? "" : " disabled"}>Keep selected (${selectedCount}) <span>✓</span></button>`;
  rcPrev.disabled = roughCut.index <= 0;
  rcNext.disabled = roughCut.index >= roughCut.queue.length - 1;
  const hasPending = roughCut.queue.some((entry) => entry.decision === "pending");
  const auditDone = $("rcAuditDone");
  auditDone.hidden = !roughCut.audit && hasPending;
  auditDone.textContent = hasPending ? "Back to pending clips" : "Done reviewing";
  renderRoughSide();
}

function roughMediaThumb(item) {
  const version = encodeURIComponent(`${item.media_key || item.id}-${item.media_version || "1"}`);
  return item.subwindow_id
    ? `/api/subclips/${item.subwindow_id}/thumb.jpg?v=${version}`
    : `/api/media/${item.window_id}/thumb.jpg?v=${version}`;
}

function renderRoughSide() {
  if (!roughCut.project) return;
  const counts = roughCut.project.counts;
  rcItemCount.textContent = roughCut.items.length;
  rcCounts.innerHTML = `
    <span><b>${counts.pending}</b>pending</span>
    <span><b class="lime">${counts.items}</b>pieces</span>
    <span><b class="coral">${counts.discard}</b>discarded</span>`;
  if (!roughCut.items.length) {
    rcItemList.innerHTML = `<p class="rc-item-empty">Keep a complete clip or choose subpieces to build the cut.</p>`;
  } else {
    rcItemList.innerHTML = roughCut.items
      .map(
        (item, index) => `<button class="rc-item${item.id === roughCut.selectedItemId ? " is-active" : ""}" type="button" data-rc-item="${item.id}">
          <span>${String(index + 1).padStart(2, "0")}</span>
          <span><strong>${esc(item.label)}</strong><small>#${item.window_id} · ${fmt(item.start_s)}–${fmt(item.end_s)}</small></span>
          <em>${Math.round(item.duration)}s</em>
        </button>`,
      )
      .join("");
  }
  renderRoughEditor();
}

function roughEditorItem() {
  return roughCut.items.find((item) => item.id === roughCut.selectedItemId) || null;
}

function roughEditValues(item) {
  return {
    rotation: Number(item.edits?.rotation ?? item.rotation ?? 0),
    zoom: Number(item.edits?.zoom ?? item.zoom ?? 1),
    crop_left: Number(item.edits?.crop_left ?? item.crop_left ?? 0),
    crop_top: Number(item.edits?.crop_top ?? item.crop_top ?? 0),
    crop_right: Number(item.edits?.crop_right ?? item.crop_right ?? 0),
    crop_bottom: Number(item.edits?.crop_bottom ?? item.crop_bottom ?? 0),
  };
}

function updateRoughPreview(item) {
  if (!item) return;
  const values = roughEditValues(item);
  rcRotation.textContent = `${values.rotation}°`;
  rcZoom.value = String(values.zoom);
  rcZoomValue.textContent = `${Math.round(values.zoom * 100)}%`;
  rcCropLeft.value = String(values.crop_left);
  rcCropRight.value = String(values.crop_right);
  rcCropTop.value = String(values.crop_top);
  rcCropBottom.value = String(values.crop_bottom);
  rcCropLeftValue.textContent = `${Math.round(values.crop_left * 100)}%`;
  rcCropRightValue.textContent = `${Math.round(values.crop_right * 100)}%`;
  rcCropTopValue.textContent = `${Math.round(values.crop_top * 100)}%`;
  rcCropBottomValue.textContent = `${Math.round(values.crop_bottom * 100)}%`;
  rcEditThumb.style.transform = `rotate(${values.rotation}deg) scale(${values.zoom})`;
  const overlay = rcEditor.querySelector(".rc-edit-preview i");
  overlay.style.inset = `${values.crop_top * 100}% ${values.crop_right * 100}% ${values.crop_bottom * 100}% ${values.crop_left * 100}%`;
  overlay.style.boxShadow = "0 0 0 999px rgba(0, 0, 0, 0.45)";
}

function renderRoughEditor() {
  const item = roughEditorItem();
  if (!item) {
    rcEditor.hidden = true;
    return;
  }
  rcEditor.hidden = false;
  rcEditName.textContent = `${item.label} · #${item.window_id}`;
  rcEditThumb.src = roughMediaThumb(item);
  updateRoughPreview(item);
}

function updateRoughEdit(changes) {
  const item = roughEditorItem();
  if (!item) return;
  const current = roughEditValues(item);
  const next = { ...current, ...changes };
  next.rotation = ((Math.round(next.rotation / 90) * 90) % 360 + 360) % 360;
  next.zoom = Math.max(1, Math.min(2.5, next.zoom));
  for (const key of ["crop_left", "crop_top", "crop_right", "crop_bottom"]) {
    next[key] = Math.max(0, Math.min(0.4, next[key]));
  }
  if (next.crop_left + next.crop_right > 0.8) next.crop_right = 0.8 - next.crop_left;
  if (next.crop_top + next.crop_bottom > 0.8) next.crop_bottom = 0.8 - next.crop_top;
  item.edits = next;
  Object.assign(item, next);
  updateRoughPreview(item);
  roughCut.pendingEdits.set(item.id, {
    projectId: roughCut.project.id,
    values: roughEditValues(item),
  });
  clearTimeout(roughCut.saveTimer);
  roughCut.saveTimer = setTimeout(() => {
    void flushRoughEdits();
  }, 260);
}

async function saveRoughEdit(itemId, projectId, values) {
  try {
    const updated = await api(`/api/roughcuts/${projectId}/items/${itemId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(values),
    });
    if (!roughCut.project || roughCut.project.id !== projectId) return;
    if (roughCut.pendingEdits.has(itemId)) return;
    const index = roughCut.items.findIndex((entry) => entry.id === itemId);
    if (index >= 0) roughCut.items[index] = { ...roughCut.items[index], ...updated };
    if (roughCut.selectedItemId === itemId) updateRoughPreview(roughCut.items[index]);
    rcSetStatus("Edits saved.");
  } catch (error) {
    if (roughCut.project?.id === projectId) {
      rcSetStatus(`Edits not saved: ${error.message}`, true);
    }
  }
}

function flushRoughEdits() {
  clearTimeout(roughCut.saveTimer);
  roughCut.saveTimer = null;
  if (roughCut.saveRun) return roughCut.saveRun;
  if (!roughCut.pendingEdits.size) return Promise.resolve();
  roughCut.saveRun = (async () => {
    while (roughCut.pendingEdits.size) {
      const pending = [...roughCut.pendingEdits];
      roughCut.pendingEdits.clear();
      for (const [itemId, edit] of pending) {
        await saveRoughEdit(itemId, edit.projectId, edit.values);
      }
    }
  })().finally(() => {
    roughCut.saveRun = null;
  });
  return roughCut.saveRun;
}

function closeCutPreview() {
  const panel = $("rcCutPreview");
  const video = $("rcCutVideo");
  if (video) {
    video.pause();
    video.removeAttribute("src");
    video.load();
  }
  if (panel) panel.hidden = true;
  const hint = $("rcCutHint");
  if (hint) hint.hidden = false;
  roughCut.previewPieceId = null;
  document.querySelectorAll("#rcCard [data-preview-piece]").forEach((element) => {
    element.classList.remove("is-previewing");
  });
}

function previewRoughPiece(pieceId) {
  const current = roughCut.queue[roughCut.index];
  if (!current) return;
  const piece = (current.subclips || []).find((entry) => entry.id === pieceId);
  const video = $("rcCutVideo");
  const panel = $("rcCutPreview");
  if (!piece || !video || !panel) return;
  roughCut.previewPieceId = piece.id;
  const main = $("rcVideo");
  if (main) main.pause();
  panel.hidden = false;
  $("rcCutPreviewTitle").textContent = piece.label;
  const offset = Math.max(0, Number(piece.offset_s ?? Number(piece.start_s) - Number(current.window.start_s)));
  $("rcCutPreviewMeta").textContent =
    `In window ${fmtOffset(offset)}–${fmtOffset(offset + Number(piece.duration))} · ` +
    `source ${fmt(piece.start_s)}–${fmt(piece.end_s)} · ${piece.kind || "highlight"}`;
  video.poster = subclipThumbURL(piece);
  video.src = subclipClipURL(piece);
  video.load();
  video.play().catch((error) => rcSetStatus(`Cannot play cut: ${error.message}`, true));
  $("rcCutHint").hidden = true;
  document.querySelectorAll("#rcCard [data-preview-piece]").forEach((element) => {
    element.classList.toggle("is-previewing", Number(element.dataset.previewPiece) === piece.id);
  });
}

function toggleRoughVideo() {
  const video = $("rcVideo");
  if (!video) return;
  if (video.paused) {
    video.play().catch((error) => rcSetStatus(`Cannot play clip: ${error.message}`, true));
  } else {
    video.pause();
  }
}

async function roughDecide(decision) {
  if (roughCut.busy || roughCut.mode !== "review") return;
  let failed = false;
  const current = roughCut.queue[roughCut.index];
  const projectId = roughCut.project?.id;
  const audit = roughCut.audit;
  const decidedIndex = roughCut.index;
  if (!current || !projectId) return;
  if (decision === "subclips" && !roughCut.selectedPieces.size) {
    rcSetStatus("Choose at least one subpiece first.", true);
    return;
  }
  roughCut.busy = true;
  rcActions.querySelectorAll("button").forEach((button) => {
    button.disabled = true;
  });
  rcSetStatus("Saving decision…");
  try {
    await flushRoughEdits();
    const payload = {
      decision,
      subwindow_ids: decision === "subclips" ? [...roughCut.selectedPieces] : [],
    };
    const result = await api(
      `/api/roughcuts/${projectId}/windows/${current.window.id}/decision`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );
    current.decision = result.decision;
    current.selected_subwindow_ids = result.items
      .filter((item) => item.subwindow_id !== null)
      .map((item) => item.subwindow_id);
    current.selected_item_ids = result.items.map((item) => item.id);
    current.kept_as_full = result.items.some((item) => item.subwindow_id === null);
    roughCut.drafts.delete(current.window.id);
    if (result.approved) {
      roughCut.approvedIds.add(current.window.id);
      current.window.feedback = 1;
    }
    const project = await api(`/api/roughcuts/${projectId}`);
    if (!roughCut.project || roughCut.project.id !== projectId) return;
    roughCut.project = project;
    roughCut.items = project.items || [];
    roughCut.previewPieceId = null;
    if (!roughCut.items.some((item) => item.id === roughCut.selectedItemId)) {
      roughCut.selectedItemId = null;
    }
    const pendingIndex = nextPendingIndex(decidedIndex);
    if (audit) {
      roughCut.index = Math.min(decidedIndex + 1, roughCut.queue.length - 1);
      roughCut.mode = "review";
    } else if (pendingIndex >= 0) {
      roughCut.index = pendingIndex;
      roughCut.mode = "review";
    } else {
      roughCut.mode = "done";
      roughCut.index = 0;
    }
    renderRoughCut();
    let message =
      decision === "discard"
        ? "Clip discarded."
        : decision === "full"
          ? "Complete clip kept."
          : `${result.items.length} subpiece${result.items.length === 1 ? "" : "s"} kept.`;
    if (result.approved) message += " Also approved in the library.";
    rcSetStatus(message);
  } catch (error) {
    failed = true;
    rcSetStatus(`Decision not saved: ${error.message}`, true);
  } finally {
    roughCut.busy = false;
    if (failed && roughCut.mode === "review") {
      rcActions.querySelectorAll("button").forEach((button) => {
        button.disabled = false;
      });
      const selectedButton = rcActions.querySelector('[data-rough-action="subclips"]');
      if (selectedButton) selectedButton.disabled = !roughCut.selectedPieces.size;
    }
  }
}

function roughGo(delta) {
  if (roughCut.busy || roughCut.mode !== "review") return;
  void flushRoughEdits();
  const next = Math.max(0, Math.min(roughCut.queue.length - 1, roughCut.index + delta));
  if (next === roughCut.index) return;
  roughCut.index = next;
  roughCut.selectedItemId = null;
  roughCut.previewPieceId = null;
  renderRoughCut();
}

rcCard.addEventListener("click", (event) => {
  const preview = event.target.closest("[data-preview-piece]");
  if (preview) {
    previewRoughPiece(Number(preview.dataset.previewPiece));
    return;
  }
  if (event.target.closest("[data-close-cut]")) {
    closeCutPreview();
  }
});

rcCard.addEventListener("change", (event) => {
  const input = event.target.closest("[data-piece-id]");
  if (!input) return;
  const pieceId = Number(input.dataset.pieceId);
  if (input.checked) roughCut.selectedPieces.add(pieceId);
  else roughCut.selectedPieces.delete(pieceId);
  const current = roughCut.queue[roughCut.index];
  if (current) roughCut.drafts.set(current.window.id, roughCut.selectedPieces);
  const cut = input.closest(".rc-cut");
  if (cut) cut.classList.toggle("is-picked", input.checked);
  const count = roughCut.selectedPieces.size;
  const button = rcActions.querySelector('[data-rough-action="subclips"]');
  if (button) {
    button.disabled = !count;
    button.innerHTML = `Keep selected (${count}) <span>✓</span>`;
  }
});

rcActions.addEventListener("click", (event) => {
  const button = event.target.closest("[data-rough-action]");
  if (!button) return;
  roughDecide(button.dataset.roughAction);
});

rcItemList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-rc-item]");
  if (!button) return;
  void flushRoughEdits();
  roughCut.selectedItemId = Number(button.dataset.rcItem);
  renderRoughSide();
});

rcEditor.addEventListener("click", (event) => {
  const rotate = event.target.closest("[data-rotate]");
  if (rotate) {
    const item = roughEditorItem();
    if (!item) return;
    const values = roughEditValues(item);
    updateRoughEdit({ ...values, rotation: values.rotation + Number(rotate.dataset.rotate) });
    return;
  }
  if (event.target.closest("#rcEditClose")) {
    roughCut.selectedItemId = null;
    renderRoughSide();
  }
  if (event.target.closest("#rcResetEdits")) {
    updateRoughEdit({
      rotation: 0,
      zoom: 1,
      crop_left: 0,
      crop_top: 0,
      crop_right: 0,
      crop_bottom: 0,
    });
  }
});

for (const [element, key] of [
  [rcZoom, "zoom"],
  [rcCropLeft, "crop_left"],
  [rcCropRight, "crop_right"],
  [rcCropTop, "crop_top"],
  [rcCropBottom, "crop_bottom"],
]) {
  element.addEventListener("input", () => {
    updateRoughEdit({ [key]: Number(element.value) });
  });
}

$("navRoughCut").addEventListener("click", openRoughCut);
$("rcClose").addEventListener("click", () => roughDialog.close());
$("rcNew").addEventListener("click", showRoughSetup);
$("rcStart").addEventListener("click", startRoughCut);
$("rcPrev").addEventListener("click", () => roughGo(-1));
$("rcNext").addEventListener("click", () => roughGo(1));
$("rcAuditDone").addEventListener("click", async () => {
  const projectId = roughCut.project?.id;
  if (!projectId || roughCut.busy) return;
  try {
    await flushRoughEdits();
    await loadRoughCut(projectId, false);
    rcSetStatus("");
  } catch (error) {
    rcSetStatus(`Could not close decision review: ${error.message}`, true);
  }
});
$("rcDoneReview").addEventListener("click", async () => {
  const projectId = roughCut.project?.id;
  if (!projectId) return;
  try {
    await loadRoughCut(projectId, true);
    rcSetStatus("Reviewing every clip in order. Changes keep your rotate/zoom/crop edits.");
  } catch (error) {
    rcSetStatus(`Could not review decisions: ${error.message}`, true);
  }
});
$("rcDoneNew").addEventListener("click", showRoughSetup);

roughDialog.addEventListener("close", () => {
  void flushRoughEdits();
  pauseRoughVideo();
  rcSetStatus("");
  if (roughCut.approvedIds.size) {
    const ids = [...roughCut.approvedIds];
    roughCut.approvedIds.clear();
    for (const id of ids) applyFeedbackLocally(id, 1);
    void loadStats();
    setStatus(`${ids.length} clip${ids.length === 1 ? "" : "s"} kept in the rough cut ${ids.length === 1 ? "was" : "were"} approved in the library.`);
  }
});

roughDialog.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest?.("input, select, textarea, video, [contenteditable]")) return;
  if (event.key === "?") {
    openShortcuts();
    event.preventDefault();
    return;
  }
  if (roughCut.mode !== "review") return;
  const key = event.key.toLowerCase();
  if (key === "arrowleft" || key === "d") {
    roughDecide("discard");
    event.preventDefault();
  } else if (key === "arrowright" || key === "f") {
    roughDecide("full");
    event.preventDefault();
  } else if (key === "s") {
    roughDecide("subclips");
    event.preventDefault();
  } else if (key === "arrowup" || key === "k") {
    roughGo(-1);
    event.preventDefault();
  } else if (key === "arrowdown" || key === "j") {
    roughGo(1);
    event.preventDefault();
  } else if (key === " " && !event.target.closest?.("button, a")) {
    toggleRoughVideo();
    event.preventDefault();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (
    filterDrawer.open
    || (highlightDialog && highlightDialog.open)
    || (shortcutsDialog && shortcutsDialog.open)
    || roughDialog.open
  ) return;
  if (["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName)) return;
  const key = event.key.toLowerCase();
  if (key === "?") {
    openShortcuts();
    event.preventDefault();
    return;
  }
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

async function bootstrap() {
  const wantedId = readURLState();
  syncControls();
  void loadStats();
  await loadWindows(true);
  // Restore the selected moment from the URL, paging in a few batches if it
  // sits further down the list.
  if (wantedId) {
    for (let page = 0; page < 10; page += 1) {
      if (state.items.some((item) => item.id === wantedId)) {
        selectItem(wantedId, true);
        break;
      }
      if (state.items.length >= state.total) break;
      await loadWindows(false);
    }
  }
  void refreshRoughCutBadge();
}

void bootstrap();
