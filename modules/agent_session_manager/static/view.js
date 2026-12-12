/** View layer: DOM references, notifications, theme application, and pure renderers. */

import { currentPageItems, state } from "./model.js";
import { paginateList, renderPaginationBar } from "../../../core/static/js/ui.js";
import { ICONS, copyText, escapeHtml, fmtBytes, fmtDate, fmtRelative, keyOf, renderMarkdown } from "../../../core/static/js/utils.js";

function collectEls() {
  return {
    theme: document.getElementById("theme-select"),
    modeToggle: document.getElementById("mode-toggle"),
    search: document.getElementById("search-input"),
    project: document.getElementById("project-filter"),
    archived: document.getElementById("archived-toggle"),
    temp: document.getElementById("temp-toggle"),
    fullText: document.getElementById("fulltext-toggle"),
    trashBtn: document.getElementById("trash-btn"),
    trashCount: document.getElementById("trash-count"),
    trashDialog: document.getElementById("trash-dialog"),
    trashList: document.getElementById("trash-list"),
    trashEmptyBtn: document.getElementById("trash-empty-btn"),
    trashCloseBtn: document.getElementById("trash-close-btn"),
    body: document.getElementById("sessions-body"),
    pagination: document.getElementById("pagination"),
    stats: document.getElementById("stats-bar"),
    navSessionsCount: document.getElementById("nav-sessions-count") || document.querySelector('[data-tab-badge="sessions"]'),
    navSkillsCount: document.getElementById("nav-skills-count") || document.querySelector('[data-tab-badge="skills"]'),
    navPlansCount: document.getElementById("nav-plans-count") || document.querySelector('[data-tab-badge="plans"]'),
    liveNavCount: document.getElementById("live-nav-count") || document.querySelector('[data-tab-badge="live"]'),
    selectAll: document.getElementById("select-all"),
    bulkBar: document.getElementById("bulk-bar"),
    selectedCount: document.getElementById("selected-count"),
    bulkCompact: document.getElementById("bulk-compact-btn"),
    bulkTrash: document.getElementById("bulk-trash-btn"),
    bulkDelete: document.getElementById("bulk-delete-btn"),
    quickChips: document.getElementById("quick-chips"),
    toast: document.getElementById("toast"),
    drawer: document.getElementById("drawer"),
    drawerBackdrop: document.getElementById("drawer-backdrop"),
    drawerExpand: document.getElementById("drawer-expand"),
    drawerClose: document.getElementById("drawer-close"),
    drawerBadge: document.getElementById("drawer-badge"),
    drawerTitle: document.getElementById("drawer-title"),
    drawerTitleInput: document.getElementById("drawer-title-input"),
    drawerMeta: document.getElementById("drawer-meta"),
    drawerActions: document.getElementById("drawer-actions"),
    drawerTabs: document.getElementById("drawer-tabs"),
    drawerMessages: document.getElementById("drawer-messages"),
    drawerTimeline: document.getElementById("drawer-timeline"),
    drawerPlans: document.getElementById("drawer-plans"),
    controls: document.querySelector(".controls"),
    tableWrap: document.querySelector(".table-wrap"),
    liveView: document.getElementById("live-view"),
    liveGrid: document.getElementById("live-grid"),
    skillsView: document.getElementById("skills-view"),
    skillsGrid: document.getElementById("skills-grid"),
    skillsSearch: document.getElementById("skills-search"),
    plansView: document.getElementById("plans-view"),
    plansGrid: document.getElementById("plans-grid"),
    plansSearch: document.getElementById("plans-search"),
    cmdTrigger: document.getElementById("cmd-trigger"),
    cmdDialog: document.getElementById("cmd-dialog"),
    cmdInput: document.getElementById("cmd-input"),
    cmdResults: document.getElementById("cmd-results"),
    confirmDialog: document.getElementById("confirm-dialog"),
    confirmTitle: document.getElementById("confirm-title"),
    confirmMsg: document.getElementById("confirm-msg"),
    confirmOk: document.getElementById("confirm-ok"),
    confirmCancel: document.getElementById("confirm-cancel"),
  };
}

export const els = collectEls();

export function refreshEls() {
  Object.assign(els, collectEls());
}

const DRAWER_TABS_HTML = `
  <button class="view-btn active" data-dtab="messages" type="button">Messages</button>
  <button class="view-btn" data-dtab="timeline" type="button">Timeline</button>
  <button class="view-btn" data-dtab="plans" type="button">Plans</button>
`;
const DRAWER_BODY_HTML = `
  <div id="drawer-messages"></div>
  <div id="drawer-timeline" hidden></div>
  <div id="drawer-plans" hidden></div>
`;

/**
 * Put the Sessions tabs and panes back into the shell drawer if they are gone.
 *
 * The shell empties the drawer tabs and body on every close, so building them once at
 * mount left every later open rendering into detached nodes. Returns true when rebuilt.
 */
export function ensureDrawerSkeleton() {
  const tabs = document.getElementById("drawer-tabs");
  const body = document.getElementById("drawer-body");
  let rebuilt = false;
  if (tabs && !tabs.innerHTML.trim()) {
    tabs.innerHTML = DRAWER_TABS_HTML;
    rebuilt = true;
  }
  if (body && !body.querySelector("#drawer-messages")) {
    body.innerHTML = DRAWER_BODY_HTML;
    rebuilt = true;
  }
  els.drawerMessages = document.getElementById("drawer-messages");
  els.drawerTimeline = document.getElementById("drawer-timeline");
  els.drawerPlans = document.getElementById("drawer-plans");
  return rebuilt;
}

export function showToast(msg) {
  els.toast.textContent = msg;
  els.toast.hidden = false;
  setTimeout(() => { els.toast.hidden = true; }, 4000);
}

export async function copyWithFeedback(cmd, btn) {
  if (!cmd) return;
  await copyText(cmd);
  if (btn) {
    const orig = btn.innerHTML;
    btn.classList.add("btn-copied");
    btn.innerHTML = `${ICONS.check}Copied!`;
    setTimeout(() => { btn.classList.remove("btn-copied"); btn.innerHTML = orig; }, 1600);
  }
  showToast(`Copied: ${cmd}`);
}

export function askConfirm(title, message, okLabel = "Delete Permanently") {
  return new Promise((resolve) => {
    els.confirmTitle.textContent = title;
    els.confirmMsg.textContent = message;
    els.confirmOk.textContent = okLabel;
    const cleanup = (result) => {
      els.confirmOk.onclick = null;
      els.confirmCancel.onclick = null;
      els.confirmDialog.oncancel = null;
      if (els.confirmDialog.open) els.confirmDialog.close();
      resolve(result);
    };
    els.confirmOk.onclick = () => cleanup(true);
    els.confirmCancel.onclick = () => cleanup(false);
    els.confirmDialog.oncancel = (e) => { e.preventDefault(); cleanup(false); };
    els.confirmDialog.showModal();
  });
}

export function applyTheme(theme, mode) {
  document.documentElement.setAttribute("data-theme", theme);
  document.documentElement.setAttribute("data-mode", mode);
  els.modeToggle.innerHTML = mode === "dark" ? ICONS.sun : ICONS.moon;
  localStorage.setItem("asm-theme", theme);
  localStorage.setItem("asm-mode", mode);
}

export function syncUrl(extraSession = null) {
  try {
    const raw = localStorage.getItem("kush-state:agent_session_manager");
    const saved = raw ? JSON.parse(raw) : {};
    saved.view = state.view;
    if (extraSession !== undefined) {
      if (extraSession) saved.session = extraSession;
      else delete saved.session;
    }
    localStorage.setItem("kush-state:agent_session_manager", JSON.stringify(saved));
  } catch {
    // Ignore storage errors in restricted contexts
  }
}

function renderProviderLinks(totalLabel, countsByProvider) {
  const allLink = `<button type="button" class="stat-link ${state.provider === "" ? "active" : ""}" data-provider="">${totalLabel}</button>`;
  const parts = ["claude", "gemini", "agy"]
    .filter((p) => (countsByProvider[p] || 0) > 0)
    .map((p) => `<button type="button" class="stat-link ${state.provider === p ? "active" : ""}" data-provider="${p}">${p}: <strong>${countsByProvider[p]}</strong></button>`);
  els.stats.innerHTML = [allLink, ...parts].join(" · ");
}

export function renderStatsForView() {
  if (state.view === "live") {
    const counts = {};
    for (const a of state.liveAgents) counts[a.provider] = (counts[a.provider] || 0) + 1;
    renderProviderLinks(`<strong>${state.liveAgents.length}</strong> live`, counts);
    return;
  }
  if (state.view === "skills") {
    const counts = {};
    for (const sk of state.skills) for (const p of sk.providers) counts[p] = (counts[p] || 0) + 1;
    renderProviderLinks(`<strong>${state.skills.length}</strong> skills`, counts);
    return;
  }
  if (state.view === "plans") {
    const counts = {};
    for (const pl of state.plans) counts[pl.provider] = (counts[pl.provider] || 0) + 1;
    renderProviderLinks(`<strong>${state.plans.length}</strong> plans`, counts);
    return;
  }
  const st = state.sessionStats;
  if (!st) return;
  els.navSessionsCount.textContent = st.total_count;
  if (typeof st.skills_count === "number") els.navSkillsCount.textContent = st.skills_count;
  const bp = st.by_provider || {};
  const counts = Object.fromEntries(Object.entries(bp).map(([p, v]) => [p, v.count]));
  renderProviderLinks(`<strong>${st.total_count}</strong> (${fmtBytes(st.total_bytes)})`, counts);
}

export function renderProjectOptions(projects) {
  const current = state.project;
  els.project.innerHTML = `<option value="">All projects</option>`;
  for (const p of projects) {
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = p;
    if (p === current) opt.selected = true;
    els.project.appendChild(opt);
  }
}

/** Show the kept filter state in freshly rendered controls (the module state outlives a remount). */
export function syncFilterControls() {
  els.search.value = state.q;
  els.archived.checked = state.includeArchived;
  els.temp.checked = state.includeTemp;
  els.fullText.checked = state.fullText;
  els.quickChips?.querySelectorAll(".chip-btn").forEach((b) => b.classList.toggle("active", b.dataset.chip === state.quickChip));
  updateSortHeaders();
}

export function updateSortHeaders() {
  document.querySelectorAll("th.sortable").forEach((th) => {
    const active = th.dataset.sort === state.sortBy;
    th.classList.toggle("sort-active", active);
    const arrow = th.querySelector(".sort-arrow");
    if (arrow) arrow.textContent = active ? (state.sortDir === "asc" ? "▲" : "▼") : "⇅";
  });
}

export function updateBulkBar() {
  const validKeys = new Set(state.sessions.map((s) => keyOf(s)));
  for (const k of state.selected) {
    if (!validKeys.has(k)) state.selected.delete(k);
  }
  const n = state.selected.size;
  els.bulkBar.hidden = n === 0;
  els.selectedCount.textContent = `${n} selected`;
  const pageItems = currentPageItems();
  const onPage = pageItems.filter((s) => state.selected.has(keyOf(s))).length;
  els.selectAll.checked = pageItems.length > 0 && onPage === pageItems.length;
  els.selectAll.indeterminate = onPage > 0 && onPage < pageItems.length;
}

export function renderTable(handlers) {
  els.body.innerHTML = "";
  const pageItems = currentPageItems();
  if (!pageItems.length) {
    els.body.innerHTML = `<tr><td colspan="9" style="text-align:center;color:var(--muted);padding:28px;">No sessions match the current filters.</td></tr>`;
    renderPagination(handlers);
    return;
  }
  pageItems.forEach((s, idx) => {
    const k = keyOf(s);
    const checked = state.selected.has(k);
    const tr = document.createElement("tr");
    if (checked) tr.classList.add("row-selected");
    if (idx === state.focusIdx) tr.classList.add("row-focused");
    const tagsHtml = (s.tags || []).map((t) => `<span class="tag-pill">${escapeHtml(t)}</span>`).join("");
    tr.innerHTML = `
      <td><input type="checkbox" class="row-check" data-key="${escapeHtml(k)}" ${checked ? "checked" : ""} /></td>
      <td class="col-provider"><span class="badge badge-${escapeHtml(s.provider)}">${ICONS[s.provider] || ""}${escapeHtml(s.provider)}</span></td>
      <td class="title-cell">
        <span class="title-link" title="${escapeHtml(s.title)}"><button type="button" class="pin-btn ${s.pinned ? "pinned" : ""}" title="${s.pinned ? "Unpin" : "Pin session"}">${s.pinned ? "★" : "☆"}</button>${escapeHtml(s.title)}</span>
        <button type="button" class="sid-pill" title="Copy resume cmd">${ICONS.terminal}#${escapeHtml(s.id.slice(0, 8))}</button>${tagsHtml}
      </td>
      <td class="col-project"><span class="proj-pill">${ICONS.folder}${escapeHtml(s.project || "—")}</span></td>
      <td class="col-status status-${s.status}">${s.status}</td>
      <td class="col-msgs mono">${s.message_count ?? "—"}</td>
      <td class="col-size mono">${fmtBytes(s.size_bytes)}</td>
      <td class="col-updated mono" title="${escapeHtml(fmtDate(s.updated_at))}">${fmtRelative(s.updated_at)}</td>
      <td class="col-actions">
        <div class="actions-cell">
          <button class="btn btn-secondary btn-icon-only btn-trash" title="Move to Trash" aria-label="Move to Trash">${ICONS.trash}</button>
          <button class="btn btn-danger btn-icon-only btn-perm" title="Delete Permanently" aria-label="Delete Permanently">${ICONS.zap}</button>
        </div>
      </td>
    `;
    tr.querySelector(".pin-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      handlers.onTogglePin(s);
    });
    tr.querySelector(".title-link").addEventListener("click", () => handlers.onOpen(s.provider, s.id));
    tr.querySelector(".row-check").addEventListener("change", (e) => {
      if (e.target.checked) { state.selected.add(k); tr.classList.add("row-selected"); }
      else { state.selected.delete(k); tr.classList.remove("row-selected"); }
      updateBulkBar();
    });
    tr.querySelector(".sid-pill").addEventListener("click", (e) => copyWithFeedback(s.resume_command, e.currentTarget));
    tr.querySelector(".btn-trash").addEventListener("click", () => handlers.onDelete(s.provider, s.id, false));
    tr.querySelector(".btn-perm").addEventListener("click", () => handlers.onDelete(s.provider, s.id, true));
    els.body.appendChild(tr);
  });
  renderPagination(handlers);
}

export function renderPagination(handlers) {
  const total = state.sessions.length;
  const pg = paginateList(state.sessions, state.page, state.pageSize);
  state.page = pg.page;
  renderPaginationBar(
    els.pagination,
    { total, start: pg.start, end: pg.end, page: pg.page, totalPages: pg.totalPages, pageSize: state.pageSize },
    {
      onPage: (next) => {
        state.page = next;
        state.focusIdx = -1;
        if (handlers) { renderTable(handlers); updateBulkBar(); }
      },
      onPageSize: (sz) => {
        state.pageSize = sz;
        state.page = 1;
        state.focusIdx = -1;
        if (handlers) { renderTable(handlers); updateBulkBar(); }
      },
    }
  );
}

export function closeDrawer() {
  els.drawer.hidden = true;
  els.drawerBackdrop.hidden = true;
  syncUrl(null);
}

function makeButton(cls, labelOrHtml, title, onClick, isHtml = false) {
  const btn = document.createElement("button");
  btn.className = cls;
  if (isHtml) btn.innerHTML = labelOrHtml;
  else btn.textContent = labelOrHtml;
  btn.title = title;
  btn.onclick = onClick;
  return btn;
}

function bindDrawerTitleEdit(s, handlers, preserveTab) {
  const editing = preserveTab && els.drawerTitleInput && !els.drawerTitleInput.hidden;
  if (!editing) {
    els.drawerTitle.textContent = s.title;
    els.drawerTitle.classList.add("editable");
    els.drawerTitle.title = "Click to rename";
    els.drawerTitle.hidden = false;
    if (els.drawerTitleInput) {
      els.drawerTitleInput.hidden = true;
      els.drawerTitleInput.value = s.title;
    }
  }
  els.drawerTitle.onclick = () => {
    if (!els.drawerTitleInput || !els.drawerTitle.classList.contains("editable")) return;
    els.drawerTitle.hidden = true;
    els.drawerTitleInput.value = s.title;
    els.drawerTitleInput.hidden = false;
    els.drawerTitleInput.focus();
    els.drawerTitleInput.select?.();
  };
  if (!els.drawerTitleInput) return;
  let done = false;
  const finish = (save) => {
    if (done) return;
    done = true;
    const next = els.drawerTitleInput.value.trim();
    els.drawerTitleInput.hidden = true;
    els.drawerTitle.hidden = false;
    if (save && next !== s.title) handlers.onRename?.(s, next);
  };
  els.drawerTitleInput.onkeydown = (ev) => {
    if (ev.code === "Enter" || ev.code === "NumpadEnter") { ev.preventDefault(); finish(true); }
    else if (ev.code === "Escape") { ev.preventDefault(); ev.stopPropagation(); finish(false); }
  };
  els.drawerTitleInput.onblur = () => finish(true);
}

export function renderSessionDrawer(s, handlers, { preserveTab = false } = {}) {
  if (ensureDrawerSkeleton()) preserveTab = false;
  syncUrl(`${s.provider}:${s.id}`);
  els.drawerBadge.className = `badge badge-${s.provider}`;
  els.drawerBadge.innerHTML = `${ICONS[s.provider] || ""}${escapeHtml(s.provider)}`;
  bindDrawerTitleEdit(s, handlers, preserveTab);

  const branchHtml = s.extra?.git_branch
    ? ` · <span class="tag-pill" title="Git branch">${escapeHtml(s.extra.git_branch)}</span>`
    : "";
  const tagsHtml = (s.tags || [])
    .map((t) => `<span class="tag-pill">${escapeHtml(t)} <button type="button" class="tag-del" data-tag="${escapeHtml(t)}" aria-label="Remove tag">×</button></span>`)
    .join("");

  const isEditingMeta = preserveTab && els.drawerMeta.contains?.(document.activeElement);
  const detailsOpen = Boolean(els.drawerMeta.querySelector("details")?.open);
  if (!isEditingMeta) {
    els.drawerMeta.innerHTML = `
      <div><strong>#${escapeHtml(s.id.slice(0, 8))}</strong> · ${escapeHtml(s.project || "—")} · ${fmtBytes(s.size_bytes)} · <strong>${escapeHtml(s.status)}</strong>${branchHtml}</div>
      <div class="drawer-edit-row">
        <span class="drawer-tags-wrap">${tagsHtml || '<span style="color:var(--muted);">No tags</span>'}</span>
        <input id="drawer-tag-input" type="text" placeholder="Add tag…" maxlength="32" style="max-width:130px;" />
        <button id="drawer-tag-btn" type="button" class="btn btn-secondary btn-sm">+ Tag</button>
      </div>
      <details${detailsOpen ? " open" : ""}>
        <summary>Details &amp; storage paths (${s.storage_paths.length})</summary>
        <div style="margin-top:6px;"><strong>Full ID:</strong> ${escapeHtml(s.id)}</div>
        <div><strong>Project path:</strong> ${escapeHtml(s.project_path || "—")}</div>
        <div><strong>Resume:</strong> <code>${escapeHtml(s.resume_command)}</code></div>
        <div><strong>Files:</strong><br>${s.storage_paths.map(escapeHtml).join("<br>")}</div>
      </details>
    `;

    els.drawerMeta.querySelector("#drawer-tag-btn")?.addEventListener("click", () => {
      const input = els.drawerMeta.querySelector("#drawer-tag-input");
      const tag = input?.value.trim() || "";
      if (!tag) return;
      const next = Array.from(new Set([...(s.tags || []), tag]));
      handlers.onUpdateTags?.(s, next);
    });
    els.drawerMeta.querySelectorAll(".tag-del").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tag;
        const next = (s.tags || []).filter((t) => t !== target);
        handlers.onUpdateTags?.(s, next);
      });
    });
  }

  els.drawerActions.innerHTML = "";
  const resBtn = makeButton("btn btn-secondary btn-sm", `${ICONS.terminal}Resume`, "Copy resume cmd", () => copyWithFeedback(s.resume_command, resBtn), true);
  const expMdBtn = makeButton("btn btn-secondary btn-sm", "↓ .md", "Export Markdown", () => handlers.onExport?.(s, "md"));
  const expJsonBtn = makeButton("btn btn-secondary btn-sm", "↓ .json", "Export JSON", () => handlers.onExport?.(s, "json"));
  const pinBtn = makeButton("btn btn-secondary btn-sm", s.pinned ? "★ Pinned" : "☆ Pin", "Toggle pin", () => handlers.onTogglePin(s));
  els.drawerActions.append(resBtn, expMdBtn, expJsonBtn);
  if (s.capabilities.includes("compact") && s.status !== "active") {
    els.drawerActions.appendChild(makeButton("btn btn-secondary btn-sm", "Compact", `Run the ${s.provider} CLI's own compaction`, () => handlers.onCompact(s)));
  }
  els.drawerActions.appendChild(pinBtn);

  if (s.capabilities.includes("archive")) {
    els.drawerActions.appendChild(
      makeButton("btn btn-secondary btn-sm", s.status === "archived" ? "Unarchive" : "Archive", "Toggle archive", () => handlers.onArchive(s))
    );
  }
  els.drawerActions.append(
    makeButton("btn btn-secondary btn-icon-only", ICONS.trash, "Move to Trash", () => handlers.onDelete(s.provider, s.id, false), true),
    makeButton("btn btn-danger btn-icon-only", ICONS.zap, "Delete Permanently", () => handlers.onDelete(s.provider, s.id, true), true),
  );

  els.drawerTabs.hidden = false;
  if (!preserveTab) {
    els.drawerTabs.querySelectorAll(".view-btn").forEach((b) => b.classList.toggle("active", b.dataset.dtab === "messages"));
    els.drawerMessages.hidden = false;
    els.drawerTimeline.hidden = true;
    els.drawerPlans.hidden = true;
  }

  const messages = [...(s.messages || [])].reverse();
  const timeline = [...(s.timeline || [])].reverse();
  const linkedPlans = s.extra?.plans || [];
  els.drawerMessages.innerHTML = messages.length
    ? messages.map((m) => `<div class="msg msg-${escapeHtml(m.role)}"><div class="msg-role">${escapeHtml(m.role)}</div><div class="md-body">${renderMarkdown(m.text)}</div></div>`).join("")
    : `<p style="color: var(--muted)">No message preview available.</p>`;
  els.drawerTimeline.innerHTML = timeline.length
    ? timeline.map((t) => `<div class="step-row"><span class="step-num">#${t.step}</span><span class="step-kind step-kind-${escapeHtml(t.kind)}">${escapeHtml(t.name)}</span><span class="step-detail mono">${escapeHtml(t.detail)}</span></div>`).join("")
    : `<p style="color: var(--muted)">No workflow steps recorded.</p>`;

  els.drawerPlans.innerHTML = "";
  if (!linkedPlans.length) {
    els.drawerPlans.innerHTML = `<p style="color: var(--muted)">No scratchpads or plans linked to this session.</p>`;
  } else {
    for (const pl of linkedPlans) {
      const card = document.createElement("div");
      card.className = "info-card";
      card.style.marginBottom = "10px";
      card.innerHTML = `
        <div class="info-card-head">
          <span class="info-card-title">${escapeHtml(pl.title)}</span>
          <span class="mono" style="font-size:11px;color:var(--muted);">${escapeHtml(pl.filename)} · ${fmtBytes(pl.size_bytes)}</span>
        </div>`;
      card.onclick = () => handlers.onOpenPlan?.(pl);
      els.drawerPlans.appendChild(card);
    }
  }
  els.drawer.hidden = false;
  els.drawerBackdrop.hidden = false;
}

export function renderPlanDrawer(plan, onOpenSession) {
  ensureDrawerSkeleton();
  els.drawerBadge.className = `badge badge-${escapeHtml(plan.provider)}`;
  els.drawerBadge.innerHTML = `${ICONS[plan.provider] || ""}${escapeHtml(plan.provider)}`;
  els.drawerTitle.textContent = plan.title || plan.filename;
  els.drawerTitle.classList.remove("editable");
  els.drawerTitle.title = "";
  els.drawerTitle.hidden = false;
  els.drawerTitle.onclick = null;
  if (els.drawerTitleInput) els.drawerTitleInput.hidden = true;
  els.drawerMeta.innerHTML = `
    <div><strong>${escapeHtml(plan.filename)}</strong> · ${fmtBytes(plan.size_bytes)} · ${escapeHtml(fmtDate(plan.updated_at))}</div>
    ${plan.session_id ? `<div style="margin-top:4px;"><strong>Linked session:</strong> #${escapeHtml(plan.session_id.slice(0, 8))}</div>` : ""}
  `;
  els.drawerActions.innerHTML = "";
  if (plan.session_id && onOpenSession) {
    els.drawerActions.appendChild(
      makeButton("btn btn-secondary btn-sm", "Open Linked Session", "Jump to session drawer", () => onOpenSession(plan.provider, plan.session_id))
    );
  }
  els.drawerTabs.hidden = true;
  els.drawerTimeline.hidden = true;
  els.drawerPlans.hidden = true;
  els.drawerMessages.hidden = false;
  els.drawerMessages.innerHTML = `<div class="msg"><div class="md-body">${renderMarkdown(plan.content)}</div></div>`;
  els.drawer.hidden = false;
  els.drawerBackdrop.hidden = false;
}

export function renderSkillDrawer(sk) {
  ensureDrawerSkeleton();
  els.drawerBadge.className = "badge";
  els.drawerBadge.textContent = sk.providers.join(" · ");
  els.drawerTitle.textContent = sk.name;
  els.drawerMeta.innerHTML = Object.entries(sk.paths).map(([p, path]) => `<div><strong>${escapeHtml(p)}:</strong> ${escapeHtml(path)}</div>`).join("");
  els.drawerActions.innerHTML = "";
  els.drawerTabs.hidden = true;
  els.drawerTimeline.hidden = true;
  els.drawerPlans.hidden = true;
  els.drawerMessages.hidden = false;
  els.drawerMessages.innerHTML = `<div class="msg"><div class="md-body">${renderMarkdown(sk.body)}</div></div>`;
  els.drawer.hidden = false;
  els.drawerBackdrop.hidden = false;
}

export function renderTrashModal(data, handlers) {
  const items = data.items || [];
  els.trashEmptyBtn.disabled = !items.length;
  if (!items.length) {
    els.trashList.innerHTML = `<p style="color:var(--muted);margin:8px 0;">Trash is empty.</p>`;
    return;
  }
  els.trashList.innerHTML = "";
  for (const item of items) {
    const row = document.createElement("div");
    row.className = "trash-item";
    row.innerHTML = `
      <div class="trash-meta">
        <div><span class="badge badge-${escapeHtml(item.provider)}">${escapeHtml(item.provider)}</span> <strong>#${escapeHtml(String(item.session_id).slice(0, 8))}</strong></div>
        <div class="mono">${fmtBytes(item.size_bytes)} · ${escapeHtml(item.trashed_at)}</div>
      </div>
      <div style="display:flex;gap:6px;">
        <button class="btn btn-secondary btn-sm btn-restore">Restore</button>
        <button class="btn btn-danger btn-sm btn-purge">Delete</button>
      </div>`;
    row.querySelector(".btn-restore").onclick = () => handlers.onRestore(item.trash_id);
    row.querySelector(".btn-purge").onclick = () => handlers.onPurge(item.trash_id);
    els.trashList.appendChild(row);
  }
}

export function renderLiveAgents(onOpen) {
  const filtered = state.provider ? state.liveAgents.filter((a) => a.provider === state.provider) : state.liveAgents;
  if (!filtered.length) {
    els.liveGrid.innerHTML = `<p style="color:var(--muted)">No active agents match the current filter.</p>`;
    return;
  }
  els.liveGrid.innerHTML = "";
  for (const a of filtered) {
    const card = document.createElement("div");
    card.className = "info-card";
    card.innerHTML = `
      <div class="info-card-head">
        <span class="badge badge-${escapeHtml(a.provider)}">${ICONS[a.provider] || ""}${escapeHtml(a.provider)}</span>
        <span class="mono" style="color:var(--agy);font-size:11px;">● ACTIVE · ${a.message_count != null ? `${a.message_count} msgs · ` : ""}${fmtBytes(a.size_bytes)}</span>
      </div>
      <div class="info-card-title">${escapeHtml(a.title)}</div>
      <div class="info-card-desc mono">${escapeHtml(a.project || "—")} · #${escapeHtml(a.id.slice(0, 8))}</div>
      <div class="info-card-desc">${escapeHtml(a.last_activity || "Waiting...")}</div>`;
    card.onclick = () => onOpen(a.provider, a.id);
    els.liveGrid.appendChild(card);
  }
}

export function renderSkills() {
  const q = els.skillsSearch.value.trim().toLowerCase();
  const filtered = state.skills.filter((sk) => {
    if (state.provider && !sk.providers.includes(state.provider)) return false;
    if (q && !sk.name.toLowerCase().includes(q) && !sk.description.toLowerCase().includes(q) && !sk.body.toLowerCase().includes(q)) return false;
    return true;
  });
  if (!filtered.length) {
    els.skillsGrid.innerHTML = `<p style="color:var(--muted)">No matching skills found.</p>`;
    return;
  }
  els.skillsGrid.innerHTML = "";
  for (const sk of filtered) {
    const card = document.createElement("div");
    card.className = "info-card";
    card.innerHTML = `
      <div class="info-card-head">
        <span class="info-card-title">${escapeHtml(sk.name)}</span>
        <div style="display:flex;gap:4px;">${sk.providers.map((p) => `<span class="badge badge-${escapeHtml(p)}">${escapeHtml(p)}</span>`).join("")}</div>
      </div>
      <div class="info-card-desc">${escapeHtml(sk.description || "No description")}</div>`;
    card.onclick = () => renderSkillDrawer(sk);
    els.skillsGrid.appendChild(card);
  }
}

export function renderPlans(onOpenPlan, onOpenSession) {
  const q = (els.plansSearch?.value || "").trim().toLowerCase();
  const filtered = state.plans.filter((pl) => {
    if (state.provider && pl.provider !== state.provider) return false;
    if (q && !pl.title.toLowerCase().includes(q) && !pl.filename.toLowerCase().includes(q) && !pl.session_id.toLowerCase().includes(q)) return false;
    return true;
  });
  if (!filtered.length) {
    els.plansGrid.innerHTML = `<p style="color:var(--muted)">No matching plans or scratchpads found.</p>`;
    return;
  }
  els.plansGrid.innerHTML = "";
  for (const pl of filtered) {
    const card = document.createElement("div");
    card.className = "info-card";
    card.innerHTML = `
      <div class="info-card-head">
        <span class="badge badge-${escapeHtml(pl.provider)}">${ICONS[pl.provider] || ""}${escapeHtml(pl.provider)}</span>
        <span class="mono" style="font-size:11px;color:var(--muted);">${fmtBytes(pl.size_bytes)} · ${escapeHtml(fmtRelative(pl.updated_at))}</span>
      </div>
      <div class="info-card-title">${escapeHtml(pl.title)}</div>
      <div class="info-card-desc mono">${escapeHtml(pl.filename)}${pl.session_id ? ` · <button type="button" class="sid-pill btn-linked-sess">#${escapeHtml(pl.session_id.slice(0, 8))}</button>` : ""}</div>`;
    const sessBtn = card.querySelector(".btn-linked-sess");
    if (sessBtn && onOpenSession) {
      sessBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        onOpenSession(pl.provider, pl.session_id);
      });
    }
    card.onclick = () => onOpenPlan(pl);
    els.plansGrid.appendChild(card);
  }
}

export function renderCmdResults(q, actions) {
  const needle = q.trim().toLowerCase();
  const matched = actions
    .filter((a) => !needle || a.label.toLowerCase().includes(needle) || a.kind.toLowerCase().includes(needle))
    .slice(0, 14);
  els.cmdResults.innerHTML = "";
  matched.forEach((a, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `cmd-item ${idx === 0 ? "active" : ""}`;
    btn.innerHTML = `<span>${escapeHtml(a.label)}</span><span class="cmd-kind">${escapeHtml(a.kind)}</span>`;
    btn.onclick = () => { els.cmdDialog.close(); a.run(); };
    els.cmdResults.appendChild(btn);
  });
}
