"""First-run page and settings: whose console it is, the code folder, and which modules to load."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter

from core.errors import BadRequest, Conflict
from core.findings import look_around
from core.module_api import MODULES_DIR, ModuleManifest, disabled_module_ids, discover_modules, enabled_module_ids
from core.settings import MAX_NAME_LEN, OLD_CONFIG_NAME, config_dir, env_setting, load_settings, owner_name, save_settings
from core.store import StoreCorruptError
from core.workspace import discover_repos, workspace_root

FOLDER_NAMES = (
    "Workspace", "workspace", "src", "code", "Code", "projects", "Projects", "dev", "Developer", "git", "repos", "odoo",
    "Documents/GitHub",
)


def all_modules() -> list[ModuleManifest]:
    return discover_modules(allowlist={p.name for p in MODULES_DIR.iterdir() if p.is_dir()})


def setup_needed(home: Path | None = None) -> bool:
    """True until something was chosen; whoever used the console before the first-run page existed skips it."""
    config = config_dir(home)
    return not (config / "config.json").exists() and not (config.parent / OLD_CONFIG_NAME).is_dir()


def _suggested_folders(home: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()  # on a Mac, src and Src are one folder
    for name in FOLDER_NAMES:
        path = home / name
        try:
            stat = path.stat()
        except OSError:
            continue
        if not path.is_dir() or (stat.st_dev, stat.st_ino) in seen:
            continue
        seen.add((stat.st_dev, stat.st_ino))
        found.append({"path": str(path), "repos": len(discover_repos(path))})
    return sorted(found, key=lambda f: -f["repos"])


def _folder(raw: Any) -> Path:
    text = str(raw or "").strip()
    if not text or len(text) > 1000 or not text.isprintable():
        raise BadRequest("Choose the folder with your code.")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise BadRequest("Write the whole path of the folder, for example ~/Workspace.")
    try:
        if path.is_dir():
            return path.resolve()
    except OSError:
        pass
    raise BadRequest(f"There is no folder {path}.")


def _fixed() -> dict[str, bool]:
    """What the environment sets: it wins over the saved settings, so the page doesn't change it."""
    return {
        "workspace": bool(env_setting("WORKSPACE_DIR")),
        "modules": bool(env_setting("MODULES") or env_setting("DISABLED_MODULES")),
    }


def describe(home: Path, workspace: str = "") -> dict[str, Any]:
    first = setup_needed(home)
    folders = _suggested_folders(home)
    if workspace:
        folder = _folder(workspace)
    elif first and not env_setting("WORKSPACE_DIR") and folders:
        folder = Path(folders[0]["path"])
    else:
        folder = workspace_root()
    found = look_around(folder, home)
    allowed, disabled = enabled_module_ids(), disabled_module_ids()
    modules = []
    for mod in all_modules():
        missing = mod.missing(found) if mod.missing else ""
        on = not missing if first else (mod.id in allowed if allowed is not None else mod.id not in disabled)
        modules.append({
            "id": mod.id, "title": mod.title, "about": mod.about, "missing": missing, "on": on,
        })
    return {
        "first_run": first,
        "name": owner_name(home),
        "workspace": str(folder),
        "repos": found.repos,
        "folders": folders,
        "modules": modules,
        "fixed": _fixed(),
    }


def save(home: Path, payload: dict[str, Any]) -> None:
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_NAME_LEN or not name.isprintable():
        raise BadRequest(f"Write a name of at most {MAX_NAME_LEN} characters.")
    values: dict[str, Any] = {"name": name.strip()}
    fixed = _fixed()
    if not fixed["workspace"]:
        values["workspace"] = str(_folder(payload.get("workspace")))
    if not fixed["modules"]:
        known = {mod.id: mod for mod in all_modules()}
        chosen = payload.get("modules")
        if not isinstance(chosen, list) or not chosen or not all(isinstance(x, str) and x in known for x in chosen):
            raise BadRequest("Choose at least one module.")
        wanted = set(chosen)
        for mod_id in chosen:
            wanted.update(known[mod_id].depends)
        values["disabled_modules"] = sorted(set(known) - wanted)
    try:
        save_settings(values, home)
    except StoreCorruptError as exc:
        raise Conflict(f"{exc}. Correct or remove that file first.") from exc


def build_router(home: Path, reload: Callable[[], None] | None) -> APIRouter:
    router = APIRouter()

    @router.get("/api/setup")
    def get_setup(workspace: str = "") -> dict[str, Any]:
        return describe(home, workspace)

    @router.post("/api/setup")
    def post_setup(payload: dict[str, Any]) -> dict[str, Any]:
        save(home, payload)
        if reload is not None:
            reload()
        return {"saved": True}

    return router
