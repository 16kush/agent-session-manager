/** Git Manager frontend module: mounts into Agent Session Manager shell. */

import { SEARCH_SVG, bindSearchInput, paginateList, renderChipGroup, renderPaginationBar, setInteractiveStats, syncChipGroup } from "../../../core/static/js/ui.js";
import { bindSortHeaders, sortRows, sortTh, syncSortHeaders } from "../../../core/static/js/kit/sort.js";
import { escapeHtml, withBusyButton } from "../../../core/static/js/utils.js";

const JOB_STORAGE_KEY = "asm:git:selectedJobId";
let pollTimer = null;
let jobs = [];
let selectedJobId = null;
const prevStatuses = new Map();
let repos = [];
let gitFilter = "all";
let searchQuery = "";
let page = 1;
let pageSize = 10;
let repoSort = { sortBy: "", sortDir: "asc" };
const REPO_SORT_KEYS = {
  name: "name",
  branch: "branch",
  state: (r) => Boolean(r.dirty),
  sync: (r) => (r.has_upstream ? (r.ahead || 0) + (r.behind || 0) : null),
  stashes: "stashes",
  gone: (r) => r.gone_count || 0,
};
let mountedRoot = null;
let mountedShell = null;
const selected = new Set();

const GIT_FILTERS = [
  ["all", "All"],
  ["dirty", "Dirty"],
  ["gone", "Gone"],
];

function stopPoll() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
}

function getSelectedJob() {
  if (!jobs.length) return null;
  const saved = selectedJobId || localStorage.getItem(JOB_STORAGE_KEY);
  if (saved) {
    const found = jobs.find((j) => j.job_id === saved);
    if (found) return found;
  }
  return jobs.find((j) => j.status === "running") || jobs[jobs.length - 1];
}

function setSelectedJobId(jobId) {
  selectedJobId = jobId || null;
  if (selectedJobId) localStorage.setItem(JOB_STORAGE_KEY, selectedJobId);
  else localStorage.removeItem(JOB_STORAGE_KEY);
}

function jobDotClass(job) {
  if (job.status === "done" && job.ok === false) return "failed";
  return job.status || "done";
}

function jobStatusText(job) {
  if (job.status === "running") return "RUNNING...";
  if (job.status === "queued") return "QUEUED";
  if (job.status === "done") return job.ok ? "OK" : `FAILED (${job.returncode ?? "?"})`;
  return `${(job.status || "done").toUpperCase()}${job.returncode != null ? ` (${job.returncode})` : ""}`;
}

function renderJobs(root, shell) {
  const outWrap = root?.querySelector("#git-output-wrap");
  if (!outWrap) return;
  if (!jobs.length) {
    outWrap.hidden = true;
    return;
  }
  outWrap.hidden = false;

  const active = getSelectedJob();
  if (active) setSelectedJobId(active.job_id);

  const tabsEl = root.querySelector("#git-output-tabs");
  if (tabsEl) {
    tabsEl.innerHTML = jobs.map((j) => {
      const isSel = active && j.job_id === active.job_id;
      const canCancelQueued = j.status === "queued";
      const canClose = j.status !== "running" && j.status !== "queued";
      const xTitle = canCancelQueued ? "Cancel queued command" : "Close tab";
      const xHtml = (canCancelQueued || canClose)
        ? `<button type="button" class="git-job-tab-x" data-x-job="${escapeHtml(j.job_id)}" data-x-mode="${canCancelQueued ? "cancel" : "close"}" title="${xTitle}" aria-label="${xTitle}">×</button>`
        : "";
      return `
        <div class="git-job-tab${isSel ? " active" : ""}" data-job-tab="${escapeHtml(j.job_id)}" role="tab" aria-selected="${isSel}">
          <span class="git-job-dot ${escapeHtml(jobDotClass(j))}"></span>
          <span class="mono">${escapeHtml(j.label || j.command)}</span>
          ${xHtml}
        </div>
      `;
    }).join("");

    tabsEl.querySelectorAll("[data-job-tab]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-x-job]")) return;
        setSelectedJobId(el.dataset.jobTab);
        renderJobs(root, shell);
      });
    });
    tabsEl.querySelectorAll("[data-x-job]").forEach((btn) => {
      btn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const jid = btn.dataset.xJob;
        if (btn.dataset.xMode === "cancel") {
          await shell.postJson(`/api/git/jobs/${encodeURIComponent(jid)}/cancel`, {});
          shell.showToast("Cancelled queued git command");
        } else {
          await shell.apiJson(`/api/git/jobs/${encodeURIComponent(jid)}`, { method: "DELETE" });
          if (selectedJobId === jid) setSelectedJobId(null);
        }
        await loadJobs(root, shell);
      });
    });
  }

  const outCmd = root.querySelector("#git-output-cmd");
  const outStatus = root.querySelector("#git-output-status");
  const outPre = root.querySelector("#git-output");
  const cancelBtn = root.querySelector("#git-cancel-btn");
  if (!active) return;

  if (outCmd) outCmd.textContent = active.command || active.label || "";
  if (outStatus) outStatus.textContent = jobStatusText(active);
  if (cancelBtn) {
    const cancellable = active.status === "running" || active.status === "queued";
    cancelBtn.hidden = !cancellable;
    cancelBtn.textContent = active.status === "queued" ? "Cancel Queue" : "Stop";
  }
  if (outPre) {
    const nextText = active.output || "";
    if (outPre.textContent !== nextText) {
      outPre.textContent = nextText;
      if (active.status === "running") outPre.scrollTop = outPre.scrollHeight;
    }
  }
}

async function loadJobs(root, shell) {
  const res = await shell.apiJson("/api/git/jobs");
  if (!res.ok) return;
  const nextJobs = res.data.jobs || [];
  let newlyFinished = false;
  for (const j of nextJobs) {
    const prev = prevStatuses.get(j.job_id);
    if ((prev === "running" || prev === "queued") && j.status !== "running" && j.status !== "queued") {
      newlyFinished = true;
      const msg = j.status === "done"
        ? (j.ok ? `git ${j.label || ""} completed` : `git ${j.label || ""} failed`)
        : `git ${j.label || ""}: ${j.status}`;
      shell.showToast(msg.trim());
    }
    prevStatuses.set(j.job_id, j.status);
  }
  jobs = nextJobs;
  renderJobs(root, shell);
  if (newlyFinished) await refreshRepos(root, shell);
  if (res.data.has_active) {
    if (!pollTimer) {
      pollTimer = setInterval(() => {
        if (mountedRoot && mountedShell) loadJobs(mountedRoot, mountedShell);
      }, 800);
    }
  } else {
    stopPoll();
  }
}

function visibleRepos() {
  const needle = searchQuery.trim().toLowerCase();
  return repos.filter((r) => {
    if (gitFilter === "dirty" && !r.dirty) return false;
    if (gitFilter === "gone" && (r.gone_count || 0) === 0) return false;
    if (needle) {
      return (
        (r.name || "").toLowerCase().includes(needle) ||
        (r.branch || "").toLowerCase().includes(needle)
      );
    }
    return true;
  });
}

function setGitFilter(mode, root, shell) {
  gitFilter = mode || "all";
  syncChipGroup(root.querySelector("#git-chip-group"), gitFilter);
  renderRepos(root, shell);
}

function renderRepos(root, shell) {
  shell.setTabBadge("git", repos.length);
  const dirtyCount = repos.filter((r) => r.dirty).length;
  const goneCount = repos.reduce((n, r) => n + (r.gone_count || 0), 0);
  setInteractiveStats(
    shell,
    [
      ["all", repos.length, "repos"],
      ["dirty", dirtyCount, "dirty"],
      ["gone", goneCount, "gone"],
    ],
    gitFilter,
    (mode) => setGitFilter(gitFilter === mode && mode !== "all" ? "all" : mode, root, shell)
  );

  const hasOdoo = repos.some((r) => r.name === "odoo");
  const hasEnt = repos.some((r) => r.name === "enterprise");
  const odooWrap = root.querySelector("#git-odoo-wrap");
  const entWrap = root.querySelector("#git-ent-wrap");
  if (odooWrap) odooWrap.hidden = !hasOdoo;
  if (entWrap) entWrap.hidden = !hasEnt;
  const createLabel = root.querySelector("#git-create-label");
  if (createLabel) createLabel.hidden = !hasOdoo && !hasEnt;

  const branchList = root.querySelector("#git-branch-list");
  if (branchList) {
    const branches = Array.from(new Set(repos.map((r) => r.branch).filter((b) => b && b !== "(detached)")));
    branchList.innerHTML = branches.map((b) => `<option value="${escapeHtml(b)}"></option>`).join("");
  }

  const rows = sortRows(visibleRepos(), repoSort, REPO_SORT_KEYS);
  syncSortHeaders(root.querySelector("#git-repos-table"), repoSort);
  const pg = paginateList(rows, page, pageSize);
  page = pg.page;
  renderPaginationBar(
    root.querySelector("#git-pagination"),
    { total: rows.length, start: pg.start, end: pg.end, page: pg.page, totalPages: pg.totalPages, pageSize },
    {
      onPage: (next) => { page = next; renderRepos(root, shell); },
      onPageSize: (sz) => { pageSize = sz; page = 1; renderRepos(root, shell); },
    }
  );

  const body = root.querySelector("#git-repos-body");
  if (!body) return;
  body.innerHTML = "";
  if (pg.pageRows.length === 0) {
    const emptyMsg = repos.length === 0 ? "No git repositories found in workspace." : "No repositories match the current filter.";
    body.innerHTML = `<tr><td colspan="7" class="empty">${emptyMsg}</td></tr>`;
    syncSelectAll(root);
    return;
  }

  for (const r of pg.pageRows) {
    const syncText = r.has_upstream ? `↑${r.ahead} ↓${r.behind}` : "no upstream";
    const stateBadge = r.dirty
      ? `<span class="badge status-active">dirty</span>`
      : `<span class="badge status-idle">clean</span>`;
    const goneHtml = r.gone_count > 0
      ? `<span class="badge status-active">${r.gone_count}</span>`
      : `<span class="muted">0</span>`;
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="col-check"><input type="checkbox" class="git-row-check" ${selected.has(r.name) ? "checked" : ""} /></td>
      <td class="mono"><strong>${escapeHtml(r.name)}</strong></td>
      <td class="mono">${escapeHtml(r.branch)}</td>
      <td>${stateBadge}</td>
      <td class="mono">${escapeHtml(syncText)}</td>
      <td class="mono">${r.stashes}</td>
      <td class="mono">${goneHtml}</td>
    `;
    tr.querySelector(".git-row-check")?.addEventListener("change", (ev) => {
      if (ev.target.checked) selected.add(r.name);
      else selected.delete(r.name);
      syncSelectAll(root);
    });
    body.appendChild(tr);
  }
  syncSelectAll(root);
}

function syncSelectAll(root) {
  const selectAll = root.querySelector("#git-select-all");
  if (!selectAll) return;
  const rows = visibleRepos();
  const total = rows.length;
  const sel = rows.filter((r) => selected.has(r.name)).length;
  selectAll.checked = total > 0 && sel === total;
  selectAll.indeterminate = sel > 0 && sel < total;
}

async function refreshRepos(root, shell) {
  const res = await shell.apiJson("/api/git/repos");
  if (!res.ok) return;
  repos = res.data.repos || [];
  renderRepos(root, shell);
}

async function runAction(root, shell, btn, command, extra = {}) {
  const dryRun = Boolean(root.querySelector("#git-dry-run")?.checked);
  if ((command === "cleanup" || command === "all") && !dryRun) {
    const ok = await shell.askConfirm(
      `Run git-helper.sh ${command}?`,
      "This will delete local branches whose upstream is [gone] across the selected repos.",
      `Run ${command}`
    );
    if (!ok) return;
  }
  const repoNames = Array.from(selected);
  if (command === "status" && !dryRun && repoNames.length === 0) {
    await refreshRepos(root, shell);
    shell.showToast("Refreshed git repo status");
    return;
  }

  await withBusyButton(btn, "Starting...", async () => {
    const r = await shell.postJson("/api/git/run", {
      command,
      repos: repoNames,
      dry_run: dryRun,
      assume_yes: command === "cleanup" || command === "all",
      ...extra,
    });
    if (!r.ok) {
      const outWrap = root.querySelector("#git-output-wrap");
      const outCmd = root.querySelector("#git-output-cmd");
      const outStatus = root.querySelector("#git-output-status");
      const outPre = root.querySelector("#git-output");
      if (outWrap) outWrap.hidden = false;
      if (outCmd) outCmd.textContent = command;
      if (outStatus) outStatus.textContent = "FAILED";
      if (outPre) outPre.textContent = r.data.detail || "Command failed";
      shell.showToast(r.data.detail || "Git command failed");
      return;
    }

    setSelectedJobId(r.data.job_id);
    prevStatuses.set(r.data.job_id, r.data.status);
    if (r.data.status === "queued") {
      shell.showToast(`Queued git ${command} (waiting for current command)`);
    }
    await loadJobs(root, shell);
  });
}

export async function mount(root, shell) {
  mountedRoot = root;
  mountedShell = shell;
  root.innerHTML = `
    <section class="extra-view">
      <div class="view-head">
        <h2>Workspace Git Manager <span class="mono muted" style="font-size:12px;font-weight:400;">(git-helper.sh)</span></h2>
        <label class="check-label"><input type="checkbox" id="git-dry-run" /> Dry run (-n)</label>
      </div>
      <div class="git-toolbar">
        <button class="btn btn-secondary btn-sm git-cmd-btn" data-gcmd="status" type="button">Refresh Status</button>
        <button class="btn btn-secondary btn-sm git-cmd-btn" data-gcmd="fetch" type="button">Fetch</button>
        <button class="btn btn-secondary btn-sm git-cmd-btn" data-gcmd="pull" type="button">Pull (FF)</button>
        <button class="btn btn-secondary btn-sm git-cmd-btn" data-gcmd="cleanup" type="button">Cleanup Gone</button>
        <button class="btn btn-secondary btn-sm git-cmd-btn" data-gcmd="rebase" type="button">Rebase</button>
        <button class="btn btn-secondary btn-sm git-cmd-btn" data-gcmd="gc" type="button">GC</button>
        <button class="btn btn-primary btn-sm git-cmd-btn" data-gcmd="all" type="button">Run All</button>
      </div>
      <div class="git-checkout-wrap">
        <div class="git-checkout-bar">
          <input id="git-checkout-branch" type="text" list="git-branch-list" placeholder="Switch or create branch (e.g. master-fix-foo)..." />
          <datalist id="git-branch-list"></datalist>
          <button id="git-opts-toggle" class="btn btn-secondary btn-sm" type="button" aria-expanded="false">Options ▾</button>
          <button id="git-checkout-btn" class="btn btn-primary btn-sm" type="button">Checkout</button>
        </div>
        <div id="git-checkout-opts" class="git-checkout-opts" hidden>
          <label class="git-opt-field">
            <span class="muted">Base version:</span>
            <input id="git-checkout-version" type="text" placeholder="auto (or 19.0, saas-19.4, master)" />
          </label>
          <span class="muted" id="git-create-label">Create if missing:</span>
          <label id="git-odoo-wrap" class="check-label" hidden><input type="checkbox" id="git-checkout-odoo" /> odoo</label>
          <label id="git-ent-wrap" class="check-label" hidden><input type="checkbox" id="git-checkout-enterprise" /> enterprise</label>
        </div>
      </div>
      <div class="controls" style="margin-top:10px;margin-bottom:8px;">
        <div id="git-chip-group"></div>
        <div class="search-wrap">
          ${SEARCH_SVG}
          <input id="git-search" class="search-input" type="search" placeholder="Filter repo or branch..." value="${escapeHtml(searchQuery)}" />
        </div>
      </div>
      <div class="table-wrap">
        <table id="git-repos-table">
          <thead>
            <tr>
              <th class="col-check"><input type="checkbox" id="git-select-all" /></th>
              ${sortTh("Repo", "name", repoSort)}
              ${sortTh("Branch", "branch", repoSort)}
              ${sortTh("State", "state", repoSort, { first: "desc" })}
              ${sortTh("Sync", "sync", repoSort, { first: "desc" })}
              ${sortTh("Stash", "stashes", repoSort, { first: "desc" })}
              ${sortTh("Gone", "gone", repoSort, { first: "desc" })}
            </tr>
          </thead>
          <tbody id="git-repos-body"></tbody>
        </table>
      </div>
      <div id="git-pagination"></div>
      <div id="git-output-wrap" class="git-output-wrap" hidden>
        <div id="git-output-tabs" class="git-output-tabs" role="tablist"></div>
        <div class="git-output-head mono">
          <span id="git-output-cmd"></span>
          <span style="display:flex;align-items:center;gap:8px;">
            <span id="git-output-status"></span>
            <button id="git-cancel-btn" class="btn btn-danger btn-xs" type="button" hidden>Stop</button>
          </span>
        </div>
        <pre id="git-output" class="git-output mono"></pre>
      </div>
    </section>
  `;

  root.querySelectorAll(".git-cmd-btn").forEach((btn) => {
    btn.addEventListener("click", () => runAction(root, shell, btn, btn.dataset.gcmd));
  });
  root.querySelector("#git-opts-toggle")?.addEventListener("click", (ev) => {
    const panel = root.querySelector("#git-checkout-opts");
    if (!panel) return;
    panel.hidden = !panel.hidden;
    ev.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
    ev.currentTarget.textContent = panel.hidden ? "Options ▾" : "Options ▴";
  });
  root.querySelector("#git-checkout-btn")?.addEventListener("click", () => {
    const branch = root.querySelector("#git-checkout-branch")?.value.trim() || "";
    if (!branch) { shell.showToast("Enter a branch name"); return; }
    runAction(root, shell, root.querySelector("#git-checkout-btn"), "checkout", {
      branch,
      version: root.querySelector("#git-checkout-version")?.value.trim() || "",
      create_odoo: Boolean(root.querySelector("#git-checkout-odoo")?.checked),
      create_enterprise: Boolean(root.querySelector("#git-checkout-enterprise")?.checked),
    });
  });
  renderChipGroup(root.querySelector("#git-chip-group"), GIT_FILTERS, gitFilter, (mode) => {
    gitFilter = mode;
    renderRepos(root, shell);
  });
  bindSearchInput(root.querySelector("#git-search"), (val) => {
    searchQuery = val;
    renderRepos(root, shell);
  });
  bindSortHeaders(root.querySelector("#git-repos-table"), () => repoSort, (next) => {
    repoSort = next;
    page = 1;
    renderRepos(root, shell);
  });
  root.querySelector("#git-select-all")?.addEventListener("change", (ev) => {
    const rows = visibleRepos();
    if (ev.target.checked) rows.forEach((r) => selected.add(r.name));
    else rows.forEach((r) => selected.delete(r.name));
    renderRepos(root, shell);
  });
  root.querySelector("#git-cancel-btn")?.addEventListener("click", async () => {
    const active = getSelectedJob();
    if (!active) return;
    await shell.postJson(`/api/git/jobs/${encodeURIComponent(active.job_id)}/cancel`, {});
    shell.showToast(active.status === "queued" ? "Cancelled queued git command" : "Stopping git-helper job...");
    await loadJobs(root, shell);
  });

  await Promise.all([refreshRepos(root, shell), loadJobs(root, shell)]);
}

export async function onEvent() {
  if (!mountedRoot || !mountedShell || pollTimer) return;
  await refreshRepos(mountedRoot, mountedShell);
}

export function unmount() {
  stopPoll();
  mountedRoot = null;
  mountedShell = null;
}
