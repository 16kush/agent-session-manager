/** Ports Monitor frontend module (kit-migrated). */

import { confirmAndRun } from "../../../core/static/js/kit/actions.js";
import { apiGet, apiPost } from "../../../core/static/js/kit/api.js";
import { html, on, raw } from "../../../core/static/js/kit/html.js";
import { createListState } from "../../../core/static/js/kit/list-state.js";
import { defineModule } from "../../../core/static/js/kit/module.js";
import { sortTh } from "../../../core/static/js/kit/sort.js";
import { mountListView } from "../../../core/static/js/kit/table.js";
import { SEARCH_SVG } from "../../../core/static/js/ui.js";
import { withBusyButton } from "../../../core/static/js/utils.js";

const CATEGORIES = [["all", "All"], ["dev", "Dev"], ["odoo", "Odoo"], ["db", "DB"]];

/** ps etime "[[dd-]hh:]mm:ss" in seconds, so Uptime sorts by duration; null when unknown. */
export function etimeSeconds(etime) {
  const m = /^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)$/.exec(String(etime || "").trim());
  if (!m) return null;
  const [, d = 0, h = 0, min, sec] = m;
  return ((Number(d) * 24 + Number(h)) * 60 + Number(min)) * 60 + Number(sec);
}

const killPort = (p, force, ctx, after) =>
  confirmAndRun(ctx.shell, {
    title: `${force ? "Force Kill" : "Kill"} PID ${p.pid}?`,
    message: `Send ${force ? "SIGKILL" : "SIGTERM"} to ${p.process} (port ${p.port})?\n${p.command || ""}`,
    confirmLabel: force ? "Force Kill" : "Kill Process",
    run: () => apiPost(ctx.shell, "/api/ports/kill", { pid: p.pid, force }),
    ok: (res) => `Sent ${res.signal} to PID ${p.pid}`,
    after: async () => {
      ctx.data = await apiGet(ctx.shell, "/api/ports");
      await after?.();
    },
  });

const openPortDrawer = (p, ctx, refresh) => {
  ctx.shell.drawer.open({
    badge: `${p.proto}:${p.port}`,
    title: p.process || `Port ${p.port}`,
    meta: html`PID ${p.pid ?? "—"} · Bind ${p.bind} · Type ${p.category} · Uptime ${p.etime || "—"}`,
    actions: p.killable
      ? html`<button type="button" class="btn btn-danger btn-sm" id="port-drawer-kill">Kill (SIGTERM)</button>
             <button type="button" class="btn btn-warning btn-sm" id="port-drawer-fkill">Force Kill</button>`
      : html`<span class="badge">${p.protected_reason || "protected"}</span>`,
    body: html`<div class="odoo-stack"><div class="odoo-cli-card">
      <div class="odoo-cli-head"><span class="odoo-field-label">Full Command</span></div>
      <pre class="odoo-cli-pre">${p.command || "—"}</pre>
    </div></div>`,
  });
  const acts = ctx.shell.els.drawerActions;
  acts.querySelector("#port-drawer-kill")?.addEventListener("click", () => killPort(p, false, ctx, () => { ctx.shell.drawer.close(); refresh(); }), { signal: ctx.shell.signal });
  acts.querySelector("#port-drawer-fkill")?.addEventListener("click", () => killPort(p, true, ctx, () => { ctx.shell.drawer.close(); refresh(); }), { signal: ctx.shell.signal });
};

export const { mount, onEvent, unmount } = defineModule({
  id: "ports_monitor",
  load: (ctx) => apiGet(ctx.shell, "/api/ports"),
  render(ctx) {
    const { root, shell } = ctx;
    const ports = () => ctx.data?.ports || [];
    shell.setTabBadge("ports", ports().length);
    root.innerHTML = html`
      <div class="module-shell">
        <div class="controls">
          <div id="ports-cat-group"></div>
          <div class="search-wrap">${raw(SEARCH_SVG)}<input id="ports-search" class="search-input" type="search" placeholder="Filter port, process, command..." /></div>
          <button id="ports-refresh" type="button" class="btn btn-secondary btn-sm">Refresh</button>
        </div>
        <div class="table-card"><table>
          <thead><tr>${raw(sortTh("Port", "port"))}${raw(sortTh("Proto", "proto"))}${raw(sortTh("Bind", "bind"))}${raw(sortTh("Type", "category"))}${raw(sortTh("PID", "pid"))}${raw(sortTh("Process", "process"))}${raw(sortTh("Uptime", "uptime", {}, { first: "desc" }))}<th>Action</th></tr></thead>
          <tbody id="ports-body"></tbody>
        </table></div>
        <div id="ports-pagination"></div>
      </div>`;

    const listState = createListState(shell, "ports", { chip: "all", pageSize: 10 });
    const { render } = mountListView(root, shell, {
      chipsEl: root.querySelector("#ports-cat-group"),
      chips: CATEGORIES,
      searchEl: root.querySelector("#ports-search"),
      tbodyEl: root.querySelector("#ports-body"),
      paginationEl: root.querySelector("#ports-pagination"),
      listState,
      getRows: ports,
      emptyColspan: 8,
      emptyText: "No matching listening ports found.",
      sortKeys: { port: "port", proto: "proto", bind: "bind", category: "category", pid: "pid", process: "process", uptime: (p) => etimeSeconds(p.etime) },
      filterOpts: {
        searchFields: ["port", "process", "command", "bind"],
        chipFilter: (p, chip) => chip === "all" || p.category === chip,
      },
      getStats: (rows) => [
        ["all", rows.length, "listening"],
        ["odoo", rows.filter((p) => p.category === "odoo").length, "odoo"],
        ["dev", rows.filter((p) => p.category === "dev").length, "dev"],
      ],
      rowFn: (p) => html`<tr>
        <td class="mono"><strong>${p.port}</strong></td>
        <td class="mono">${p.proto}</td>
        <td class="mono">${p.bind}</td>
        <td><span class="badge ${p.category === "odoo" || p.category === "console" ? "status-active" : "status-idle"}">${p.category}</span></td>
        <td class="mono">${p.pid ?? "—"}</td>
        <td><button type="button" class="preview-btn port-preview-btn" data-port="${p.port}" data-pid="${p.pid ?? ""}" style="max-width:340px;">
          <div class="mono"><strong>${p.process}</strong></div>
          <div class="muted truncate" style="max-width:340px">${p.command}</div>
        </button></td>
        <td class="mono">${p.etime}</td>
        <td><div class="actions-cell" style="display:flex;gap:6px;flex-wrap:nowrap;">${raw(
          p.killable ? html`<button type="button" class="btn btn-danger btn-sm port-kill-btn" data-pid="${p.pid}">Kill</button>` : html`<span class="muted">${p.protected_reason || "protected"}</span>`
        )}</div></td>
      </tr>`,
    });

    const findPort = (el) => ports().find((p) => String(p.pid ?? "") === el.dataset.pid && (!el.dataset.port || String(p.port) === el.dataset.port));
    on(root, "click", ".port-preview-btn", (_e, btn) => { const p = findPort(btn); if (p) openPortDrawer(p, ctx, render); }, shell.signal);
    on(root, "click", ".port-kill-btn", (_e, btn) => { const p = findPort(btn); if (p) killPort(p, false, ctx, render); }, shell.signal);
    const refreshBtn = root.querySelector("#ports-refresh");
    refreshBtn?.addEventListener("click", () => withBusyButton(refreshBtn, "Refreshing…", async () => { ctx.data = await apiGet(shell, "/api/ports"); render(); }), { signal: shell.signal });
  },
});
