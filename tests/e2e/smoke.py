#!/usr/bin/env python3
"""Read-only browser smoke test for a running e2e sandbox (see sandbox.sh).

Visits every app and sub-tab, tries the global shortcuts, theme and light/dark toggle,
opens the first row's drawer where a table has rows, and screenshots each view. Every
mutating request is aborted except preview/preflight calls, so the smoke test never
changes data. Exit code 1 when the page throws, logs a console error, or an API call
returns >= 400.

    tests/e2e/sandbox.sh up
    venv/bin/python tests/e2e/smoke.py            # PLAYWRIGHT_BROWSERS_PATH if browsers live elsewhere
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from playwright.sync_api import Request, Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

QA = Path(
    os.environ.get("ASM_E2E_DIR") or f"{os.environ.get('TMPDIR', '/tmp')}/asm-e2e-{os.environ.get('USER', 'user')}"
)
BASE = f"http://127.0.0.1:{os.environ.get('ASM_E2E_PORT', '8799')}"
SHOTS = QA / "shots" / "smoke"
READ_ONLY_POSTS = ("/api/odoo/command-preview", "/api/odoo/upgrade/preview")

errors: list[str] = []
blocked: list[str] = []
notes: list[str] = []


def guard(route: Route, request: Request) -> None:
    path = request.url.removeprefix(BASE).split("?", 1)[0]
    if request.method in ("GET", "HEAD") or path in READ_ONLY_POSTS:
        route.continue_()
        return
    blocked.append(f"{request.method} {path}")
    route.abort()


def main() -> int:
    if not (QA / ".asm-e2e-sandbox").is_file():
        print(f"no e2e sandbox at {QA}; run tests/e2e/sandbox.sh up first")
        return 2
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        page.route("**/api/**", guard)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text[:300]}") if m.type == "error" else None)
        page.on(
            "response",
            lambda r: (
                errors.append(f"HTTP {r.status} {r.request.method} {r.url.removeprefix(BASE)}")
                if r.status >= 400
                else None
            ),
        )

        page.goto(BASE)
        page.wait_for_selector("#view-nav .side-btn")
        page.wait_for_timeout(1500)
        apps = page.locator("#view-nav .side-btn")
        visited = []
        for i in range(apps.count()):
            apps.nth(i).click()
            page.wait_for_timeout(1200)
            subs = page.locator("#app-subnav .subnav-btn")
            for j in range(max(subs.count(), 1)):
                if subs.count():
                    subs.nth(j).click()
                    page.wait_for_timeout(1200)
                    label = subs.nth(j).inner_text().split("\n")[0].strip()
                else:
                    label = apps.nth(i).inner_text().split("\n")[0].strip()
                slug = "".join(c if c.isalnum() else "-" for c in label.lower()).strip("-")
                page.screenshot(path=str(SHOTS / f"{i}-{j}-{slug}.png"))
                rows = page.locator("#module-root tbody tr:visible")
                if rows.count() and not rows.first.locator("td[colspan]").count():
                    try:
                        opener = rows.first.locator(".title-link, .preview-btn")
                        target = (
                            opener.first
                            if opener.count()
                            else rows.first.locator("td:not(:has(button)):not(:has(input))").first
                        )
                        target.click(timeout=3000)
                    except PlaywrightTimeoutError:
                        notes.append(f"{label}: first row not clickable")
                    page.wait_for_timeout(600)
                    if not page.locator("#drawer:not([hidden])").count():
                        notes.append(f"{label}: first row opened no drawer")
                    else:
                        page.screenshot(path=str(SHOTS / f"{i}-{j}-{slug}-drawer.png"))
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(300)
                for dialog in ("#confirm-dialog[open]", "#cmd-dialog[open]", "dialog[open]"):
                    if page.locator(dialog).count():
                        notes.append(f"{label}: closed a dialog left open ({dialog})")
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(200)
                visited.append(label)

        page.locator("body").click(position={"x": 5, "y": 5})
        for key in "1234567890":
            page.keyboard.press(key)
            page.wait_for_timeout(500)
        page.keyboard.press("Control+k")
        page.wait_for_timeout(300)
        if not page.locator("#cmd-dialog[open]").count():
            errors.append("Ctrl+K did not open the command palette")
        page.keyboard.press("Escape")
        page.select_option("#theme-select", index=1)
        page.click("#mode-toggle")
        page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS / "theme-switched.png"))
        browser.close()

    report = {"visited": visited, "errors": errors, "notes": notes, "blocked_mutations": sorted(set(blocked))}
    (QA / "logs").mkdir(parents=True, exist_ok=True)
    (QA / "logs" / "smoke.json").write_text(json.dumps(report, indent=1))
    print(f"visited {len(visited)} views: {', '.join(visited)}")
    print(f"blocked {len(blocked)} mutating requests (expected, smoke is read-only)")
    for note in notes:
        print("  note", note)
    for err in errors:
        print("  ERROR", err)
    print(f"{len(errors)} error(s); screenshots in {SHOTS}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
