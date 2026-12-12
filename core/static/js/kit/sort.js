/** Sortable list headers: click a header to sort ascending, click again for descending. */

import { escapeHtml } from "../utils.js";

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

function isEmpty(v) {
  return v === null || v === undefined || v === "";
}

/** Compare two cell values: numbers by value, text naturally ("db9" before "db10"). */
export function compareValues(a, b) {
  if (typeof a === "number" && typeof b === "number") return a - b;
  if (typeof a === "boolean" && typeof b === "boolean") return Number(a) - Number(b);
  return collator.compare(String(a), String(b));
}

/**
 * Return a sorted copy of `rows`. `keys` maps a column to a field name or an accessor,
 * so a column can sort by a raw value (bytes) while showing a label ("2 KB").
 * Empty values stay last in both directions.
 */
export function sortRows(rows, { sortBy, sortDir } = {}, keys = {}) {
  const out = Array.isArray(rows) ? [...rows] : [];
  if (!sortBy) return out;
  const key = keys[sortBy] ?? sortBy;
  const get = typeof key === "function" ? key : (r) => r?.[key];
  const dir = sortDir === "desc" ? -1 : 1;
  return out.sort((ra, rb) => {
    const a = get(ra);
    const b = get(rb);
    if (isEmpty(a) || isEmpty(b)) return isEmpty(a) - isEmpty(b);
    return compareValues(a, b) * dir;
  });
}

/** Same column flips direction; a new column starts at `first` (desc suits sizes and dates). */
export function nextSort({ sortBy, sortDir } = {}, col, first = "asc") {
  if (sortBy === col) return { sortBy: col, sortDir: sortDir === "asc" ? "desc" : "asc" };
  return { sortBy: col, sortDir: first === "desc" ? "desc" : "asc" };
}

function arrow(active, dir) {
  if (!active) return "⇅";
  return dir === "desc" ? "▼" : "▲";
}

/** Header cell markup reflecting the current sort. */
export function sortTh(label, col, st = {}, { first = "asc", cls = "" } = {}) {
  const active = st.sortBy === col;
  const aria = active ? (st.sortDir === "desc" ? "descending" : "ascending") : "none";
  const classes = ["sortable", cls, active ? "sort-active" : ""].filter(Boolean).join(" ");
  return `<th class="${classes}" data-sort="${escapeHtml(col)}" data-sort-first="${first === "desc" ? "desc" : "asc"}" aria-sort="${aria}">${escapeHtml(label)} <span class="sort-arrow">${arrow(active, st.sortDir)}</span></th>`;
}

/** Update headers rendered once (not re-rendered on every sort). */
export function syncSortHeaders(root, st = {}) {
  root?.querySelectorAll?.("th[data-sort]").forEach((th) => {
    const active = st.sortBy === th.dataset.sort;
    th.classList.toggle("sort-active", active);
    th.setAttribute("aria-sort", active ? (st.sortDir === "desc" ? "descending" : "ascending") : "none");
    const el = th.querySelector(".sort-arrow");
    if (el) el.textContent = arrow(active, st.sortDir);
  });
}

/** Delegate header clicks under `root` to `onSort(next)`; survives re-rendered headers. */
export function bindSortHeaders(root, getSort, onSort, signal) {
  if (!root) return;
  root.addEventListener(
    "click",
    (e) => {
      const th = e.target?.closest?.("th[data-sort]");
      if (!th) return;
      onSort(nextSort(getSort(), th.dataset.sort, th.dataset.sortFirst));
    },
    signal ? { signal } : undefined
  );
}
