# Kush UI Tool (`agent-session-manager`)

A fast, localhost-only developer console that puts your daily AI coding sessions, Git repositories, local ports, prompt snippets, and usage stats in one place. Companion to [agentic-workbench](https://github.com/16kush/agentic-workbench).

---

## Quick Start

```bash
git clone <your-repo-url> agent-session-manager
cd agent-session-manager

python3 -m venv venv
./venv/bin/pip install -r requirements.txt

# Start on http://127.0.0.1:8765 (or PORT=9000 ./run.sh)
./run.sh

# Or launch the GNOME/Linux system tray icon
./tray.py
```

Want to load only specific modules? Set `KUSH_MODULES` (for example: `KUSH_MODULES=agent_session_manager,git_manager ./run.sh`).

---

## What's Inside (4 Apps)

The left sidebar groups everything into **4 Apps**. When an App has multiple tools inside it, a clean **sub-navbar** appears at the top so you can switch views without cluttering the sidebar or the browser URL bar.

| App | Views Included | What You Use It For | Guide |
| :--- | :--- | :--- | :--- |
| **Sessions** | `Sessions`, `Live`, `Skills`, `Plans` | Browse, search, resume, compact, export, and restore Claude, Gemini, and Antigravity sessions | [Sessions Guide](modules/agent_session_manager/README.md) |
| **Git** | `Repositories`, `Worktrees` | Check branch/dirty status across repos, batch fetch/pull/rebase, and manage parallel `git worktree` checkouts | [Git](modules/git_manager/README.md) · [Worktrees](modules/worktrees/README.md) |
| **System** | `Ports`, `Live I/O` | Spot listening dev/DB ports, inspect full commands, kill stuck processes, and watch live API traffic | [Ports](modules/ports_monitor/README.md) · [Live I/O](modules/live_io/README.md) |
| **Usage & Snippets** | `Usage`, `Snippets` | View local-only session/token/model breakdowns across AI CLIs and store reusable `{{variable}}` templates | [Usage](modules/ai_usage/README.md) · [Snippets](modules/snippets/README.md) |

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
./venv/bin/pytest -v
node tests/js/ui.test.mjs
for f in core/static/js/*.js modules/*/static/*.js; do node --check "$f"; done
```

---

## Author

Built and maintained by **Kush Shah** ([@16kush](https://github.com/16kush)).
