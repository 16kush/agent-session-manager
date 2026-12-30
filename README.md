# Agent Session Manager

[![CI](https://github.com/16kush/agent-session-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/16kush/agent-session-manager/actions/workflows/ci.yml)

A fast, localhost-only developer console that puts your daily AI coding sessions, Git repositories, local ports, prompt snippets, and usage stats in one place. Companion to [agentic-workbench](https://github.com/16kush/agentic-workbench).

Linux-first: developed and tested on Linux. The Sessions, Git, Usage, and Snippets pages should also work on macOS; the Ports page and the GNOME tray are Linux only.

---

## Quick Start

Needs Python 3.11 or newer and git. On macOS, the batch Git commands need Bash 4 or newer.

```bash
git clone https://github.com/16kush/agent-session-manager.git
cd agent-session-manager
./run.sh
```

The first start installs its packages into `./venv` (a minute or two on a slow connection), then opens http://127.0.0.1:8765.
Later starts only open it. If something is missing, `run.sh` says what to install.

The first page asks for your name, the folder with your code and what to show; it ticks what it finds on your
computer. **Settings** in the sidebar changes the answers later, without a restart.

- Another port: `PORT=9000 ./run.sh`. Don't open the browser: `ASM_OPEN=0 ./run.sh`.
- Start it from anywhere: `ln -s "$PWD/run.sh" ~/.local/bin/agent-sessions`
- Tray icon on GNOME/Linux: `./tray.py` (needs `gir1.2-ayatanaappindicator3-0.1`)

### Optional: the Review page

`./run.sh review-hooks install` lets Claude Code record what each answer changed, so you can read it on the Review
page. It shows what it adds to Claude Code's settings and asks first; `uninstall` takes it out again.
See the [Review guide](modules/review/README.md).

### Settings

The settings page writes `~/.config/agent-session-manager/config.json`. Environment variables win over them:

| Variable | What it sets |
| :--- | :--- |
| `ASM_WORKSPACE_DIR` | The folder with your git repositories (default `~/Workspace`) |
| `ASM_MODULES` | Load only these modules, e.g. `agent_session_manager,git_manager` |
| `ASM_DISABLED_MODULES` | Load all modules but these |
| `ASM_PYTHON` | The Python that `run.sh` sets up `./venv` with |

The older `KUSH_*` names still work.

---

## What's Inside (5 Apps)

The left sidebar groups everything into **5 Apps**. When an App has multiple tools inside it, a clean **sub-navbar** appears at the top so you can switch views without cluttering the sidebar or the browser URL bar.

| App | Views Included | What You Use It For | Guide |
| :--- | :--- | :--- | :--- |
| **Sessions** | `Sessions`, `Live`, `Skills`, `Plans` | Browse, search, resume, compact, export, and restore Claude, Gemini, and Antigravity sessions | [Sessions Guide](modules/agent_session_manager/README.md) |
| **Git** | `Repositories`, `Worktrees`, `Review` | Check branch/dirty status across repos, batch fetch/pull/rebase, manage parallel `git worktree` checkouts, and review what a Claude chat just changed | [Git](modules/git_manager/README.md) · [Worktrees](modules/worktrees/README.md) · [Review](modules/review/README.md) |
| **System** | `Ports`, `Live I/O` | Spot listening dev/Odoo/DB ports, inspect full commands, kill stuck processes, and watch live API traffic | [Ports](modules/ports_monitor/README.md) · [Live I/O](modules/live_io/README.md) |
| **Usage** | `Usage` | View local-only session, message, token, and model breakdowns across AI CLIs (exportable to JSON/CSV) | [Usage Guide](modules/ai_usage/README.md) |
| **Snippets** | `Snippets` | Store reusable Odoo, Git, SQL, and prompt templates with `{{variable}}` fill-in before copying | [Snippets Guide](modules/snippets/README.md) |

**Your own page:** a folder in `modules/` with a `module.py` that exports `MODULE` shows up by itself. Copy a small one, such as `modules/snippets`.

---

## Everyday Tips

- **Flexible Pagination:** Every table (`Sessions`, `Ports`, `Worktrees`, `Repositories`, `Snippets`) has a **Rows:** number box at the bottom — type any page size you want, or `0` to show all rows.
- **Click to Preview:** Long paths, process commands, snippet bodies, and session titles stay on one clean line in tables. Click any preview or row to open the full details in the slide-over drawer.
- **Keyboard Shortcuts:**
  - `Ctrl+K` / `⌘K` — Command Palette (jump to any view or theme)
  - `1`–`9` — Jump straight to a view (`1` Sessions, `2` Live, `3` Skills, `4` Plans, `5` Git, `6` Ports, `7` Worktrees, `8` Usage, `9` Snippets)
  - `j` / `k` / `Enter` / `Esc` — Navigate session rows and close drawers/dialogs
- **6 Themes (Dark & Light):** Switch themes anytime from the top-right selector (`Obsidian Pulse`, `Velvet Terracotta`, `Amber Terminal`, `Kyoto Indigo`, `Nordic Slate`, `Jaipur Saffron`).
- **Clean URLs:** Navigation and filters stay scoped to each module in browser storage instead of leaving messy `?view=...` query strings in your address bar.

---

## Security & Testing

- **Local-only:** Binds to `127.0.0.1` with `Host` allowlisting, `Origin` + `X-Requested-With` CSRF checks on mutating requests, path-containment guards, and strict CSP headers.
- **Run all checks:**

```bash
./venv/bin/pip install -r requirements-dev.txt
./venv/bin/pytest -v
for t in tests/js/*.test.mjs; do node "$t"; done
for f in core/static/js/*.js modules/*/static/*.js; do node --check "$f"; done
```

  Expected: pytest ends with `115 passed`, and each JS suite prints `hoot summary: N passed, 0 failed` (37 JS tests in all). CI runs pytest on Python 3.11 to 3.14 with Node 22.

- **Updating packages:** `requirements.in` lists what the app uses itself, `requirements.txt` pins everything. Change
  the version in both, install into a new venv, run the tests, and copy the versions of `pip freeze` over.

---

## Author

Built and maintained by **Kush Shah** ([@16kush](https://github.com/16kush)).

Released under the [MIT License](LICENSE).
