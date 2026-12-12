from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from modules.agent_session_manager.models import (
    DeleteResult,
    MessagePreview,
    SessionDetail,
    SessionSummary,
    TimelineStep,
    UpdateSessionRequest,
)
from modules.agent_session_manager.providers.base import (
    ProviderAdapter,
    apply_file_deletion,
    failed_delete_result,
    file_contains_text,
    file_mtime_iso,
    format_resume_cmd,
)
from modules.agent_session_manager.services.trash import DEFAULT_TRASH_DIR, path_size


def _extract_gemini_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content") or ""
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
        return "\n".join(parts).strip()
    if isinstance(content, dict):
        text = content.get("text") or content.get("content") or ""
        return text.strip() if isinstance(text, str) else ""
    return ""


class GeminiProvider(ProviderAdapter):
    name = "gemini"

    def __init__(
        self,
        base_dir: Path | None = None,
        trash_dir: Path = DEFAULT_TRASH_DIR,
    ) -> None:
        self.base_dir = base_dir or (Path.home() / ".gemini")
        self.trash_dir = trash_dir
        self._summary_cache: dict[Path, tuple[int, int, str, str, str, str, int]] = {}
        self._path_cache: dict[str, tuple[Path, Path]] = {}

    def _project_root(self, proj_dir: Path) -> str:
        root_file = proj_dir / ".project_root"
        if root_file.is_file():
            try:
                return root_file.read_text(encoding="utf-8").strip()
            except OSError:
                pass
        return proj_dir.name

    def _parse_chat(
        self, chat_file: Path, max_messages: int | None = None
    ) -> tuple[str, str, str, str, int, list[MessagePreview], list[TimelineStep]]:
        session_id = chat_file.stem
        summary_title = title = created_at = updated_at = ""
        msg_count = 0
        messages: list[MessagePreview] = []
        timeline: list[TimelineStep] = []

        try:
            with chat_file.open("r", encoding="utf-8", errors="replace") as fh:
                for idx, line in enumerate(fh):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    if isinstance(obj.get("$set"), dict) and obj["$set"].get("summary"):
                        summary_title = str(obj["$set"]["summary"]).strip()
                        continue
                    if isinstance(obj.get("summary"), str) and obj["summary"].strip():
                        summary_title = obj["summary"].strip()

                    if idx == 0 and "sessionId" in obj:
                        session_id = obj.get("sessionId") or session_id
                        created_at = obj.get("startTime") or created_at
                        updated_at = obj.get("lastUpdated") or updated_at
                        continue

                    ts = obj.get("timestamp") or ""
                    if ts:
                        created_at = created_at or ts
                        updated_at = ts

                    rec_type = obj.get("type") or obj.get("role") or ""
                    if rec_type in ("user", "gemini", "model", "assistant"):
                        role = "user" if rec_type == "user" else "assistant"
                        if max_messages != 0 and len(timeline) < 200:
                            for tc in obj.get("toolCalls") or []:
                                if isinstance(tc, dict):
                                    tname = str(tc.get("name") or tc.get("displayName") or "tool")
                                    tdetail = str(tc.get("args") or tc.get("description") or "")[:180]
                                    timeline.append(TimelineStep(step=len(timeline) + 1, kind="tool", name=tname, detail=tdetail, timestamp=ts or None))
                        text = _extract_gemini_text(obj.get("content"))
                        if not text or (role == "user" and text.lstrip().startswith("<session_context>")):
                            continue
                        msg_count += 1
                        if role == "user":
                            if not title:
                                title = text.splitlines()[0].strip()[:120]
                            if max_messages != 0 and len(timeline) < 200:
                                timeline.append(TimelineStep(step=len(timeline) + 1, kind="user", name="User Prompt", detail=text.splitlines()[0].strip()[:180], timestamp=ts or None))
                        if max_messages is None or len(messages) < max_messages:
                            messages.append(MessagePreview(role=role, text=text[:2000], timestamp=ts or None))
        except OSError:
            pass

        if not updated_at and chat_file.exists():
            updated_at = file_mtime_iso(chat_file)
            created_at = created_at or updated_at

        return session_id, summary_title or title or chat_file.stem, created_at, updated_at, msg_count, messages, timeline

    def _build_summary(
        self, proj_dir: Path, chat_file: Path, max_messages: int | None = 0
    ) -> tuple[SessionSummary, list[MessagePreview], list[TimelineStep]]:
        project_path = self._project_root(proj_dir)
        project_name = Path(project_path).name or proj_dir.name
        try:
            st = chat_file.stat()
            is_recent = (time.time() - st.st_mtime) < 90
            file_size = st.st_size
        except OSError:
            st = None
            is_recent = False
            file_size = path_size(chat_file)

        if max_messages == 0 and st is not None:
            cached = self._summary_cache.get(chat_file)
            if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                _, _, sid, title, created_at, updated_at, msg_count = cached
                messages: list[MessagePreview] = []
                timeline: list[TimelineStep] = []
            else:
                sid, title, created_at, updated_at, msg_count, messages, timeline = self._parse_chat(chat_file, max_messages=0)
                self._summary_cache[chat_file] = (st.st_mtime_ns, st.st_size, sid, title, created_at, updated_at, msg_count)
        else:
            sid, title, created_at, updated_at, msg_count, messages, timeline = self._parse_chat(chat_file, max_messages=max_messages)

        self._path_cache[sid] = (proj_dir, chat_file)
        summary = SessionSummary(
            id=sid,
            provider="gemini",
            title=title,
            project=project_name,
            project_path=project_path,
            created_at=created_at,
            updated_at=updated_at,
            size_bytes=file_size,
            message_count=msg_count,
            status="active" if is_recent else "idle",
            storage_paths=[str(chat_file)],
            capabilities=["preview", "delete", "rename"],
            resume_command=format_resume_cmd("gemini", project_path, sid, require_abs_path=True),
        )
        return summary, messages, timeline

    def update_session(self, session_id: str, req: UpdateSessionRequest) -> SessionSummary | None:
        found = self._find_chat_file(session_id)
        if not found:
            return None
        _, chat_file = found
        if req.title is not None:
            record = {"$set": {"summary": req.title}}
            need_nl = chat_file.stat().st_size > 0 and not chat_file.read_bytes().endswith(b"\n")
            with chat_file.open("a", encoding="utf-8") as fh:
                if need_nl:
                    fh.write("\n")
                fh.write(json.dumps(record) + "\n")
            self._summary_cache.pop(chat_file, None)
        return self.get_summary(session_id)

    def _find_chat_file(self, session_id: str) -> tuple[Path, Path] | None:
        cached = self._path_cache.get(session_id)
        if cached and cached[1].is_file():
            return cached
        tmp_dir = self.base_dir / "tmp"
        if not tmp_dir.is_dir():
            return None
        for proj_dir in tmp_dir.iterdir():
            chats_dir = proj_dir / "chats"
            if not chats_dir.is_dir():
                continue
            for chat_file in chats_dir.glob("*.jsonl"):
                if chat_file.stem == session_id:
                    return proj_dir, chat_file
                try:
                    first_line = chat_file.open("r", encoding="utf-8", errors="replace").readline()
                    if session_id in first_line and json.loads(first_line).get("sessionId") == session_id:
                        return proj_dir, chat_file
                except (OSError, json.JSONDecodeError):
                    continue
        return None

    def list_sessions(self, include_archived: bool = False, include_temp: bool = False) -> list[SessionSummary]:
        tmp_dir = self.base_dir / "tmp"
        if not tmp_dir.is_dir():
            return []

        results = [
            self._build_summary(proj_dir, chat_file, max_messages=0)[0]
            for proj_dir in tmp_dir.iterdir()
            if (proj_dir / "chats").is_dir()
            for chat_file in (proj_dir / "chats").glob("*.jsonl")
        ]
        results.sort(key=lambda s: s.updated_at, reverse=True)
        return results

    def get_session(self, session_id: str) -> SessionDetail | None:
        found = self._find_chat_file(session_id)
        if not found:
            return None
        proj_dir, chat_file = found
        summary, messages, timeline = self._build_summary(proj_dir, chat_file, max_messages=100)
        return SessionDetail(**summary.model_dump(), messages=messages, timeline=timeline)

    def delete_session(self, session_id: str, permanent: bool = False) -> DeleteResult:
        found = self._find_chat_file(session_id)
        if not found:
            return failed_delete_result("gemini", session_id, permanent, "Session not found.")

        _, chat_file = found
        if permanent:
            freed = path_size(chat_file)
            gemini_bin = shutil.which("gemini")
            if gemini_bin:
                proc = subprocess.run([gemini_bin, "--delete-session", "--", session_id], capture_output=True, text=True, timeout=15)
                if proc.returncode == 0 and not chat_file.exists():
                    return DeleteResult(
                        id=session_id,
                        provider="gemini",
                        deleted=True,
                        mode="permanent",
                        freed_bytes=freed,
                        message="Deleted via gemini --delete-session.",
                    )
        return apply_file_deletion(
            "gemini", session_id, [chat_file],
            permanent, self.trash_dir, "Permanently deleted Gemini session file.",
        )

    def matches_text(self, session_id: str, query: str) -> bool:
        found = self._find_chat_file(session_id)
        return file_contains_text(found[1], query) if found else False
