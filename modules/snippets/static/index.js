/** Prompt & Command Snippets frontend module (kit-migrated). */

import { confirmAndRun } from "../../../core/static/js/kit/actions.js";
import { apiGet, apiMutate } from "../../../core/static/js/kit/api.js";
import { html, on, raw } from "../../../core/static/js/kit/html.js";
import { createListState } from "../../../core/static/js/kit/list-state.js";
import { defineModule } from "../../../core/static/js/kit/module.js";
import { sortTh } from "../../../core/static/js/kit/sort.js";
import { mountListView } from "../../../core/static/js/kit/table.js";
import { SEARCH_SVG } from "../../../core/static/js/ui.js";

const CATEGORIES = [["all", "All"], ["odoo", "Odoo"], ["git", "Git"], ["sql", "SQL"], ["prompt", "Prompt"], ["shell", "Shell"]];

async function copyText(shell, text, label = "Copied to clipboard") {
  try { await navigator.clipboard.writeText(text); shell.showToast(label); } catch { shell.showToast(text); }
}

function openVarDrawer(shell, snippet) {
  shell.drawer.open({
    badge: snippet.category,
    title: `Fill Variables: ${snippet.title}`,
    meta: `${snippet.vars.length} placeholder(s)`,
    body: html`<div class="drawer-form">
      ${raw(snippet.vars.map((v) => html`<label class="form-field"><span class="mono">{{${v}}}</span><input type="text" class="search-input snip-var-input" data-var="${v}" placeholder="${v}" /></label>`).join(""))}
      <label class="form-field"><span>Preview</span><pre id="snip-var-preview" class="git-output">${snippet.body}</pre></label>
      <div class="controls"><button id="snip-var-copy" type="button" class="btn btn-sm">Copy Rendered</button></div>
    </div>`,
  });
  const body = shell.els.drawerBody;
  const renderPreview = () => {
    let out = snippet.body;
    body.querySelectorAll(".snip-var-input").forEach((inp) => {
      const val = inp.value || `{{${inp.dataset.var}}}`;
      const re = new RegExp(`\\{\\{\\s*${inp.dataset.var.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\}\\}`, "g");
      out = out.replace(re, () => val);
    });
    const pre = body.querySelector("#snip-var-preview");
    if (pre) pre.textContent = out;
    return out;
  };
  on(body, "input", ".snip-var-input", renderPreview, shell.signal);
  body.querySelector("#snip-var-copy")?.addEventListener("click", async () => {
    await copyText(shell, renderPreview(), `Copied "${snippet.title}"`);
    shell.drawer.close();
  }, { signal: shell.signal });
  body.querySelector(".snip-var-input")?.focus();
}

function openEditDrawer(ctx, refresh, existing = null) {
  const { shell } = ctx;
  shell.drawer.open({
    badge: existing ? "edit" : "new",
    title: existing ? `Edit: ${existing.title}` : "New Snippet",
    meta: "Supports {{variable}} placeholders",
    body: html`<div class="drawer-form">
      <label class="form-field"><span>Title</span><input id="snip-f-title" type="text" class="search-input" value="${existing?.title || ""}" placeholder="e.g. Run Odoo test tag" /></label>
      <label class="form-field"><span>Category</span><select id="snip-f-cat" class="select-input">
        ${raw(CATEGORIES.filter(([id]) => id !== "all").map(([id, label]) => html`<option value="${id}" ${raw((existing?.category || "shell") === id ? "selected" : "")}>${label}</option>`).join(""))}
      </select></label>
      <label class="form-field"><span>Tags (comma separated)</span><input id="snip-f-tags" type="text" class="search-input" value="${(existing?.tags || []).join(", ")}" placeholder="odoo, test, debug" /></label>
      <label class="form-field"><span>Body</span><textarea id="snip-f-body" class="search-input mono" rows="8" placeholder="./odoo-bin -d {{db}} --test-tags {{tag}}">${existing?.body || ""}</textarea></label>
      <div class="controls"><button id="snip-f-save" type="button" class="btn btn-sm">Save Snippet</button></div>
    </div>`,
  });
  const body = shell.els.drawerBody;
  const saveBtn = body.querySelector("#snip-f-save");
  saveBtn?.addEventListener("click", () => confirmAndRun(shell, {
    button: saveBtn,
    busyLabel: "Saving…",
    run: () => apiMutate(shell, existing ? "PUT" : "POST", existing ? `/api/snippets/${encodeURIComponent(existing.id)}` : "/api/snippets", {
      title: body.querySelector("#snip-f-title")?.value || "",
      category: body.querySelector("#snip-f-cat")?.value || "shell",
      tags: (body.querySelector("#snip-f-tags")?.value || "").split(",").map((s) => s.trim()).filter(Boolean),
      body: body.querySelector("#snip-f-body")?.value || "",
    }),
    ok: existing ? "Snippet updated" : "Snippet created",
    after: async () => { shell.drawer.close(); ctx.data = await apiGet(shell, "/api/snippets"); refresh(); },
  }), { signal: shell.signal });
  body.querySelector("#snip-f-title")?.focus();
}

export const { mount, onEvent, unmount } = defineModule({
  id: "snippets",
  load: (ctx) => apiGet(ctx.shell, "/api/snippets"),
  render(ctx) {
    const { root, shell } = ctx;
    const snippets = () => ctx.data?.snippets || [];
    shell.setTabBadge("snippets", snippets().length);
    shell.registerCmdActions(snippets().slice(0, 12).map((s) => ({
      label: `Snippet: ${s.title}`,
      kind: s.category,
      run: () => (s.vars?.length ? openVarDrawer(shell, s) : copyText(shell, s.body, `Copied "${s.title}"`)),
    })));
    root.innerHTML = html`
      <div class="module-shell">
        <div class="controls">
          <div id="snip-cat-group"></div>
          <div class="search-wrap">${raw(SEARCH_SVG)}<input id="snip-search" class="search-input" type="search" placeholder="Filter title, body, tags..." /></div>
          <button id="snip-new-btn" type="button" class="btn btn-sm">+ New Snippet</button>
        </div>
        <div class="table-card"><table>
          <thead><tr>${raw(sortTh("Title", "title"))}${raw(sortTh("Category", "category"))}${raw(sortTh("Tags", "tags"))}<th>Snippet</th><th>Actions</th></tr></thead>
          <tbody id="snip-body"></tbody>
        </table></div>
        <div id="snip-pagination"></div>
      </div>`;

    const listState = createListState(shell, "snippets", { chip: "all", pageSize: 10 });
    const { render } = mountListView(root, shell, {
      chipsEl: root.querySelector("#snip-cat-group"),
      chips: CATEGORIES,
      searchEl: root.querySelector("#snip-search"),
      tbodyEl: root.querySelector("#snip-body"),
      paginationEl: root.querySelector("#snip-pagination"),
      listState,
      getRows: snippets,
      emptyColspan: 5,
      emptyText: "No snippets match the current filters.",
      sortKeys: { title: "title", category: "category", tags: (s) => (s.tags || []).join(", ") },
      filterOpts: {
        searchFields: ["title", "body", (s) => (s.tags || []).join(" ")],
        chipFilter: (s, chip) => chip === "all" || s.category === chip,
      },
      getStats: (rows) => [
        ["all", rows.length, "snippets"],
        ["odoo", rows.filter((s) => s.category === "odoo").length, "odoo"],
        ["git", rows.filter((s) => s.category === "git").length, "git"],
      ],
      rowFn: (s) => html`<tr>
        <td><strong>${s.title}</strong></td>
        <td><span class="badge status-idle">${s.category}</span></td>
        <td>${raw((s.tags || []).length ? s.tags.map((t) => html`<span class="badge">${t}</span>`).join(" ") : '<span class="muted">—</span>')}</td>
        <td><button type="button" class="preview-btn mono truncate snip-preview-btn" data-id="${s.id}" style="max-width:340px" title="Click to preview/edit">${s.body}</button></td>
        <td class="actions-cell">
          <button type="button" class="btn btn-sm snip-copy-btn" data-id="${s.id}">${s.vars?.length ? "Fill & Copy" : "Copy"}</button>
          <button type="button" class="btn btn-secondary btn-sm snip-edit-btn" data-id="${s.id}">Edit</button>
          <button type="button" class="btn btn-danger btn-sm snip-del-btn" data-id="${s.id}">Delete</button>
        </td>
      </tr>`,
    });

    const find = (el) => snippets().find((s) => s.id === el.dataset.id);
    root.querySelector("#snip-new-btn")?.addEventListener("click", () => openEditDrawer(ctx, render), { signal: shell.signal });
    on(root, "click", ".snip-preview-btn, .snip-edit-btn", (_e, btn) => { const s = find(btn); if (s) openEditDrawer(ctx, render, s); }, shell.signal);
    on(root, "click", ".snip-copy-btn", (_e, btn) => {
      const s = find(btn);
      if (!s) return;
      if (s.vars?.length) openVarDrawer(shell, s);
      else copyText(shell, s.body, `Copied "${s.title}"`);
    }, shell.signal);
    on(root, "click", ".snip-del-btn", (_e, btn) => {
      const s = find(btn);
      if (!s) return;
      confirmAndRun(shell, {
        title: "Delete snippet?",
        message: `Delete "${s.title}"?`,
        confirmLabel: "Delete",
        run: () => apiMutate(shell, "DELETE", `/api/snippets/${encodeURIComponent(s.id)}`),
        ok: `Deleted "${s.title}"`,
        after: async () => { ctx.data = await apiGet(shell, "/api/snippets"); render(); },
      });
    }, shell.signal);
  },
});
