from __future__ import annotations

import fcntl
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

import httpx

from modules.agent_session_manager.models import CompactResult, DeleteResult, MessagePreview, SessionDetail, SessionSummary, TimelineStep, UpdateSessionRequest
from modules.agent_session_manager.providers.base import (
    ProviderAdapter,
    apply_file_deletion,
    failed_delete_result,
    format_resume_cmd,
    resolve_cli,
    run_cli_compact,
)
from modules.agent_session_manager.services.trash import DEFAULT_TRASH_DIR, path_size


class AgyProvider(ProviderAdapter):
    name = "agy"

    def __init__(
        self,
        base_dir: Path | None = None,
        trash_dir: Path = DEFAULT_TRASH_DIR,
        ls_address: str | None = None,
        csrf_token: str | None = None,
    ) -> None:
        self.base_dir = base_dir or (Path.home() / ".gemini" / "antigravity-cli")
        self.trash_dir = trash_dir
        self._ls_address = ls_address
        self._csrf_token = csrf_token
        self._size_cache: dict[str, tuple[str, int]] = {}

    def _rpc_config(self) -> tuple[str, str] | None:
        addr = self._ls_address if self._ls_address is not None else os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")
        token = self._csrf_token if self._csrf_token is not None else os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
        if addr and token:
            return addr, token
        return None

    def _rpc_call(self, method: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        cfg = self._rpc_config()
        if not cfg:
            return None
        addr, token = cfg
        url = f"http://{addr}/product.v1.ConversationService/{method}"
        headers = {
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": token,
        }
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code == 200:
                    return resp.json()
        except httpx.HTTPError:
            return None
        return None

    def _session_paths(self, conversation_id: str) -> list[Path]:
        paths: list[Path] = []
        conv_dir = self.base_dir / "conversations"
        for suffix in (".db", ".db-wal", ".db-shm"):
            p = conv_dir / f"{conversation_id}{suffix}"
            if p.exists():
                paths.append(p)
        brain_dir = self.base_dir / "brain" / conversation_id
        if brain_dir.exists():
            paths.append(brain_dir)
        ann_dir = self.base_dir / "annotations"
        if ann_dir.is_dir():
            for p in ann_dir.glob(f"{conversation_id}*"):
                paths.append(p)
        return paths

    def _parse_workspace(self, workspace_uris: str) -> tuple[str, str]:
        if not workspace_uris:
            return "", ""
        first = ""
        raw = workspace_uris.strip()
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list) and parsed:
                    first = str(parsed[0]).strip()
            except json.JSONDecodeError:
                pass
        if not first:
            first = raw.split(",")[0].strip().strip("[]\"'")
        if first.startswith("file://"):
            first = first[7:]
        return Path(first).name or first, first

    def _summaries_db(self) -> Path:
        return self.base_dir / "conversation_summaries.db"

    def _active_presence_ids(self) -> set[str]:
        active: set[str] = set()
        pres_dir = self.base_dir / "presence"
        if not pres_dir.is_dir():
            return active
        for lock_file in pres_dir.glob("*.lock"):
            try:
                fd = os.open(lock_file, os.O_RDONLY)
            except OSError:
                continue
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            except BlockingIOError:
                active.add(lock_file.stem)
            except OSError:
                pass
            finally:
                os.close(fd)
        return active

    def _subagent_info_from_sqlite(self) -> tuple[set[str], dict[str, str]]:
        """Return `(subagent_ids, fallback_labels)` for child subagent conversations."""
        db_path = self._summaries_db()
        if not db_path.is_file():
            return set(), {}
        subagent_ids: set[str] = set()
        labels: dict[str, str] = {}
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            cols = {c[1] for c in conn.execute("PRAGMA table_info(conversation_summaries)").fetchall()}
            if "parent_conversation_id" not in cols and "nesting_depth" not in cols:
                conn.close()
                return set(), {}
            parent_expr = "COALESCE(parent_conversation_id, '')" if "parent_conversation_id" in cols else "''"
            depth_expr = "COALESCE(nesting_depth, 0)" if "nesting_depth" in cols else "0"
            agent_expr = "COALESCE(agent_name, '')" if "agent_name" in cols else "''"
            rows = conn.execute(
                f"""
                SELECT conversation_id, title, preview, {agent_expr} AS agent_name
                FROM conversation_summaries
                WHERE {parent_expr} != ''
                   OR {depth_expr} > 0
                   OR COALESCE(preview, '') LIKE '%in a shared multi-agent engineering room.%'
                """
            ).fetchall()
            conn.close()
            for r in rows:
                cid = str(r["conversation_id"] or "")
                if not cid:
                    continue
                subagent_ids.add(cid)
                if not r["title"]:
                    preview = str(r["preview"] or "").strip()
                    if "in a shared multi-agent engineering room." in preview:
                        labels[cid] = f"[room-turn] {preview[:80]}"
                    elif not preview:
                        agent = str(r["agent_name"] or "").strip() or "subagent"
                        labels[cid] = f"[{agent}] {cid[:8]}"
        except sqlite3.Error:
            return set(), {}
        return subagent_ids, labels

    def _list_from_sqlite(self, include_archived: bool = False, include_temp: bool = False) -> list[SessionSummary]:
        db_path = self._summaries_db()
        if not db_path.is_file():
            return []

        subagent_ids, subagent_labels = self._subagent_info_from_sqlite()
        results: list[SessionSummary] = []
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            archived_ids: set[str] = set()
            try:
                for row in conn.execute("SELECT DISTINCT conversation_id FROM conversations_fts WHERE archived = 1"):
                    archived_ids.add(row[0])
            except sqlite3.Error:
                pass

            rows = conn.execute(
                """
                SELECT conversation_id, title, preview, step_count, last_modified_time,
                       workspace_uris, status, not_fully_idle, killed
                FROM conversation_summaries
                ORDER BY last_modified_time DESC
                """
            ).fetchall()
            conn.close()
        except sqlite3.Error:
            return []

        active_locks = self._active_presence_ids()
        for r in rows:
            cid = r["conversation_id"]
            if not include_temp and cid in subagent_ids:
                continue
            is_archived = cid in archived_ids
            if is_archived and not include_archived:
                continue
            proj_name, proj_path = self._parse_workspace(r["workspace_uris"] or "")
            if not (self.base_dir / "conversations" / f"{cid}.db").is_file():
                continue
            paths = self._session_paths(cid)
            mtime_key = str(r["last_modified_time"] or "")
            cached_sz = self._size_cache.get(cid)
            if cached_sz and cached_sz[0] == mtime_key:
                total_size = cached_sz[1]
            else:
                total_size = sum(path_size(p) for p in paths)
                self._size_cache[cid] = (mtime_key, total_size)
            is_active = (cid in active_locks) or (bool(r["not_fully_idle"]) and not bool(r["killed"]))
            status = "archived" if is_archived else ("active" if is_active else "idle")

            results.append(
                SessionSummary(
                    id=cid,
                    provider="agy",
                    title=(r["title"] or r["preview"] or subagent_labels.get(cid) or cid)[:120],
                    project=proj_name,
                    project_path=proj_path,
                    updated_at=str(r["last_modified_time"] or ""),
                    size_bytes=total_size,
                    message_count=int(r["step_count"] or 0),
                    status=status,
                    storage_paths=[str(p) for p in paths],
                    capabilities=["preview", "delete", "archive", "pin", "rename", "compact"],
                    resume_command=format_resume_cmd("agy", proj_path, cid, require_abs_path=True),
                )
            )
        return results

    def _step_counts_from_sqlite(self) -> dict[str, int]:
        """Return {conversation_id: step_count} from conversation_summaries.db if readable."""
        db_path = self._summaries_db()
        if not db_path.is_file():
            return {}
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            rows = conn.execute("SELECT conversation_id, step_count FROM conversation_summaries").fetchall()
            conn.close()
            return {r[0]: int(r[1]) for r in rows if r[0] and r[1] is not None}
        except sqlite3.Error:
            return {}

    def list_sessions(self, include_archived: bool = False, include_temp: bool = False) -> list[SessionSummary]:
        conversations: list[dict[str, Any]] = []
        page_token = ""
        seen_tokens: set[str] = set()
        while True:
            payload: dict[str, Any] = {"pageSize": 100, "includeArchived": include_archived}
            if page_token:
                payload["pageToken"] = page_token
            rpc_data = self._rpc_call("ListConversations", payload)
            if not rpc_data or "conversations" not in rpc_data:
                if not conversations:
                    return self._list_from_sqlite(include_archived=include_archived, include_temp=include_temp)
                break
            conversations.extend(rpc_data["conversations"] or [])
            next_token = rpc_data.get("nextPageToken") or ""
            if not next_token or next_token in seen_tokens:
                break
            seen_tokens.add(next_token)
            page_token = next_token

        step_counts = self._step_counts_from_sqlite()
        subagent_ids, subagent_labels = self._subagent_info_from_sqlite()
        results: list[SessionSummary] = []
        for conv in conversations:
            cid = conv.get("id", "")
            if not include_temp and cid in subagent_ids:
                continue
            if not (self.base_dir / "conversations" / f"{cid}.db").is_file():
                continue  # moved to trash (or removed) locally; same rule as the SQLite listing
            meta = conv.get("metadata") or {}
            ann = conv.get("annotations") or {}
            state = conv.get("state") or {}
            run_state = state.get("runState", "")
            is_archived = bool(ann.get("archived"))
            status = "archived" if is_archived else ("active" if run_state == "RUN_STATE_RUNNING" else "idle")
            paths = self._session_paths(cid)
            proj_id = meta.get("projectId") or ""
            results.append(
                SessionSummary(
                    id=cid,
                    provider="agy",
                    title=(ann.get("title") or state.get("summary") or subagent_labels.get(cid) or cid)[:120],
                    project=proj_id,
                    project_path=proj_id,
                    created_at=meta.get("createTime", ""),
                    updated_at=state.get("updateTime", ""),
                    size_bytes=sum(path_size(p) for p in paths),
                    message_count=step_counts.get(cid),
                    status=status,
                    pinned=bool(ann.get("pinned")),
                    tags=list(ann.get("tags") or meta.get("tags") or []),
                    storage_paths=[str(p) for p in paths],
                    capabilities=["preview", "delete", "archive", "pin", "rename", "compact"],
                    resume_command=format_resume_cmd("agy", proj_id, cid, require_abs_path=True),
                )
            )
        return results

    def get_session(self, session_id: str) -> SessionDetail | None:
        match: SessionSummary | None = None
        db_path = self._summaries_db()
        if db_path.is_file() and self._rpc_config() is None:
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    """
                    SELECT conversation_id, title, preview, step_count, last_modified_time,
                           workspace_uris, status, not_fully_idle, killed
                    FROM conversation_summaries WHERE conversation_id = ?
                    """,
                    (session_id,),
                ).fetchone()
                conn.close()
                if row:
                    proj_name, proj_path = self._parse_workspace(row["workspace_uris"] or "")
                    paths = self._session_paths(session_id)
                    is_active = (session_id in self._active_presence_ids()) or (bool(row["not_fully_idle"]) and not bool(row["killed"]))
                    match = SessionSummary(
                        id=session_id,
                        provider="agy",
                        title=(row["title"] or row["preview"] or session_id)[:120],
                        project=proj_name,
                        project_path=proj_path,
                        updated_at=str(row["last_modified_time"] or ""),
                        size_bytes=sum(path_size(p) for p in paths),
                        message_count=int(row["step_count"] or 0),
                        status="active" if is_active else "idle",
                        storage_paths=[str(p) for p in paths],
                        capabilities=["preview", "delete", "archive", "pin", "rename", "compact"],
                        resume_command=format_resume_cmd("agy", proj_path, session_id, require_abs_path=True),
                    )
            except sqlite3.Error:
                pass
        if match is None:
            match = next((s for s in self.list_sessions(include_archived=True) if s.id == session_id), None)
        if not match:
            return None

        messages: list[MessagePreview] = []
        timeline: list[TimelineStep] = []
        db_path = self._summaries_db()
        if db_path.is_file():
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                try:
                    rows = conn.execute(
                        "SELECT user_body, agent_body, last_modified_time, user_step_byte_offsets, agent_step_byte_offsets FROM conversations_fts WHERE conversation_id = ? ORDER BY chunk_index ASC LIMIT 50",
                        (session_id,),
                    ).fetchall()
                except sqlite3.Error:
                    rows = [
                        (*r, None, None)
                        for r in conn.execute(
                            "SELECT user_body, agent_body, last_modified_time FROM conversations_fts WHERE conversation_id = ? ORDER BY chunk_index ASC LIMIT 50",
                            (session_id,),
                        ).fetchall()
                    ]
                conn.close()
                turns: list[tuple[int, str, str, str]] = []
                for idx, (user_body, agent_body, ts, u_off, a_off) in enumerate(rows):
                    ts_s = str(ts or "")
                    u_slices = self._slice_offsets(str(user_body or ""), u_off)
                    a_slices = self._slice_offsets(str(agent_body or ""), a_off)
                    if u_slices or a_slices:
                        for step_i, txt in u_slices:
                            turns.append((step_i, "user", txt, ts_s))
                        for step_i, txt in a_slices:
                            turns.append((step_i, "assistant", txt, ts_s))
                    else:
                        if user_body:
                            turns.append((idx * 2, "user", str(user_body), ts_s))
                        if agent_body:
                            turns.append((idx * 2 + 1, "assistant", str(agent_body), ts_s))
                turns.sort(key=lambda t: t[0])
                for _, role, txt, ts_s in turns:
                    messages.append(MessagePreview(role=role, text=txt[:2000], timestamp=ts_s))
                    label = "User Prompt" if role == "user" else "Agent Step"
                    timeline.append(TimelineStep(step=len(timeline) + 1, kind=role, name=label, detail=txt.splitlines()[0].strip()[:180], timestamp=ts_s))
            except sqlite3.Error:
                pass

        return SessionDetail(**match.model_dump(), messages=messages, timeline=timeline)

    @staticmethod
    def _slice_offsets(body: str, raw_offsets: Any) -> list[tuple[int, str]]:
        if not body or not raw_offsets:
            return []
        try:
            raw = raw_offsets.decode("utf-8") if isinstance(raw_offsets, (bytes, bytearray)) else str(raw_offsets)
            pairs = json.loads(raw)
        except (ValueError, TypeError):
            return []
        if not isinstance(pairs, list) or not pairs:
            return []
        data = body.encode("utf-8", errors="replace")
        out: list[tuple[int, str]] = []
        for i, item in enumerate(pairs):
            if not isinstance(item, list) or len(item) < 2:
                continue
            step_idx, start = int(item[0]), int(item[1])
            end = int(pairs[i + 1][1]) if i + 1 < len(pairs) and isinstance(pairs[i + 1], list) else len(data)
            chunk = data[start:end].decode("utf-8", errors="replace").strip()
            if chunk:
                out.append((step_idx, chunk))
        return out

    def update_session(self, session_id: str, req: UpdateSessionRequest) -> SessionSummary | None:
        annotations: dict[str, Any] = {}
        if req.title is not None:
            annotations["title"] = req.title
        if req.archived is not None:
            annotations["archived"] = req.archived
        if req.pinned is not None:
            annotations["pinned"] = req.pinned
        if not annotations:
            return self.get_session(session_id)

        rpc_res = self._rpc_call("UpdateConversation", {"conversationId": session_id, "annotations": annotations})
        if rpc_res is None:
            raise RuntimeError("Updating agy metadata requires a running Antigravity language server (ANTIGRAVITY_LS_ADDRESS).")

        return next((s for s in self.list_sessions(include_archived=True) if s.id == session_id), None)

    def delete_session(self, session_id: str, permanent: bool = False) -> DeleteResult:
        sessions = self.list_sessions(include_archived=True)
        target = next((s for s in sessions if s.id == session_id), None)
        if not target:
            return failed_delete_result("agy", session_id, permanent, "Session not found.")
        if target.status == "active":
            return failed_delete_result("agy", session_id, permanent, "Session is currently running; stop it before deleting.")

        paths = self._session_paths(session_id)
        # Moving to trash only moves the files: the index rows stay, so a restored session
        # shows up again (listing skips rows whose conversation file is missing). The
        # language server's DeleteConversation keeps no copy, so it is only used for an
        # explicit permanent delete.
        if permanent and self._rpc_config() is not None:
            rpc_res = self._rpc_call("DeleteConversation", {"conversationId": session_id})
            if rpc_res is not None:
                return DeleteResult(
                    id=session_id,
                    provider="agy",
                    deleted=True,
                    mode="permanent",
                    freed_bytes=target.size_bytes,
                    message="Deleted via Antigravity ConversationService.",
                )

        result = apply_file_deletion(
            "agy", session_id, paths,
            permanent, self.trash_dir, "Permanently deleted agy session files and index entry.",
        )
        if permanent:
            self._delete_from_sqlite(session_id)
        return result

    def forget_session(self, session_id: str) -> None:
        """Drop the index rows (and the language server's record) of a purged conversation.

        Trash keeps the rows so a restore brings the session back; once the trash entry is
        purged nothing can be restored, so the rows would only show a conversation that
        cannot be opened. Skipped when the conversation file exists again.
        """
        if (self.base_dir / "conversations" / f"{session_id}.db").exists():
            return
        if self._rpc_config() is not None:
            self._rpc_call("DeleteConversation", {"conversationId": session_id})
        self._delete_from_sqlite(session_id)

    def _delete_from_sqlite(self, session_id: str) -> None:
        db_path = self._summaries_db()
        if not db_path.is_file():
            return
        try:
            conn = sqlite3.connect(db_path, timeout=10.0)
            conn.execute("DELETE FROM conversation_summaries WHERE conversation_id = ?", (session_id,))
            conn.execute("DELETE FROM conversations_fts WHERE conversation_id = ?", (session_id,))
            conn.commit()
            conn.close()
        except sqlite3.Error:
            pass

    def matches_text(self, session_id: str, query: str) -> bool:
        db_path = self._summaries_db()
        if not db_path.is_file():
            return False
        needle = f"%{query.lower()}%"
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            row = conn.execute(
                """
                SELECT 1 FROM conversations_fts
                WHERE conversation_id = ?
                  AND (lower(user_body) LIKE ? OR lower(agent_body) LIKE ?)
                LIMIT 1
                """,
                (session_id, needle, needle),
            ).fetchone()
            conn.close()
            return row is not None
        except sqlite3.Error:
            return False

    def compact_session(self, session_id: str) -> CompactResult:
        """Run `agy conversations compact`: agy shrinks the conversation and keeps its own
        pre-compact backup, which `agy conversations compact --undo <id>` restores."""
        detail = self.get_session(session_id)
        if not detail:
            return CompactResult(id=session_id, provider="agy", compacted=False, message="Session not found.")
        if detail.status == "active":
            return CompactResult(id=session_id, provider="agy", compacted=False, message="Session is active; stop it before compacting.")
        if self.base_dir.resolve() != (Path.home() / ".gemini" / "antigravity-cli").resolve():
            return CompactResult(
                id=session_id,
                provider="agy",
                compacted=False,
                message="The agy CLI only compacts sessions under ~/.gemini/antigravity-cli.",
            )
        agy_bin = resolve_cli("agy")
        if not agy_bin:
            return CompactResult(
                id=session_id, provider="agy", compacted=False, message="The agy CLI is not installed."
            )

        before = sum(path_size(p) for p in self._session_paths(session_id))
        ok, output = run_cli_compact([agy_bin, "conversations", "compact", "--yes", "--", session_id])
        self._size_cache.pop(session_id, None)
        if not ok:
            return CompactResult(
                id=session_id, provider="agy", compacted=False, message=output or "agy conversations compact failed."
            )
        after = sum(path_size(p) for p in self._session_paths(session_id))
        return CompactResult(
            id=session_id,
            provider="agy",
            compacted=True,
            before_bytes=before,
            after_bytes=after,
            saved_bytes=max(0, before - after),
            message=f"Compacted with agy (undo: agy conversations compact --undo {session_id}).",
        )
