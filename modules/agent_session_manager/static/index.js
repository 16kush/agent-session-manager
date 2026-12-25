/** Agent Session Manager module entrypoint for Agent Session Manager shell. */

import {
  LiveAPI,
  SessionAPI,
  TrashAPI,
  currentPageItems,
  fetchSessions,
  filterSessions,
  sortSessions,
  state,
} from "./model.js";
import { fmtBytes, keyOf } from "../../../core/static/js/utils.js";
import {
  els,
  ensureDrawerSkeleton,
  refreshEls,
  renderLiveAgents,
  renderPlanDrawer,
  renderPlans,
  renderProjectOptions,
  renderSessionDrawer,
  renderSkills,
  renderStatsForView,
  renderTable,
  renderTrashModal,
  showToast,
  syncFilterControls,
  updateBulkBar,
  updateSortHeaders,
} from "./view.js";

let shellRef = null;
// Aborted on unmount: removes listeners on nodes that outlive the module (shell stats bar, drawer tabs, document).
let mountListeners = null;

function stopDrawerTail() {
  if (state.drawerTimer) { clearInterval(state.drawerTimer); state.drawerTimer = null; }
  state.drawerTarget = null;
}

async function refreshCounts() {
  const [tr, lv, pl] = await Promise.all([TrashAPI.list(), LiveAPI.list(), LiveAPI.plans()]);
  if (tr.ok && els.trashCount) els.trashCount.textContent = tr.data.total_count;
  if (lv.ok) shellRef?.setTabBadge("live", lv.data.total_count);
  if (pl.ok) {
    state.plans = pl.data.plans || [];
    shellRef?.setTabBadge("plans", state.plans.length);
  }
}

const tableHandlers = {
  onOpen: (p, id) => openDrawer(p, id),
  onDelete: (p, id, perm) => handleDeleteOne(p, id, perm),
  onTogglePin: (sess) => handleTogglePin(sess, false),
  onSelectChange: () => updateBulkBar(),
};

async function loadAndRenderSessions({ preservePage = false } = {}) {
  const res = await fetchSessions();
  if (!res.ok) {
    if (els.body) els.body.innerHTML = '<tr><td colspan="9" class="empty">Failed to load sessions.</td></tr>';
    return;
  }
  renderProjectOptions(res.data.projects || []);
  filterSessions({ preservePage });
  sortSessions();
  renderStatsForView();
  updateSortHeaders();
  renderTable(tableHandlers);
  updateBulkBar();
}

async function handleDeleteOne(provider, id, permanent) {
  if (permanent) {
    const ok = await shellRef.askConfirm(
      "Permanently delete session?",
      `This will permanently erase ${provider} session #${id.slice(0, 8)} from disk. It cannot be undone.`
    );
    if (!ok) return;
  }
  const res = await SessionAPI.remove(provider, id, permanent);
  if (!res.ok) { showToast(`Error: ${res.data.detail || "Delete failed"}`); return; }
  state.selected.delete(keyOf({ provider, id }));
  showToast(res.data.message);
  if (!els.drawer.hidden) { stopDrawerTail(); shellRef.closeDrawer(); }
  await Promise.all([loadAndRenderSessions({ preservePage: true }), refreshCounts()]);
}

async function handleTogglePin(sess, refreshDrawerToo = false) {
  const res = await SessionAPI.patch(sess.provider, sess.id, { pinned: !sess.pinned });
  if (!res.ok) { showToast(res.data.detail || "Pin update failed"); return; }
  showToast(res.data.pinned ? "Pinned session" : "Unpinned session");
  await loadAndRenderSessions({ preservePage: true });
  if (refreshDrawerToo && !els.drawer.hidden) await openDrawer(sess.provider, sess.id, { preserveTab: true });
}

async function handleBulkDelete(permanent) {
  if (state.selected.size === 0) return;
  if (permanent) {
    const ok = await shellRef.askConfirm(
      `Permanently delete ${state.selected.size} session(s)?`,
      "This permanently erases the selected sessions from disk and cannot be undone."
    );
    if (!ok) return;
  }
  const items = Array.from(state.selected).map((k) => {
    const idx = k.indexOf(":");
    return { provider: k.slice(0, idx), id: k.slice(idx + 1) };
  });
  const res = await SessionAPI.bulkRemove(items, permanent);
  if (!res.ok) { showToast(`Bulk delete failed: ${res.data.detail || "error"}`); return; }
  state.selected.clear();
  showToast(`Deleted ${res.data.deleted_count} session(s) · freed ${fmtBytes(res.data.freed_bytes)}${res.data.failed_count ? ` (${res.data.failed_count} skipped)` : ""}`);
  await Promise.all([loadAndRenderSessions({ preservePage: true }), refreshCounts()]);
}

async function handleBulkCompact() {
  if (state.selected.size === 0) return;
  const ok = await shellRef.askConfirm(
    `Compact ${state.selected.size} session(s)?`,
    "Runs each CLI's own compaction: claude /compact (keeps the history in the transcript) or agy conversations compact (undo with --undo). Gemini sessions are skipped. Claude needs one model call per session, so this can take a few minutes.",
    "Compact"
  );
  if (!ok) return;
  const items = Array.from(state.selected).map((k) => {
    const idx = k.indexOf(":");
    return { provider: k.slice(0, idx), id: k.slice(idx + 1) };
  });
  const res = await SessionAPI.bulkCompact(items);
  if (!res.ok) { showToast(`Bulk compact failed: ${res.data.detail || "error"}`); return; }
  state.selected.clear();
  const skipped = (res.data.results || []).filter((r) => !r.compacted);
  const firstReason = skipped[0] ? ` · ${skipped[0].provider} #${skipped[0].id.slice(0, 8)}: ${skipped[0].message}` : "";
  showToast(`Compacted ${res.data.compacted_count} session(s)${skipped.length ? ` (${skipped.length} skipped${firstReason})` : ""}`);
  await Promise.all([loadAndRenderSessions({ preservePage: true }), refreshCounts()]);
}

async function handleExport(sess, fmt) {
  const res = await SessionAPI.exportBlob(sess.provider, sess.id, fmt);
  if (!res.ok) { showToast("Export failed"); return; }
  const url = URL.createObjectURL(res.blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${sess.provider}-${sess.id.slice(0, 8)}.${fmt}`;
  a.click();
  URL.revokeObjectURL(url);
  showToast(`Exported ${a.download}`);
}

async function openDrawer(provider, id, { preserveTab = false } = {}) {
  const res = await SessionAPI.detail(provider, id);
  if (!res.ok) return;
  const s = res.data;
  renderSessionDrawer(s, {
    onDelete: (p, sid, perm) => handleDeleteOne(p, sid, perm),
    onExport: (sess, fmt) => handleExport(sess, fmt),
    onCompact: async (sess) => {
      const ok = await shellRef.askConfirm(
        "Compact session?",
        sess.provider === "claude"
          ? `Run claude /compact on #${sess.id.slice(0, 8)}: the next resume starts from a summary; the full history stays in the transcript.`
          : `Run agy conversations compact on #${sess.id.slice(0, 8)}: agy keeps its own backup (undo: agy conversations compact --undo ${sess.id}).`,
        "Compact"
      );
      if (!ok) return;
      const r = await SessionAPI.compact(sess.provider, sess.id);
      if (!r.ok) { showToast(`Not compacted: ${r.data.detail || "error"}`); return; }
      showToast(r.data.message);
      await loadAndRenderSessions({ preservePage: true });
      await openDrawer(sess.provider, sess.id);
    },
    onArchive: async (sess) => {
      const r = await SessionAPI.patch(sess.provider, sess.id, { archived: sess.status !== "archived" });
      if (!r.ok) { showToast(r.data.detail || "Update failed"); return; }
      showToast("Updated archive state");
      stopDrawerTail();
      shellRef.closeDrawer();
      await loadAndRenderSessions({ preservePage: true });
    },
    onTogglePin: (sess) => handleTogglePin(sess, true),
    onRename: async (sess, title) => {
      const r = await SessionAPI.patch(sess.provider, sess.id, { title });
      if (!r.ok) { showToast(r.data.detail || "Rename failed"); return; }
      showToast("Updated session title");
      await loadAndRenderSessions({ preservePage: true });
      if (!els.drawer.hidden) await openDrawer(sess.provider, sess.id, { preserveTab: true });
    },
    onUpdateTags: async (sess, tags) => {
      const r = await SessionAPI.patch(sess.provider, sess.id, { tags });
      if (!r.ok) { showToast(r.data.detail || "Tag update failed"); return; }
      showToast("Updated tags");
      await loadAndRenderSessions({ preservePage: true });
      if (!els.drawer.hidden) await openDrawer(sess.provider, sess.id, { preserveTab: true });
    },
    onOpenPlan: (pl) => openPlanPreview(pl),
  }, { preserveTab });

  if (!preserveTab) {
    stopDrawerTail();
    state.drawerTarget = { provider, id };
    if (s.status === "active") {
      state.drawerTimer = setInterval(() => {
        if (!els.drawer.hidden && state.drawerTarget) {
          if (els.drawerMeta?.contains(document.activeElement) || !els.drawerTitleInput?.hidden) return;
          openDrawer(state.drawerTarget.provider, state.drawerTarget.id, { preserveTab: true });
        } else {
          stopDrawerTail();
        }
      }, 3000);
    }
  }
}

async function openTrash() {
  const res = await TrashAPI.list();
  if (!res.ok) return;
  const byId = new Map((res.data.items || []).map((i) => [i.trash_id, i]));
  renderTrashModal(res.data, {
    onRestore: async (trashId) => {
      const item = byId.get(trashId);
      const r = await TrashAPI.restore(trashId);
      if (!r.ok) { showToast(`Restore failed: ${r.data.detail || "error"}`); return; }
      showToast(`Restored ${item.provider} #${String(item.session_id).slice(0, 8)}`);
      await Promise.all([openTrash(), loadAndRenderSessions({ preservePage: true }), refreshCounts()]);
    },
    onPurge: async (trashId) => {
      const ok = await shellRef.askConfirm("Delete permanently?", "This trash entry cannot be restored afterwards.", "Delete");
      if (!ok) return;
      const r = await TrashAPI.purge(trashId);
      if (!r.ok) { showToast(`Delete failed: ${r.data.detail || "error"}`); return; }
      showToast(`Permanently deleted (${fmtBytes(r.data.freed_bytes)})`);
      await Promise.all([openTrash(), refreshCounts()]);
    },
  });
  await refreshCounts();
}

async function loadLiveAgents() {
  const res = await LiveAPI.list();
  if (!res.ok) return;
  state.liveAgents = res.data.agents || [];
  shellRef?.setTabBadge("live", state.liveAgents.length);
  if (state.view === "live") {
    renderStatsForView();
    renderLiveAgents((p, id) => openDrawer(p, id));
  }
}

async function loadSkills() {
  const res = await LiveAPI.skills();
  if (!res.ok) return;
  state.skills = res.data.skills || [];
  shellRef?.setTabBadge("skills", state.skills.length);
  if (state.view === "skills") {
    renderStatsForView();
    renderSkills();
  }
}

async function openPlanPreview(pl) {
  stopDrawerTail();
  const res = await LiveAPI.planDetail(pl.provider, pl.scope, pl.filename);
  if (!res.ok) { showToast(res.data.detail || "Failed to load plan"); return; }
  renderPlanDrawer(res.data, (prov, sid) => openDrawer(prov, sid));
}

async function loadPlans() {
  const res = await LiveAPI.plans();
  if (!res.ok) return;
  state.plans = res.data.plans || [];
  shellRef?.setTabBadge("plans", state.plans.length);
  if (state.view === "plans") {
    renderStatsForView();
    renderPlans((pl) => openPlanPreview(pl), (prov, sid) => openDrawer(prov, sid));
  }
}

export async function onTabChange(tabId) {
  state.view = ["sessions", "live", "skills", "plans"].includes(tabId) ? tabId : "sessions";
  const isSessions = state.view === "sessions";
  if (els.controls) els.controls.hidden = !isSessions;
  if (els.tableWrap) els.tableWrap.hidden = !isSessions;
  if (els.pagination) els.pagination.hidden = !isSessions;
  if (els.liveView) els.liveView.hidden = state.view !== "live";
  if (els.skillsView) els.skillsView.hidden = state.view !== "skills";
  if (els.plansView) els.plansView.hidden = state.view !== "plans";
  if (state.liveTimer) { clearInterval(state.liveTimer); state.liveTimer = null; }
  renderStatsForView();
  if (state.view === "live") { await loadLiveAgents(); state.liveTimer = setInterval(loadLiveAgents, 3000); }
  else if (state.view === "skills") { await loadSkills(); }
  else if (state.view === "plans") { await loadPlans(); }
  else { await loadAndRenderSessions({ preservePage: true }); }
}

export function onDrawerClose() {
  stopDrawerTail();
}

export async function onEvent() {
  if (!shellRef?.isActive()) return;
  const tasks = [refreshCounts()];
  if (state.view === "live") tasks.push(loadLiveAgents());
  else if (state.view === "plans") tasks.push(loadPlans());
  else if (state.view === "sessions" && document.activeElement !== els.search) {
    tasks.push(loadAndRenderSessions({ preservePage: true }));
  }
  if (!els.drawer?.hidden && state.drawerTarget) {
    const editing = els.drawerMeta?.contains(document.activeElement) || !els.drawerTitleInput?.hidden;
    if (!editing) {
      tasks.push(openDrawer(state.drawerTarget.provider, state.drawerTarget.id, { preserveTab: true }));
    }
  }
  await Promise.all(tasks);
}

export function unmount() {
  if (state.liveTimer) { clearInterval(state.liveTimer); state.liveTimer = null; }
  stopDrawerTail();
  mountListeners?.abort();
  mountListeners = null;
}

export async function mount(root, shell, initialTab = "sessions") {
  shellRef = shell;
  mountListeners?.abort();
  mountListeners = new AbortController();
  const { signal } = mountListeners;

  ensureDrawerSkeleton();

  const actionsWrap = document.createElement("div");
  actionsWrap.style.cssText = "display:flex;gap:8px;align-items:center;";
  actionsWrap.innerHTML = `
    <button id="trash-btn" class="btn btn-secondary" type="button">Trash <span id="trash-count" class="trash-count mono">0</span></button>
  `;
  shell.setTopbarActions(actionsWrap);

  root.innerHTML = `
    <section class="controls">
      <div class="search-wrap">
        <svg class="search-icon" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        <input id="search-input" type="search" placeholder="Search title, project, or session ID...  (press /)" autocomplete="off" />
      </div>
      <div class="filters">
        <select id="project-filter"><option value="">All projects</option></select>
        <label class="check-label"><input type="checkbox" id="archived-toggle" /> Archived</label>
        <label class="check-label"><input type="checkbox" id="temp-toggle" /> Temp</label>
        <label class="check-label" title="Search inside full transcripts"><input type="checkbox" id="fulltext-toggle" /> Full-text</label>
      </div>
      <div id="quick-chips" class="quick-chips">
        <button class="chip-btn active" data-chip="all" type="button">All</button>
        <button class="chip-btn" data-chip="pinned" type="button">★ Pinned</button>
        <button class="chip-btn" data-chip="active" type="button">● Active</button>
        <button class="chip-btn" data-chip="large" type="button">&gt; 100 KB</button>
      </div>
      <div id="bulk-bar" class="bulk-bar" hidden>
        <span id="selected-count">0 selected</span>
        <div class="bulk-actions">
          <button id="bulk-compact-btn" class="btn btn-secondary" type="button">Compact Selected</button>
          <button id="bulk-trash-btn" class="btn btn-secondary" type="button">Move to Trash</button>
          <button id="bulk-delete-btn" class="btn btn-danger" type="button">Delete Permanently</button>
        </div>
      </div>
    </section>

    <section class="table-wrap">
      <table>
        <thead>
          <tr>
            <th class="col-check"><input type="checkbox" id="select-all" /></th>
            <th class="sortable col-provider" data-sort="provider">Provider <span class="sort-arrow">⇅</span></th>
            <th class="sortable" data-sort="title">Session Title <span class="sort-arrow">⇅</span></th>
            <th class="sortable col-project" data-sort="project">Project <span class="sort-arrow">⇅</span></th>
            <th class="sortable col-status" data-sort="status">Status <span class="sort-arrow">⇅</span></th>
            <th class="sortable col-msgs" data-sort="message_count">Msgs <span class="sort-arrow">⇅</span></th>
            <th class="sortable col-size" data-sort="size_bytes">Size <span class="sort-arrow">⇅</span></th>
            <th class="sortable col-updated" data-sort="updated_at">Updated <span class="sort-arrow">▼</span></th>
            <th class="col-actions">Actions</th>
          </tr>
        </thead>
        <tbody id="sessions-body"></tbody>
      </table>
    </section>

    <nav id="pagination" class="pagination" aria-label="Pagination"></nav>

    <section id="live-view" class="extra-view" hidden>
      <div class="view-head">
        <h2>Live Agent Monitor</h2>
        <span class="mono muted">Polling every 3s across Claude, Gemini &amp; agy</span>
      </div>
      <div id="live-grid" class="card-grid"></div>
    </section>

    <section id="skills-view" class="extra-view" hidden>
      <div class="view-head">
        <h2>Installed Skills (Claude · Gemini · agy)</h2>
        <input id="skills-search" type="search" placeholder="Filter skills by name or description..." />
      </div>
      <div id="skills-grid" class="card-grid"></div>
    </section>

    <section id="plans-view" class="extra-view" hidden>
      <div class="view-head">
        <h2>Plans &amp; Scratchpads (Claude · Gemini · agy)</h2>
        <input id="plans-search" type="search" placeholder="Filter plans by title, file, or session ID..." />
      </div>
      <div id="plans-grid" class="card-grid"></div>
    </section>

    <dialog id="trash-dialog" class="modal">
      <div class="modal-head">
        <div>
          <h2>Session Trash</h2>
          <p class="modal-subtitle mono">~/.local/share/agent-session-trash</p>
        </div>
        <div class="modal-actions">
          <button id="trash-empty-btn" class="btn btn-danger" type="button">Empty Trash</button>
          <button id="trash-close-btn" class="btn btn-secondary" type="button">Close</button>
        </div>
      </div>
      <div id="trash-list" class="trash-list"></div>
    </dialog>

  `;

  refreshEls();
  syncFilterControls();

  shell.registerCmdActions([
    { label: "Open: Trash Manager", kind: "modal", run: async () => { await openTrash(); els.trashDialog.showModal(); } },
  ]);

  els.search.addEventListener("input", () => {
    state.q = els.search.value;
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => {
      if (state.fullText) loadAndRenderSessions();
      else { filterSessions(); sortSessions(); renderTable(tableHandlers); updateBulkBar(); }
    }, 180);
  });
  els.project.addEventListener("change", () => { state.project = els.project.value; loadAndRenderSessions(); });
  els.archived.addEventListener("change", () => { state.includeArchived = els.archived.checked; loadAndRenderSessions(); });
  els.temp.addEventListener("change", () => { state.includeTemp = els.temp.checked; loadAndRenderSessions(); });
  els.fullText.addEventListener("change", () => { state.fullText = els.fullText.checked; loadAndRenderSessions(); });

  els.quickChips?.addEventListener("click", (e) => {
    const btn = e.target.closest(".chip-btn");
    if (!btn) return;
    state.quickChip = btn.dataset.chip || "all";
    els.quickChips.querySelectorAll(".chip-btn").forEach((b) => b.classList.toggle("active", b === btn));
    filterSessions();
    sortSessions();
    renderTable(tableHandlers);
    updateBulkBar();
  });

  els.stats.addEventListener("click", (e) => {
    const pill = e.target.closest("[data-provider]");
    if (!pill) return;
    const p = pill.dataset.provider;
    state.provider = state.provider === p ? "" : p;
    if (state.view === "live") {
      renderStatsForView();
      renderLiveAgents((prov, id) => openDrawer(prov, id));
    } else if (state.view === "skills") {
      renderStatsForView();
      renderSkills();
    } else if (state.view === "plans") {
      renderStatsForView();
      renderPlans((pl) => openPlanPreview(pl), (prov, sid) => openDrawer(prov, sid));
    } else {
      loadAndRenderSessions();
    }
  }, { signal });

  root.querySelectorAll("th.sortable").forEach((th) => {
    th.addEventListener("click", () => {
      const col = th.dataset.sort;
      if (state.sortBy === col) state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
      else { state.sortBy = col; state.sortDir = col === "title" || col === "project" || col === "provider" ? "asc" : "desc"; }
      updateSortHeaders();
      sortSessions();
      renderTable(tableHandlers);
      updateBulkBar();
    });
  });

  els.selectAll.addEventListener("change", () => {
    const pageItems = currentPageItems();
    if (els.selectAll.checked) pageItems.forEach((s) => state.selected.add(keyOf(s)));
    else pageItems.forEach((s) => state.selected.delete(keyOf(s)));
    renderTable(tableHandlers);
    updateBulkBar();
  });

  els.pagination?.addEventListener("click", (e) => {
    const btn = e.target.closest(".page-btn");
    if (!btn || btn.disabled) return;
    const page = Number(btn.dataset.page);
    if (!Number.isFinite(page) || page < 1) return;
    state.page = page;
    state.focusIdx = -1;
    renderTable(tableHandlers);
    updateBulkBar();
  });

  els.bulkCompact.addEventListener("click", handleBulkCompact);
  els.bulkTrash.addEventListener("click", () => handleBulkDelete(false));
  els.bulkDelete.addEventListener("click", () => handleBulkDelete(true));

  els.drawerTabs.addEventListener("click", (e) => {
    const btn = e.target.closest(".view-btn");
    if (!btn) return;
    const tab = btn.dataset.dtab;
    els.drawerTabs.querySelectorAll(".view-btn").forEach((b) => b.classList.toggle("active", b === btn));
    els.drawerMessages.hidden = tab !== "messages";
    els.drawerTimeline.hidden = tab !== "timeline";
    if (els.drawerPlans) els.drawerPlans.hidden = tab !== "plans";
  }, { signal });

  els.trashBtn.addEventListener("click", async () => { await openTrash(); els.trashDialog.showModal(); });
  els.trashCloseBtn.addEventListener("click", () => els.trashDialog.close());
  els.trashEmptyBtn.addEventListener("click", async () => {
    const ok = await shell.askConfirm("Empty entire trash?", "This permanently deletes all trashed sessions and cannot be undone.");
    if (!ok) return;
    const r = await TrashAPI.empty();
    if (!r.ok) { showToast("Failed to empty trash"); return; }
    showToast(`Trash emptied · freed ${fmtBytes(r.data.freed_bytes)}`);
    await Promise.all([openTrash(), refreshCounts()]);
  });

  els.skillsSearch.addEventListener("input", renderSkills);
  els.plansSearch.addEventListener("input", () => renderPlans((pl) => openPlanPreview(pl), (prov, sid) => openDrawer(prov, sid)));

  const keyHandler = (e) => {
    if (!shell.isActive()) return;
    if (e.code === "Escape") {
      if (els.trashDialog?.open) { els.trashDialog.close(); return; }
      if (state.selected.size > 0 && els.drawer.hidden) {
        state.selected.clear();
        renderTable(tableHandlers);
        updateBulkBar();
        return;
      }
    }
    const inInput = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName || "");
    if (inInput) return;
    if (e.code === "Slash") {
      e.preventDefault();
      const target = state.view === "skills" ? els.skillsSearch : (state.view === "plans" ? els.plansSearch : els.search);
      target?.focus();
      return;
    }
    if (!els.drawer.hidden && !els.drawerTabs.hidden && (e.code === "ArrowRight" || e.code === "ArrowLeft")) {
      e.preventDefault();
      const tabOrder = ["messages", "timeline", "plans"];
      const curIdx = tabOrder.findIndex((t) => els.drawerTabs.querySelector(`[data-dtab="${t}"]`)?.classList.contains("active"));
      const nextIdx = (curIdx + (e.code === "ArrowRight" ? 1 : -1) + tabOrder.length) % tabOrder.length;
      els.drawerTabs.querySelector(`[data-dtab="${tabOrder[nextIdx]}"]`)?.click();
      return;
    }
    if (state.view !== "sessions") return;
    if (e.code === "BracketLeft") { e.preventDefault(); els.pagination.querySelector(".page-btn")?.click(); return; }
    if (e.code === "BracketRight") { e.preventDefault(); els.pagination.querySelector(".page-btn:last-child")?.click(); return; }
    const items = currentPageItems();
    if (!items.length) return;
    if (e.code === "KeyJ") { state.focusIdx = Math.min(items.length - 1, state.focusIdx + 1); renderTable(tableHandlers); }
    else if (e.code === "KeyK") { state.focusIdx = Math.max(0, state.focusIdx - 1); renderTable(tableHandlers); }
    else if (e.code === "Enter" && state.focusIdx >= 0 && items[state.focusIdx]) { openDrawer(items[state.focusIdx].provider, items[state.focusIdx].id); }
    else if (e.code === "KeyX" && state.focusIdx >= 0 && items[state.focusIdx]) {
      const k = keyOf(items[state.focusIdx]);
      if (state.selected.has(k)) state.selected.delete(k); else state.selected.add(k);
      renderTable(tableHandlers);
      updateBulkBar();
    }
  };
  document.addEventListener("keydown", keyHandler, { signal });

  await Promise.all([onTabChange(initialTab), refreshCounts()]);
}
