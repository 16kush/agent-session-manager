# Worktrees (`worktrees`)

Part of the **Git** app (`Worktrees` tab). Ideal for keeping multiple Odoo versions or branches checked out side-by-side without stashing.

## How to Use It
- **Create a Worktree:** Pick a repository, type a branch name (the target folder `<repo>-<branch>` is suggested for you), optionally check **New branch** with a base ref, and click **Add Worktree**.
- **Inspect & Clean Up:** Click any truncated path to preview the full path and status in the drawer, **Copy Path** to jump to it in your terminal, **Remove** linked worktrees (uses `--force` only after confirmation if dirty), or **Prune** stale entries.
