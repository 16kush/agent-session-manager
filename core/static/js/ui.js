/** Shared DRY UI builders for Agent Session Manager modules. */

import { escapeHtml } from "./utils.js";

export const SEARCH_SVG = `<svg class="search-icon" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`;

export function renderChipGroup(container, items, activeValue, onSelect) {
  if (!container) return;
  container.classList.add("quick-chips");
  container.innerHTML = items
    .map(([id, label]) => {
      const isActive = String(id) === String(activeValue);
      return `<button type="button" class="chip-btn ${isActive ? "active" : ""}" data-chip="${escapeHtml(id)}">${escapeHtml(label)}</button>`;
    })
    .join("");
  container.querySelectorAll("[data-chip]").forEach((btn) => {
    btn.onclick = () => {
      const val = btn.dataset.chip;
      syncChipGroup(container, val);
      onSelect(val);
    };
  });
}

export function syncChipGroup(container, activeValue) {
  if (!container) return;
  container.querySelectorAll("[data-chip]").forEach((b) => {
    b.classList.toggle("active", String(b.dataset.chip) === String(activeValue));
  });
}

export function bindSearchInput(inputEl, onInput) {
  if (!inputEl) return;
  inputEl.addEventListener("input", () => onInput(inputEl.value));
}

export function setInteractiveStats(shell, segments, activeKey, onSelect) {
  const html = segments
    .map(([key, count, label]) => {
      if (key === null || key === undefined) {
        return `<span class="stat-item"><strong>${escapeHtml(count)}</strong> ${escapeHtml(label)}</span>`;
      }
      const isActive = String(key) === String(activeKey);
      return `<button type="button" class="stat-link ${isActive ? "active" : ""}" data-stat-key="${escapeHtml(key)}"><strong>${escapeHtml(count)}</strong> ${escapeHtml(label)}</button>`;
    })
    .join(" · ");
  shell.setStatsHtml(html);
  shell.els.statsBar.querySelectorAll("[data-stat-key]").forEach((btn) => {
    btn.onclick = () => onSelect(btn.dataset.statKey);
  });
}

export function paginateList(rows, page, pageSize) {
  if (!pageSize || pageSize <= 0) {
    return { pageRows: rows, page: 1, totalPages: 1, start: rows.length ? 1 : 0, end: rows.length };
  }
  const totalPages = Math.max(1, Math.ceil(rows.length / pageSize));
  const safePage = Math.min(Math.max(1, page || 1), totalPages);
  const startIdx = (safePage - 1) * pageSize;
  const pageRows = rows.slice(startIdx, startIdx + pageSize);
  return {
    pageRows,
    page: safePage,
    totalPages,
    start: rows.length ? startIdx + 1 : 0,
    end: startIdx + pageRows.length,
  };
}

export function renderPaginationBar(container, { total, start, end, page, totalPages, pageSize }, { onPage, onPageSize }) {
  if (!container) return;
  const btns = [];
  if (totalPages > 1) {
    btns.push(`<button type="button" class="page-btn" data-page="${page - 1}" ${page <= 1 ? "disabled" : ""}>Prev</button>`);
    for (let p = 1; p <= totalPages; p += 1) {
      if (p === 1 || p === totalPages || Math.abs(p - page) <= 1) {
        btns.push(`<button type="button" class="page-btn ${p === page ? "active" : ""}" data-page="${p}">${p}</button>`);
      } else if (btns[btns.length - 1] !== `<span class="muted">…</span>`) {
        btns.push(`<span class="muted">…</span>`);
      }
    }
    btns.push(`<button type="button" class="page-btn" data-page="${page + 1}" ${page >= totalPages ? "disabled" : ""}>Next</button>`);
  }
  container.className = "pagination";
  container.innerHTML = `
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
      <span>Showing ${start}–${end} of ${total}</span>
      <label style="display:inline-flex;align-items:center;gap:6px;" title="Rows per page (0 = All)">
        <span>Rows:</span>
        <input type="number" class="pg-size-sel odoo-input" min="0" max="500" step="1" value="${escapeHtml(pageSize)}" style="width:68px;padding:4px 8px;font-size:12px;" />
      </label>
    </div>
    <div class="page-btns">${btns.join("")}</div>
  `;
  const sel = container.querySelector(".pg-size-sel");
  if (sel) {
    sel.onchange = (e) => {
      const raw = String(e.target.value ?? "").trim();
      if (!raw) return;
      const val = Math.max(0, Math.min(500, Math.floor(Number(raw))));
      if (Number.isFinite(val)) onPageSize(val);
    };
  }
  container.querySelectorAll("button[data-page]")?.forEach((btn) => {
    btn.onclick = () => onPage(Number(btn.dataset.page));
  });
}
