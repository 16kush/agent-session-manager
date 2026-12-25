"""Module manifest contract and dynamic discovery for Agent Session Manager."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter

from core.findings import Finding
from core.settings import env_setting, load_settings

MODULES_DIR = Path(__file__).resolve().parent.parent / "modules"


@dataclass(frozen=True)
class NavTab:
    """Navigation tab exposed by a module in the shell topbar."""

    id: str
    label: str
    shortcut: str = ""
    has_live_dot: bool = False


@dataclass(frozen=True)
class ModuleContext:
    """Runtime paths and per-module config injected into `ModuleManifest.build(ctx)`."""

    home: Path
    config_dir: Path
    workspace_root: Path
    kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass
class ModuleRuntime:
    """Runtime hooks returned by `ModuleManifest.build(ctx)`."""

    router: APIRouter | None = None
    fingerprint: Callable[[], str] | None = None
    badge_counts: Callable[[], dict[str, int | str]] | None = None
    on_shutdown: Callable[[], None] | None = None


@dataclass(frozen=True)
class ModuleManifest:
    """Contract exported as `MODULE` by every `modules/<id>/module.py`."""

    id: str
    title: str
    static_dir: Path
    about: str = ""  # one line for the settings page
    missing: Callable[[Finding], str] | None = None  # what to do before the module is useful, or ""
    nav_tabs: tuple[NavTab, ...] = ()
    depends: tuple[str, ...] = ()
    css: tuple[str, ...] = ()
    api_prefix: str = ""
    build: Callable[[ModuleContext], ModuleRuntime] | None = None
    build_router: Callable[..., APIRouter] | None = None
    fingerprint: Callable[[], str] | None = None
    badge_counts: Callable[[], dict[str, int | str]] | None = None
    entry_js: str = "index.js"
    order: int = 100
    app_id: str = ""
    app_title: str = ""
    app_order: int = 100


def enabled_module_ids() -> set[str] | None:
    """Return explicit module allowlist from the `ASM_MODULES` env, or None for all."""
    raw = env_setting("MODULES")
    if not raw:
        return None
    return {part.strip() for part in raw.split(",") if part.strip()}


def disabled_module_ids() -> set[str]:
    """Modules switched off: `disabled_modules` in the app config plus the `ASM_DISABLED_MODULES` env.

    The code stays in place; removing an id from the list brings the module back on the next start.
    """
    raw = env_setting("DISABLED_MODULES")
    ids = {part.strip() for part in raw.split(",") if part.strip()}
    listed = load_settings().get("disabled_modules")
    if isinstance(listed, list):
        ids.update(str(x).strip() for x in listed if str(x).strip())
    return ids


def sort_by_depends(manifests: list[ModuleManifest]) -> list[ModuleManifest]:
    """Order manifests so each module's `depends` load first, preserving `(order, id)` order."""
    by_id = {m.id: m for m in manifests}
    ordered: list[ModuleManifest] = []
    state: dict[str, int] = {}  # 1 = visiting, 2 = done

    def _visit(m: ModuleManifest) -> None:
        st = state.get(m.id, 0)
        if st == 2:
            return
        if st == 1:
            raise RuntimeError(f"Cyclic module dependency involving {m.id!r}")
        state[m.id] = 1
        for dep in m.depends:
            if dep not in by_id:
                raise RuntimeError(f"Module {m.id!r} depends on missing/disabled module {dep!r}")
            _visit(by_id[dep])
        state[m.id] = 2
        ordered.append(m)

    for m in manifests:
        _visit(m)
    return ordered


def discover_modules(modules_dir: Path = MODULES_DIR, allowlist: set[str] | None = None) -> list[ModuleManifest]:
    """Discover and import enabled `modules/*/module.py` manifests sorted by `(order, id)` and `depends`."""
    if not modules_dir.is_dir():
        return []
    allowed = allowlist if allowlist is not None else enabled_module_ids()
    # An explicit allowlist (tests, ASM_MODULES) wins; otherwise honour the disabled list.
    disabled = disabled_module_ids() if allowed is None else set()
    manifests: list[ModuleManifest] = []
    for entry in sorted(modules_dir.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_dir():
            continue
        mod_file = entry / "module.py"
        if not mod_file.is_file() or mod_file.is_symlink():
            continue
        if allowed is not None and entry.name not in allowed:
            continue
        if entry.name in disabled:
            continue
        pkg = importlib.import_module(f"modules.{entry.name}.module")
        manifest = getattr(pkg, "MODULE", None)
        if isinstance(manifest, ModuleManifest):
            manifests.append(manifest)
    manifests.sort(key=lambda m: (m.order, m.id))
    return sort_by_depends(manifests)
