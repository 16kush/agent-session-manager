/** Persisted list state and pure search/chip/sort pipeline. */

export function createListState(shell, key, defaults = {}) {
  const base = { q: "", chip: "all", sortBy: "", sortDir: "asc", page: 1, pageSize: 25, ...defaults };
  const store = shell?.state ? shell.state(key, base) : null;
  let current = store ? store.get() : { ...base };
  return {
    get() {
      return current;
    },
    set(patch) {
      current = store ? store.set(patch) : { ...current, ...patch };
      return current;
    },
    reset() {
      current = store ? store.reset() : { ...base };
      return current;
    },
  };
}

export function applyList(rows, st, { searchFields = [], chipFilter = null, sort = null } = {}) {
  let out = Array.isArray(rows) ? [...rows] : [];
  if (chipFilter) {
    out = out.filter((r) => chipFilter(r, st.chip));
  }
  const q = (st.q || "").trim().toLowerCase();
  if (q && searchFields.length) {
    out = out.filter((r) =>
      searchFields.some((f) => {
        const val = typeof f === "function" ? f(r) : r[f];
        return String(val ?? "").toLowerCase().includes(q);
      })
    );
  }
  if (sort && st.sortBy) {
    const dir = st.sortDir === "desc" ? -1 : 1;
    out.sort((a, b) => sort(a, b, st.sortBy) * dir);
  }
  return out;
}
