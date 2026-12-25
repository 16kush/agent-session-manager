/** Review: what one answer of an AI chat changed, with server-saved ticks, notes, and word-level diffs. */

import { apiGet, apiMutate } from "../../../core/static/js/kit/api.js";
import { html, on, raw } from "../../../core/static/js/kit/html.js";
import { defineModule } from "../../../core/static/js/kit/module.js";
import { copyText, fmtRelative } from "../../../core/static/js/utils.js";

const BIG_FILE = 600;
const BIG_ROW_COUNT = 1200;

/** What the page says while there is no review: how to turn it on, or that it waits. */
export function emptyHtml(data) {
  if (data?.hooks_installed === false) {
    return html`<p>This page shows what each answer of Claude Code changed in your repositories. It is off.</p>
      <p>To turn it on, run this in a terminal. It shows what it adds to Claude Code's settings and asks first:</p>
      <p class="mono">${data.install_command}</p>`;
  }
  return html`Nothing to review yet. When a Claude chat changes files in one of your repositories, the change shows up here.`;
}

/** Rows of a hunk as pairs for two columns: removed lines next to the added lines that replace them. */
export function pairRows(rows) {
  const pairs = [];
  let removed = [];
  let added = [];
  const flush = () => {
    for (let i = 0; i < Math.max(removed.length, added.length); i += 1) pairs.push([removed[i] || null, added[i] || null]);
    removed = [];
    added = [];
  };
  for (const row of rows) {
    if (row[0] === "-") removed.push(row);
    else if (row[0] === "+") added.push(row);
    else {
      flush();
      pairs.push([row, row]);
    }
  }
  flush();
  return pairs;
}

/** Word-level inline diff markup for a paired replacement line (`[leftHtml, rightHtml]`). */
export function diffPairHtml(oldText, newText) {
  if (oldText === newText || oldText.length > 500 || newText.length > 500) {
    return [html`${oldText}`, html`${newText}`];
  }
  const tok = (s) => s.match(/(\s+|[A-Za-z0-9_]+|.)/g) || [];
  const a = tok(oldText);
  const b = tok(newText);
  let pre = 0;
  while (pre < a.length && pre < b.length && a[pre] === b[pre]) pre += 1;
  let suf = 0;
  while (suf < a.length - pre && suf < b.length - pre && a[a.length - 1 - suf] === b[b.length - 1 - suf]) suf += 1;
  const wrap = (arr, cls) => {
    const mid = arr.slice(pre, arr.length - suf).join("");
    if (!mid) return html`${arr.join("")}`;
    return html`${arr.slice(0, pre).join("")}<mark class="${cls}">${mid}</mark>${arr.slice(arr.length - suf).join("")}`;
  };
  return [wrap(a, "rv-wdel"), wrap(b, "rv-wadd")];
}

/** Name of a line for its note: "new:12", or "old:12" for a removed one. */
export function lineKey(row) {
  return row[0] === "-" ? `old:${row[1]}` : `new:${row[2]}`;
}

/** Every file of the review with the key its tick and notes are saved under. */
export function reviewFiles(review) {
  return (review?.parts || []).flatMap((part, p) =>
    (part.files_shown || []).map((file, f) => ({ ...file, part, key: `${p}/${file.path}`, id: `${p}-${f}` })));
}

/** Total hunk rows of a file (including context). */
function totalRows(file) {
  return (file.hunks || []).reduce((n, h) => n + h.rows.length, 0);
}

/** All notes as one message to paste in the chat. */
export function notesMessage(review, notes) {
  const out = [];
  for (const file of reviewFiles(review)) {
    const own = notes[file.key] || {};
    for (const hunk of file.hunks) {
      for (const row of hunk.rows) {
        const note = own[lineKey(row)];
        if (!note) continue;
        const line = row[0] === "-" ? `${row[1]} (removed line)` : row[2];
        out.push(`${file.part.repo}/${file.path}:${line}\n> ${row[3].trim()}\n${note}`);
      }
    }
  }
  return out.length ? `My notes on your changes:\n\n${out.join("\n\n")}` : "";
}

const lineClass = (row) => (row ? { "-": "rv-del", "+": "rv-add" }[row[0]] || "" : "rv-none");
const eofMark = (file, row) => ((file.no_eof_nl || []).includes(lineKey(row)) ? raw('<span class="rv-eof" title="No newline at end of file">↵</span>') : "");

function noteEditorHtml(text, span) {
  return html`<td colspan="${span}" class="rv-note-cell">
    <textarea class="rv-note-input" rows="3" aria-label="Note on this line" placeholder="Your note on this line (Ctrl+Enter to save, Esc to cancel)">${text}</textarea>
    <div class="rv-note-actions">
      <button type="button" class="btn btn-primary btn-sm" data-act="save-note">Save note</button>
      ${text ? raw('<button type="button" class="btn btn-danger btn-sm" data-act="delete-note">Delete</button>') : ""}
      <button type="button" class="btn btn-secondary btn-sm" data-act="cancel-note">Cancel</button>
    </div>
  </td>`;
}

function noteViewHtml(fileKey, key, text, span) {
  return html`<td colspan="${span}" class="rv-note-cell">
    <div class="rv-note-saved">
      <button type="button" class="rv-note-text" data-act="note" data-line="${key}" data-file-key="${fileKey}" title="Edit this note">${text}</button>
      <button type="button" class="btn btn-sm rv-note-del" data-act="delete-note" data-line="${key}" data-file-key="${fileKey}" title="Delete this note">×</button>
    </div>
  </td>`;
}

function noteRow(file, row, notes, editing, span) {
  const key = lineKey(row);
  const text = notes[file.key]?.[key] || "";
  if (editing?.file === file.key && editing.line === key) {
    return html`<tr class="rv-note">${raw(noteEditorHtml(text, span))}</tr>`;
  }
  return text ? html`<tr class="rv-note">${raw(noteViewHtml(file.key, key, text, span))}</tr>` : "";
}

function splitNoteRows(file, left, right, notes, editing) {
  if (left && left === right) return noteRow(file, right, notes, editing, 4);
  const cellFor = (row) => {
    if (!row) return '<td colspan="2" class="rv-note-empty"></td>';
    const key = lineKey(row);
    const text = notes[file.key]?.[key] || "";
    if (editing?.file === file.key && editing.line === key) return noteEditorHtml(text, 2);
    return text ? noteViewHtml(file.key, key, text, 2) : '<td colspan="2" class="rv-note-empty"></td>';
  };
  const showLeft = left && ((editing?.file === file.key && editing.line === lineKey(left)) || notes[file.key]?.[lineKey(left)]);
  const showRight = right && ((editing?.file === file.key && editing.line === lineKey(right)) || notes[file.key]?.[lineKey(right)]);
  if (!showLeft && !showRight) return "";
  return html`<tr class="rv-note">${raw(cellFor(showLeft ? left : null))}${raw(cellFor(showRight ? right : null))}</tr>`;
}

const lineNo = (row, no) => (row && no != null
  ? html`<button type="button" class="rv-no-btn" data-act="note" data-line="${lineKey(row)}" title="Write a note on this line">${no}</button>` : "");

export function renderFileBody(file, { split, notes, editing, wrap = true }) {
  if (file.binary) return html`<p class="muted rv-pad">Binary file, nothing to show.</p>`;
  if (!file.hunks.length) {
    const detail = file.status === "mode" && file.old_mode && file.new_mode
      ? `mode ${file.old_mode} → ${file.new_mode}`
      : file.old_path ? `${file.status} from ${file.old_path}` : "no line changes";
    return html`<p class="muted rv-pad">No lines changed (${detail}).</p>`;
  }
  const span = split ? 4 : 3;
  const body = file.hunks.map((hunk) => {
    const head = html`<tr class="rv-hunk"><td colspan="${span}">${hunk.title || "…"}</td></tr>`;
    const pairs = pairRows(hunk.rows);
    if (!split) {
      const codeByRow = new Map();
      for (const [l, r] of pairs) {
        if (l && r && l !== r) {
          const [lh, rh] = diffPairHtml(l[3], r[3]);
          codeByRow.set(l, lh);
          codeByRow.set(r, rh);
        }
      }
      return head + hunk.rows.map((row) => {
        const code = codeByRow.has(row) ? raw(codeByRow.get(row)) : row[3];
        return html`<tr class="${lineClass(row)}"><td class="rv-no">${raw(lineNo(row, row[1]))}</td><td class="rv-no">${raw(lineNo(row, row[2]))}</td><td class="rv-code">${code}${eofMark(file, row)}</td></tr>`
          + noteRow(file, row, notes, editing, span);
      }).join("");
    }
    return head + pairs.map(([left, right]) => {
      let leftCode = left ? html`${left[3]}` : "";
      let rightCode = right ? html`${right[3]}` : "";
      if (left && right && left !== right) {
        [leftCode, rightCode] = diffPairHtml(left[3], right[3]);
      }
      return html`<tr><td class="rv-no ${lineClass(left)}">${raw(lineNo(left, left?.[1]))}</td><td class="rv-code ${lineClass(left)}">${raw(leftCode)}${left ? eofMark(file, left) : ""}</td><td class="rv-no ${lineClass(right)}">${raw(lineNo(right, right?.[2]))}</td><td class="rv-code ${lineClass(right)}">${raw(rightCode)}${right ? eofMark(file, right) : ""}</td></tr>`
        + splitNoteRows(file, left, right, notes, editing);
    }).join("");
  }).join("");
  const columns = split ? '<col class="rv-col-no"><col><col class="rv-col-no"><col>' : '<col class="rv-col-no"><col class="rv-col-no"><col>';
  const tableCls = wrap ? "rv-table rv-wrap" : "rv-table rv-scroll";
  return `<div class="${wrap ? "" : "rv-scroll-wrap"}"><table class="${tableCls}"><colgroup>${columns}</colgroup><tbody>${body}</tbody></table></div>`;
}

const counts = (file) => raw(html`<span class="rv-plus">+${file.added}</span> <span class="rv-minus">−${file.removed}</span>`);
const displayTitle = (r) => r.task_prompt || r.question || "(no question saved)";
const repoSummary = (repos) => (repos || []).map((r) => `${r.repo}: ${r.files}`).join(", ");
const when = (r) => (r.created ? fmtRelative(new Date(r.created * 1000).toISOString()) : "");

function isFileOpen(ui, file, isDone) {
  if (ui.open.has(file.key)) return true;
  if (ui.closed.has(file.key) || isDone) return false;
  return file.added + file.removed <= BIG_FILE && totalRows(file) <= BIG_ROW_COUNT;
}

function renderFileArticle(ui, file, { split, wrap, done, notes }) {
  const isDone = Boolean(done[file.key]);
  const open = isFileOpen(ui, file, isDone);
  const fullPath = `${file.part.repo}/${file.path}`;
  const noteCount = Object.keys(notes[file.key] || {}).length;
  return html`<article class="rv-file ${isDone ? "rv-done" : ""} ${ui.activeFile === file.key ? "rv-active" : ""}" id="rv-${file.id}" data-file="${file.key}">
    <header class="rv-file-head">
      <button type="button" class="rv-toggle" data-act="toggle" aria-expanded="${open}">
        <span aria-hidden="true">${open ? "▾" : "▸"}</span>
        <span class="mono">${file.old_path ? `${file.old_path} → ` : ""}${file.path}</span>
      </button>
      ${file.status !== "changed" ? raw(html`<span class="rv-status">${file.status}</span>`) : ""}
      ${noteCount ? raw(html`<span class="rv-status">${noteCount} note${noteCount === 1 ? "" : "s"}</span>`) : ""}
      <span class="mono rv-file-counts">${counts(file)}</span>
      <button type="button" class="btn btn-sm rv-copy-path" data-act="copy-path" data-path="${fullPath}" title="Copy repo/path">Copy path</button>
      <label class="check-label"><input type="checkbox" data-act="done" ${isDone ? raw("checked") : ""}> Reviewed</label>
    </header>
    ${open ? raw(`<div class="rv-body">${renderFileBody(file, { split, notes, editing: ui.editing, wrap })}</div>`) : ""}
  </article>`;
}

function renderPickerOptions(reviews, selectedId) {
  const bySession = new Map();
  for (const r of reviews) {
    const skey = r.session || r.id;
    if (!bySession.has(skey)) bySession.set(skey, []);
    bySession.get(skey).push(r);
  }
  const opt = (r) => {
    const totalFiles = (r.repos || []).reduce((n, x) => n + (x.files || 0), 0);
    const stat = (r.total_added || r.total_removed) ? ` (+${r.total_added} −${r.total_removed})` : "";
    const prog = r.reviewed_count ? ` [${r.reviewed_count}/${totalFiles}✓]` : "";
    const note = r.note_count ? ` [${r.note_count}📝]` : "";
    return html`<option value="${r.id}" ${r.id === selectedId ? raw("selected") : ""}>${when(r)} · ${repoSummary(r.repos)}${stat}${prog}${note} · ${displayTitle(r).slice(0, 72)}</option>`;
  };
  const out = [];
  for (const [skey, items] of bySession) {
    if (items.length > 1 && items[0].session) {
      out.push(html`<optgroup label="Chat ${skey.slice(0, 8)} (${items.length} answers)">${raw(items.map(opt).join(""))}</optgroup>`);
    } else {
      out.push(items.map(opt).join(""));
    }
  }
  return out.join("");
}

function renderListItem(ui, file, isDone) {
  const name = file.path.split("/").pop();
  const dir = file.path.split("/").slice(0, -1).join("/");
  const noteCount = Object.keys(ui.state.notes[file.key] || {}).length;
  return html`<button type="button" class="rv-list-item ${isDone ? "rv-done" : ""} ${ui.activeFile === file.key ? "rv-active" : ""}" data-act="jump" data-target="rv-${file.id}" data-key="${file.key}" data-path="${file.path.toLowerCase()}" title="${file.part.repo}/${file.path}">
    <span class="rv-list-name">${isDone ? "✓ " : ""}${name}${noteCount ? raw(html` <span class="rv-badge-mini">${noteCount}</span>`) : ""}</span>
    <span class="mono">${counts(file)}</span>
    <span class="rv-list-dir muted">${dir}</span>
  </button>`;
}

function updateStatsAndCopy(ctx) {
  const { root, shell, ui } = ctx;
  const files = reviewFiles(ui.review);
  const { done, notes } = ui.state;
  const left = files.filter((f) => !done[f.key]).length;
  const noteCount = Object.values(notes).reduce((n, x) => n + Object.keys(x).length, 0);
  const totalAdd = files.reduce((n, f) => n + f.added, 0);
  const totalDel = files.reduce((n, f) => n + f.removed, 0);
  shell.setTabBadge("review", (ctx.data?.reviews || []).length);
  shell.setStatsHtml(ui.review
    ? html`<strong>${files.length}</strong> files · <strong>${left}</strong> left · <span class="rv-plus">+${totalAdd}</span> <span class="rv-minus">−${totalDel}</span>`
    : "");
  const copyBtn = root.querySelector('[data-act="copy"]');
  if (copyBtn) {
    copyBtn.disabled = noteCount === 0;
    copyBtn.textContent = `Copy ${noteCount || ""} note${noteCount === 1 ? "" : "s"} for the chat`;
  }
}

function applyFileFilter(ctx) {
  const { root, ui } = ctx;
  const q = (ui.filter || "").trim().toLowerCase();
  const leftOnly = Boolean(ui.leftOnly);
  const { done } = ui.state;
  root.querySelectorAll(".rv-list-item").forEach((el) => {
    const key = el.dataset.key;
    const hide = (q && !el.dataset.path.includes(q)) || (leftOnly && Boolean(done[key]));
    el.hidden = hide;
  });
  root.querySelectorAll(".rv-file").forEach((el) => {
    const key = el.dataset.file;
    const pathLower = key.slice(key.indexOf("/") + 1).toLowerCase();
    const hide = (q && !pathLower.includes(q)) || (leftOnly && Boolean(done[key]));
    el.hidden = hide;
  });
}

function updateFileDom(ctx, fileKey) {
  const { root, ui } = ctx;
  const file = reviewFiles(ui.review).find((f) => f.key === fileKey);
  if (!file) return;
  const { split, wrap = true } = ui.view.get();
  const node = root.querySelector(`.rv-file[data-file="${CSS.escape(fileKey)}"]`);
  if (node) node.outerHTML = renderFileArticle(ui, file, { split, wrap, done: ui.state.done, notes: ui.state.notes });
  const navNode = root.querySelector(`.rv-list-item[data-key="${CSS.escape(fileKey)}"]`);
  if (navNode) navNode.outerHTML = renderListItem(ui, file, Boolean(ui.state.done[fileKey]));
  applyFileFilter(ctx);
  updateStatsAndCopy(ctx);
}

function renderPickerOnly(ctx) {
  const pick = ctx.root.querySelector(".rv-pick");
  if (pick) pick.innerHTML = renderPickerOptions(ctx.data?.reviews || [], ctx.ui.id);
  const pill = ctx.root.querySelector(".rv-new-pill");
  if (pill) pill.hidden = !ctx.ui.newAvailable;
  updateStatsAndCopy(ctx);
}

function renderPage(ctx) {
  const { root, shell, ui } = ctx;
  const reviews = ctx.data?.reviews || [];
  if (!reviews.length) {
    shell.setTabBadge("review", 0);
    shell.setStatsHtml("");
    root.innerHTML = html`<div class="module-shell"><div class="empty">${raw(emptyHtml(ctx.data))}</div></div>`;
    return;
  }
  const { review } = ui;
  const files = reviewFiles(review);
  const { split, wrap = true } = ui.view.get();
  const { done, notes } = ui.state;
  const multiRepo = (review?.parts || []).length > 1;

  const parts = (review?.parts || []).map((part) => {
    const own = files.filter((f) => f.part === part);
    const more = (part.files || 0) - own.length;
    return html`<section class="rv-part">
      <h2 class="rv-repo">${part.repo}${part.branch ? raw(html` <span class="muted mono rv-branch">${part.branch}</span>`) : ""}${part.is_worktree ? raw(' <span class="rv-status">worktree</span>') : ""}</h2>
      ${(part.commits || []).length ? raw(html`<ul class="rv-commits mono">${raw(part.commits.map((c) => html`<li>${c}</li>`).join(""))}</ul>`) : ""}
      ${part.rebased ? raw('<p class="muted rv-meta-note">Branch was rebased, amended, or pulled. Changes from others are left out.</p>') : ""}
      ${more > 0 ? raw(html`<p class="muted rv-meta-note">${more} more file${more === 1 ? "" : "s"} not shown.</p>`) : ""}
      ${raw(own.map((f) => renderFileArticle(ui, f, { split, wrap, done, notes })).join(""))}
    </section>`;
  }).join("");

  const navItems = (review?.parts || []).map((part) => {
    const own = files.filter((f) => f.part === part);
    const groupHead = multiRepo ? html`<div class="rv-list-group">${part.repo}</div>` : "";
    return groupHead + own.map((f) => renderListItem(ui, f, Boolean(done[f.key]))).join("");
  }).join("");

  const metaCard = review ? html`<div class="rv-context">
    <div class="rv-context-top">
      <p class="rv-question">${review.question || "(no question saved)"}</p>
      ${review.session ? raw(html`<button type="button" class="btn btn-sm" data-act="copy-session" title="Copy session ID">Chat ${review.session.slice(0, 8)}</button>`) : ""}
    </div>
    ${review.task_prompt ? raw(html`<p class="rv-task muted"><strong>Task:</strong> ${review.task_prompt}</p>`) : ""}
    ${review.summary ? raw(html`<p class="rv-summary">${review.summary}</p>`) : ""}
    ${review.skipped ? raw(html`<p class="muted rv-meta-note">${review.skipped} other file${review.skipped === 1 ? "" : "s"} changed meanwhile (by you or another chat). Not shown here.</p>`) : ""}
  </div>` : "";

  root.innerHTML = html`<div class="module-shell">
    <div class="controls rv-controls">
      <select class="select-input rv-pick" data-act="pick" aria-label="Which answer">${raw(renderPickerOptions(reviews, ui.id))}</select>
      <button type="button" class="btn btn-secondary btn-sm rv-new-pill" data-act="open-newest" ${ui.newAvailable ? "" : raw("hidden")}>New review</button>
      <button type="button" class="btn btn-secondary btn-sm" data-act="split">${split ? "One column" : "Side by side"}</button>
      <button type="button" class="btn btn-secondary btn-sm" data-act="wrap">${wrap ? "Scroll lines" : "Wrap lines"}</button>
      <button type="button" class="btn btn-primary btn-sm" data-act="copy" disabled>Copy notes for the chat</button>
    </div>
    ${ui.error ? raw(html`<div class="empty">${ui.error}</div>`) : ""}
    ${review ? raw(html`<div class="rv-layout">
      <nav class="rv-list" aria-label="Changed files">
        <div class="rv-list-tools">
          <input type="search" class="search-input rv-filter" data-act="filter" placeholder="Filter files…" value="${ui.filter || ""}" aria-label="Filter changed files">
          <label class="check-label"><input type="checkbox" data-act="left-only" ${ui.leftOnly ? raw("checked") : ""}> Left only</label>
        </div>
        ${raw(navItems)}
      </nav>
      <div class="rv-main">${raw(metaCard)}${raw(parts)}</div>
    </div>`) : ""}
  </div>`;
  applyFileFilter(ctx);
  updateStatsAndCopy(ctx);
}

async function persistState(ctx, nextState, prevState) {
  ctx.ui.state = nextState;
  try {
    const res = await apiMutate(ctx.shell, "PATCH", `/api/reviews/${encodeURIComponent(ctx.ui.id)}/state`, nextState);
    if (res?.state) ctx.ui.state = res.state;
  } catch (err) {
    ctx.ui.state = prevState;
    ctx.shell.showToast(`Could not save review state: ${err.message}`);
    renderPage(ctx);
  }
}

async function openReview(ctx, id) {
  Object.assign(ctx.ui, {
    id, review: null, error: "", editing: null, open: new Set(), closed: new Set(),
    state: { done: {}, notes: {} }, activeFile: null, newAvailable: false,
  });
  if (!id) return;
  ctx.ui.view.set({ lastId: id });
  try {
    const data = await apiGet(ctx.shell, `/api/reviews/${encodeURIComponent(id)}`);
    ctx.ui.review = data;
    let state = data.state || { done: {}, notes: {} };
    // Migrate legacy browser-only ticks/notes to server once when server state is empty
    const hasServer = Object.keys(state.done || {}).length || Object.keys(state.notes || {}).length;
    if (!hasServer) {
      const legacy = ctx.shell.state("reviews", { byId: {} }).get().byId[id];
      if (legacy && (Object.keys(legacy.done || {}).length || Object.keys(legacy.notes || {}).length)) {
        state = { done: { ...(legacy.done || {}) }, notes: { ...(legacy.notes || {}) } };
        apiMutate(ctx.shell, "PATCH", `/api/reviews/${encodeURIComponent(id)}/state`, state).catch(() => {});
      }
    }
    ctx.ui.state = state;
    ctx.ui.activeFile = reviewFiles(data)[0]?.key || null;
  } catch (err) {
    ctx.ui.error = err.message;
  }
}

function setActiveFile(ctx, fileKey) {
  const prev = ctx.ui.activeFile;
  ctx.ui.activeFile = fileKey;
  if (prev && prev !== fileKey) {
    ctx.root.querySelector(`.rv-file[data-file="${CSS.escape(prev)}"]`)?.classList.remove("rv-active");
    ctx.root.querySelector(`.rv-list-item[data-key="${CSS.escape(prev)}"]`)?.classList.remove("rv-active");
  }
  ctx.root.querySelector(`.rv-file[data-file="${CSS.escape(fileKey)}"]`)?.classList.add("rv-active");
  ctx.root.querySelector(`.rv-list-item[data-key="${CSS.escape(fileKey)}"]`)?.classList.add("rv-active");
}

function guardDirtyNote(ctx) {
  const input = ctx.root.querySelector(".rv-note-input");
  if (input && input.value.trim()) {
    ctx.shell.showToast("Save or cancel the open note first");
    input.focus();
    input.scrollIntoView({ block: "center" });
    return true;
  }
  return false;
}

function saveOpenNote(ctx) {
  const { file, line } = ctx.ui.editing || {};
  const input = ctx.root.querySelector(".rv-note-input");
  if (!file || !line || !input) return;
  const text = input.value.trim();
  const prev = structuredClone(ctx.ui.state);
  const next = structuredClone(ctx.ui.state);
  next.notes[file] = { ...(next.notes[file] || {}) };
  if (text) next.notes[file][line] = text;
  else delete next.notes[file][line];
  if (!Object.keys(next.notes[file]).length) delete next.notes[file];
  ctx.ui.editing = null;
  persistState(ctx, next, prev);
  updateFileDom(ctx, file);
}

function deleteNote(ctx, fileKey, line) {
  if (!fileKey || !line) return;
  const prev = structuredClone(ctx.ui.state);
  const next = structuredClone(ctx.ui.state);
  if (next.notes[fileKey]) {
    delete next.notes[fileKey][line];
    if (!Object.keys(next.notes[fileKey]).length) delete next.notes[fileKey];
  }
  if (ctx.ui.editing?.file === fileKey && ctx.ui.editing?.line === line) ctx.ui.editing = null;
  persistState(ctx, next, prev);
  updateFileDom(ctx, fileKey);
}

function toggleDone(ctx, fileKey, checked) {
  const prev = structuredClone(ctx.ui.state);
  const next = structuredClone(ctx.ui.state);
  if (checked) next.done[fileKey] = 1;
  else delete next.done[fileKey];
  ctx.ui.open.delete(fileKey);
  ctx.ui.closed.delete(fileKey);
  persistState(ctx, next, prev);
  updateFileDom(ctx, fileKey);
}

function wire(ctx) {
  const { root, shell, ui } = ctx;
  const fileOf = (el) => el.dataset.fileKey || el.closest("[data-file]")?.dataset.file;

  on(root, "click", "[data-act]", async (_e, el) => {
    const { act } = el.dataset;
    if (act === "copy") {
      await copyText(notesMessage(ui.review, ui.state.notes));
      shell.showToast("Notes copied, paste them in the chat");
      return;
    }
    if (act === "copy-path") {
      await copyText(el.dataset.path);
      shell.showToast("Path copied");
      return;
    }
    if (act === "copy-session" && ui.review?.session) {
      await copyText(ui.review.session);
      shell.showToast("Session ID copied");
      return;
    }
    if (act === "open-newest") {
      const newest = ctx.data?.reviews?.[0]?.id;
      if (newest) {
        await openReview(ctx, newest);
        renderPage(ctx);
      }
      return;
    }
    if (act === "split") {
      if (guardDirtyNote(ctx)) return;
      ui.view.set({ split: !ui.view.get().split });
      renderPage(ctx);
      return;
    }
    if (act === "wrap") {
      if (guardDirtyNote(ctx)) return;
      ui.view.set({ wrap: !(ui.view.get().wrap ?? true) });
      renderPage(ctx);
      return;
    }
    if (act === "toggle") {
      const key = fileOf(el);
      if (ui.editing?.file === key && guardDirtyNote(ctx)) return;
      const isOpen = el.getAttribute("aria-expanded") === "true";
      ui.open.delete(key);
      ui.closed.delete(key);
      (isOpen ? ui.closed : ui.open).add(key);
      setActiveFile(ctx, key);
      updateFileDom(ctx, key);
      return;
    }
    if (act === "note") {
      if (guardDirtyNote(ctx)) return;
      const prevFile = ui.editing?.file;
      const file = fileOf(el);
      ui.editing = { file, line: el.dataset.line };
      if (prevFile && prevFile !== file) updateFileDom(ctx, prevFile);
      updateFileDom(ctx, file);
      root.querySelector(".rv-note-input")?.focus();
      return;
    }
    if (act === "cancel-note") {
      const prevFile = ui.editing?.file;
      ui.editing = null;
      if (prevFile) updateFileDom(ctx, prevFile);
      return;
    }
    if (act === "save-note") {
      saveOpenNote(ctx);
      return;
    }
    if (act === "delete-note") {
      deleteNote(ctx, el.dataset.fileKey || ui.editing?.file, el.dataset.line || ui.editing?.line);
      return;
    }
    if (act === "jump") {
      const key = el.dataset.key;
      ui.closed.delete(key);
      ui.open.add(key);
      setActiveFile(ctx, key);
      updateFileDom(ctx, key);
      document.getElementById(el.dataset.target)?.scrollIntoView({ block: "start" });
    }
  }, shell.signal);

  on(root, "change", "[data-act]", async (_e, el) => {
    if (el.dataset.act === "pick") {
      if (guardDirtyNote(ctx)) { el.value = ui.id; return; }
      await openReview(ctx, el.value);
      renderPage(ctx);
    } else if (el.dataset.act === "done") {
      const key = fileOf(el);
      if (ui.editing?.file === key && guardDirtyNote(ctx)) { el.checked = !el.checked; return; }
      toggleDone(ctx, key, el.checked);
    } else if (el.dataset.act === "left-only") {
      ui.leftOnly = el.checked;
      applyFileFilter(ctx);
    }
  }, shell.signal);

  on(root, "input", '[data-act="filter"]', (_e, el) => {
    ui.filter = el.value;
    applyFileFilter(ctx);
  }, shell.signal);

  on(root, "keydown", ".rv-note-input", (ev) => {
    if (ev.key === "Escape") {
      ev.preventDefault();
      const prevFile = ui.editing?.file;
      ui.editing = null;
      if (prevFile) updateFileDom(ctx, prevFile);
    } else if (ev.key === "Enter" && (ev.getModifierState("Control") || ev.getModifierState("Meta"))) {
      ev.preventDefault();
      saveOpenNote(ctx);
    }
  }, shell.signal);

  document.addEventListener("keydown", (ev) => {
    const tag = document.activeElement?.tagName || "";
    if (["INPUT", "TEXTAREA", "SELECT"].includes(tag) || ev.getModifierState("Control") || ev.getModifierState("Meta") || ev.getModifierState("Alt")) return;
    if (!shell.isActive("review") || !ui.review) return;
    const files = reviewFiles(ui.review);
    if (!files.length) return;
    if (ev.key === "j" || ev.key === "k") {
      const idx = Math.max(0, files.findIndex((f) => f.key === ui.activeFile));
      const next = files[ev.key === "j" ? Math.min(files.length - 1, idx + 1) : Math.max(0, idx - 1)];
      if (next) {
        ui.closed.delete(next.key);
        ui.open.add(next.key);
        setActiveFile(ctx, next.key);
        updateFileDom(ctx, next.key);
        document.getElementById(`rv-${next.id}`)?.scrollIntoView({ block: "start" });
      }
    } else if (ev.key === "r" && ui.activeFile) {
      toggleDone(ctx, ui.activeFile, !ui.state.done[ui.activeFile]);
    } else if (ev.key === "s") {
      if (!guardDirtyNote(ctx)) { ui.view.set({ split: !ui.view.get().split }); renderPage(ctx); }
    } else if (ev.key === "w") {
      if (!guardDirtyNote(ctx)) { ui.view.set({ wrap: !(ui.view.get().wrap ?? true) }); renderPage(ctx); }
    }
  }, { signal: shell.signal });
}

export const { mount, onEvent, onTabChange, unmount } = defineModule({
  id: "review",
  load: (ctx) => apiGet(ctx.shell, "/api/reviews"),
  async render(ctx) {
    ctx.ui = {
      view: ctx.shell.state("view", { split: true, wrap: true, lastId: "" }),
      state: { done: {}, notes: {} },
      filter: "",
      leftOnly: false,
      newAvailable: false,
    };
    const reviews = ctx.data?.reviews || [];
    const linked = ctx.shell.takeLinkKey();
    const lastId = ctx.ui.view.get().lastId;
    const initialId = (linked && reviews.some((r) => r.id === linked) ? linked : "")
      || (lastId && reviews.some((r) => r.id === lastId) ? lastId : "")
      || reviews[0]?.id;
    await openReview(ctx, initialId);
    wire(ctx);
    renderPage(ctx);
  },
  onTabChange() {},
  async onEvent(ctx, evt) {
    if (evt?.reason === "visibility") return;
    if (evt?.reason === "link" && evt.key) {
      ctx.shell.takeLinkKey();
      ctx.data = await apiGet(ctx.shell, "/api/reviews");
      await openReview(ctx, evt.key);
      renderPage(ctx);
      return;
    }
    const prevTop = ctx.data?.reviews?.[0]?.id;
    ctx.data = await apiGet(ctx.shell, "/api/reviews");
    const nextTop = ctx.data?.reviews?.[0]?.id;
    if (!ctx.ui.id && nextTop) {
      await openReview(ctx, nextTop);
      renderPage(ctx);
      return;
    }
    if (nextTop && prevTop && nextTop !== prevTop && ctx.ui.id !== nextTop) {
      ctx.ui.newAvailable = true;
    }
    // Never wipe scroll/focus of the review currently being read
    renderPickerOnly(ctx);
  },
});
