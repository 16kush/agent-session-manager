# End-to-end sandbox

Runs the real app against fake data so features can be checked by hand or in a browser
without touching your sessions, config, repos or databases. Not part of `pytest` or CI.

What `sandbox.sh up` creates, all under `$ASM_E2E_DIR` (default `${TMPDIR:-/tmp}/asm-e2e-$USER`):
- a fake `HOME` seeded with Claude, Gemini and agy sessions, plans and skills (`seed_sessions.py`);
- git repos with local upstreams (pull, fetch, rebase, dirty, stash, a linked worktree, a fake
  `odoo` repo with 17.0/18.0 branches and a stub `odoo-bin` for the runner and upgrade pipeline);
- stub `gh`, `gemini`, `agy` and `claude` commands that only log their calls;
- PostgreSQL databases named `asmqa_*` (the only names it ever creates or drops); every other
  database is hidden from the app with `KUSH_PG_EXCLUDE_DBS`;
- the app itself on `127.0.0.1:$ASM_E2E_PORT` (default 8799).

```bash
tests/e2e/sandbox.sh up          # set up and start
venv/bin/python tests/e2e/smoke.py   # read-only browser pass over every view (needs Playwright browsers)
venv/bin/python tests/e2e/flows.py   # Sessions flows that change sandbox data: remount, export, trash, compact button
tests/e2e/sandbox.sh restart     # after a code change
tests/e2e/sandbox.sh down        # stop processes, drop asmqa_* databases, keep files
tests/e2e/sandbox.sh wipe        # down + delete the sandbox folder
```

`smoke.py` aborts every mutating request except previews, so it never changes data. It fails
on page errors, console errors and API responses >= 400, and writes screenshots to
`$ASM_E2E_DIR/shots/smoke` and a summary to `$ASM_E2E_DIR/logs/smoke.json`.

The stub `odoo-bin` reads `$ASM_E2E_DIR/config/stub_control.json` to decide the exit code and
duration per stage (`test_prepare`, `update`, `test_check`, `default`) and logs each call to
`$ASM_E2E_DIR/logs/odoo-bin-stub.calls.log`.

Set `ASM_E2E_REAL_ODOO=/path/to/odoo` before `up` to add a runner version pointing at a real
checkout. It is used read-only by the runner; the upgrade pipeline only uses the fake repos.
