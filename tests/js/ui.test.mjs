/** JS Hoot unit & UI tests (zero Playwright/browser required). */

import { beforeEach, describe, expect, installMockDom, runHoot, test } from "./hoot.mjs";

const DOM_IDS = [
  "theme-select", "mode-toggle", "search-input", "project-filter", "archived-toggle",
  "temp-toggle", "fulltext-toggle", "trash-btn", "trash-count", "trash-dialog", "trash-list", "trash-empty-btn", "trash-close-btn",
  "sessions-body", "pagination", "stats-bar", "nav-sessions-count", "nav-skills-count",
  "live-nav-count", "select-all", "bulk-bar", "selected-count", "bulk-compact-btn",
  "bulk-trash-btn", "bulk-delete-btn", "quick-chips", "toast", "drawer", "drawer-backdrop",
  "drawer-expand", "drawer-close", "drawer-badge", "drawer-title", "drawer-meta",
  "drawer-actions", "drawer-tabs", "drawer-messages", "drawer-timeline", "drawer-plans",
  "live-view", "live-grid", "skills-view", "skills-grid", "skills-search", "plans-view",
  "plans-grid", "plans-search", "nav-plans-count", "nav-git-count", "git-view", "git-repos-body", "git-select-all", "cmd-trigger", "cmd-dialog",
  "cmd-input", "cmd-results", "confirm-dialog", "confirm-title", "confirm-msg",
  "confirm-ok", "confirm-cancel",
];

installMockDom(DOM_IDS);

const { THEMES, escapeHtml, fmtBytes, renderMarkdown } = await import("../../core/static/js/utils.js");
const { apiFetch, filterSessions, sortSessions, state } = await import("../../modules/agent_session_manager/static/model.js");
const { applyTheme, els, renderCmdResults, renderPlanDrawer, renderPlans, renderSessionDrawer, renderStatsForView, renderTable, updateBulkBar } = await import("../../modules/agent_session_manager/static/view.js");

const DUMMY_SESSIONS = [
  {
    id: "11111111-1111-1111-1111-111111111111",
    provider: "claude",
    title: "Auth-Fix — Login bug <script>alert(1)</script>",
    project: "demo",
    project_path: "/home/user/demo",
    updated_at: "2026-12-01T10:00:00Z",
    size_bytes: 204800,
    message_count: 6,
    status: "idle",
    pinned: true,
    tags: ["auth", "urgent"],
    resume_command: "claude --resume 11111111",
  },
  {
    id: "gem-uuid-1",
    provider: "gemini",
    title: "Explain ORM",
    project: "myrepo",
    project_path: "/home/user/myrepo",
    updated_at: "2026-12-05T10:00:00Z",
    size_bytes: 4096,
    message_count: 2,
    status: "active",
    pinned: false,
    tags: [],
    resume_command: "gemini --resume gem-uuid-1",
  },
];

describe("utils & themes", () => {
  test("escapes XSS and formats markdown/bytes", () => {
    expect(escapeHtml('<img src=x onerror="1">')).toBe("&lt;img src=x onerror=&quot;1&quot;&gt;");
    expect(fmtBytes(1536)).toBe("1.5 KB");
    expect(renderMarkdown("**hi** `code`")).toContain("<strong>hi</strong>");
    expect(THEMES.map(([, n]) => n)).toEqual([
      "Obsidian Pulse",
      "Velvet Terracotta",
      "Amber Terminal",
      "Kyoto Indigo",
      "Nordic Slate",
      "Jaipur Saffron",
    ]);
  });
});

describe("model: filtering, sorting, and CSRF header", () => {
  beforeEach(() => {
    state.allSessions = DUMMY_SESSIONS.map((s) => ({ ...s }));
    state.provider = "";
    state.project = "";
    state.q = "";
    state.quickChip = "all";
    state.sortBy = "updated_at";
    state.sortDir = "desc";
  });

  test("filters by quick chips (pinned, active, large)", () => {
    state.quickChip = "pinned";
    filterSessions();
    expect(state.sessions.map((s) => s.id)).toEqual(["11111111-1111-1111-1111-111111111111"]);

    state.quickChip = "active";
    filterSessions();
    expect(state.sessions.map((s) => s.id)).toEqual(["gem-uuid-1"]);

    state.quickChip = "large";
    filterSessions();
    expect(state.sessions.map((s) => s.id)).toEqual(["11111111-1111-1111-1111-111111111111"]);
  });

  test("sorts pinned sessions before active sessions", () => {
    filterSessions();
    sortSessions();
    expect(state.sessions[0].id).toBe("11111111-1111-1111-1111-111111111111");
  });

  test("apiFetch injects X-Requested-With: agent-ctl", async () => {
    let seenHeaders = null;
    globalThis.fetch = async (_url, opts) => { seenHeaders = opts.headers; return { ok: true }; };
    await apiFetch("/api/trash", { method: "DELETE" });
    expect(seenHeaders["X-Requested-With"]).toBe("agent-ctl");
  });
});

describe("view: regressions & UI rendering", () => {
  beforeEach(() => {
    localStorage.clear();
    globalThis.window.location.search = "";
    state.view = "sessions";
    state.allSessions = DUMMY_SESSIONS.map((s) => ({ ...s }));
    state.sessionStats = {
      total_count: 2,
      total_bytes: 208896,
      skills_count: 5,
      by_provider: { claude: { count: 1 }, gemini: { count: 1 } },
    };
    filterSessions();
    sortSessions();
  });

  test("initial load populates Skills count (never em-dash)", () => {
    renderStatsForView();
    expect(els.navSkillsCount.textContent).toBe("5");
    expect(els.navSessionsCount.textContent).toBe("2");
  });

  test("table escapes XSS and renders pins & tags", () => {
    renderTable({ onOpen() {}, onDelete() {}, onTogglePin() {} });
    expect(els.body.children).toHaveLength(2);
    const firstHtml = els.body.children[0].innerHTML;
    expect(firstHtml).notToContain("<script>");
    expect(firstHtml).toContain("&lt;script&gt;");
    expect(firstHtml).toContain("★");
    expect(firstHtml).toContain("tag-pill");
  });

  test("drawer renders newest messages & timeline first with branch, rename, tags, and export buttons", () => {
    renderSessionDrawer({
      ...DUMMY_SESSIONS[0],
      storage_paths: ["/home/u/.claude/a.jsonl"],
      capabilities: ["preview", "delete"],
      extra: { git_branch: "main" },
      messages: [
        { role: "user", text: "first msg" },
        { role: "assistant", text: "latest reply" },
      ],
      timeline: [
        { step: 1, kind: "user", name: "prompt", detail: "old" },
        { step: 2, kind: "tool", name: "bash", detail: "newest" },
      ],
    }, { onCompact() {}, onTogglePin() {}, onDelete() {}, onExport() {} });

    const msgsHtml = els.drawerMessages.innerHTML;
    expect(msgsHtml.indexOf("latest reply") < msgsHtml.indexOf("first msg")).toBe(true);
    const tlHtml = els.drawerTimeline.innerHTML;
    expect(tlHtml.indexOf("#2") < tlHtml.indexOf("#1")).toBe(true);
    expect(els.drawerMeta.innerHTML).toContain("main");
    expect(els.drawerTitle.classList.contains("editable")).toBe(true);
    expect(els.drawerMeta.innerHTML).notToContain("drawer-rename-input");
    expect(els.drawerMeta.innerHTML).toContain("drawer-tag-input");
    expect(els.drawerActions.children.some((b) => b.textContent === "↓ .json")).toBe(true);
    expect(els.drawerActions.children.some((b) => b.textContent === "Compact")).toBe(false);
  });

  test("Compact shows only when the provider can compact the session", () => {
    let compacted = null;
    renderSessionDrawer({
      ...DUMMY_SESSIONS[0],
      storage_paths: [],
      capabilities: ["preview", "delete", "compact"],
      messages: [],
      timeline: [],
    }, { onCompact(s) { compacted = s.id; }, onTogglePin() {}, onDelete() {}, onExport() {} });
    const btn = els.drawerActions.children.find((b) => b.textContent === "Compact");
    expect(Boolean(btn)).toBe(true);
    btn.onclick();
    expect(compacted).toBe(DUMMY_SESSIONS[0].id);

    // The CLI refuses a running session, so do not offer it.
    renderSessionDrawer({
      ...DUMMY_SESSIONS[0],
      status: "active",
      storage_paths: [],
      capabilities: ["preview", "delete", "compact"],
      messages: [],
      timeline: [],
    }, { onCompact() {}, onTogglePin() {}, onDelete() {}, onExport() {} });
    expect(els.drawerActions.children.some((b) => b.textContent === "Compact")).toBe(false);
  });

  test("plans grid & drawer render safely and link sessions", () => {
    state.plans = [
      { provider: "agy", scope: "agy-1", filename: "plan.md", title: "Agy Plan", session_id: "agy-1", size_bytes: 128, updated_at: "2026-12-06T00:00:00Z" },
    ];
    renderPlans(() => {}, () => {});
    expect(els.plansGrid.children).toHaveLength(1);
    expect(els.plansGrid.children[0].innerHTML).toContain("Agy Plan");

    renderPlanDrawer({
      provider: "agy",
      filename: "plan.md",
      title: "Agy Plan",
      session_id: "agy-1",
      size_bytes: 128,
      updated_at: "2026-12-06T00:00:00Z",
      content: "# Hello\n<script>alert(1)</script>",
    }, () => {});
    expect(els.drawerMessages.innerHTML).notToContain("<script>");
    expect(els.drawerActions.children.some((b) => b.textContent === "Open Linked Session")).toBe(true);
  });

  test("select-all syncs checked/indeterminate state on partial unselect", () => {
    state.selected.clear();
    state.sessions.forEach((s) => state.selected.add(`${s.provider}:${s.id}`));
    updateBulkBar();
    expect(els.selectAll.checked).toBe(true);
    expect(els.selectAll.indeterminate).toBe(false);

    state.selected.delete("gemini:gem-uuid-1");
    updateBulkBar();
    expect(els.selectAll.checked).toBe(false);
    expect(els.selectAll.indeterminate).toBe(true);
    expect(els.selectedCount.textContent).toBe("1 selected");

    state.selected.clear();
    updateBulkBar();
    expect(els.selectAll.checked).toBe(false);
    expect(els.selectAll.indeterminate).toBe(false);
    expect(els.bulkBar.hidden).toBe(true);
  });

  test("theme application updates data attributes & command palette filters", () => {
    applyTheme("bohemian", "light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("bohemian");
    expect(document.documentElement.getAttribute("data-mode")).toBe("light");
    renderCmdResults("Velvet", [
      { label: "Theme: Velvet Terracotta", kind: "theme", run() {} },
      { label: "View: Skills", kind: "view", run() {} },
    ]);
    expect(els.cmdResults.children).toHaveLength(1);
  });

  test("renderSessionDrawer preserves drawerMeta and inline title edit during preserveTab", () => {
    const sess = {
      id: "claude-edit-1",
      provider: "claude",
      title: "Original Title",
      project: "repo",
      project_path: "/tmp/repo",
      size_bytes: 1024,
      status: "active",
      capabilities: [],
      tags: [],
      storage_paths: ["/tmp/repo/s.jsonl"],
      resume_command: "claude --resume claude-edit-1",
      messages: [],
      timeline: [],
      plans: [],
    };
    renderSessionDrawer(sess, {});
    els.drawerTitle.onclick();
    expect(els.drawerTitle.hidden).toBe(true);
    expect(els.drawerTitleInput.hidden).toBe(false);
    els.drawerTitleInput.value = "Draft Title";

    const marker = document.createElement("input");
    els.drawerMeta.appendChild(marker);
    marker.focus();
    const beforeHtml = els.drawerMeta.innerHTML;

    renderSessionDrawer({ ...sess, title: "Server Title" }, {}, { preserveTab: true });
    expect(els.drawerTitleInput.hidden).toBe(false);
    expect(els.drawerTitleInput.value).toBe("Draft Title");
    expect(els.drawerMeta.innerHTML).toBe(beforeHtml);
    expect(document.activeElement).toBe(marker);
    els.drawerTitleInput.hidden = true;
    els.drawerTitle.hidden = false;
    document.activeElement = null;
  });
});

describe("controller ↔ model/view contract", () => {
  test("every API method the controller calls exists in the model", async () => {
    const { readFile } = await import("node:fs/promises");
    const model = await import("../../modules/agent_session_manager/static/model.js");
    const src = await readFile(new URL("../../modules/agent_session_manager/static/index.js", import.meta.url), "utf-8");
    const calls = [...src.matchAll(/\b(SessionAPI|TrashAPI|LiveAPI)\.(\w+)/g)];
    expect(calls.length > 10).toBeTruthy();
    const missing = calls.filter(([, api, fn]) => typeof model[api]?.[fn] !== "function").map(([m]) => m);
    expect(missing).toEqual([]);
  });
});

await runHoot();
