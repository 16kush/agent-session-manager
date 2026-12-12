#!/usr/bin/env python3
"""Seed fake Claude / Gemini / Antigravity data under a fake HOME (never the real one).

Usage: seed_sessions.py <fake_home> <holder_pid>
Writes <fake_home>/../config/seed_manifest.json with the expected counts per provider/window.
"""

from __future__ import annotations

import json
import os
import pwd
import sqlite3
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

home = Path(sys.argv[1]).resolve()
holder_pid = int(sys.argv[2])
real_home = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
assert home != real_home, "refusing to seed the real HOME"
assert (home / ".asm-e2e-sandbox").is_file(), f"refusing to seed outside an e2e sandbox HOME: {home}"

NOW = datetime.now(timezone.utc)
manifest: dict = {"claude": [], "gemini": [], "agy": []}


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def sid(n: int, prefix: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"asmqa-{prefix}-{n}"))


def set_mtime(p: Path, dt: datetime) -> None:
    ts = dt.timestamp()
    os.utime(p, (ts, ts))


# ------------------------------------------------------------------ Claude
cl = home / ".claude"
projects = {
    "-srv-qa-qaalpha": "/srv/qa/qaalpha",
    "-srv-qa-qabeta": "/srv/qa/qabeta",
    "-srv-qa-qagamma": "/srv/qa/qagamma",
}
ages_days = [0, 0, 0, 1, 2, 3, 5, 6, 8, 10, 12, 15, 20, 25, 29, 35, 45, 60, 90, 120, 200, 300]
n = 0
for slug, ppath in projects.items():
    pdir = cl / "projects" / slug
    pdir.mkdir(parents=True, exist_ok=True)
    for age in ages_days:
        n += 1
        s = sid(n, "claude")
        t0 = NOW - timedelta(days=age, hours=1)
        lines = [
            {
                "type": "user",
                "timestamp": iso(t0),
                "sessionId": s,
                "message": {"role": "user", "content": f"QA prompt {n}: please refactor module qa{n} (age {age}d)"},
            },
            {
                "type": "assistant",
                "timestamp": iso(t0 + timedelta(minutes=1)),
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": f"Sure, working on qa{n}."},
                        {"type": "tool_use", "id": f"tu{n}", "name": "Read", "input": {"file_path": f"/tmp/qa{n}.py"}},
                    ],
                },
            },
            {
                "type": "user",
                "timestamp": iso(t0 + timedelta(minutes=2)),
                "message": {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": f"tu{n}", "content": "x" * 50},
                    ],
                },
            },
            {
                "type": "assistant",
                "timestamp": iso(t0 + timedelta(minutes=3)),
                "message": {"role": "assistant", "content": [{"type": "text", "text": f"Done with qa{n}. NEEDLE-{n}"}]},
            },
        ]
        f = pdir / f"{s}.jsonl"
        f.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        set_mtime(f, t0 + timedelta(minutes=3))
        manifest["claude"].append(
            {"id": s, "project": Path(ppath).name, "updated": iso(t0 + timedelta(minutes=3)), "messages": 3, "age": age}
        )

# Special Claude sessions in qaalpha
pdir = cl / "projects" / "-srv-qa-qaalpha"
# 1) big tool output -> compactable
big = sid(1001, "claude")
t0 = NOW - timedelta(days=4)
lines = [{"type": "user", "timestamp": iso(t0), "message": {"role": "user", "content": "BIG session for compaction"}}]
for i in range(30):
    lines.append(
        {
            "type": "assistant",
            "timestamp": iso(t0 + timedelta(minutes=i)),
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": f"step {i}"},
                    {"type": "tool_use", "id": f"b{i}", "name": "Bash", "input": {"command": f"ls {i}"}},
                ],
            },
        }
    )
    lines.append(
        {
            "type": "user",
            "timestamp": iso(t0 + timedelta(minutes=i)),
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": f"b{i}", "content": "Z" * 20000}],
            },
        }
    )
    lines.append({"type": "progress", "timestamp": iso(t0 + timedelta(minutes=i)), "data": "p" * 2000})
(pdir / f"{big}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
set_mtime(pdir / f"{big}.jsonl", t0 + timedelta(minutes=30))
(cl / "file-history" / big).mkdir(parents=True, exist_ok=True)
(cl / "file-history" / big / "snap1").write_text("history")
manifest["claude"].append(
    {
        "id": big,
        "project": "qaalpha",
        "updated": iso(t0 + timedelta(minutes=29)),
        "messages": 31,
        "age": 4,
        "tag": "big",
    }
)

# 2) custom title + plan slug
titled = sid(1002, "claude")
t0 = NOW - timedelta(hours=3)
lines = [
    {
        "type": "user",
        "timestamp": iso(t0),
        "slug": "qa-plan-alpha",
        "message": {"role": "user", "content": "Plan the alpha feature"},
    },
    {
        "type": "assistant",
        "timestamp": iso(t0 + timedelta(minutes=1)),
        "message": {"role": "assistant", "content": [{"type": "text", "text": "Here is the plan"}]},
    },
    {"type": "custom-title", "customTitle": "QA Custom Titled Session", "sessionId": titled},
]
(pdir / f"{titled}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
manifest["claude"].append(
    {
        "id": titled,
        "project": "qaalpha",
        "updated": iso(t0 + timedelta(minutes=1)),
        "messages": 2,
        "age": 0,
        "tag": "titled",
    }
)

# 3) active session (pid alive = holder process)
active = sid(1003, "claude")
t0 = NOW - timedelta(minutes=5)
lines = [
    {"type": "user", "timestamp": iso(t0), "message": {"role": "user", "content": "ACTIVE claude session"}},
    {
        "type": "assistant",
        "timestamp": iso(t0 + timedelta(minutes=1)),
        "message": {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "running"},
                {"type": "tool_use", "id": "a1", "name": "Edit", "input": {"file_path": "/srv/qa/qaalpha/x.py"}},
            ],
        },
    },
]
(pdir / f"{active}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
(cl / "sessions").mkdir(parents=True, exist_ok=True)
(cl / "sessions" / f"{holder_pid}.json").write_text(
    json.dumps({"pid": holder_pid, "sessionId": active, "cwd": "/srv/qa/qaalpha"})
)
manifest["claude"].append(
    {
        "id": active,
        "project": "qaalpha",
        "updated": iso(t0 + timedelta(minutes=1)),
        "messages": 2,
        "age": 0,
        "tag": "active",
    }
)

# 4) zero-message session (should be hidden), agent-* file (ignored), temp project
(pdir / f"{sid(1004, 'claude')}.jsonl").write_text(json.dumps({"type": "summary", "summary": "empty"}) + "\n")
(pdir / "agent-deadbeef.jsonl").write_text(json.dumps({"type": "user", "message": {"content": "agent sub"}}) + "\n")
tmpp = cl / "projects" / "-tmp-qa-scratch"
tmpp.mkdir(parents=True, exist_ok=True)
tsid = sid(1005, "claude")
(tmpp / f"{tsid}.jsonl").write_text(
    json.dumps(
        {"type": "user", "timestamp": iso(NOW - timedelta(days=1)), "message": {"content": "TEMP project session"}}
    )
    + "\n"
)
manifest["claude_temp"] = tsid

# Plans
(cl / "plans").mkdir(parents=True, exist_ok=True)
(cl / "plans" / "qa-plan-alpha.md").write_text("# QA Plan Alpha\n\n- step one\n- step two\n\n```py\nprint('x')\n```\n")
(cl / "plans" / "qa-orphan-plan.md").write_text("# Orphan plan without session\n\nbody\n")

# Skills
for name, desc, root in [
    ("qa-skill-shared", "Shared QA skill present in claude and gemini", cl / "skills"),
    ("qa-skill-claude", "Claude only QA skill", cl / "skills"),
    ("qa-skill-shared", "Shared QA skill present in claude and gemini", home / ".gemini" / "skills"),
    ("qa-skill-agy", "Antigravity QA skill", home / ".gemini" / "antigravity-cli" / "skills"),
]:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\nInstructions for {name}.\n"
    )

# ------------------------------------------------------------------ Gemini
gtmp = home / ".gemini" / "tmp"
for pi, proj in enumerate(["qagem1", "qagem2"]):
    pdir = gtmp / f"hash{pi}abc"
    (pdir / "chats").mkdir(parents=True, exist_ok=True)
    (pdir / ".project_root").write_text(f"/srv/qa/{proj}\n")
    for j, age in enumerate([0, 2, 9, 40]):
        gid = sid(pi * 10 + j, "gemini")
        t0 = NOW - timedelta(days=age, hours=2)
        lines = [
            {
                "sessionId": gid,
                "projectHash": f"hash{pi}abc",
                "startTime": iso(t0),
                "lastUpdated": iso(t0 + timedelta(minutes=2)),
                "kind": "main",
            },
            {"id": "m1", "timestamp": iso(t0), "type": "user", "content": [{"text": f"Gemini QA prompt {proj}-{j}"}]},
            {
                "id": "m2",
                "timestamp": iso(t0 + timedelta(minutes=1)),
                "type": "gemini",
                "content": "Gemini answer",
                "toolCalls": [{"name": "read_file", "args": {"path": "/tmp/" + "y" * 900}}],
                "thoughts": [{"t": 1}, {"t": 2}, {"t": 3}],
            },
            {
                "id": "m3",
                "timestamp": iso(t0 + timedelta(minutes=2)),
                "type": "user",
                "content": [{"text": f"thanks GEMNEEDLE-{pi}{j}"}],
            },
        ]
        f = pdir / "chats" / f"session-{t0.strftime('%Y-%m-%dT%H-%M')}-{gid[:8]}.jsonl"
        f.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        set_mtime(f, t0 + timedelta(minutes=2))
        manifest["gemini"].append(
            {"id": gid, "project": proj, "updated": iso(t0 + timedelta(minutes=2)), "messages": 3, "age": age}
        )
    (pdir / "qa-gemini-plan.md").write_text(f"# Gemini plan for {proj}\n\ncontent\n")

# ------------------------------------------------------------------ Antigravity
agy = home / ".gemini" / "antigravity-cli"
for sub in ("conversations", "brain", "annotations", "presence", "builtin/skills"):
    (agy / sub).mkdir(parents=True, exist_ok=True)
db = sqlite3.connect(agy / "conversation_summaries.db")
db.executescript(
    """
CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text NOT NULL DEFAULT "", preview text NOT NULL DEFAULT "",
 step_count integer NOT NULL DEFAULT 0, last_modified_time datetime NOT NULL, workspace_uris text NOT NULL, status text NOT NULL DEFAULT "",
 source text NOT NULL DEFAULT "", project_id text NOT NULL DEFAULT "", agent_name text NOT NULL DEFAULT "", parent_conversation_id text NOT NULL DEFAULT "",
 nesting_depth integer NOT NULL DEFAULT 0, battle_id text NOT NULL DEFAULT "", winning_conversation_id text NOT NULL DEFAULT "",
 not_fully_idle numeric NOT NULL DEFAULT false, killed numeric NOT NULL DEFAULT false, last_user_input_time datetime NOT NULL,
 last_user_input_step_index integer NOT NULL DEFAULT -1, app_data_dir text NOT NULL DEFAULT "", raw_summary blob, group_id text NOT NULL DEFAULT "");
CREATE VIRTUAL TABLE conversations_fts USING fts5(conversation_id UNINDEXED, chunk_index UNINDEXED, chunk_first_step UNINDEXED,
 chunk_last_step UNINDEXED, last_modified_time UNINDEXED, step_count UNINDEXED, last_step_created_at UNINDEXED, archived UNINDEXED,
 user_step_byte_offsets UNINDEXED, agent_step_byte_offsets UNINDEXED, title, workspace, project, user_body, agent_body);
"""
)
for k, (age, archived, active_flag) in enumerate([(0, 0, 0), (1, 0, 0), (7, 0, 0), (50, 1, 0), (0, 0, 1)]):
    cid = sid(k, "agy")
    t = NOW - timedelta(days=age, hours=1)
    ws = json.dumps([f"file:///srv/qa/qaagy{k % 2}"])
    db.execute(
        "INSERT INTO conversation_summaries (conversation_id,title,preview,step_count,last_modified_time,workspace_uris,not_fully_idle,killed,last_user_input_time) VALUES (?,?,?,?,?,?,?,?,?)",
        (cid, f"AGY QA conversation {k}", "preview", 4, iso(t), ws, active_flag, 0, iso(t)),
    )
    ub, ab = f"agy user ask {k} AGYNEEDLE-{k}", f"agy agent reply {k}"
    db.execute(
        "INSERT INTO conversations_fts (conversation_id,chunk_index,last_modified_time,archived,user_step_byte_offsets,agent_step_byte_offsets,title,user_body,agent_body) VALUES (?,?,?,?,?,?,?,?,?)",
        (cid, 0, iso(t), archived, json.dumps([[0, 0]]), json.dumps([[1, 0]]), f"AGY QA conversation {k}", ub, ab),
    )
    cdb = sqlite3.connect(agy / "conversations" / f"{cid}.db")
    cdb.execute("create table steps(id integer primary key, blob text)")
    cdb.executemany("insert into steps(blob) values (?)", [("s" * 4000,)] * 20)
    cdb.execute("delete from steps where id > 5")
    cdb.commit()
    cdb.close()
    (agy / "brain" / cid / "scratch").mkdir(parents=True, exist_ok=True)
    (agy / "brain" / cid / "task.md").write_text(f"# AGY task plan {k}\n\n- do it\n")
    (agy / "brain" / cid / "scratch" / "notes.md").write_text(f"# AGY scratch {k}\n")
    (agy / "annotations" / f"{cid}.pbtxt").write_text("title: 'x'\n")
    manifest["agy"].append(
        {
            "id": cid,
            "project": f"qaagy{k % 2}",
            "updated": iso(t),
            "messages": 4,
            "age": age,
            "archived": bool(archived),
            "active": bool(active_flag),
        }
    )
db.commit()
db.close()

out = home.parent / "config" / "seed_manifest.json"
out.write_text(json.dumps(manifest, indent=2))
print(f"seeded claude={len(manifest['claude'])} gemini={len(manifest['gemini'])} agy={len(manifest['agy'])} -> {out}")
