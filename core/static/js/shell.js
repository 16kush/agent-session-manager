/** Agent Session Manager core shell: dynamic module loader, shared API, drawer, toast, confirm, and Ctrl+K. */

import { renderSetup } from "./setup.js";
import { THEMES, escapeHtml } from "./utils.js";

export const shellEls = {
  viewNav: document.getElementById("view-nav"),
  settingsOpen: document.getElementById("settings-open"),
  moduleNotice: document.getElementById("module-notice"),
  sidebarOwner: document.getElementById("sidebar-owner"),
  appSubnav: document.getElementById("app-subnav"),
  statsBar: document.getElementById("stats-bar"),
  topbarActions: document.getElementById("topbar-actions"),
  moduleRoot: document.getElementById("module-root"),
  themeSelect: document.getElementById("theme-select"),
  modeToggle: document.getElementById("mode-toggle"),
  toast: document.getElementById("toast"),
  drawer: document.getElementById("drawer"),
  drawerBackdrop: document.getElementById("drawer-backdrop"),
  drawerExpand: document.getElementById("drawer-expand"),
  drawerClose: document.getElementById("drawer-close"),
  drawerBadge: document.getElementById("drawer-badge"),
  drawerTitle: document.getElementById("drawer-title"),
  drawerTitleInput: document.getElementById("drawer-title-input"),
  drawerMeta: document.getElementById("drawer-meta"),
  drawerTabs: document.getElementById("drawer-tabs"),
  drawerActions: document.getElementById("drawer-actions"),
  drawerBody: document.getElementById("drawer-body"),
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

let toastTimer = null;
export function showToast(msg) {
  shellEls.toast.textContent = msg;
  shellEls.toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { shellEls.toast.hidden = true; }, 3200);
}

export function askConfirm(title, message, okLabel = "Confirm") {
  return new Promise((resolve) => {
    shellEls.confirmTitle.textContent = title;
    shellEls.confirmMsg.textContent = message;
    shellEls.confirmOk.textContent = okLabel;
    const cleanup = (val) => {
      shellEls.confirmDialog.close();
      shellEls.confirmOk.onclick = null;
      shellEls.confirmCancel.onclick = null;
      shellEls.confirmDialog.oncancel = null;
      resolve(val);
    };
    shellEls.confirmOk.onclick = () => cleanup(true);
    shellEls.confirmCancel.onclick = () => cleanup(false);
    shellEls.confirmDialog.oncancel = (e) => { e.preventDefault(); cleanup(false); };
    shellEls.confirmDialog.showModal();
  });
}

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

/** Browser data saved before the tool was renamed: `kush-state:…` becomes `asm-state:…`. */
export function migrateStorage(storage) {
  const old = Array.from({ length: storage.length }, (_, i) => storage.key(i)).filter((k) => k?.startsWith("kush-"));
  for (const key of old) {
    const next = `asm-${key.slice("kush-".length)}`;
    if (storage.getItem(next) === null) storage.setItem(next, storage.getItem(key));
    storage.removeItem(key);
  }
}

export function applyTheme(theme, mode) {
  const safeTheme = THEMES.some(([t]) => t === theme) ? theme : "midnight";
  const safeMode = mode === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", safeTheme);
  document.documentElement.setAttribute("data-mode", safeMode);
  localStorage.setItem("asm-theme", safeTheme);
  localStorage.setItem("asm-mode", safeMode);
  if (shellEls.themeSelect) shellEls.themeSelect.value = safeTheme;
  if (shellEls.modeToggle) shellEls.modeToggle.textContent = safeMode === "dark" ? "☀" : "☾";
}

let activeAbort = new AbortController();
let activeKeyHandlers = [];
let activeDrawerClose = null;
const loadedCss = new Set();

function ensureModuleCss(urls) {
  if (typeof document === "undefined" || !document.head) return;
  for (const href of urls || []) {
    if (!href || loadedCss.has(href)) continue;
    loadedCss.add(href);
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    document.head.appendChild(link);
  }
}

export function closeDrawer() {
  const onClose = activeDrawerClose;
  activeDrawerClose = null;
  if (shellEls.drawer) shellEls.drawer.hidden = true;
  if (shellEls.drawerBackdrop) shellEls.drawerBackdrop.hidden = true;
  if (shellEls.drawerTitle) shellEls.drawerTitle.onclick = null;
  if (shellEls.drawerTitleInput) shellEls.drawerTitleInput.hidden = true;
  if (shellEls.drawerBadge) shellEls.drawerBadge.textContent = "";
  if (shellEls.drawerMeta) shellEls.drawerMeta.innerHTML = "";
  if (shellEls.drawerTabs) { shellEls.drawerTabs.hidden = true; shellEls.drawerTabs.innerHTML = ""; }
  if (shellEls.drawerActions) shellEls.drawerActions.innerHTML = "";
  if (shellEls.drawerBody) shellEls.drawerBody.innerHTML = "";
  onClose?.();
}

export function openDrawer(opts = {}) {
  const {
    badge = "",
    badgeClass = "badge",
    title = "",
    onRename = null,
    meta = "",
    tabs = null,
    actions = "",
    body = "",
    onClose = null,
  } = opts;
  activeDrawerClose = null;
  if (shellEls.drawerBadge) {
    shellEls.drawerBadge.textContent = badge;
    shellEls.drawerBadge.className = badgeClass;
  }
  if (shellEls.drawerTitle) {
    shellEls.drawerTitle.textContent = title;
    shellEls.drawerTitle.hidden = false;
    shellEls.drawerTitle.onclick = onRename
      ? () => {
          if (!shellEls.drawerTitleInput) return;
          shellEls.drawerTitleInput.value = shellEls.drawerTitle.textContent || "";
          shellEls.drawerTitle.hidden = true;
          shellEls.drawerTitleInput.hidden = false;
          shellEls.drawerTitleInput.focus();
          shellEls.drawerTitleInput.select();
          const finish = async (save) => {
            shellEls.drawerTitleInput.hidden = true;
            shellEls.drawerTitle.hidden = false;
            if (save) {
              const next = shellEls.drawerTitleInput.value.trim();
              if (next && next !== title) await onRename(next);
            }
          };
          shellEls.drawerTitleInput.onkeydown = (e) => {
            if (e.key === "Enter") { e.preventDefault(); finish(true); }
            else if (e.key === "Escape") { e.preventDefault(); finish(false); }
          };
          shellEls.drawerTitleInput.onblur = () => finish(true);
        }
      : null;
  }
  if (shellEls.drawerTitleInput) shellEls.drawerTitleInput.hidden = true;
  if (shellEls.drawerMeta) shellEls.drawerMeta.innerHTML = meta;
  if (shellEls.drawerTabs) {
    shellEls.drawerTabs.innerHTML = "";
    if (Array.isArray(tabs) && tabs.length) {
      shellEls.drawerTabs.hidden = false;
      for (const t of tabs) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `tab-btn ${t.active ? "active" : ""}`;
        btn.textContent = t.label;
        btn.onclick = () => t.onClick?.();
        shellEls.drawerTabs.appendChild(btn);
      }
    } else {
      shellEls.drawerTabs.hidden = true;
    }
  }
  if (shellEls.drawerActions) {
    shellEls.drawerActions.innerHTML = "";
    if (typeof actions === "string") shellEls.drawerActions.innerHTML = actions;
    else if (actions) shellEls.drawerActions.appendChild(actions);
  }
  if (shellEls.drawerBody) {
    shellEls.drawerBody.innerHTML = "";
    if (typeof body === "string") shellEls.drawerBody.innerHTML = body;
    else if (body) shellEls.drawerBody.appendChild(body);
  }
  activeDrawerClose = onClose;
  if (shellEls.drawer) shellEls.drawer.hidden = false;
  if (shellEls.drawerBackdrop) shellEls.drawerBackdrop.hidden = false;
}

const loadedModules = new Map();
const extraCmdActions = new Map();
const badgeCache = new Map();
const shortcutMap = new Map();
let activeState = { appId: null, moduleId: null, tabId: null, instance: null };
let moduleList = [];
let appGroups = [];
let linkKey = null; // the <key> of a link like /#<tab>/<key>, until its module takes it

/** Split "#<tab>/<key>", the only kind of link into the app. */
export function parseLink(hash) {
  const match = /^#([\w-]+)\/([\w-]+)$/.exec(hash || "");
  return match ? { tabId: match[1], key: match[2] } : null;
}

function cleanStaleUrl() {
  if (typeof window === "undefined") return;
  if (window.location.search || window.location.hash) {
    history.replaceState(null, "", window.location.pathname || "/");
  }
}

function buildAppGroups(modules) {
  const byApp = new Map();
  modules.forEach((mod, idx) => {
    const appId = mod.app_id || mod.id;
    const appTitle = mod.app_title || mod.title;
    const appOrder = typeof mod.app_order === "number" ? mod.app_order : 100 + idx;
    if (!byApp.has(appId)) {
      byApp.set(appId, { id: appId, title: appTitle, order: appOrder, firstIdx: idx, tabs: [] });
    }
    const grp = byApp.get(appId);
    for (const tab of mod.nav_tabs || []) {
      grp.tabs.push({ ...tab, modId: mod.id, modEntry: mod.entry });
    }
  });
  return Array.from(byApp.values()).sort((a, b) => (a.order - b.order) || (a.firstIdx - b.firstIdx));
}

function renderSubnav(appGrp, activeModId, activeTabId) {
  const el = shellEls.appSubnav;
  if (!el) return;
  if (!appGrp || appGrp.tabs.length <= 1) {
    el.hidden = true;
    el.innerHTML = "";
    return;
  }
  el.hidden = false;
  el.innerHTML = "";
  for (const tab of appGrp.tabs) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "subnav-btn";
    btn.dataset.mod = tab.modId;
    btn.dataset.tab = tab.id;
    const isCurrent = tab.modId === activeModId && tab.id === activeTabId;
    btn.classList.toggle("active", isCurrent);
    const dot = tab.has_live_dot ? '<span class="live-dot"></span>' : "";
    const cached = badgeCache.has(tab.id) ? String(badgeCache.get(tab.id)) : "—";
    btn.innerHTML = `${dot}<span>${escapeHtml(tab.label)}</span><span class="nav-count mono" data-tab-badge="${escapeHtml(tab.id)}">${escapeHtml(cached)}</span>`;
    btn.onclick = () => activateTab(tab.modId, tab.id);
    el.appendChild(btn);
  }
}

function updateAppBadge(appGrp) {
  if (!appGrp || !appGrp.tabs.length) return;
  const badge = shellEls.viewNav?.querySelector(`[data-app-badge="${appGrp.id}"]`);
  if (!badge) return;
  const primary = appGrp.tabs.find((t) => badgeCache.has(t.id)) || appGrp.tabs[0];
  if (badgeCache.has(primary.id)) {
    badge.textContent = String(badgeCache.get(primary.id));
  }
}

function renderCmdResults(q, actions) {
  const needle = q.trim().toLowerCase();
  const matched = actions
    .filter((a) => !needle || a.label.toLowerCase().includes(needle) || a.kind.toLowerCase().includes(needle))
    .slice(0, 14);
  shellEls.cmdResults.innerHTML = "";
  matched.forEach((a, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `cmd-item ${idx === 0 ? "active" : ""}`;
    btn.innerHTML = `<span>${escapeHtml(a.label)}</span><span class="cmd-kind">${escapeHtml(a.kind)}</span>`;
    btn.onclick = () => { shellEls.cmdDialog.close(); a.run(); };
    shellEls.cmdResults.appendChild(btn);
  });
}

function getAllCmdActions() {
  const navActions = moduleList.flatMap((m) =>
    m.nav_tabs.map((t) => ({
      label: `View: ${t.label} (${m.title})`,
      kind: "view",
      run: () => activateTab(m.id, t.id),
    }))
  );
  const modActions = Array.from(extraCmdActions.values()).flat();
  const themeActions = [
    { label: "Toggle: Light / Dark Mode", kind: "theme", run: () => shellEls.modeToggle.click() },
    ...THEMES.map(([t, name]) => ({
      label: `Theme: ${name}`,
      kind: "theme",
      run: () => {
        shellEls.themeSelect.value = t;
        applyTheme(t, document.documentElement.getAttribute("data-mode") || "dark");
      },
    })),
  ];
  return [...navActions, ...modActions, ...themeActions];
}

export function makeShellApi(modId, signal = activeAbort.signal) {
  return {
    els: shellEls,
    signal,
    apiFetch,
    apiJson,
    postJson,
    showToast,
    askConfirm,
    closeDrawer,
    drawer: { open: openDrawer, close: closeDrawer },
    onKey(fn) {
      if (typeof fn === "function") activeKeyHandlers.push(fn);
    },
    state(key, defaults = {}) {
      const storageKey = `asm-state:${modId}:${key}`;
      return {
        get() {
          try {
            const raw = localStorage.getItem(storageKey);
            return raw ? { ...defaults, ...JSON.parse(raw) } : { ...defaults };
          } catch {
            return { ...defaults };
          }
        },
        set(patch) {
          const next = { ...this.get(), ...patch };
          try {
            localStorage.setItem(storageKey, JSON.stringify(next));
          } catch {
            // Ignore storage quota errors
          }
          return next;
        },
        reset() {
          try {
            localStorage.removeItem(storageKey);
          } catch {
            // Ignore
          }
          return { ...defaults };
        },
      };
    },
    setStatsHtml(html) { shellEls.statsBar.innerHTML = html; },
    setTopbarActions(nodeOrNull) {
      shellEls.topbarActions.innerHTML = "";
      if (nodeOrNull) shellEls.topbarActions.appendChild(nodeOrNull);
    },
    setTabBadge(tabId, text) {
      badgeCache.set(tabId, text);
      const subBadge = shellEls.appSubnav?.querySelector(`[data-tab-badge="${tabId}"]`);
      if (subBadge) subBadge.textContent = String(text);
      const grp = appGroups.find((g) => g.tabs.some((t) => t.id === tabId));
      if (grp) updateAppBadge(grp);
    },
    activateTab,
    /** The key of the link that opened the page, once. */
    takeLinkKey() {
      const key = linkKey;
      linkKey = null;
      return key;
    },
    registerCmdActions(actions) { extraCmdActions.set(modId, actions || []); },
    isActive(tabId) { return activeState.moduleId === modId && (!tabId || activeState.tabId === tabId); },
  };
}

export async function activateTab(modId, tabId) {
  const modMeta = moduleList.find((m) => m.id === modId) || moduleList[0];
  if (!modMeta) return;
  const resolvedTab = tabId || modMeta.nav_tabs[0]?.id || modMeta.id;
  const appId = modMeta.app_id || modMeta.id;
  const appGrp = appGroups.find((g) => g.id === appId);

  cleanStaleUrl();
  shellEls.viewNav.querySelectorAll(".side-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.app === appId);
  });
  renderSubnav(appGrp, modMeta.id, resolvedTab);

  localStorage.setItem("asm-active-app", appId);
  localStorage.setItem("asm-active-mod", modMeta.id);
  localStorage.setItem("asm-active-tab", resolvedTab);
  localStorage.setItem(`asm-app-tab:${appId}`, JSON.stringify({ modId: modMeta.id, tabId: resolvedTab }));

  if (activeState.moduleId && activeState.moduleId !== modMeta.id) {
    activeState.instance?.unmount?.();
    activeAbort.abort();
    activeAbort = new AbortController();
    activeKeyHandlers = [];
    extraCmdActions.delete(activeState.moduleId);
    shellEls.statsBar.innerHTML = "";
    shellEls.topbarActions.innerHTML = "";
    shellEls.moduleRoot.innerHTML = "";
    closeDrawer();
  }

  shellEls.moduleNotice.textContent = modMeta.missing || "";
  shellEls.moduleNotice.hidden = !modMeta.missing;
  ensureModuleCss(modMeta.css);
  let mod = loadedModules.get(modMeta.id);
  try {
    if (!mod) {
      mod = await import(modMeta.entry);
      loadedModules.set(modMeta.id, mod);
    }
    const switchingModule = activeState.moduleId !== modMeta.id;
    activeState = { appId, moduleId: modMeta.id, tabId: resolvedTab, instance: mod };
    const api = makeShellApi(modMeta.id, activeAbort.signal);
    if (switchingModule) {
      await mod.mount?.(shellEls.moduleRoot, api, resolvedTab);
    } else {
      await mod.onTabChange?.(resolvedTab, api);
    }
  } catch (err) {
    console.error(`[shell] ${modMeta.id} failed to load`, err);
    // Nothing mounted: the next activation must mount again, not reuse a dead instance.
    activeState = { appId, moduleId: null, tabId: resolvedTab, instance: null };
    showModuleError(modMeta, err);
  }
}

/**
 * Say that a module failed instead of leaving a blank page under "Loading...".
 * A failed ES module import stays failed for the life of the page, so the way out is a reload.
 */
function showModuleError(modMeta, err) {
  shellEls.statsBar.textContent = `${modMeta.title} failed to load`;
  const box = document.createElement("div");
  box.className = "module-error empty";
  const title = document.createElement("strong");
  title.textContent = `${modMeta.title} failed to load.`;
  const detail = document.createElement("pre");
  detail.className = "mono";
  detail.textContent = String(err?.message || err);
  const hint = document.createElement("p");
  hint.className = "muted";
  hint.textContent = "Usually the browser mixed old and new files after an update. Reload to fetch them again.";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-primary btn-sm";
  btn.textContent = "Reload";
  btn.onclick = () => window.location.reload();
  box.append(title, detail, hint, btn);
  shellEls.moduleRoot.replaceChildren(box);
}

function showOwner(name) {
  if (!shellEls.sidebarOwner) return;
  shellEls.sidebarOwner.textContent = name ? `${name}'s console` : "";
  shellEls.sidebarOwner.hidden = !name;
}

async function boot() {
  try {
    migrateStorage(localStorage);
  } catch {
    // Storage full or blocked: the old keys stay
  }
  const savedTheme = localStorage.getItem("asm-theme") || "midnight";
  const savedMode = localStorage.getItem("asm-mode") || "dark";
  shellEls.themeSelect.value = savedTheme;
  applyTheme(savedTheme, savedMode);
  shellEls.themeSelect.onchange = () => applyTheme(shellEls.themeSelect.value, document.documentElement.getAttribute("data-mode") || "dark");
  shellEls.modeToggle.onclick = () => {
    const next = (document.documentElement.getAttribute("data-mode") || "dark") === "dark" ? "light" : "dark";
    applyTheme(shellEls.themeSelect.value, next);
  };
  shellEls.drawerClose.onclick = () => { activeState.instance?.onDrawerClose?.(); closeDrawer(); };
  shellEls.drawerBackdrop.onclick = () => { activeState.instance?.onDrawerClose?.(); closeDrawer(); };
  shellEls.drawerExpand.onclick = () => {
    shellEls.drawer.classList.toggle("drawer-wide");
    shellEls.drawerExpand.textContent = shellEls.drawer.classList.contains("drawer-wide") ? "⤡ Narrow" : "⤢ Wide";
  };
  shellEls.cmdTrigger.onclick = () => {
    shellEls.cmdInput.value = "";
    renderCmdResults("", getAllCmdActions());
    shellEls.cmdDialog.showModal();
    shellEls.cmdInput.focus();
  };
  shellEls.cmdInput.oninput = () => renderCmdResults(shellEls.cmdInput.value, getAllCmdActions());
  shellEls.cmdInput.onkeydown = (e) => {
    const items = Array.from(shellEls.cmdResults.querySelectorAll(".cmd-item"));
    if (!items.length) return;
    const idx = Math.max(0, items.findIndex((el) => el.classList.contains("active")));
    if (e.code === "ArrowDown") {
      e.preventDefault();
      const next = (idx + 1) % items.length;
      items.forEach((el, i) => el.classList.toggle("active", i === next));
    } else if (e.code === "ArrowUp") {
      e.preventDefault();
      const prev = (idx - 1 + items.length) % items.length;
      items.forEach((el, i) => el.classList.toggle("active", i === prev));
    } else if (e.code === "Enter") {
      e.preventDefault();
      items[idx]?.click();
    }
  };

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.code === "KeyK") {
      e.preventDefault();
      shellEls.cmdTrigger.click();
      return;
    }
    if (e.code === "Escape") {
      if (shellEls.confirmDialog.open) { shellEls.confirmCancel.click(); return; }
      if (shellEls.cmdDialog.open) { shellEls.cmdDialog.close(); return; }
      if (!shellEls.drawerTitleInput?.hidden) return;
      if (!shellEls.drawer.hidden) { activeState.instance?.onDrawerClose?.(); closeDrawer(); return; }
    }
    for (const fn of activeKeyHandlers) {
      fn(e);
    }
    const inInput = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName || "");
    if (inInput) return;
    const target = shortcutMap.get(e.key);
    if (target) {
      activateTab(target.modId, target.tabId);
    }
  });

  const link = parseLink(window.location.hash);
  cleanStaleUrl();
  window.addEventListener("hashchange", () => {
    const next = parseLink(window.location.hash);
    if (!next) return;
    cleanStaleUrl();
    const targetMod = moduleList.find((m) => m.nav_tabs.some((t) => t.id === next.tabId));
    if (!targetMod) return;
    linkKey = next.key;
    if (activeState.moduleId === targetMod.id && activeState.tabId === next.tabId) {
      activeState.instance?.onEvent?.({ reason: "link", module: targetMod.id, key: next.key });
    } else {
      activateTab(targetMod.id, next.tabId);
    }
  });
  const res = await apiJson("/api/modules");
  moduleList = res.ok ? (res.data.modules || []) : [];
  showOwner(res.data?.owner);
  const setupApi = { apiJson, postJson, onSaved: () => window.location.reload() };
  shellEls.settingsOpen.onclick = async () => {
    const box = document.createElement("div");
    openDrawer({ badge: "Settings", title: "Your console", body: box });
    await renderSetup(box, setupApi);
  };
  if (res.data?.setup_needed) {
    shellEls.settingsOpen.hidden = true;
    shellEls.statsBar.textContent = "";
    await renderSetup(shellEls.moduleRoot, setupApi);
    return;
  }
  appGroups = buildAppGroups(moduleList);
  shortcutMap.clear();
  shellEls.viewNav.innerHTML = "";
  for (const grp of appGroups) {
    for (const tab of grp.tabs) {
      if (tab.shortcut) shortcutMap.set(tab.shortcut, { modId: tab.modId, tabId: tab.id });
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "side-btn";
    btn.dataset.app = grp.id;
    const hasDot = grp.tabs.some((t) => t.has_live_dot);
    const dot = hasDot ? '<span class="live-dot"></span>' : "";
    btn.innerHTML = `<span class="side-btn-label">${dot}${escapeHtml(grp.title)}</span><span class="nav-count mono" data-app-badge="${escapeHtml(grp.id)}">—</span>`;
    btn.onclick = () => {
      let saved = null;
      try {
        saved = JSON.parse(localStorage.getItem(`asm-app-tab:${grp.id}`) || "null");
      } catch {
        saved = null;
      }
      const match = saved && grp.tabs.find((t) => t.modId === saved.modId && t.id === saved.tabId);
      const first = match || grp.tabs[0];
      if (first) activateTab(first.modId, first.tabId);
    };
    shellEls.viewNav.appendChild(btn);
  }

  async function refreshOverview() {
    const ov = await apiJson("/api/overview");
    if (!ov.ok || !ov.data?.badges) return;
    for (const [tabId, val] of Object.entries(ov.data.badges)) {
      badgeCache.set(tabId, val);
      const subBadge = shellEls.appSubnav?.querySelector(`[data-tab-badge="${tabId}"]`);
      if (subBadge) subBadge.textContent = String(val);
    }
    for (const grp of appGroups) updateAppBadge(grp);
  }

  const linkedMod = link && moduleList.find((m) => m.nav_tabs.some((t) => t.id === link.tabId));
  if (linkedMod) linkKey = link.key;
  const savedMod = linkedMod ? linkedMod.id : localStorage.getItem("asm-active-mod");
  const savedTab = linkedMod ? link.tabId : localStorage.getItem("asm-active-tab");
  const initialMod = moduleList.find((m) => m.id === savedMod) || moduleList[0];
  if (initialMod) {
    const initialTab = initialMod.nav_tabs.some((t) => t.id === savedTab)
      ? savedTab
      : initialMod.nav_tabs[0]?.id;
    refreshOverview(); // not awaited: it can take seconds, and changes are only seen once the events below are open
    await activateTab(initialMod.id, initialTab);
  } else {
    shellEls.statsBar.textContent = res.ok ? "No modules enabled. Choose some in Settings." : "The console does not answer. Is it still running?";
  }

  if (typeof EventSource !== "undefined") {
    const es = new EventSource("/api/events");
    es.addEventListener("module_changed", (ev) => {
      try {
        const data = JSON.parse(ev.data || "{}");
        if (data.module && data.module === activeState.moduleId) {
          activeState.instance?.onEvent?.(data);
        }
        refreshOverview();
      } catch {
        // Ignore malformed SSE payload
      }
    });
    es.addEventListener("telemetry", (ev) => {
      try {
        const data = JSON.parse(ev.data || "{}");
        activeState.instance?.onTelemetry?.(data);
      } catch {
        // Ignore malformed telemetry payload
      }
    });
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) activeState.instance?.onEvent?.({ reason: "visibility" });
  });
}

if (typeof window !== "undefined" && !window.__ASM_TEST__) {
  boot();
}
