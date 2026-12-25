/** First-run page and settings form: name, code folder and modules. */
import { html, raw } from "./kit/html.js";

const FOLDER_CHECK_MS = 400;

const repoCount = (n) => `${n} git ${n === 1 ? "repository" : "repositories"} found there`;

function moduleRow(mod) {
  return html`<label class="setup-module">
    <input type="checkbox" name="modules" value="${mod.id}" ${mod.on ? "checked" : ""} />
    <span>${mod.title}</span>
    <small>${mod.about}${mod.missing ? `. ${mod.missing}` : ""}</small>
  </label>`;
}

function formHtml(data) {
  return html`<form class="setup ${data.first_run ? "setup-page" : ""}">
    ${data.first_run ? raw("<div><h2>Set up your console</h2><p class=\"setup-hint\">You can change all of this later under Settings.</p></div>") : ""}
    <div>
      <label class="setup-label" for="setup-name">Your name</label>
      <input id="setup-name" class="odoo-input" name="name" maxlength="40" required value="${data.name}" autocomplete="off" />
    </div>
    <div>
      <label class="setup-label" for="setup-folder">Folder with your code</label>
      <input id="setup-folder" class="odoo-input mono" name="workspace" list="setup-folders" required value="${data.workspace}" ${data.fixed.workspace ? "disabled" : ""} autocomplete="off" spellcheck="false" />
      <datalist id="setup-folders">${data.folders.map((f) => raw(html`<option value="${f.path}">${repoCount(f.repos)}</option>`))}</datalist>
      <p class="setup-hint" data-role="folder" role="status">${data.fixed.workspace ? "Set by ASM_WORKSPACE_DIR in the environment." : repoCount(data.repos)}</p>
    </div>
    <fieldset ${data.fixed.modules ? "disabled" : ""}>
      <legend>What to show</legend>
      ${data.fixed.modules ? raw("<p class=\"setup-hint\">Set by ASM_MODULES or ASM_DISABLED_MODULES in the environment.</p>") : ""}
      <div data-role="modules">${data.modules.map((m) => raw(moduleRow(m)))}</div>
    </fieldset>
    <p class="setup-error" role="alert" hidden></p>
    <div><button class="btn btn-primary" type="submit">${data.first_run ? "Start" : "Save"}</button></div>
  </form>`;
}

/** What the form sends. Disabled inputs are left out of FormData, so those come from `data`. */
export function formPayload(form, data) {
  const values = new FormData(form);
  return {
    name: values.get("name"),
    workspace: values.get("workspace") ?? data.workspace,
    modules: data.fixed.modules ? data.modules.filter((m) => m.on).map((m) => m.id) : values.getAll("modules"),
  };
}

export async function renderSetup(root, { apiJson, postJson, onSaved }) {
  const res = await apiJson("/api/setup");
  if (!res.ok) {
    root.textContent = res.data?.detail || "The settings could not be read.";
    return;
  }
  let data = res.data;
  root.innerHTML = formHtml(data);
  const form = root.querySelector("form");
  const error = form.querySelector(".setup-error");
  const folder = form.querySelector('[data-role="folder"]');
  const list = form.querySelector('[data-role="modules"]');
  const touched = new Set(); // ticks the person set stay when another folder is looked at
  list.addEventListener("change", (e) => touched.add(e.target.value));

  let timer = null;
  let asked = 0;
  form.elements.workspace.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const turn = ++asked;
      const found = await apiJson(`/api/setup?workspace=${encodeURIComponent(form.elements.workspace.value)}`);
      if (turn !== asked) return;
      folder.textContent = found.ok ? repoCount(found.data.repos) : found.data?.detail || "This folder could not be read.";
      if (!found.ok) return;
      const ticked = new Set(new FormData(form).getAll("modules"));
      const modules = found.data.modules.map((m) => ({ ...m, on: !data.first_run || touched.has(m.id) ? ticked.has(m.id) : m.on }));
      data = { ...data, modules };
      list.innerHTML = modules.map(moduleRow).join("");
    }, FOLDER_CHECK_MS);
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    error.hidden = true;
    const saved = await postJson("/api/setup", formPayload(form, data)).catch(() => ({ ok: false }));
    if (saved.ok) {
      onSaved();
      return;
    }
    button.disabled = false;
    error.textContent = saved.data?.detail || "Not saved: the console does not answer. Is it still running?";
    error.hidden = false;
  });
}
