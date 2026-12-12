/** Append-only log console with level chips, search, auto-scroll, and copy-errors. */

import { renderChipGroup, syncChipGroup } from "../ui.js";
import { escapeHtml } from "../utils.js";

export function createLogConsole(container, { levels = [["all", "All"], ["ERROR", "Errors"], ["WARNING", "Warnings"]], isError = (e) => e.level === "ERROR" || e.level === "TEST_FAIL" } = {}) {
  let entries = [];
  let level = "all";
  let query = "";
  let autoScroll = true;

  container.innerHTML = `
    <div class="controls" style="margin-bottom:8px;justify-content:space-between;">
      <div class="filters">
        <input type="search" class="odoo-input lc-search" placeholder="Filter logs..." style="min-width:180px;" />
        <div class="quick-chips lc-chips"></div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        <label class="checkbox-label"><input type="checkbox" class="lc-auto" checked /><span>Auto-scroll</span></label>
        <button type="button" class="btn btn-sm btn-secondary lc-clear">Clear</button>
        <button type="button" class="btn btn-sm btn-secondary lc-copy">Copy Errors</button>
      </div>
    </div>
    <div class="odoo-log-console lc-out"></div>
  `;

  const out = container.querySelector(".lc-out");
  const chipsEl = container.querySelector(".lc-chips");
  const searchEl = container.querySelector(".lc-search");
  const autoEl = container.querySelector(".lc-auto");

  const render = () => {
    const q = query.trim().toLowerCase();
    const visible = entries.filter((e) => {
      if (level !== "all" && e.level !== level) return false;
      if (q && !String(e.text || "").toLowerCase().includes(q)) return false;
      return true;
    });
    out.innerHTML = visible
      .map((e) => `<div class="log-line log-${escapeHtml(String(e.level || "info").toLowerCase())}">${escapeHtml(e.text || "")}</div>`)
      .join("");
    if (autoScroll) out.scrollTop = out.scrollHeight;
  };

  renderChipGroup(chipsEl, levels, level, (val) => {
    level = val;
    syncChipGroup(chipsEl, level);
    render();
  });
  searchEl.oninput = () => { query = searchEl.value; render(); };
  autoEl.onchange = () => { autoScroll = autoEl.checked; };
  container.querySelector(".lc-clear").onclick = () => { entries = []; render(); };
  container.querySelector(".lc-copy").onclick = async () => {
    const errs = entries.filter(isError).map((e) => e.text).join("\n");
    if (errs && navigator?.clipboard?.writeText) await navigator.clipboard.writeText(errs);
  };

  return {
    append(items) {
      entries.push(...(Array.isArray(items) ? items : [items]));
      render();
    },
    setEntries(items) {
      entries = Array.isArray(items) ? [...items] : [];
      render();
    },
    getEntries() {
      return entries;
    },
    clear() {
      entries = [];
      render();
    },
  };
}
