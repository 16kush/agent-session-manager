from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from modules.agent_session_manager.models import CompactResult, DeleteResult, MessagePreview, SessionDetail, SessionSummary, TimelineStep, UpdateSessionRequest
from modules.agent_session_manager.providers.base import (
    ProviderAdapter,
    apply_file_deletion,
    failed_delete_result,
    file_contains_text,
    file_mtime_iso,
    format_resume_cmd,
    resolve_cli,
    run_cli_compact,
)
from modules.agent_session_manager.services.trash import DEFAULT_TRASH_DIR, path_size


def _decode_project_slug(slug: str) -> str:
    return "/" + slug[1:].replace("-", "/") if slug.startswith("-") else slug


def _count_compact_boundaries(jsonl_path: Path) -> int:
    """How many times Claude has compacted this transcript (one `compact_boundary` record each)."""
    try:
        with jsonl_path.open("r", encoding="utf-8", errors="replace") as fh:
            return sum(1 for line in fh if '"compact_boundary"' in line)
    except OSError:
        return 0


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            item.get("text", "").strip()
            for item in content
            if isinstance(item, dict) and item.get("type") == "text" and item.get("text")
        ]
        return "\n".join(parts).strip()
    return ""


def _extract_tool_steps(content: Any, ts: str | None, start_idx: int) -> list[TimelineStep]:
    if not isinstance(content, list):
        return []
    steps: list[TimelineStep] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "tool_use":
            continue
        name = str(item.get("name") or "tool")
        inp = item.get("input") or {}
        detail = ""
        if isinstance(inp, dict):
            detail = str(
                inp.get("file_path")
                or inp.get("path")
                or inp.get("command")
                or inp.get("pattern")
                or inp.get("description")
                or inp.get("query")
                or ""
            )[:180]
        steps.append(TimelineStep(step=start_idx + len(steps) + 1, kind="tool", name=name, detail=detail, timestamp=ts or None))
    return steps


def _is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class ClaudeProvider(ProviderAdapter):
    name = "claude"

    def __init__(
        self,
        base_dir: Path | None = None,
        trash_dir: Path = DEFAULT_TRASH_DIR,
    ) -> None:
        self.base_dir = base_dir or (Path.home() / ".claude")
        self.trash_dir = trash_dir
        self._summary_cache: dict[Path, tuple[int, int, str, str, str, int, int]] = {}
        self._path_cache: dict[str, tuple[Path, Path]] = {}

    def _active_session_ids(self) -> set[str]:
        active: set[str] = set()
        sessions_dir = self.base_dir / "sessions"
        if not sessions_dir.is_dir():
            return active
        for f in sessions_dir.glob("*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                sid, pid = data.get("sessionId"), data.get("pid")
                if sid and isinstance(pid, int) and _is_pid_alive(pid):
                    active.add(sid)
            except (OSError, json.JSONDecodeError):
                continue
        return active

    def _session_paths(self, project_dir: Path, session_id: str) -> list[Path]:
        candidates = [
            project_dir / f"{session_id}.jsonl",
            project_dir / session_id,
            self.base_dir / "file-history" / session_id,
            self.base_dir / "session-env" / session_id,
        ]
        return [p for p in candidates if p.exists()]

    def _parse_jsonl(
        self, jsonl_path: Path, max_messages: int | None = None
    ) -> tuple[str, str, str, int, list[MessagePreview], list[TimelineStep], str]:
        custom_title = ai_title = summary_title = first_prompt = created_at = updated_at = cwd = ""
        msg_count = 0
        messages: list[MessagePreview] = []
        timeline: list[TimelineStep] = []

        try:
            with jsonl_path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    if max_messages == 0 and not any(
                        tok in line for tok in ('"user"', '"assistant"', '"custom-title"', '"ai-title"', '"summary"')
                    ):
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    ts = obj.get("timestamp") or ""
                    if ts:
                        created_at = created_at or ts
                        updated_at = ts
                    if not cwd and obj.get("cwd"):
                        cwd = str(obj["cwd"]).strip()

                    rec_type = obj.get("type")
                    if rec_type == "custom-title" and obj.get("customTitle"):
                        custom_title = str(obj["customTitle"]).strip()
                        continue
                    if rec_type == "ai-title" and obj.get("aiTitle"):
                        ai_title = str(obj["aiTitle"]).strip()
                        continue
                    if rec_type == "summary" and obj.get("summary"):
                        summary_title = str(obj["summary"]).strip()
                        continue
                    if rec_type not in ("user", "assistant"):
                        continue

                    raw_content = (obj.get("message") or {}).get("content")
                    if max_messages is None or len(timeline) < 200:
                        if rec_type == "assistant":
                            timeline.extend(_extract_tool_steps(raw_content, ts or None, len(timeline)))
                    text = _extract_text(raw_content)
                    if not text:
                        continue

                    msg_count += 1
                    if rec_type == "user":
                        if not first_prompt:
                            first_prompt = text.splitlines()[0].strip()[:120]
                        if max_messages is None or len(timeline) < 200:
                            timeline.append(TimelineStep(step=len(timeline) + 1, kind="user", name="User Prompt", detail=text.splitlines()[0].strip()[:180], timestamp=ts or None))
                    if max_messages is None or len(messages) < max_messages:
                        messages.append(MessagePreview(role=rec_type, text=text[:2000], timestamp=ts or None))
        except OSError:
            pass

        if not updated_at and jsonl_path.exists():
            updated_at = file_mtime_iso(jsonl_path)
            created_at = created_at or updated_at

        if custom_title and ai_title and custom_title != ai_title:
            title = f"{custom_title} — {ai_title}"
        else:
            title = custom_title or ai_title or summary_title or first_prompt or jsonl_path.stem

        return title[:140], created_at, updated_at, msg_count, messages, timeline, cwd

    def _build_summary(
        self, proj: Path, jsonl_path: Path, active_ids: set[str], max_messages: int | None = 0
    ) -> tuple[SessionSummary, list[MessagePreview], list[TimelineStep]]:
        sid = jsonl_path.stem
        cwd = ""
        if max_messages == 0:
            try:
                st = jsonl_path.stat()
                cached = self._summary_cache.get(jsonl_path)
                if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                    _, _, title, created_at, updated_at, msg_count, total_size, cwd = cached
                    messages: list[MessagePreview] = []
                    timeline: list[TimelineStep] = []
                    paths = self._session_paths(proj, sid)
                else:
                    title, created_at, updated_at, msg_count, messages, timeline, cwd = self._parse_jsonl(jsonl_path, max_messages=0)
                    paths = self._session_paths(proj, sid)
                    total_size = sum(path_size(p) for p in paths)
                    self._summary_cache[jsonl_path] = (st.st_mtime_ns, st.st_size, title, created_at, updated_at, msg_count, total_size, cwd)
            except OSError:
                title, created_at, updated_at, msg_count, messages, timeline, cwd = self._parse_jsonl(jsonl_path, max_messages=0)
                paths = self._session_paths(proj, sid)
                total_size = sum(path_size(p) for p in paths)
        else:
            title, created_at, updated_at, msg_count, messages, timeline, cwd = self._parse_jsonl(jsonl_path, max_messages=max_messages)
            paths = self._session_paths(proj, sid)
            total_size = sum(path_size(p) for p in paths)
        project_path = cwd or _decode_project_slug(proj.name)
        project_name = Path(project_path).name or proj.name
        summary = SessionSummary(
            id=sid,
            provider="claude",
            title=title,
            project=project_name,
            project_path=project_path,
            created_at=created_at,
            updated_at=updated_at,
            size_bytes=total_size,
            message_count=msg_count,
            status="active" if sid in active_ids else "idle",
            storage_paths=[str(p) for p in paths],
            capabilities=["preview", "delete", "rename", "compact"],
            resume_command=format_resume_cmd("claude", project_path, sid),
        )
        return summary, messages, timeline

    def update_session(self, session_id: str, req: UpdateSessionRequest) -> SessionSummary | None:
        found = self._find_session_dir(session_id)
        if not found:
            return None
        _, jsonl_path = found
        if req.title is not None:
            record = {"type": "custom-title", "customTitle": req.title, "sessionId": session_id}
            need_nl = jsonl_path.stat().st_size > 0 and not jsonl_path.read_bytes().endswith(b"\n")
            with jsonl_path.open("a", encoding="utf-8") as fh:
                if need_nl:
                    fh.write("\n")
                fh.write(json.dumps(record) + "\n")
            self._summary_cache.pop(jsonl_path, None)
        return self.get_summary(session_id)

    def _find_session_dir(self, session_id: str) -> tuple[Path, Path] | None:
        cached = self._path_cache.get(session_id)
        if cached and cached[1].is_file():
            return cached
        projects_dir = self.base_dir / "projects"
        if not projects_dir.is_dir():
            return None
        for proj in projects_dir.iterdir():
            if proj.is_dir():
                jsonl_path = proj / f"{session_id}.jsonl"
                if jsonl_path.is_file():
                    self._path_cache[session_id] = (proj, jsonl_path)
                    return proj, jsonl_path
        return None

    def list_sessions(self, include_archived: bool = False, include_temp: bool = False) -> list[SessionSummary]:
        projects_dir = self.base_dir / "projects"
        if not projects_dir.is_dir():
            return []

        active_ids = self._active_session_ids()
        results: list[SessionSummary] = []
        for proj in projects_dir.iterdir():
            if not proj.is_dir():
                continue
            if not include_temp and proj.name.startswith("-tmp-"):
                continue
            for jsonl_path in proj.glob("*.jsonl"):
                if jsonl_path.name.startswith("agent-"):
                    continue
                self._path_cache[jsonl_path.stem] = (proj, jsonl_path)
                summary, _, _ = self._build_summary(proj, jsonl_path, active_ids, max_messages=0)
                if summary.message_count > 0:
                    results.append(summary)

        results.sort(key=lambda s: s.updated_at, reverse=True)
        return results

    def get_session(self, session_id: str) -> SessionDetail | None:
        found = self._find_session_dir(session_id)
        if not found:
            return None
        proj, jsonl_path = found
        summary, messages, timeline = self._build_summary(proj, jsonl_path, self._active_session_ids(), max_messages=100)
        return SessionDetail(**summary.model_dump(), messages=messages, timeline=timeline)

    def delete_session(self, session_id: str, permanent: bool = False) -> DeleteResult:
        if session_id in self._active_session_ids():
            return failed_delete_result(
                "claude", session_id, permanent,
                "Session is currently active (running PID detected); close it before deleting.",
            )
        found = self._find_session_dir(session_id)
        if not found:
            return failed_delete_result("claude", session_id, permanent, "Session not found.")

        proj, _ = found
        return apply_file_deletion(
            "claude", session_id, self._session_paths(proj, session_id),
            permanent, self.trash_dir, "Permanently deleted Claude session.",
        )

    def matches_text(self, session_id: str, query: str) -> bool:
        found = self._find_session_dir(session_id)
        return file_contains_text(found[1], query) if found else False

    def compact_session(self, session_id: str) -> CompactResult:
        """Run Claude Code's own `/compact` on the saved session.

        Claude appends a summary and a `compact_boundary` record to the same transcript and keeps
        the history above it, so nothing is lost and no backup is needed: a later `--resume`
        starts from the summary. The file grows a little; what shrinks is the resumed context.
        """
        if session_id in self._active_session_ids():
            return CompactResult(id=session_id, provider="claude", compacted=False, message="Session is active; close it before compacting.")
        found = self._find_session_dir(session_id)
        if not found:
            return CompactResult(id=session_id, provider="claude", compacted=False, message="Session not found.")
        if self.base_dir.resolve() != (Path.home() / ".claude").resolve():
            return CompactResult(
                id=session_id,
                provider="claude",
                compacted=False,
                message="The claude CLI only compacts sessions under ~/.claude.",
            )
        claude_bin = resolve_cli("claude")
        if not claude_bin:
            return CompactResult(
                id=session_id, provider="claude", compacted=False, message="The claude CLI is not installed."
            )

        proj, jsonl_path = found
        summary, _, _ = self._build_summary(proj, jsonl_path, set(), max_messages=0)
        cwd = Path(summary.project_path)
        if not cwd.is_dir():
            return CompactResult(
                id=session_id,
                provider="claude",
                compacted=False,
                message=f"Project folder {summary.project_path} no longer exists; claude --resume needs it.",
            )
        before = path_size(jsonl_path)
        boundaries = _count_compact_boundaries(jsonl_path)
        # --safe-mode: no hooks, plugins or CLAUDE.md run for this maintenance turn.
        argv = [claude_bin, "-p", "--safe-mode", "--resume", session_id, "--tools", "", "--", "/compact"]
        ok, output = run_cli_compact(argv, cwd=cwd)
        self._summary_cache.pop(jsonl_path, None)
        if not ok or _count_compact_boundaries(jsonl_path) <= boundaries:
            return CompactResult(
                id=session_id,
                provider="claude",
                compacted=False,
                message=output or "claude /compact did not compact the session.",
            )
        after = path_size(jsonl_path)
        return CompactResult(
            id=session_id,
            provider="claude",
            compacted=True,
            before_bytes=before,
            after_bytes=after,
            saved_bytes=max(0, before - after),
            message="Compacted with claude /compact (history kept in the transcript).",
        )
