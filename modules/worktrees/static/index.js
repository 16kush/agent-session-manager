/** Git Worktrees frontend module (kit-migrated). */

import { confirmAndRun } from "../../../core/static/js/kit/actions.js";
import { apiGet, apiPost } from "../../../core/static/js/kit/api.js";
import { html, on, raw } from "../../../core/static/js/kit/html.js";
import { createListState } from "../../../core/static/js/kit/list-state.js";
import { defineModule } from "../../../core/static/js/kit/module.js";
import { sortTh } from "../../../core/static/js/kit/sort.js";
import { mountListView } from "../../../core/static/js/kit/table.js";
import { SEARCH_SVG } from "../../../core/static/js/ui.js";
import { withBusyButton } from "../../../core/static/js/utils.js";

const WT_FILTERS = [["all", "All"], ["linked", "Linked"], ["dirty", "Dirty"]];

async function copyPath(shell, path) {
  try { await navigator.clipboard.writeText(path); shell.showToast(`Copied ${path}`); } catch { shell.showToast(path); }
}

function openWorktreeDrawer(w, shell) {
  shell.drawer.open({
    badge: w.repo,
    title: w.branch || "(detached)",
    meta: `HEAD ${w.head || "—"} · ${w.is_main ? "Main" : "Linked"} · ${w.dirty_count || 0} dirty`,
    actions: `<button type="button" class="btn btn-secondary btn-sm" id="wt-drawer-copy">Copy Path</button>`,
    body: html`<div class="odoo-stack">
      <div class="odoo-cli-card">
        <div class="odoo-cli-head"><span class="odoo-field-label">Worktree Path</span></div>
        <pre class="odoo-cli-pre">${w.path}</pre>
      </div>
      <div class="muted mono" style="font-size:12px;">Locked: ${w.locked ? "yes" : "no"} · Prunable: ${w.prunable ? "yes" : "no"}</div>
    </div>`,
  });
  shell.els.drawerActions.querySelector("#wt-drawer-copy")?.addEventListener("click", () => copyPath(shell, w.path), { signal: shell.signal });
}

export const { mount, onEvent, unmount } = defineModule({
  id: "worktrees",
  load: (ctx) => apiGet(ctx.shell, "/api/worktrees"),
  render(ctx) {
    const { root, shell } = ctx;
    let pathTouched = false;
    let repoFilter = "all";
    const worktrees = () => ctx.data?.worktrees || [];
    const repos = () => ctx.data?.repos || [];
    shell.setTabBadge("worktrees", worktrees().length);

    root.innerHTML = html`
      <div class="module-shell">
        <div class="controls">
          <select id="wt-repo" class="select-input" aria-label="Repository">
            ${raw(repos().map((r) => html`<option value="${r.name}">${r.name}</option>`).join(""))}
          </select>
          <input id="wt-branch" class="search-input" type="text" placeholder="Branch name..." />
          <input id="wt-path" class="search-input" type="text" placeholder="Target dir (relative to workspace)..." />
          <label class="check-label"><input id="wt-new-branch" type="checkbox" /> New branch</label>
          <input id="wt-base" class="search-input" type="text" placeholder="Base ref (optional)" style="max-width:160px" />
          <button id="wt-add-btn" type="button" class="btn btn-sm">Add Worktree</button>
        </div>
        <div class="controls">
          <div id="wt-chip-group"></div>
          <select id="wt-filter-repo" class="select-input" aria-label="Filter by repository">
            <option value="all">All Repos</option>
            ${raw(repos().map((r) => html`<option value="${r.name}">${r.name} (${r.worktree_count})</option>`).join(""))}
          </select>
          <div class="search-wrap">${raw(SEARCH_SVG)}<input id="wt-search" class="search-input" type="search" placeholder="Filter repo, branch, path..." /></div>
          <button id="wt-refresh" type="button" class="btn btn-secondary btn-sm">Refresh</button>
        </div>
        <div class="table-card"><table>
          <thead><tr>${raw(sortTh("Repo", "repo"))}${raw(sortTh("Branch", "branch"))}${raw(sortTh("HEAD", "head"))}${raw(sortTh("State", "state", {}, { first: "desc" }))}${raw(sortTh("Path", "path"))}<th>Actions</th></tr></thead>
          <tbody id="wt-body"></tbody>
        </table></div>
        <div id="wt-pagination"></div>
      </div>`;

    const listState = createListState(shell, "worktrees", { chip: "all", pageSize: 10 });
    const { render } = mountListView(root, shell, {
      chipsEl: root.querySelector("#wt-chip-group"),
      chips: WT_FILTERS,
      searchEl: root.querySelector("#wt-search"),
      tbodyEl: root.querySelector("#wt-body"),
      paginationEl: root.querySelector("#wt-pagination"),
      listState,
      getRows: () => (repoFilter === "all" ? worktrees() : worktrees().filter((w) => w.repo === repoFilter)),
      emptyColspan: 6,
      emptyText: "No worktrees found.",
      // State: dirty first, then linked before main.
      sortKeys: { repo: "repo", branch: "branch", head: "head", path: "path", state: (w) => (w.dirty_count || 0) * 2 + (w.is_main ? 0 : 1) },
      filterOpts: {
        searchFields: ["repo", "branch", "path"],
        chipFilter: (w, chip) => (chip === "linked" ? !w.is_main : chip === "dirty" ? (w.dirty_count || 0) > 0 : true),
      },
      getStats: () => [
        ["all", worktrees().length, "worktrees"],
        ["linked", worktrees().filter((w) => !w.is_main).length, "linked"],
        ["dirty", worktrees().filter((w) => (w.dirty_count || 0) > 0).length, "dirty"],
        [null, repos().length, "repos"],
      ],
      rowFn: (w) => {
        const badges = [
          w.is_main ? '<span class="badge status-idle">main</span>' : '<span class="badge status-active">linked</span>',
          w.dirty_count > 0 ? html`<span class="badge status-active">${w.dirty_count} dirty</span>` : "",
          w.prunable ? '<span class="badge status-active">prunable</span>' : "",
          w.locked ? '<span class="badge">locked</span>' : "",
        ].filter(Boolean).join(" ");
        const actions = [
          html`<button type="button" class="btn btn-secondary btn-sm wt-copy-btn" data-path="${w.path}">Copy Path</button>`,
          !w.is_main ? html`<button type="button" class="btn btn-danger btn-sm wt-remove-btn" data-path="${w.path}">Remove</button>` : "",
          w.prunable ? html`<button type="button" class="btn btn-secondary btn-sm wt-prune-btn" data-repo="${w.repo}">Prune</button>` : "",
        ].filter(Boolean).join(" ");
        return html`<tr>
          <td class="mono"><strong>${w.repo}</strong></td>
          <td class="mono"><span class="truncate" style="max-width:220px" title="${w.branch}">${w.branch}</span></td>
          <td class="mono">${w.head || "—"}</td>
          <td>${raw(badges)}</td>
          <td><button type="button" class="preview-btn mono truncate wt-preview-btn" data-path="${w.path}" style="max-width:300px" title="Click to preview">${w.path}</button></td>
          <td class="actions-cell">${raw(actions)}</td>
        </tr>`;
      },
    });

    const suggestPath = () => {
      if (pathTouched) return;
      const repo = root.querySelector("#wt-repo")?.value || "";
      const branch = (root.querySelector("#wt-branch")?.value || "").trim().replace(/[^A-Za-z0-9._-]+/g, "-");
      const pathInp = root.querySelector("#wt-path");
      if (pathInp && repo && branch) pathInp.value = `${repo}-${branch}`;
    };
    root.querySelector("#wt-repo")?.addEventListener("change", suggestPath, { signal: shell.signal });
    root.querySelector("#wt-branch")?.addEventListener("input", suggestPath, { signal: shell.signal });
    root.querySelector("#wt-path")?.addEventListener("input", () => { pathTouched = true; }, { signal: shell.signal });
    root.querySelector("#wt-filter-repo")?.addEventListener("change", (e) => { repoFilter = e.target.value || "all"; render(); }, { signal: shell.signal });

    const addBtn = root.querySelector("#wt-add-btn");
    addBtn?.addEventListener("click", () => confirmAndRun(shell, {
      button: addBtn,
      busyLabel: "Adding…",
      run: () => apiPost(shell, "/api/worktrees/add", {
        repo: root.querySelector("#wt-repo")?.value || "",
        branch: root.querySelector("#wt-branch")?.value || "",
        path: root.querySelector("#wt-path")?.value || "",
        create_branch: Boolean(root.querySelector("#wt-new-branch")?.checked),
        base_ref: root.querySelector("#wt-base")?.value || "",
      }),
      ok: (res) => `Added worktree ${res.branch}`,
      after: async () => { ctx.data = await apiGet(shell, "/api/worktrees"); ctx.tab && render(); },
    }), { signal: shell.signal });

    const refreshBtn = root.querySelector("#wt-refresh");
    refreshBtn?.addEventListener("click", () => withBusyButton(refreshBtn, "Refreshing…", async () => { ctx.data = await apiGet(shell, "/api/worktrees"); render(); }), { signal: shell.signal });

    const findWt = (el) => worktrees().find((w) => w.path === el.dataset.path);
    on(root, "click", ".wt-preview-btn", (_e, btn) => { const w = findWt(btn); if (w) openWorktreeDrawer(w, shell); }, shell.signal);
    on(root, "click", ".wt-copy-btn", (_e, btn) => copyPath(shell, btn.dataset.path), shell.signal);
    on(root, "click", ".wt-remove-btn", (_e, btn) => {
      const w = findWt(btn);
      if (!w) return;
      const force = w.dirty_count > 0;
      confirmAndRun(shell, {
        title: "Remove worktree?",
        message: `${force ? "Worktree has uncommitted changes (will use --force).\n" : ""}Path: ${w.path}`,
        confirmLabel: force ? "Force Remove" : "Remove",
        run: () => apiPost(shell, "/api/worktrees/remove", { repo: w.repo, path: w.path, force }),
        ok: `Removed ${w.branch}`,
        after: async () => { ctx.data = await apiGet(shell, "/api/worktrees"); render(); },
      });
    }, shell.signal);
    on(root, "click", ".wt-prune-btn", (_e, btn) => confirmAndRun(shell, {
      run: () => apiPost(shell, "/api/worktrees/prune", { repo: btn.dataset.repo }),
      ok: `Pruned stale worktrees in ${btn.dataset.repo}`,
      after: async () => { ctx.data = await apiGet(shell, "/api/worktrees"); render(); },
    }), shell.signal);
  },
});
