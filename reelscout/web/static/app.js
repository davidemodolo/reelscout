const state = {
  sort: "score",
  category: "",
  label: "",
  dateFrom: "",
  dateTo: "",
  minScore: 0,
  nsfwFilter: "hide",
  groupByFile: false,
  days: [],
  lastSource: null,
  items: [],
  total: 0,
  offset: 0,
  limit: 120,
  index: -1,
  loading: false,
  requestId: 0,
  highlight: null,
};

const grid = document.getElementById("grid");
const statsEl = document.getElementById("stats");
const statusEl = document.getElementById("status");
const sortEl = document.getElementById("sort");
const categoryEl = document.getElementById("category");
const labelEl = document.getElementById("label");
const dateFromEl = document.getElementById("dateFrom");
const dateToEl = document.getElementById("dateTo");
const minScoreEl = document.getElementById("minScore");
const minScoreValueEl = document.getElementById("minScoreValue");
const retrainEl = document.getElementById("retrain");
const loadMoreEl = document.getElementById("loadMore");
const nsfwFilterEl = document.getElementById("nsfwFilter");
const groupByFileEl = document.getElementById("groupByFile");
const highlightDialog = document.getElementById("highlightDialog");
const highlightInfoEl = document.getElementById("highlightInfo");
const highlightTimelineEl = document.getElementById("highlightTimeline");
const highlightVideoEl = document.getElementById("highlightVideo");
const highlightHintEl = document.getElementById("highlightHint");
const closeHighlightsEl = document.getElementById("closeHighlights");

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ESCAPES[char]);
}

function fmt(seconds) {
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`
    : `${minutes}:${String(secs).padStart(2, "0")}`;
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
      /* keep statusText */
    }
    throw new Error(`${response.status} ${detail}`);
  }
  return response.json();
}

function cardHTML(w) {
  const classes = [];
  if (w.feedback === 1) classes.push("approved");
  if (w.feedback === -1) classes.push("rejected");
  if (w.nsfw) classes.push("nsfw");
  const category = esc((w.top_category || "").replace("_", " / "));
  const learned =
    w.learned_score !== undefined ? `<span class="badge learned">${w.learned_score.toFixed(3)}</span>` : "";
  const nsfwBadge = w.nsfw ? `<span class="badge nsfw">NSFW</span>` : "";
  const version = encodeURIComponent(`${w.media_key || w.id}-${w.media_version || "1"}`);
  return `<article class="card ${classes.join(" ")}" data-id="${w.id}" tabindex="0">
    <div class="video-wrap">
      <video preload="none" loop playsinline controls poster="/api/media/${w.id}/thumb.jpg?v=${version}" src="/api/media/${w.id}/clip.mp4?v=${version}"></video>
      <button class="play-overlay" data-play="${w.id}" aria-label="Play clip">▶</button>
    </div>
    <div class="meta">
      <div class="row">
        <span class="badge cat ${esc(w.top_category)}">${category}</span>
        ${nsfwBadge}
        <span class="badge score">${w.score.toFixed(3)}</span>
        ${learned}
      </div>
      <div class="prompt">${esc(w.best_prompt)}</div>
      <div class="where">${w.recorded_at ? `${esc(w.recorded_at.slice(0, 10))} · ` : ""}${esc(w.relpath)} · ${fmt(w.start_s)}–${fmt(w.end_s)}</div>
      <div class="breakdown">novelty ${w.novelty.toFixed(2)} · category ${w.category.toFixed(2)} · audio ${w.audio.toFixed(2)} · dwell ${w.dwell.toFixed(2)}</div>
      ${w.nsfw ? `<div class="breakdown nsfw-meta" title="auto score ${Number(w.nsfw_score).toFixed(3)}">NSFW · ${esc(w.nsfw_reason || "flagged")}${w.nsfw_label === 1 ? " · confirmed" : ""}</div>` : ""}
      ${w.subclip_count ? `<div class="actions highlight-bar"><button data-subclips="${w.id}" type="button">Highlights</button><span class="hint">${w.subclip_count} cuts</span></div>` : ""}
      <div class="actions">
        <button data-action="good" title="approve (a)">Approve</button>
        <button data-action="bad" title="reject (r)">Reject</button>
        <button data-action="clear" title="clear (c)">Clear</button>
      </div>
      <div class="actions nsfw-bar">
        <button data-nsfw="yes" title="confirm NSFW">NSFW</button>
        <button data-nsfw="safe" title="mark safe / false positive">Safe</button>
        <button data-nsfw="clear" title="clear NSFW decision">Clear NSFW</button>
      </div>
    </div>
  </article>`;
}

function updateLoadMore() {
  loadMoreEl.hidden = state.items.length >= state.total;
}

function groupHeaderHTML(w) {
  const date = w.recorded_at ? esc(w.recorded_at.slice(0, 10)) : "unknown date";
  return `<div class="group-header">${date} · ${esc(w.relpath)}</div>`;
}

function render(reset) {
  if (reset) {
    grid.innerHTML = "";
    state.lastSource = null;
  }
  if (state.items.length === 0) {
    grid.innerHTML = `<p class="empty">no windows match the filters</p>`;
    updateLoadMore();
    return;
  }
  const existing = reset ? 0 : grid.querySelectorAll(".card").length;
  const parts = [];
  for (const w of state.items.slice(existing)) {
    if (state.groupByFile && w.source_id !== state.lastSource) {
      parts.push(groupHeaderHTML(w));
    }
    state.lastSource = w.source_id;
    parts.push(cardHTML(w));
  }
  grid.insertAdjacentHTML("beforeend", parts.join(""));
  updateLoadMore();
}

async function load(reset = true) {
  if (!reset && state.loading) return;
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
  try {
    const data = await api(`/api/windows?${params}`);
    if (requestId !== state.requestId) return;
    state.total = data.total;
    state.items = reset ? data.items : state.items.concat(data.items);
    state.offset = state.items.length;
    if (reset) state.index = state.items.length ? 0 : -1;
    render(reset);
    const range = state.dateFrom || state.dateTo ? ` · ${state.dateFrom || "…"} → ${state.dateTo || "…"}` : "";
    const nsfwNote =
      state.nsfwFilter === "hide" ? " · NSFW hidden" : state.nsfwFilter === "only" ? " · only NSFW" : "";
    const groupNote = state.groupByFile ? " · grouped by file" : "";
    setStatus(
      state.total
        ? `showing ${state.items.length} of ${state.total} windows${range}${nsfwNote}${groupNote}`
        : "no windows match the filters",
    );
    if (reset && state.index >= 0) focusCard(0, false);
  } catch (error) {
    if (requestId === state.requestId) setStatus(`failed to load windows: ${error.message}`, true);
  } finally {
    if (requestId === state.requestId) state.loading = false;
  }
}

function refreshDateSelects() {
  const days = state.days.map((d) => d.day);
  for (const [select, value] of [
    [dateFromEl, state.dateFrom],
    [dateToEl, state.dateTo],
  ]) {
    const options = [`<option value="">any</option>`]
      .concat(state.days.map((d) => `<option value="${d.day}">${d.day} (${d.n})</option>`))
      .join("");
    select.innerHTML = options;
    select.value = days.includes(value) ? value : "";
  }
  if (!days.includes(state.dateFrom)) state.dateFrom = "";
  if (!days.includes(state.dateTo)) state.dateTo = "";
}

async function loadStats() {
  try {
    const data = await api("/api/stats");
    statsEl.textContent = `${data.processed}/${data.sources} clips processed · ${data.hours} h · ${data.windows} windows · ${data.good} 👍 / ${data.bad} 👎 · ${data.nsfw || 0} NSFW`;
    state.days = data.days || [];
    refreshDateSelects();
  } catch (error) {
    setStatus(`failed to load stats: ${error.message}`, true);
  }
}

function focusCard(index, scroll = true) {
  if (index < 0 || index >= state.items.length) return;
  state.index = index;
  const card = grid.querySelector(`[data-id="${state.items[index].id}"]`);
  if (!card) return;
  card.focus({ preventScroll: true });
  if (scroll) card.scrollIntoView({ block: "center", behavior: "smooth" });
}

function togglePlay(id) {
  const wrap = grid.querySelector(`[data-id="${id}"] .video-wrap`);
  if (!wrap) return;
  const video = wrap.querySelector("video");
  if (video.paused) {
    video.play().catch((error) => setStatus(`cannot play clip: ${error.message}`, true));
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
    setStatus(`feedback not saved: ${error.message}`, true);
    return;
  }
  const item = state.items.find((entry) => entry.id === id);
  if (item) item.feedback = label === "good" ? 1 : label === "bad" ? -1 : null;
  const card = grid.querySelector(`[data-id="${id}"]`);
  if (card) {
    card.classList.toggle("approved", label === "good");
    card.classList.toggle("rejected", label === "bad");
  }
  loadStats();
  if (state.label) load(true);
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
  loadStats();
  load(true);
}

function renderHighlightDialog(parent, data) {
  const start = Number(data.window_start_s);
  const end = Number(data.window_end_s);
  const total = Math.max(0.001, end - start);
  const position = (value) =>
    Math.max(0, Math.min(100, ((Number(value) - start) / total) * 100));
  const parts = [
    parent.recorded_at ? parent.recorded_at.slice(0, 10) : "",
    parent.relpath,
    `${fmt(parent.start_s)}–${fmt(parent.end_s)}`,
    parent.nsfw ? "NSFW" : "",
  ].filter(Boolean);
  highlightInfoEl.textContent = parts.join(" · ");

  const rows = data.items.map((item) => {
    const left = position(item.start_s);
    const width = Math.max(0.8, position(item.end_s) - left);
    return `<button class="timeline-row" type="button" data-subclip="${item.id}" data-variant="${esc(item.variant)}" title="${esc(item.label)} · ${esc(item.kind)}">
      <span class="timeline-label">${esc(item.label)} · ${Math.round(item.duration)}s</span>
      <span class="timeline-track"><span class="timeline-bar" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%"></span></span>
      <span class="timeline-time">${fmt(item.start_s)}–${fmt(item.end_s)}</span>
    </button>`;
  });
  rows.push(`<button class="timeline-row" type="button" data-subclip="full" data-variant="full">
    <span class="timeline-label">Full window · ${Math.round(total)}s</span>
    <span class="timeline-track"><span class="timeline-bar" style="left:0%;width:100%"></span></span>
    <span class="timeline-time">${fmt(start)}–${fmt(end)}</span>
  </button>`);
  highlightTimelineEl.innerHTML = `<div class="timeline-ruler">
    <span></span>
    <span class="ruler-track"><span>${fmt(start)}</span><span>${fmt(start + total / 2)}</span><span>${fmt(end)}</span></span>
    <span></span>
  </div>${rows.join("")}`;
}

function selectHighlight(key, autoplay = true) {
  const context = state.highlight;
  if (!context) return;
  const { parent, data } = context;
  const item =
    key === "full" ? null : data.items.find((entry) => String(entry.id) === String(key));
  if (key !== "full" && !item) return;
  const selected = highlightTimelineEl.querySelector(`[data-subclip="${key}"]`);
  if (!selected) return;
  highlightTimelineEl.querySelectorAll(".timeline-row").forEach((row) => {
    row.classList.toggle("selected", row === selected);
  });

  const mediaKey = item ? item.media_key : parent.media_key || parent.id;
  const mediaVersion = item ? item.media_version : parent.media_version || "1";
  const version = encodeURIComponent(`${mediaKey}-${mediaVersion}`);
  const base = item ? `/api/subclips/${item.id}` : `/api/media/${parent.id}`;
  highlightVideoEl.pause();
  highlightVideoEl.poster = `${base}/thumb.jpg?v=${version}`;
  highlightVideoEl.src = `${base}/clip.mp4?v=${version}`;
  highlightVideoEl.load();
  highlightHintEl.textContent = item
    ? `${item.label} · ${Math.round(item.duration)}s · ${fmt(item.start_s)}–${fmt(item.end_s)} · ${item.kind}`
    : `Full ${Math.round(parent.end_s - parent.start_s)}s window`;
  if (autoplay) {
    highlightVideoEl.play().catch((error) => {
      setStatus(`cannot play highlight: ${error.message}`, true);
    });
  }
}

async function openHighlights(windowId) {
  const parent = state.items.find((item) => item.id === windowId);
  if (!parent) return;
  if (highlightDialog.open) highlightDialog.close();
  setStatus("loading highlights…");
  try {
    const data = await api(`/api/windows/${windowId}/subclips`);
    if (!data.items.length) {
      setStatus("no short cuts for this window");
      return;
    }
    state.highlight = { parent, data };
    renderHighlightDialog(parent, data);
    highlightDialog.showModal();
    selectHighlight(String(data.items[0].id), false);
    setStatus(`showing ${data.items.length} cuts for ${parent.relpath}`);
  } catch (error) {
    setStatus(`highlights failed: ${error.message}`, true);
  }
}

grid.addEventListener("click", (event) => {
  const subclipsButton = event.target.closest("button[data-subclips]");
  if (subclipsButton) {
    openHighlights(Number(subclipsButton.dataset.subclips));
    return;
  }
  const button = event.target.closest("button[data-action]");
  if (button) {
    const card = button.closest(".card");
    sendFeedback(Number(card.dataset.id), button.dataset.action);
    return;
  }
  const nsfwButton = event.target.closest("button[data-nsfw]");
  if (nsfwButton) {
    const card = nsfwButton.closest(".card");
    sendNsfw(Number(card.dataset.id), nsfwButton.dataset.nsfw);
    return;
  }
  const play = event.target.closest("button[data-play]");
  if (play) {
    const id = Number(play.dataset.play);
    const index = state.items.findIndex((entry) => entry.id === id);
    if (index >= 0) state.index = index;
    play.textContent = "…";
    const video = play.closest(".video-wrap").querySelector("video");
    video.play().catch((error) => {
      play.textContent = "▶";
      setStatus(`cannot play clip: ${error.message}`, true);
    });
    return;
  }
  const card = event.target.closest(".card");
  if (!card) return;
  const index = state.items.findIndex((entry) => entry.id === Number(card.dataset.id));
  if (index >= 0) state.index = index;
});

grid.addEventListener(
  "play",
  (event) => {
    const wrap = event.target.closest(".video-wrap");
    if (wrap) wrap.classList.add("playing");
  },
  true,
);
grid.addEventListener(
  "pause",
  (event) => {
    const wrap = event.target.closest(".video-wrap");
    if (wrap) {
      wrap.classList.remove("playing");
      const overlay = wrap.querySelector(".play-overlay");
      if (overlay) overlay.textContent = "▶";
    }
  },
  true,
);

sortEl.addEventListener("change", () => { state.sort = sortEl.value; load(true); });
categoryEl.addEventListener("change", () => { state.category = categoryEl.value; load(true); });
labelEl.addEventListener("change", () => { state.label = labelEl.value; load(true); });
dateFromEl.addEventListener("change", () => {
  state.dateFrom = dateFromEl.value;
  if (state.dateFrom && state.dateTo && state.dateFrom > state.dateTo) {
    state.dateTo = state.dateFrom;
    dateToEl.value = state.dateTo;
  }
  load(true);
});
dateToEl.addEventListener("change", () => {
  state.dateTo = dateToEl.value;
  if (state.dateFrom && state.dateTo && state.dateTo < state.dateFrom) {
    state.dateFrom = state.dateTo;
    dateFromEl.value = state.dateFrom;
  }
  load(true);
});
nsfwFilterEl.addEventListener("change", () => { state.nsfwFilter = nsfwFilterEl.value; load(true); });
groupByFileEl.addEventListener("change", () => { state.groupByFile = groupByFileEl.checked; load(true); });
minScoreEl.addEventListener("input", () => {
  state.minScore = Number(minScoreEl.value);
  minScoreValueEl.textContent = state.minScore.toFixed(2);
});
minScoreEl.addEventListener("change", () => load(true));
loadMoreEl.addEventListener("click", () => load(false));

retrainEl.addEventListener("click", async () => {
  setStatus("training…");
  try {
    const data = await api("/api/retrain", { method: "POST" });
    if (data.trained) {
      setStatus(`ranker trained on ${data.n} reviewed windows (accuracy ${(data.accuracy * 100).toFixed(0)}%)`);
      state.sort = "learned";
      sortEl.value = "learned";
      load(true);
    } else {
      setStatus(data.message);
    }
  } catch (error) {
    setStatus(`retrain failed: ${error.message}`, true);
  }
});

highlightTimelineEl.addEventListener("click", (event) => {
  const row = event.target.closest(".timeline-row[data-subclip]");
  if (!row) return;
  selectHighlight(row.dataset.subclip, true);
});

closeHighlightsEl.addEventListener("click", () => highlightDialog.close());
highlightDialog.addEventListener("click", (event) => {
  if (event.target === highlightDialog) highlightDialog.close();
});
highlightDialog.addEventListener("close", () => {
  highlightVideoEl.pause();
  highlightVideoEl.removeAttribute("src");
  highlightVideoEl.load();
  state.highlight = null;
});

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (highlightDialog.open) return;
  const tag = document.activeElement ? document.activeElement.tagName : "";
  if (["INPUT", "SELECT", "TEXTAREA", "BUTTON"].includes(tag)) return;
  const key = event.key.toLowerCase();
  const current = state.items[state.index];
  if (key === "j") { focusCard(state.index + 1); event.preventDefault(); }
  else if (key === "k") { focusCard(state.index - 1); event.preventDefault(); }
  else if (key === "a" && current) { sendFeedback(current.id, "good"); event.preventDefault(); }
  else if (key === "r" && current) { sendFeedback(current.id, "bad"); event.preventDefault(); }
  else if (key === "c" && current) { sendFeedback(current.id, "clear"); event.preventDefault(); }
  else if (key === " " && current) { togglePlay(current.id); event.preventDefault(); }
});

loadStats();
load(true);
