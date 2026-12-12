#!/usr/bin/env python3
"""Browser flows for the Sessions app against a running e2e sandbox (see sandbox.sh).

Unlike smoke.py these flows change sandbox data (they trash, restore and purge seeded
sessions), so they refuse to run without the sandbox marker. Each flow prints PASS/FAIL;
exit code 1 when any flow fails or the page logs an error.

    tests/e2e/sandbox.sh up
    venv/bin/python tests/e2e/flows.py
"""

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import sys
from urllib.parse import urlparse

from playwright.sync_api import Page, sync_playwright

QA = Path(
    os.environ.get("ASM_E2E_DIR") or f"{os.environ.get('TMPDIR', '/tmp')}/asm-e2e-{os.environ.get('USER', 'user')}"
)
BASE = f"http://127.0.0.1:{os.environ.get('ASM_E2E_PORT', '8799')}"

errors: list[str] = []


def api(page: Page, method: str, path: str) -> dict:
    """Same-origin call with the app's CSRF header."""
    return page.evaluate(
        """async ([method, path]) => {
            const r = await fetch(path, {method, headers: {"X-Requested-With": "kush-ui"}});
            return {status: r.status, body: await r.json().catch(() => null)};
        }""",
        [method, path],
    )


def open_app(page: Page, app_id: str) -> None:
    page.click(f'#view-nav .side-btn[data-app="{app_id}"]')
    page.wait_for_timeout(800)


def row_providers(page: Page) -> set[str]:
    return {t.strip().lower() for t in page.locator("#sessions-body td.col-provider .badge").all_text_contents()}


def flow_provider_pill_after_remount(page: Page) -> None:
    """A provider pill must still filter after re-entering the app once and twice.

    Stacked click listeners each toggle the filter, so an even number of them cancels out:
    checking both counts catches the leak whatever its parity.
    """
    for remounts in (1, 2):
        open_app(page, "git")
        open_app(page, "sessions")
        page.click('#stats-bar .stat-link[data-provider="gemini"]')
        page.wait_for_timeout(800)
        providers = row_providers(page)
        page.click('#stats-bar .stat-link[data-provider=""]')
        page.wait_for_timeout(800)
        assert providers == {"gemini"}, f"rows after gemini pill, {remounts} remount(s): {providers}"


def flow_filters_survive_remount(page: Page) -> None:
    page.fill("#search-input", "zz-no-such-session")
    page.check("#archived-toggle")
    page.click('#quick-chips .chip-btn[data-chip="pinned"]')
    page.wait_for_timeout(500)
    open_app(page, "git")
    open_app(page, "sessions")
    try:
        assert page.input_value("#search-input") == "zz-no-such-session", "search text lost"
        assert page.is_checked("#archived-toggle"), "archived toggle lost"
        assert "active" in page.get_attribute('#quick-chips .chip-btn[data-chip="pinned"]', "class"), "chip lost"
    finally:
        # Reset through the UI either way, so later flows see the full list.
        page.fill("#search-input", "x")
        page.fill("#search-input", "")
        page.check("#archived-toggle")
        page.uncheck("#archived-toggle")
        page.click('#quick-chips .chip-btn[data-chip="all"]')
        page.wait_for_timeout(800)


def flow_reopened_drawer_shows_messages(page: Page) -> None:
    """Closing the drawer must not leave the next session's chat empty.

    The shell empties the drawer tabs and body on close, so every open after the first
    used to render into detached nodes: no tabs, no messages.
    """
    titles = page.locator("#sessions-body tr .title-link")
    for i in range(3):
        titles.nth(i).click()
        page.wait_for_selector("#drawer:not([hidden])")
        page.wait_for_timeout(500)
        assert page.locator("#drawer-tabs [data-dtab=messages]").is_visible(), f"open {i + 1}: no drawer tabs"
        assert page.locator("#drawer-messages .msg, #drawer-messages p").count(), f"open {i + 1}: empty chat"
        page.click("#drawer-close")
        page.wait_for_timeout(200)


def flow_drawer_tabs_after_remount(page: Page) -> None:
    open_app(page, "git")
    open_app(page, "sessions")
    page.locator("#sessions-body tr .title-link").first.click()
    page.wait_for_selector("#drawer:not([hidden])")
    page.click('#drawer-tabs [data-dtab="timeline"]')
    assert page.is_visible("#drawer-timeline") and not page.is_visible("#drawer-messages")
    page.click('#drawer-tabs [data-dtab="messages"]')
    assert page.is_visible("#drawer-messages")


def flow_export_downloads(page: Page) -> None:
    with page.expect_download() as dl:
        page.click('#drawer button[title="Export Markdown"]')
    assert dl.value.suggested_filename.endswith(".md"), dl.value.suggested_filename
    page.click("#drawer-close")


def _trash_one(page: Page) -> str:
    sessions = api(page, "GET", "/api/sessions?provider=claude")["body"]["sessions"]
    victim = sessions[-1]
    res = api(page, "DELETE", f"/api/sessions/claude/{victim['id']}?permanent=false")
    assert res["status"] == 200, res
    return victim["id"]


def flow_trash_restore_and_purge(page: Page) -> None:
    restored = _trash_one(page)
    page.click("#trash-btn")
    page.wait_for_selector("#trash-dialog[open] .btn-restore")
    page.locator("#trash-dialog .btn-restore").first.click()
    page.wait_for_timeout(800)
    trash = api(page, "GET", "/api/trash")["body"]["items"]
    assert restored not in {t["session_id"] for t in trash}, "restore left the item in trash"

    purged = _trash_one(page)
    page.click("#trash-close-btn")
    page.click("#trash-btn")
    page.wait_for_selector("#trash-dialog[open] .btn-purge")
    page.locator("#trash-dialog .btn-purge").first.click()
    page.wait_for_selector("#confirm-dialog[open]")
    page.click("#confirm-ok")
    page.wait_for_timeout(800)
    trash = api(page, "GET", "/api/trash")["body"]["items"]
    assert purged not in {t["session_id"] for t in trash}, "purge left the item in trash"
    page.click("#trash-close-btn")


def _drawer_buttons_for(page: Page, provider: str) -> list[str]:
    page.click(f'#stats-bar .stat-link[data-provider="{provider}"]')
    page.wait_for_timeout(800)
    # An idle session: Compact is never offered on a running one.
    idle = next(
        s["id"]
        for s in api(page, "GET", f"/api/sessions?provider={provider}")["body"]["sessions"]
        if s["provider"] == provider and s["status"] != "active"
    )
    page.locator(f'#sessions-body tr:has-text("#{idle[:8]}") .title-link').first.click()
    page.wait_for_selector("#drawer:not([hidden])")
    page.wait_for_timeout(300)
    labels = [t.strip() for t in page.locator("#drawer-actions button").all_text_contents()]
    page.click("#drawer-close")
    return labels


def flow_compact_only_where_the_cli_can(page: Page) -> None:
    """Compact runs each CLI's own command; gemini has none, so its drawer has no button."""
    try:
        assert "Compact" in _drawer_buttons_for(page, "claude"), "claude drawer lost Compact"
        assert "Compact" not in _drawer_buttons_for(page, "gemini"), "gemini drawer offers Compact"
    finally:
        page.click('#stats-bar .stat-link[data-provider=""]')
        page.wait_for_timeout(800)


def _db_rows(page: Page) -> list[str]:
    return page.locator("#odoo-db-tbody tr[data-db]").evaluate_all("rows => rows.map(r => r.dataset.db)")


def flow_db_manager_sorts_by_size(page: Page) -> None:
    """Size sorts by bytes, biggest first on the first click, smallest first on the second.

    Read-only: it lists databases and never drops or clones one.
    """
    dbs = api(page, "GET", "/api/odoo/dbs")["body"]["databases"]
    assert len({d["size_bytes"] for d in dbs}) > 1, "need two databases of different sizes"
    by_name = {d["name"]: d["size_bytes"] for d in dbs}
    open_app(page, "odoo")
    page.wait_for_selector("#odoo-db-tbody tr[data-db]")
    size_th = page.locator('#odoo-db-table th[data-sort="size"]')
    try:
        size_th.click()
        page.wait_for_timeout(300)
        desc = [by_name[n] for n in _db_rows(page)]
        assert desc == sorted(desc, reverse=True), f"first click not biggest first: {desc}"
        assert size_th.get_attribute("aria-sort") == "descending"
        size_th.click()
        page.wait_for_timeout(300)
        asc = [by_name[n] for n in _db_rows(page)]
        assert asc == sorted(asc), f"second click not smallest first: {asc}"
        assert size_th.get_attribute("aria-sort") == "ascending"
        assert page.locator("#odoo-db-table th.sort-active").count() == 1
    finally:
        open_app(page, "sessions")


def flow_broken_module_says_so(page: Page) -> None:
    """A module that fails to load (stale cache, bad deploy) shows an error, not a blank page."""
    stale = "export const els = {};\n"  # an old view.js without the exports index.js needs
    page.route(
        "**/agent_session_manager/static/view.js", lambda r: r.fulfill(body=stale, content_type="text/javascript")
    )
    seen_before = len(errors)
    try:
        page.reload()
        page.wait_for_selector("#view-nav .side-btn")
        page.wait_for_selector("#module-root .module-error", timeout=8000)
        text = page.locator("#module-root .module-error").inner_text()
        assert "Agent Sessions" in text, text
        assert "ensureDrawerSkeleton" in text or "export" in text, text
        assert page.locator("#module-root .module-error button", has_text="Reload").count() == 1
        assert page.locator("#stats-bar").inner_text().strip() != "Loading...", "stats bar still says Loading..."
    finally:
        del errors[seen_before:]  # the failure is expected here; it is logged on purpose
        page.unroute("**/agent_session_manager/static/view.js")
        page.reload()
        page.wait_for_selector("#sessions-body tr")


def flow_scripts_load_from_versioned_urls(page: Page) -> None:
    """Every script comes from /v/<version>/: copies cached under older URLs can never be used."""
    scripts: list[str] = []
    listener = lambda req: scripts.append(req.url) if req.resource_type == "script" else None  # noqa: E731
    page.on("request", listener)
    try:
        page.reload()
        page.wait_for_selector("#sessions-body tr")
        for app in page.locator("#view-nav .side-btn").all():
            app.click()
            page.wait_for_timeout(400)
        paths = sorted({urlparse(u).path for u in scripts})
        assert any(p.endswith("/agent_session_manager/static/view.js") for p in paths), paths
        stray = [p for p in paths if not p.startswith("/v/")]
        assert not stray, f"unversioned scripts: {stray}"
        assert len({p.split("/")[2] for p in paths}) == 1, f"mixed versions: {paths}"
    finally:
        page.remove_listener("request", listener)
        open_app(page, "sessions")
        page.wait_for_selector("#sessions-body tr")


FLOWS: list[Callable[[Page], None]] = [
    flow_reopened_drawer_shows_messages,
    flow_provider_pill_after_remount,
    flow_filters_survive_remount,
    flow_drawer_tabs_after_remount,
    flow_export_downloads,
    flow_trash_restore_and_purge,
    flow_compact_only_where_the_cli_can,
    flow_db_manager_sorts_by_size,
    flow_broken_module_says_so,
    flow_scripts_load_from_versioned_urls,
]


def main() -> int:
    if not (QA / ".asm-e2e-sandbox").is_file():
        print(f"no e2e sandbox at {QA}; run tests/e2e/sandbox.sh up first")
        return 2
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 950}, accept_downloads=True)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text[:300]}") if m.type == "error" else None)
        page.goto(BASE)
        page.wait_for_selector("#view-nav .side-btn")
        open_app(page, "sessions")
        page.wait_for_selector("#sessions-body tr")
        for flow in FLOWS:
            try:
                flow(page)
                print(f"PASS {flow.__name__}")
            except Exception as e:  # noqa: BLE001 - report every flow
                failed += 1
                print(f"FAIL {flow.__name__}: {e}")
                page.keyboard.press("Escape")
        browser.close()
    for e in errors:
        print(e)
    return 1 if failed or errors else 0


if __name__ == "__main__":
    sys.exit(main())
