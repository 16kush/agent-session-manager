"""Read saved reviews and persist per-review ticks/notes (`<id>.state.json`).

Reviews are written by `tools/review_hook.py`, or by a workspace's own hooks (see `core.workspace.reviews_dir`).
Review files themselves are never modified; ticks and line notes live in `<id>.state.json`.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

from core.fs_utils import read_json_dict, write_json
from core.workspace import own_reviews_dir, reviews_dir

ID_RE = re.compile(r"[0-9]{8}-[0-9]{6}-\w{1,8}(?:-\d{1,3})?")
HUNK_RE = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)")
MAX_NOTE_LEN = 4000
MAX_FILES_STATE = 500
MAX_NOTES_PER_FILE = 500

_META_CACHE: dict[Path, tuple[int, int, dict[str, Any]]] = {}


def hooks_installed(root: Path | None = None) -> bool:
    """Whether something records reviews: our hooks in Claude Code's settings, or the workspace's own."""
    if reviews_dir(root) != own_reviews_dir():
        return True
    folder = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    path = (Path(folder).expanduser() if folder else Path.home() / ".claude") / "settings.json"
    try:
        return "tools/review_hook.py" in path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def _unquote(text: str) -> str:
    """Unquote a git path (without stripping any `a/` or `b/` prefix)."""
    text = text.rstrip("\t")
    if text.startswith('"') and text.endswith('"'):
        text = text[1:-1].replace('\\"', '"').replace("\\t", "\t").replace("\\\\", "\\")
    return text


def _path(text: str) -> str | None:
    """`a/dir/file.py` -> `dir/file.py`; git quotes a name with a tab or a quote."""
    text = _unquote(text)
    return None if text == "/dev/null" else text[2:]


def _split_diff_git(names: str) -> tuple[str | None, str | None]:
    """Parse `diff --git <a_path> <b_path>` without assuming both paths share length."""
    if names.startswith('"'):
        i = 1
        while i < len(names):
            if names[i] == "\\":
                i += 2
                continue
            if names[i] == '"':
                left = names[: i + 1]
                right = names[i + 1 :].lstrip(" ")
                return _path(left), _path(right)
            i += 1
    half = names[: len(names) // 2]
    rest = names[len(names) // 2 :]
    if rest.startswith(" b/") and half.startswith("a/") and half[2:] == rest[3:]:
        return half[2:], rest[3:]
    idx = names.rfind(" b/")
    if idx != -1 and names.startswith("a/"):
        return _path(names[:idx]), _path(names[idx + 1 :])
    return _path(half), _path(half)


def _patch_counts(patch: str) -> tuple[int, int]:
    """Fast `(+added, -removed)` scan over unified diff hunks without building rows."""
    added = removed = old_left = new_left = 0
    for line in patch.split("\n"):
        if old_left > 0 or new_left > 0:
            kind = line[:1]
            if kind == "\\":
                continue
            if kind != "+":
                old_left -= 1
            if kind != "-":
                new_left -= 1
            added += kind == "+"
            removed += kind == "-"
        elif match := HUNK_RE.match(line):
            old_left, new_left = int(match[2] or 1), int(match[4] or 1)
    return added, removed


def parse_patch(patch: str) -> list[dict[str, Any]]:
    """Files with their hunks. A row is [kind, old line, new line, text], kind being " ", "-" or "+"."""
    files: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    raw_old = raw_new = ""
    old_left = new_left = old_no = new_no = 0
    for line in patch.split("\n"):
        if old_left > 0 or new_left > 0:
            kind, text = line[:1] or " ", line[1:]
            if kind == "\\":
                # Keep trailing-newline mismatch visible as a marker on the file
                prev = current["hunks"][-1]["rows"][-1] if current.get("hunks") and current["hunks"][-1]["rows"] else None
                if prev is not None:
                    side = "old" if prev[0] == "-" else "new"
                    ln = prev[1] if side == "old" else prev[2]
                    if ln is not None:
                        current.setdefault("no_eof_nl", []).append(f"{side}:{ln}")
                continue
            row = [kind, None, None, text.rstrip("\r")]
            if kind != "+":
                row[1], old_no, old_left = old_no, old_no + 1, old_left - 1
            if kind != "-":
                row[2], new_no, new_left = new_no, new_no + 1, new_left - 1
            current["added"] += kind == "+"
            current["removed"] += kind == "-"
            current["hunks"][-1]["rows"].append(row)
        elif line.startswith("diff --git "):
            names = line[len("diff --git "):]
            old_p, new_p = _split_diff_git(names)
            raw_old, raw_new = f"a/{old_p}" if old_p is not None else "", f"b/{new_p}" if new_p is not None else ""
            current = {
                "path": new_p or old_p or "",
                "old_path": old_p if old_p and new_p and old_p != new_p else None,
                "status": "changed",
                "added": 0,
                "removed": 0,
                "binary": False,
                "hunks": [],
            }
            files.append(current)
        elif match := HUNK_RE.match(line):
            old_no, new_no = int(match[1]), int(match[3])
            old_left, new_left = int(match[2] or 1), int(match[4] or 1)
            current["hunks"].append({"title": match[5], "rows": []})
        elif line.startswith("new file"):
            current["status"] = "new"
        elif line.startswith("deleted file"):
            current["status"] = "deleted"
        elif line.startswith("old mode "):
            current["old_mode"] = line[len("old mode "):].strip()
        elif line.startswith("new mode "):
            current["new_mode"] = line[len("new mode "):].strip()
            if current["status"] == "changed":
                current["status"] = "mode"
        elif line.startswith("rename from "):
            val = _unquote(line[len("rename from "):])
            current.update(status="renamed", old_path=val[2:] if val == raw_old and val.startswith("a/") else val)
        elif line.startswith("rename to "):
            val = _unquote(line[len("rename to "):])
            current["path"] = val[2:] if val == raw_new and val.startswith("b/") else val
        elif line.startswith("copy from "):
            val = _unquote(line[len("copy from "):])
            current.update(status="copied", old_path=val[2:] if val == raw_old and val.startswith("a/") else val)
        elif line.startswith("copy to "):
            val = _unquote(line[len("copy to "):])
            current["path"] = val[2:] if val == raw_new and val.startswith("b/") else val
        elif line.startswith("--- ") or line.startswith("+++ "):
            current["path"] = _path(line[4:]) or current["path"]
        elif line.startswith("Binary files "):
            current["binary"] = True
    for f in files:
        if f.get("status") == "mode" and (f["added"] or f["removed"]):
            f["status"] = "changed"
    return files


def _load(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("parts"), list) else None


def _meta_for(path: Path) -> dict[str, Any] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    key = path.resolve()
    cached = _META_CACHE.get(key)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    data = _load(path)
    if data is None:
        return None
    repos = []
    total_added = total_removed = 0
    for p in data["parts"]:
        if not isinstance(p, dict):
            continue
        added = p.get("added")
        removed = p.get("removed")
        if not isinstance(added, int) or not isinstance(removed, int):
            added, removed = _patch_counts(str(p.get("patch") or ""))
        total_added += added
        total_removed += removed
        repos.append({
            "repo": str(p.get("repo") or ""),
            "branch": str(p.get("branch") or ""),
            "files": int(p.get("files") or 0),
            "added": added,
            "removed": removed,
        })
    meta = {
        "id": path.stem,
        "session": str(data.get("session") or ""),
        "created": data.get("created") or 0,
        "question": str(data.get("question") or ""),
        "task_prompt": str(data.get("task_prompt") or ""),
        "summary": str(data.get("summary") or ""),
        "skipped": int(data.get("skipped") or 0),
        "total_added": total_added,
        "total_removed": total_removed,
        "repos": repos,
    }
    _META_CACHE[key] = (st.st_mtime_ns, st.st_size, meta)
    return meta


def _review_files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        (p for p in folder.glob("*.json") if ID_RE.fullmatch(p.stem)),
        key=lambda p: p.name,
        reverse=True,
    )


def _state_path(review_id: str, root: Path | None = None) -> Path:
    return reviews_dir(root) / f"{review_id}.state.json"


def _clean_state(raw: dict[str, Any]) -> dict[str, Any]:
    done_in = raw.get("done")
    done: dict[str, int] = {}
    if isinstance(done_in, dict):
        for k, v in list(done_in.items())[:MAX_FILES_STATE]:
            if isinstance(k, str) and v:
                done[k[:512]] = 1
    notes_in = raw.get("notes")
    notes: dict[str, dict[str, str]] = {}
    if isinstance(notes_in, dict):
        for fkey, fmap in list(notes_in.items())[:MAX_FILES_STATE]:
            if not isinstance(fkey, str) or not isinstance(fmap, dict):
                continue
            cleaned: dict[str, str] = {}
            for lkey, text in list(fmap.items())[:MAX_NOTES_PER_FILE]:
                if isinstance(lkey, str) and isinstance(text, str):
                    val = text.strip()[:MAX_NOTE_LEN]
                    if val:
                        cleaned[lkey[:64]] = val
            if cleaned:
                notes[fkey[:512]] = cleaned
    return {"done": done, "notes": notes}


def get_review_state(review_id: str, root: Path | None = None) -> dict[str, Any]:
    if not ID_RE.fullmatch(review_id):
        raise ValueError("Not a review id")
    return _clean_state(read_json_dict(_state_path(review_id, root)))


def save_review_state(review_id: str, payload: dict[str, Any], root: Path | None = None) -> dict[str, Any]:
    if not ID_RE.fullmatch(review_id):
        raise ValueError("Not a review id")
    if not (reviews_dir(root) / f"{review_id}.json").is_file():
        raise FileNotFoundError("This review is gone, or was never saved")
    state = _clean_state(payload)
    write_json(_state_path(review_id, root), state)
    return state


def list_reviews(root: Path | None = None, limit: int = 100) -> dict[str, Any]:
    folder = reviews_dir(root)
    found = []
    for path in _review_files(folder)[:limit]:
        meta = _meta_for(path)
        if not meta:
            continue
        state = _clean_state(read_json_dict(folder / f"{path.stem}.state.json"))
        note_count = sum(len(x) for x in state["notes"].values())
        found.append({**meta, "reviewed_count": len(state["done"]), "note_count": note_count})
    return {"reviews": found}


def count_reviews(root: Path | None = None) -> int:
    return sum(1 for p in _review_files(reviews_dir(root)) if _meta_for(p) is not None)


def get_review(review_id: str, root: Path | None = None) -> dict[str, Any]:
    if not ID_RE.fullmatch(review_id):
        raise ValueError("Not a review id")
    data = _load(reviews_dir(root) / f"{review_id}.json")
    if data is None:
        raise FileNotFoundError("This review is gone, or was never saved")
    for part in data["parts"]:
        if isinstance(part, dict):
            part["files_shown"] = parse_patch(str(part.pop("patch", "") or ""))
    data["state"] = get_review_state(review_id, root)
    return data


def reviews_fingerprint(root: Path | None = None) -> str:
    folder = reviews_dir(root)
    if not folder.is_dir():
        return ""
    h = hashlib.blake2b(digest_size=8)
    items = []
    for p in folder.glob("*.json"):
        stem = p.stem[:-6] if p.stem.endswith(".state") else p.stem
        if not ID_RE.fullmatch(stem):
            continue
        try:
            st = p.stat()
            items.append((p.name, st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    items.sort()
    h.update(json.dumps(items).encode())
    return h.hexdigest()
