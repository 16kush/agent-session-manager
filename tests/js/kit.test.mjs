/** JS Hoot tests for core/static/js/shell.js and core/static/js/kit/*. */

import { beforeEach, describe, expect, installMockDom, runHoot, test } from "./hoot.mjs";

const SHELL_DOM_IDS = [
  "settings-open", "module-notice", "view-nav", "app-subnav", "stats-bar", "topbar-actions", "module-root",
  "theme-select", "mode-toggle", "toast", "drawer", "drawer-backdrop",
  "drawer-expand", "drawer-close", "drawer-badge", "drawer-title",
  "drawer-title-input", "drawer-meta", "drawer-tabs", "drawer-actions",
  "drawer-body", "cmd-trigger", "cmd-dialog", "cmd-input", "cmd-results",
  "confirm-dialog", "confirm-title", "confirm-msg", "confirm-ok", "confirm-cancel",
];

installMockDom(SHELL_DOM_IDS);
globalThis.window.__ASM_TEST__ = true;

const shellMod = await import("../../core/static/js/shell.js");
const { html, raw, on } = await import("../../core/static/js/kit/html.js");
const { apiGet, apiPost } = await import("../../core/static/js/kit/api.js");
const { createListState, applyList } = await import("../../core/static/js/kit/list-state.js");
const { renderRows, mountListView } = await import("../../core/static/js/kit/table.js");
const { bindSortHeaders, nextSort, sortRows, sortTh } = await import("../../core/static/js/kit/sort.js");
const { confirmAndRun } = await import("../../core/static/js/kit/actions.js");
const { createLogConsole } = await import("../../core/static/js/kit/log_console.js");
const { defineModule } = await import("../../core/static/js/kit/module.js");

beforeEach(() => {
  localStorage.clear();
  shellMod.closeDrawer();
});

describe("shell API & drawer", () => {
  test("migrateStorage renames the old keys and keeps a newer value", () => {
    localStorage.setItem("kush-state:review:view", '{"split":true}');
    localStorage.setItem("kush-active-tab", "git");
    localStorage.setItem("asm-active-tab", "review");
    localStorage.setItem("asm-theme", "japanese");
    shellMod.migrateStorage(localStorage);
    expect(localStorage.getItem("asm-state:review:view")).toBe('{"split":true}');
    expect(localStorage.getItem("asm-active-tab")).toBe("review");
    expect(localStorage.getItem("asm-theme")).toBe("japanese");
    expect(localStorage.getItem("kush-state:review:view")).toBe(null);
    expect(localStorage.getItem("kush-active-tab")).toBe(null);
  });

  test("openDrawer shows drawer, resets on close, and invokes onClose once", () => {
    let closed = 0;
    shellMod.openDrawer({
      badge: "GIT",
      title: "Repo status",
      meta: "<span>main</span>",
      tabs: [{ label: "Diff", active: true, onClick: () => {} }],
      body: "<p>hello</p>",
      onClose: () => { closed += 1; },
    });
    expect(shellMod.shellEls.drawer.hidden).toBe(false);
    expect(shellMod.shellEls.drawerBackdrop.hidden).toBe(false);
    expect(shellMod.shellEls.drawerTitle.textContent).toBe("Repo status");
    expect(shellMod.shellEls.drawerTabs.hidden).toBe(false);

    shellMod.closeDrawer();
    expect(shellMod.shellEls.drawer.hidden).toBe(true);
    expect(shellMod.shellEls.drawerTabs.hidden).toBe(true);
    expect(shellMod.shellEls.drawerBody.innerHTML).toBe("");
    expect(closed).toBe(1);

    shellMod.closeDrawer();
    expect(closed).toBe(1);
  });

  test("makeShellApi state() persists per module and resets cleanly", () => {
    const ctrl = new AbortController();
    const api = shellMod.makeShellApi("ports_monitor", ctrl.signal);
    const st = api.state("filters", { chip: "all", q: "" });
    expect(st.get()).toEqual({ chip: "all", q: "" });
    st.set({ chip: "listening" });
    expect(st.get()).toEqual({ chip: "listening", q: "" });
    st.reset();
    expect(st.get()).toEqual({ chip: "all", q: "" });
    expect(api.signal.aborted).toBe(false);
    ctrl.abort();
    expect(api.signal.aborted).toBe(true);
  });
});

describe("kit/html & kit/api", () => {
  test("html escapes values, preserves raw(), and on() delegates with signal", () => {
    const markup = html`<div title="${"<script>"}">${raw("<b>ok</b>")}</div>`;
    expect(markup).toContain("&lt;script&gt;");
    expect(markup).toContain("<b>ok</b>");

    const root = document.createElement("div");
    const btn = document.createElement("button");
    btn.className = "go";
    root.appendChild(btn);
    let hits = 0;
    const ctrl = new AbortController();
    on(root, "click", ".go", () => { hits += 1; }, ctrl.signal);
    root.listeners.click[0]({ target: { closest: () => btn } });
    expect(hits).toBe(1);
  });

  test("apiGet and apiPost throw detail on non-ok responses", async () => {
    const fakeShell = {
      apiJson: async () => ({ ok: false, status: 404, data: { detail: "Not found" } }),
      postJson: async () => ({ ok: true, status: 200, data: { saved: true } }),
    };
    let caught = "";
    try {
      await apiGet(fakeShell, "/api/missing");
    } catch (err) {
      caught = err.message;
    }
    expect(caught).toBe("Not found");
    expect(await apiPost(fakeShell, "/api/ok", { x: 1 })).toEqual({ saved: true });
  });
});

describe("kit/list-state, kit/table, kit/actions", () => {
  test("applyList filters by chip, search, and sort", () => {
    const api = shellMod.makeShellApi("pilot");
    const ls = createListState(api, "list", { chip: "active", q: "alp", sortBy: "name" });
    const rows = [
      { name: "zeta", status: "active" },
      { name: "alpha-2", status: "active" },
      { name: "alpha-1", status: "idle" },
    ];
    const res = applyList(rows, ls.get(), {
      searchFields: ["name"],
      chipFilter: (r, chip) => chip === "all" || r.status === chip,
      sort: (a, b, key) => String(a[key]).localeCompare(String(b[key])),
    });
    expect(res.map((r) => r.name)).toEqual(["alpha-2"]);
  });

  test("renderRows and mountListView render empty state and paginated rows", () => {
    const tbody = document.createElement("tbody");
    renderRows(tbody, [], () => "", 3, "Nothing here");
    expect(tbody.innerHTML).toContain("Nothing here");

    const search = document.createElement("input");
    const chips = document.createElement("div");
    const pag = document.createElement("div");
    const api = shellMod.makeShellApi("tbl");
    const ls = createListState(api, "tbl", { pageSize: 2 });
    mountListView(document.createElement("div"), api, {
      chipsEl: chips,
      chips: [["all", "All"]],
      searchEl: search,
      tbodyEl: tbody,
      paginationEl: pag,
      listState: ls,
      getRows: () => [{ id: 1 }, { id: 2 }, { id: 3 }],
      rowFn: (r) => `<tr data-id="${r.id}"><td>${r.id}</td></tr>`,
    });
    expect(tbody.innerHTML).toContain("data-id=\"1\"");
    expect(tbody.innerHTML.includes("data-id=\"3\"")).toBe(false);
  });

  test("confirmAndRun handles cancel, success, and error toasts", async () => {
    const toasts = [];
    const shell = {
      askConfirm: async () => false,
      showToast: (m) => toasts.push(m),
    };
    const cancelled = await confirmAndRun(shell, { title: "Drop", message: "Sure?", run: async () => {} });
    expect(cancelled).toBe(false);

    shell.askConfirm = async () => true;
    const ok = await confirmAndRun(shell, {
      title: "Drop",
      message: "Sure?",
      run: async () => ({ count: 2 }),
      ok: (r) => `Done ${r.count}`,
    });
    expect(ok).toBe(true);
    expect(toasts).toEqual(["Done 2"]);

    const failed = await confirmAndRun(shell, {
      run: async () => { throw new Error("boom"); },
    });
    expect(failed).toBe(false);
    expect(toasts[1]).toContain("boom");
  });
});

describe("kit/sort", () => {
  const dbs = [
    { name: "asmqa_b", size_bytes: 2048, size_human: "2 KB", owner: null },
    { name: "asmqa_a10", size_bytes: 10 * 1024 * 1024, size_human: "10 MB", owner: "odoo" },
    { name: "asmqa_a9", size_bytes: 900 * 1024, size_human: "900 KB", owner: "kush" },
  ];

  test("sortRows orders by the accessor, numbers by value and text naturally, empty last", () => {
    const keys = { name: "name", size: (d) => d.size_bytes, owner: "owner" };
    const names = (rows) => rows.map((d) => d.name);
    // "10 MB" < "2 KB" as text: Size must sort by bytes.
    expect(names(sortRows(dbs, { sortBy: "size", sortDir: "asc" }, keys))).toEqual(["asmqa_b", "asmqa_a9", "asmqa_a10"]);
    expect(names(sortRows(dbs, { sortBy: "size", sortDir: "desc" }, keys))).toEqual(["asmqa_a10", "asmqa_a9", "asmqa_b"]);
    expect(names(sortRows(dbs, { sortBy: "name", sortDir: "asc" }, keys))).toEqual(["asmqa_a9", "asmqa_a10", "asmqa_b"]);
    expect(names(sortRows(dbs, { sortBy: "owner", sortDir: "asc" }, keys))).toEqual(["asmqa_a9", "asmqa_a10", "asmqa_b"]);
    expect(names(sortRows(dbs, { sortBy: "owner", sortDir: "desc" }, keys))).toEqual(["asmqa_a10", "asmqa_a9", "asmqa_b"]);
    expect(names(sortRows(dbs, { sortBy: "", sortDir: "asc" }, keys))).toEqual(names(dbs));
    expect(dbs[0].name).toBe("asmqa_b");
  });

  test("nextSort flips the active column and starts a new one at its own default", () => {
    expect(nextSort({ sortBy: "", sortDir: "asc" }, "name")).toEqual({ sortBy: "name", sortDir: "asc" });
    expect(nextSort({ sortBy: "name", sortDir: "asc" }, "name")).toEqual({ sortBy: "name", sortDir: "desc" });
    expect(nextSort({ sortBy: "name", sortDir: "desc" }, "name")).toEqual({ sortBy: "name", sortDir: "asc" });
    expect(nextSort({ sortBy: "name", sortDir: "desc" }, "size", "desc")).toEqual({ sortBy: "size", sortDir: "desc" });
  });

  test("sortTh marks the active column with its arrow and aria-sort", () => {
    const st = { sortBy: "size", sortDir: "desc" };
    const active = sortTh("Size", "size", st, { first: "desc" });
    expect(active).toContain('data-sort="size"');
    expect(active).toContain('data-sort-first="desc"');
    expect(active).toContain("sort-active");
    expect(active).toContain('aria-sort="descending"');
    expect(active).toContain("▼");
    const idle = sortTh("Owner <x>", "owner", st);
    expect(idle).toContain("Owner &lt;x&gt;");
    expect(idle).toContain("⇅");
    expect(idle.includes("sort-active")).toBe(false);
  });

  test("bindSortHeaders turns a header click into the next sort", () => {
    const root = document.createElement("div");
    let st = { sortBy: "name", sortDir: "asc" };
    const seen = [];
    bindSortHeaders(root, () => st, (next) => { st = next; seen.push(next); });
    const th = { dataset: { sort: "size", sortFirst: "desc" } };
    root.listeners.click[0]({ target: { closest: (sel) => (sel === "th[data-sort]" ? th : null) } });
    root.listeners.click[0]({ target: { closest: (sel) => (sel === "th[data-sort]" ? th : null) } });
    root.listeners.click[0]({ target: { closest: () => null } });
    expect(seen).toEqual([{ sortBy: "size", sortDir: "desc" }, { sortBy: "size", sortDir: "asc" }]);
  });

  test("mountListView sorts with sortKeys and resets to page 1 on a header click", () => {
    const root = document.createElement("div");
    const tbody = document.createElement("tbody");
    const api = shellMod.makeShellApi("sorted");
    const ls = createListState(api, "sorted", { pageSize: 2, page: 2 });
    mountListView(root, api, {
      tbodyEl: tbody,
      listState: ls,
      getRows: () => dbs,
      sortKeys: { size: (d) => d.size_bytes },
      rowFn: (d) => `<tr data-db="${d.name}"></tr>`,
    });
    const th = { dataset: { sort: "size", sortFirst: "desc" } };
    root.listeners.click[0]({ target: { closest: (sel) => (sel === "th[data-sort]" ? th : null) } });
    expect(ls.get().sortBy).toBe("size");
    expect(ls.get().page).toBe(1);
    expect(tbody.innerHTML.indexOf("asmqa_a10") < tbody.innerHTML.indexOf("asmqa_a9")).toBe(true);
    expect(tbody.innerHTML.includes("asmqa_b")).toBe(false);
  });
});

describe("kit/log_console & kit/module", () => {
  test("createLogConsole appends, filters, and clears entries", () => {
    const box = document.createElement("div");
    const lc = createLogConsole(box);
    lc.append([
      { level: "INFO", text: "booted" },
      { level: "ERROR", text: "failed" },
    ]);
    expect(lc.getEntries().length).toBe(2);
    lc.clear();
    expect(lc.getEntries().length).toBe(0);
  });

  test("defineModule wires mount, onTabChange, and module-filtered onEvent", async () => {
    let renders = 0;
    const mod = defineModule({
      id: "demo",
      load: async () => [{ x: 1 }],
      render: async () => { renders += 1; },
    });
    const fakeShell = { isActive: () => true };
    await mod.mount(document.createElement("div"), fakeShell, "main");
    expect(renders).toBe(1);
    await mod.onEvent({ module: "other" });
    expect(renders).toBe(1);
    await mod.onEvent({ module: "demo" });
    expect(renders).toBe(2);
    mod.unmount();
  });
});

const failed = await runHoot();
if (failed > 0) process.exit(1);
