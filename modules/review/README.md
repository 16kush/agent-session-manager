# Review (`review`)

Part of the **Git** app (`Review` tab). Shows what one answer of a Claude chat changed in your repositories.

## How to Use It
- **Open it:** Click the desktop notification that appears when an answer changed files, or open the tab and pick an answer in the list (the newest 100).
- **Read:** Switch between side by side and one column. Files with more than 600 changed lines start closed.
- **Tick:** Mark a file as **Reviewed** to close it. The top bar counts what is left.
- **Comment:** Click a line number to write a note, then **Copy notes for the chat** and paste them as your next message.

Ticks and notes are saved next to the review. The page changes nothing in the repos.

## Turn It On
```bash
./run.sh review-hooks install     # shows what it adds to ~/.claude/settings.json, asks, and keeps a copy of the file
./run.sh review-hooks status
./run.sh review-hooks uninstall
```
Run `install` again after moving the folder of this app.

## Where It Comes From
Claude Code runs `tools/review_hook.py` before and after a tool that can write, and at the end of an answer. It compares the repositories inside your code folder and saves the change in `~/.local/share/agent-session-manager/reviews` for 30 days. Nothing leaves the computer; files that usually hold secrets (`.env`, keys) are left out. A link to one review is `http://127.0.0.1:8765/#review/<id>`.

The notification uses `notify-send` (Linux). Turn it off with `"review_notify": false` in `~/.config/agent-session-manager/config.json`.

A workspace that writes its own reviews to `ai/work/reviews` in the code folder is read from there instead.
