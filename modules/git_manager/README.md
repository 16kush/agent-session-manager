# Git Repositories (`git_manager`)

Part of the **Git** app (`Repositories` tab). Lets you check and sync all local git checkouts under your workspace at once.

## How to Use It
- **Filter & Search:** Use `All`, `Dirty`, and `Gone` chips (or the stats bar) and the search box to find repos with uncommitted changes or deleted upstream branches.
- **Batch Commands:** Check one or more repositories and run **Fetch**, **Pull (FF)**, **Cleanup Gone**, **Rebase**, **GC**, or **Run All** — live command output streams right below the table.
- **Switch or Create Branches:** Enter a branch name in the checkout bar (with optional base version like `19.0`, `saas-19.4`, or `master` under **Options ▾**) and click **Checkout** across selected repos or `odoo`/`enterprise`.

The commands run `tools/git-helper.sh` of this app, or your own copy: `GIT_HELPER_PATH`, or `git-helper.sh` in your code folder or its `tools` folder. It needs bash 4 or newer (on a Mac: `brew install bash`).
