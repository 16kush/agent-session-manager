/** AI Usage frontend module (kit-migrated). */

import { apiGet } from "../../../core/static/js/kit/api.js";
import { html, raw } from "../../../core/static/js/kit/html.js";
import { defineModule } from "../../../core/static/js/kit/module.js";
import { bindSortHeaders, sortRows, sortTh } from "../../../core/static/js/kit/sort.js";
import { renderChipGroup, setInteractiveStats, syncChipGroup } from "../../../core/static/js/ui.js";
import { fmtBytes, withBusyButton } from "../../../core/static/js/utils.js";

const PERIODS = [[1, "Today"], [7, "7d"], [30, "30d"], [0, "All"]];

function renderBars(rows, labelKey) {
  if (!rows || !rows.length) return '<div class="empty">No activity in this window.</div>';
  const maxMsg = Math.max(1, ...rows.map((r) => r.messages || 0));
  return rows.map((r) => html`
    <div class="usage-bar-row">
      <div class="usage-bar-meta">
        <span class="mono"><strong>${r[labelKey]}</strong></span>
        <span class="mono muted">${r.sessions} sess · ${r.messages} msgs · ${fmtBytes(r.size_bytes || 0)}</span>
      </div>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round(((r.messages || 0) / maxMsg) * 100)}%"></div></div>
    </div>`).join("");
}

function renderUsage(ctx) {
  const { root, shell } = ctx;
  const st = shell.state("usage", { days: 30 });
  const activeDays = Number(st.get().days);
  const summary = ctx.data || {};
  const t = summary.totals || {};

  shell.setTabBadge("usage", t.sessions ?? 0);
  setInteractiveStats(shell, [
    [null, t.sessions ?? 0, "sessions"],
    [null, t.messages ?? 0, "messages"],
    [null, fmtBytes(t.size_bytes || 0), "storage"],
  ], activeDays);

  const daySort = shell.state("usage-days-sort", { sortBy: "date", sortDir: "desc" });
  const nonZeroDays = sortRows((summary.daily_series || []).filter((d) => d.sessions > 0 || d.messages > 0), daySort.get());
  root.innerHTML = html`
    <div class="module-shell">
      <div class="controls">
        <div id="usage-period-group"></div>
        <a id="usage-export-json" class="btn btn-secondary btn-sm" href="/api/usage/export?days=${activeDays}&format=json" download>Export JSON</a>
        <a id="usage-export-csv" class="btn btn-secondary btn-sm" href="/api/usage/export?days=${activeDays}&format=csv" download>Export CSV</a>
        <button id="usage-refresh" type="button" class="btn btn-secondary btn-sm">Refresh</button>
      </div>
      <div class="kpi-grid">
        <div class="kpi-card"><div class="muted">Sessions</div><div class="kpi-val mono">${t.sessions ?? 0}</div></div>
        <div class="kpi-card"><div class="muted">Messages</div><div class="kpi-val mono">${t.messages ?? 0}</div></div>
        <div class="kpi-card"><div class="muted">Storage</div><div class="kpi-val mono">${fmtBytes(t.size_bytes || 0)}</div></div>
        <div class="kpi-card"><div class="muted">Top Provider</div><div class="kpi-val mono">${t.top_provider || "—"}</div></div>
      </div>
      <div class="usage-panels">
        <section class="panel-card"><h3 class="panel-title">By Provider</h3>${raw(renderBars(summary.by_provider, "provider"))}</section>
        <section class="panel-card"><h3 class="panel-title">Top Projects</h3>${raw(renderBars(summary.by_project, "project"))}</section>
      </div>
      <div class="table-card"><table id="usage-days">
        <thead><tr>${raw(sortTh("Date", "date", daySort.get(), { first: "desc" }))}${raw(sortTh("Sessions", "sessions", daySort.get(), { first: "desc" }))}${raw(sortTh("Messages", "messages", daySort.get(), { first: "desc" }))}</tr></thead>
        <tbody>${raw(nonZeroDays.length ? nonZeroDays.map((d) => html`<tr><td class="mono">${d.date}</td><td class="mono">${d.sessions}</td><td class="mono">${d.messages}</td></tr>`).join("") : '<tr><td colspan="3" class="empty">No daily activity in this window.</td></tr>')}</tbody>
      </table></div>
    </div>`;

  const reload = async () => {
    try {
      ctx.data = await apiGet(shell, `/api/usage?days=${st.get().days}`);
      renderUsage(ctx);
    } catch (err) {
      shell.showToast(`Error: ${err.message}`);
    }
  };
  renderChipGroup(root.querySelector("#usage-period-group"), PERIODS, activeDays, (days) => {
    st.set({ days: Number(days) });
    syncChipGroup(root.querySelector("#usage-period-group"), Number(days));
    reload();
  });
  // Bound on the table, which is rebuilt with each render, so listeners do not pile up on root.
  bindSortHeaders(root.querySelector("#usage-days"), () => daySort.get(), (next) => { daySort.set(next); renderUsage(ctx); }, shell.signal);
  const refreshBtn = root.querySelector("#usage-refresh");
  refreshBtn?.addEventListener("click", () => withBusyButton(refreshBtn, "Refreshing…", reload), { signal: shell.signal });
}

export const { mount, onEvent, unmount } = defineModule({
  id: "ai_usage",
  load: (ctx) => apiGet(ctx.shell, `/api/usage?days=${ctx.shell.state("usage", { days: 30 }).get().days}`),
  render: renderUsage,
});
