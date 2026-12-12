/** Model layer: application state, API transport, filtering, and sorting. */

import { keyOf, tsEpoch } from "../../../core/static/js/utils.js";

export const state = {
  provider: "",
  project: "",
  q: "",
  sortBy: "updated_at",
  sortDir: "desc",
  page: 1,
  pageSize: 10,
  focusIdx: -1,
  includeArchived: false,
  includeTemp: false,
  fullText: false,
  quickChip: "all",
  view: "sessions",
  liveTimer: null,
  drawerTimer: null,
  drawerTarget: null,
  searchTimer: null,
  allSessions: [],
  sessions: [],
  liveAgents: [],
  skills: [],
  plans: [],
  sessionStats: null,
  selected: new Set(),
};

export function apiFetch(url, opts = {}) {
  return fetch(url, {
    ...opts,
    headers: { "X-Requested-With": "agent-ctl", ...(opts.headers || {}) },
  });
}

export async function apiJson(url, opts = {}) {
  const res = await apiFetch(url, opts);
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, data };
}

export function postJson(url, body) {
  return apiJson(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function fetchSessions() {
  const params = new URLSearchParams({
    sort_by: state.sortBy,
    sort_dir: state.sortDir,
    include_archived: String(state.includeArchived),
    include_temp: String(state.includeTemp),
    full_text: String(state.fullText),
  });
  if (state.fullText && state.q) params.set("q", state.q);
  const res = await apiJson(`/api/sessions?${params}`);
  if (res.ok) {
    state.allSessions = res.data.sessions || [];
    state.sessionStats = res.data.stats;
  }
  return res;
}

export function filterSessions({ preservePage = false } = {}) {
  const needle = state.q.toLowerCase();
  state.sessions = state.allSessions.filter((s) => {
    if (state.provider && s.provider !== state.provider) return false;
    if (state.project && s.project !== state.project && s.project_path !== state.project) return false;
    if (state.quickChip === "pinned" && !s.pinned) return false;
    if (state.quickChip === "active" && s.status !== "active") return false;
    if (state.quickChip === "large" && (s.size_bytes || 0) < 102400) return false;
    if (!state.fullText && needle) {
      return (
        s.title.toLowerCase().includes(needle) ||
        s.project.toLowerCase().includes(needle) ||
        s.id.toLowerCase().includes(needle)
      );
    }
    return true;
  });
  const maxPage = state.pageSize > 0 ? Math.max(1, Math.ceil(state.sessions.length / state.pageSize)) : 1;
  state.page = preservePage ? Math.min(state.page, maxPage) : 1;
  state.focusIdx = -1;
  const validKeys = new Set(state.sessions.map((s) => keyOf(s)));
  for (const k of state.selected) {
    if (!validKeys.has(k)) state.selected.delete(k);
  }
}

export function sortSessions() {
  const dir = state.sortDir === "asc" ? 1 : -1;
  const col = state.sortBy;
  state.sessions.sort((a, b) => {
    if (col === "updated_at" && state.sortDir === "desc") {
      const pinDiff = (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0);
      if (pinDiff !== 0) return pinDiff;
      const actDiff = (b.status === "active" ? 1 : 0) - (a.status === "active" ? 1 : 0);
      if (actDiff !== 0) return actDiff;
    }
    let cmp = 0;
    if (col === "updated_at") cmp = (tsEpoch(a.updated_at) - tsEpoch(b.updated_at)) * dir;
    else {
      const va = a[col] ?? "";
      const vb = b[col] ?? "";
      cmp = (typeof va === "number" && typeof vb === "number")
        ? (va - vb) * dir
        : String(va).localeCompare(String(vb)) * dir;
    }
    return cmp !== 0 ? cmp : String(a.title || "").localeCompare(String(b.title || ""));
  });
}

export function currentPageItems() {
  if (!state.pageSize || state.pageSize <= 0) return state.sessions;
  const start = (state.page - 1) * state.pageSize;
  return state.sessions.slice(start, start + state.pageSize);
}

export const SessionAPI = {
  detail: (provider, id) => apiJson(`/api/sessions/${provider}/${encodeURIComponent(id)}`),
  remove: (provider, id, permanent) => apiJson(`/api/sessions/${provider}/${encodeURIComponent(id)}?permanent=${permanent}`, { method: "DELETE" }),
  bulkRemove: (items, permanent) => postJson("/api/sessions/bulk-delete", { items, permanent }),
  bulkCompact: (items) => postJson("/api/sessions/bulk-compact", { items }),
  compact: (provider, id) => apiJson(`/api/sessions/${provider}/${encodeURIComponent(id)}/compact`, { method: "POST" }),
  patch: (provider, id, body) => apiJson(`/api/sessions/${provider}/${encodeURIComponent(id)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }),
  exportBlob: async (provider, id, format = "md") => {
    const res = await apiFetch(`/api/sessions/${provider}/${encodeURIComponent(id)}/export?format=${encodeURIComponent(format)}`);
    if (!res.ok) return { ok: false, status: res.status, blob: null };
    return { ok: true, status: res.status, blob: await res.blob() };
  },
};

export const TrashAPI = {
  list: () => apiJson("/api/trash"),
  restore: (id) => apiJson(`/api/trash/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  purge: (id) => apiJson(`/api/trash/${encodeURIComponent(id)}`, { method: "DELETE" }),
  empty: () => apiJson("/api/trash", { method: "DELETE" }),
};

export const LiveAPI = {
  list: () => apiJson("/api/live"),
  skills: () => apiJson("/api/skills"),
  plans: () => apiJson("/api/plans"),
  planDetail: (provider, scope, filename) => apiJson(`/api/plans/${encodeURIComponent(provider)}/${encodeURIComponent(scope)}/${encodeURIComponent(filename)}`),
};
