/** Live I/O Dashboard frontend module: real-time inbound/outbound telemetry stream. */

import { renderChipGroup, setInteractiveStats, syncChipGroup } from "../../../core/static/js/ui.js";
import { escapeHtml, fmtBytes, withBusyButton } from "../../../core/static/js/utils.js";

let snapshot = { seq: 0, uptime_s: 0, stats: {}, events: [] };
let filterMode = "all";
let paused = false;
let mountedRoot = null;
let mountedShell = null;

const IO_FILTERS = [
  ["all", "All"],
  ["in", "Inbound ↘"],
  ["out", "Outbound ↗"],
  ["err", "Errors"],
];

function fmtUptime(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${rem}s`;
  return `${rem}s`;
}

function fmtClock(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function statusClass(code) {
  if (code >= 500) return "io-err";
  if (code >= 400) return "io-warn";
  return "io-ok";
}

function renderRow(ev) {
  const isIn = ev.direction === "in";
  const arrow = isIn ? "↘" : "↗";
  const metaParts = [
    ev.duration_ms ? `${ev.duration_ms}ms` : "",
    ev.bytes ? fmtBytes(ev.bytes) : "",
    ev.detail || "",
  ].filter(Boolean).join(" · ");

  return `
    <div class="io-row ${isIn ? "io-row-in" : "io-row-out"}">
      <div class="io-row-main">
        <span class="io-dir mono">${arrow}</span>
        <span class="badge mono">${escapeHtml(ev.channel)}</span>
        <span class="mono io-summary truncate" title="${escapeHtml(ev.summary)}">${escapeHtml(ev.summary)}</span>
      </div>
      <div class="io-row-meta mono">
        ${metaParts ? `<span class="muted">${escapeHtml(metaParts)}</span>` : ""}
        <span class="io-pill ${statusClass(ev.status)}">${ev.status}</span>
        <span class="muted">${fmtClock(ev.ts)}</span>
      </div>
    </div>
  `;
}

function renderSpark(events) {
  const buckets = Array.from({ length: 24 }, () => ({ inCount: 0, outCount: 0 }));
  const slice = (events || []).slice(0, 72);
  slice.forEach((ev, idx) => {
    const b = buckets[Math.min(23, Math.floor(idx / 3))];
    if (ev.direction === "in") b.inCount += 1;
    else b.outCount += 1;
  });
  const maxTotal = Math.max(1, ...buckets.map((b) => b.inCount + b.outCount));
  return buckets.reverse().map((b) => {
    const hIn = Math.round((b.inCount / maxTotal) * 100);
    const hOut = Math.round((b.outCount / maxTotal) * 100);
    return `
      <div class="io-spark-col" title="In: ${b.inCount}, Out: ${b.outCount}">
        <div class="io-spark-bar io-spark-out" style="height:${hOut}%"></div>
        <div class="io-spark-bar io-spark-in" style="height:${hIn}%"></div>
      </div>
    `;
  }).join("");
}

function setFilter(mode, root, shell) {
  filterMode = mode || "all";
  syncChipGroup(root.querySelector("#io-filter-group"), filterMode);
  renderDashboard(root, shell);
}

function renderDashboard(root, shell) {
  const st = snapshot.stats || {};
  const events = snapshot.events || [];
  const total = (st.in_count || 0) + (st.out_count || 0);
  shell.setTabBadge("live_io", total);
  setInteractiveStats(
    shell,
    [
      ["in", st.in_count || 0, "in ↘"],
      ["out", st.out_count || 0, "out ↗"],
      ["err", st.error_count || 0, "errors"],
      [null, `${st.avg_ms || 0}ms`, "avg"],
    ],
    filterMode,
    (mode) => setFilter(filterMode === mode ? "all" : mode, root, shell)
  );

  const kpis = root.querySelector("#io-kpis");
  if (kpis) {
    kpis.innerHTML = `
      <div class="kpi-card io-kpi-in">
        <div class="muted">Inbound Traffic ↘</div>
        <div class="kpi-val mono">${st.in_count || 0}</div>
        <div class="muted mono">${fmtBytes(st.bytes_in || 0)} received</div>
      </div>
      <div class="kpi-card io-kpi-out">
        <div class="muted">Outbound SSE / Push ↗</div>
        <div class="kpi-val mono">${st.out_count || 0}</div>
        <div class="muted mono">${fmtBytes(st.bytes_out || 0)} pushed</div>
      </div>
      <div class="kpi-card">
        <div class="muted">Latency & Errors</div>
        <div class="kpi-val mono">${st.avg_ms || 0} ms</div>
        <div class="muted mono">${st.error_count || 0} error(s)</div>
      </div>
      <div class="kpi-card">
        <div class="muted">Stream Pulse</div>
        <div class="kpi-val mono">${fmtUptime(snapshot.uptime_s)}</div>
        <div class="muted mono">${paused ? "Paused" : "Live SSE"}</div>
      </div>
    `;
  }

  const spark = root.querySelector("#io-spark");
  if (spark) spark.innerHTML = renderSpark(events);

  const filtered = events.filter((ev) => {
    if (filterMode === "in") return ev.direction === "in";
    if (filterMode === "out") return ev.direction === "out";
    if (filterMode === "err") return (ev.status || 200) >= 400;
    return true;
  });

  const inList = filtered.filter((e) => e.direction === "in");
  const outList = filtered.filter((e) => e.direction === "out");

  const inEl = root.querySelector("#io-in-feed");
  if (inEl) {
    inEl.innerHTML = inList.length
      ? inList.map(renderRow).join("")
      : `<div class="empty">Waiting for inbound API requests…</div>`;
  }

  const outEl = root.querySelector("#io-out-feed");
  if (outEl) {
    outEl.innerHTML = outList.length
      ? outList.map(renderRow).join("")
      : `<div class="empty">Waiting for outbound SSE / job events…</div>`;
  }
}

async function loadTelemetry(root, shell) {
  const res = await shell.apiJson("/api/telemetry?limit=80");
  if (!res.ok) {
    shell.showToast(res.data?.detail || "Failed to load telemetry");
    return;
  }
  snapshot = res.data;
  renderDashboard(root, shell);
}

export async function mount(root, shell) {
  mountedRoot = root;
  mountedShell = shell;
  root.innerHTML = `
    <div class="module-shell">
      <div class="controls">
        <div id="io-filter-group"></div>
        <button id="io-pause-btn" type="button" class="btn btn-secondary btn-sm">${paused ? "Resume" : "Pause"}</button>
        <button id="io-clear-btn" type="button" class="btn btn-secondary btn-sm">Clear</button>
        <button id="io-refresh-btn" type="button" class="btn btn-secondary btn-sm">Refresh</button>
      </div>
      <div id="io-kpis" class="kpi-grid"></div>
      <section class="panel-card io-spark-card">
        <div class="io-spark-head">
          <span class="panel-title">Live I/O Pulse</span>
          <span class="muted mono">Inbound ↘ vs Outbound ↗</span>
        </div>
        <div id="io-spark" class="io-spark"></div>
      </section>
      <div class="io-split">
        <section class="panel-card io-pane">
          <h3 class="panel-title">Data Coming In (Inbound ↘)</h3>
          <div id="io-in-feed" class="io-feed"></div>
        </section>
        <section class="panel-card io-pane">
          <h3 class="panel-title">Data Going Out (Outbound ↗)</h3>
          <div id="io-out-feed" class="io-feed"></div>
        </section>
      </div>
    </div>
  `;

  renderChipGroup(root.querySelector("#io-filter-group"), IO_FILTERS, filterMode, (mode) => {
    filterMode = mode;
    renderDashboard(root, shell);
  });

  const pauseBtn = root.querySelector("#io-pause-btn");
  if (pauseBtn) {
    pauseBtn.onclick = () => {
      paused = !paused;
      pauseBtn.textContent = paused ? "Resume" : "Pause";
      renderDashboard(root, shell);
    };
  }

  root.querySelector("#io-clear-btn")?.addEventListener("click", async () => {
    await shell.postJson("/api/telemetry/clear", {});
    snapshot.events = [];
    renderDashboard(root, shell);
  });

  const refreshBtn = root.querySelector("#io-refresh-btn");
  if (refreshBtn) {
    refreshBtn.onclick = () => withBusyButton(refreshBtn, "Refreshing…", () => loadTelemetry(root, shell));
  }

  await loadTelemetry(root, shell);
}

export function onTelemetry(ev) {
  if (paused || !mountedRoot || !mountedShell || !ev) return;
  if (ev.direction === "in") {
    snapshot.stats.in_count = (snapshot.stats.in_count || 0) + 1;
    snapshot.stats.bytes_in = (snapshot.stats.bytes_in || 0) + (ev.bytes || 0);
  } else {
    snapshot.stats.out_count = (snapshot.stats.out_count || 0) + 1;
    snapshot.stats.bytes_out = (snapshot.stats.bytes_out || 0) + (ev.bytes || 0);
  }
  if ((ev.status || 200) >= 400) {
    snapshot.stats.error_count = (snapshot.stats.error_count || 0) + 1;
  }
  snapshot.events = [ev, ...(snapshot.events || [])].slice(0, 80);
  renderDashboard(mountedRoot, mountedShell);
}

export function onEvent() {
  if (!paused && mountedRoot && mountedShell) loadTelemetry(mountedRoot, mountedShell);
}

export function unmount() {
  mountedRoot = null;
  mountedShell = null;
}
