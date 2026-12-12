# Sessions (`agent_session_manager`)

Your unified inbox for **Claude Code**, **Gemini CLI**, and **Antigravity (`agy`)** conversations.

## How to Use It
- **Sessions:** Search by title, project, or session ID (turn on **Full-text** when you need to search inside transcripts). Click any session title to read the conversation, rename it, tag it, or export it as Markdown. Click the `#id` pill to copy the exact `--resume` command.
- **Bulk Actions:** Select rows with checkboxes to **Compact Selected** (runs each CLI's own compaction: `claude /compact`, `agy conversations compact`; Gemini CLI has none, so its sessions are skipped), **Move to Trash** (recoverable anytime), or **Delete Permanently**.
- **Live:** Watch currently active AI agent processes across all three CLIs (auto-refreshes every 3s).
- **Skills:** Browse all local `SKILL.md` files in one place and click any card to read its instructions.
- **Plans:** Review saved `.md` implementation plans and see which sessions they belong to.
- **Trash:** Open **Trash** in the top-right bar to restore or purge deleted sessions.
- **Undo a compaction:** Claude keeps the full history above its compact boundary; for agy run `agy conversations compact --undo <id>`.
