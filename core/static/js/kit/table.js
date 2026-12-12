/** Reusable table and list-view mounting helpers. */

import { paginateList, renderChipGroup, renderPaginationBar, setInteractiveStats, syncChipGroup } from "../ui.js";
import { applyList } from "./list-state.js";
import { bindSortHeaders, sortRows, syncSortHeaders } from "./sort.js";

export function renderRows(tbody, rows, rowFn, emptyColspan = 1, emptyText = "No items.") {
  if (!tbody) return;
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="${emptyColspan}" class="muted">${emptyText}</td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map(rowFn).join("");
}

export function mountListView(root, shell, opts) {
  const {
    chipsEl,
    chips = [],
    searchEl,
    tbodyEl,
    paginationEl,
    listState,
    getRows,
    rowFn,
    emptyColspan = 1,
    emptyText = "No items.",
    filterOpts = {},
    getStats = null,
    sortKeys = null,
  } = opts;

  const render = () => {
    const st = listState.get();
    const allRows = getRows();
    if (getStats) setInteractiveStats(shell, getStats(allRows, st));
    let filtered = applyList(allRows, st, filterOpts);
    if (sortKeys) {
      filtered = sortRows(filtered, st, sortKeys);
      syncSortHeaders(root, st);
    }
    const { pageRows, page, totalPages, start, end } = paginateList(filtered, st.page, st.pageSize);
    if (page !== st.page) listState.set({ page });
    renderRows(tbodyEl, pageRows, rowFn, emptyColspan, emptyText);
    if (paginationEl) {
      renderPaginationBar(
        paginationEl,
        { total: filtered.length, start, end, page, totalPages, pageSize: st.pageSize },
        {
          onPage: (nextPage) => { listState.set({ page: nextPage }); render(); },
          onPageSize: (nextSize) => { listState.set({ page: 1, pageSize: nextSize }); render(); },
        }
      );
    }
  };

  if (chipsEl && chips.length) {
    renderChipGroup(chipsEl, chips, listState.get().chip, (val) => {
      listState.set({ chip: val, page: 1 });
      syncChipGroup(chipsEl, val);
      render();
    });
  }
  if (searchEl) {
    searchEl.value = listState.get().q || "";
    searchEl.addEventListener(
      "input",
      () => {
        listState.set({ q: searchEl.value, page: 1 });
        render();
      },
      shell?.signal ? { signal: shell.signal } : undefined
    );
  }
  if (sortKeys) {
    bindSortHeaders(root, () => listState.get(), (next) => { listState.set({ ...next, page: 1 }); render(); }, shell?.signal);
  }
  render();
  return { render };
}
