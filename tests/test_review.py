"""Tests for the Review module."""

import json
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from core.app import create_app
import modules.review.module as review_mod
from modules.review.service import parse_patch

ID = "20261223-101500-abcd1234"


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(enabled_modules={"review"}, module_kwargs={"review": {"workspace_root": tmp_path}}))


def _save(tmp_path: Path, patch: str = "", name: str = ID) -> Path:
    folder = tmp_path / "ai" / "work" / "reviews"
    folder.mkdir(parents=True, exist_ok=True)
    part = {"repo": "odoo", "path": "/x/odoo", "branch": "master", "commits": [], "uncommitted": True, "rebased": False, "files": 1, "patch": patch}
    path = folder / f"{name}.json"
    path.write_text(json.dumps({"id": name, "session": "s", "created": 1, "question": "Fix it", "skipped": 0, "parts": [part]}))
    return path


def _git_patch(tmp_path: Path, before: dict[str, bytes], after: dict[str, bytes]) -> str:
    for side, files in (("a", before), ("b", after)):
        (tmp_path / side).mkdir()
        for name, data in files.items():
            (tmp_path / side / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / side / name).write_bytes(data)
    cmd = ["git", "-c", "core.quotepath=off", "diff", "--no-index", "--no-prefix", "-M", "a", "b"]
    return subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True).stdout


def test_parse_patch_from_git(tmp_path: Path) -> None:
    long = b"".join(b"line %d\n" % i for i in range(20))
    patch = _git_patch(
        tmp_path,
        {"m/é a.py": b"one\n-- two\nthree", "gone.py": b"x\n", "old.py": long, "pic.png": b"\0\1", "same name.py": b""},
        {"m/é a.py": b"one\n++ 2\nthree\n", "new.py": b"n\n", "moved.py": long, "pic.png": b"\0\2", "same name.py": b""},
    )
    files = {f["path"]: f for f in parse_patch(patch)}
    assert set(files) == {"m/é a.py", "gone.py", "new.py", "moved.py", "pic.png"}
    changed = files["m/é a.py"]
    # lines that look like file headers, and a missing newline at the end, stay lines of the file
    assert changed["hunks"][0]["rows"] == [
        [" ", 1, 1, "one"], ["-", 2, None, "-- two"], ["-", 3, None, "three"], ["+", None, 2, "++ 2"], ["+", None, 3, "three"],
    ]
    assert (changed["added"], changed["removed"]) == (2, 2)
    assert files["gone.py"]["status"] == "deleted" and files["new.py"]["status"] == "new"
    assert files["moved.py"]["old_path"] == "old.py" and files["pic.png"]["binary"]


def test_list_and_open(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.get("/api/reviews").json()["reviews"] == []
    _save(tmp_path, "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n")
    (tmp_path / "ai/work/reviews/20261223-101501-abcd1234.json").write_text("{broken")
    listed = client.get("/api/reviews").json()["reviews"]
    assert [(r["id"], r["question"], r["repos"]) for r in listed] == [
        (ID, "Fix it", [{"repo": "odoo", "branch": "master", "files": 1, "added": 1, "removed": 1}])
    ]
    part = client.get(f"/api/reviews/{ID}").json()["parts"][0]
    assert part["files_shown"][0]["path"] == "x.py" and "patch" not in part


def test_only_review_ids_are_read(tmp_path: Path) -> None:
    _save(tmp_path)
    (tmp_path / "ai/work/secret.json").write_text('{"parts": []}')
    client = _client(tmp_path)
    assert client.get("/api/reviews/..%2Fsecret").status_code in (400, 404)
    assert client.get("/api/reviews/secret").status_code == 400
    assert client.get("/api/reviews/20200101-000000-abcd1234").status_code == 404


def test_fingerprint_follows_new_reviews(tmp_path: Path) -> None:
    before = review_mod.reviews_fingerprint(tmp_path)
    p1 = _save(tmp_path, name="20261223-101500-abcd1234")
    after_add = review_mod.reviews_fingerprint(tmp_path)
    assert after_add != before
    _save(tmp_path, name="20261223-101505-abcd1234")
    after_second = review_mod.reviews_fingerprint(tmp_path)
    assert after_second != after_add
    p1.unlink()  # deleting an older review must also change the fingerprint
    assert review_mod.reviews_fingerprint(tmp_path) != after_second


def test_parse_patch_edge_cases() -> None:
    patch = (
        "diff --git a/old.py b/much_longer_new_name.py\n"
        "similarity index 100%\n"
        "rename from old.py\n"
        "rename to much_longer_new_name.py\n"
        "diff --git a/script.sh b/script.sh\n"
        "old mode 100644\n"
        "new mode 100755\n"
        "diff --git a/eof.py b/eof.py\n"
        "--- a/eof.py\n"
        "+++ b/eof.py\n"
        "@@ -1 +1 @@\n"
        "-a\n"
        "\\ No newline at end of file\n"
        "+b\n"
    )
    files = {f["path"]: f for f in parse_patch(patch)}
    assert files["much_longer_new_name.py"]["old_path"] == "old.py"
    assert files["much_longer_new_name.py"]["status"] == "renamed"
    assert files["script.sh"]["status"] == "mode"
    assert files["script.sh"]["new_mode"] == "100755"
    assert files["eof.py"]["no_eof_nl"] == ["old:1"]


def test_server_side_state_and_malformed_parts(tmp_path: Path) -> None:
    _save(tmp_path, "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n")
    broken_part = tmp_path / "ai/work/reviews/20261223-101502-abcd1234.json"
    broken_part.write_text(json.dumps({"parts": [{"weird": 1}, "not-a-dict"]}))
    client = _client(tmp_path)
    headers = {"X-Requested-With": "agent-ctl"}

    listed = client.get("/api/reviews").json()["reviews"]
    assert len(listed) == 2
    assert listed[1]["total_added"] == 1 and listed[1]["total_removed"] == 1
    assert listed[1]["reviewed_count"] == 0 and listed[1]["note_count"] == 0
    assert review_mod.count_reviews(tmp_path) == 2

    fp_before = review_mod.reviews_fingerprint(tmp_path)
    res = client.patch(
        f"/api/reviews/{ID}/state",
        headers=headers,
        json={"done": {"0/x.py": 1}, "notes": {"0/x.py": {"new:1": "  fix this  ", "old:1": "   "}}},
    )
    assert res.status_code == 200
    assert res.json()["state"] == {"done": {"0/x.py": 1}, "notes": {"0/x.py": {"new:1": "fix this"}}}
    assert review_mod.reviews_fingerprint(tmp_path) != fp_before

    detail = client.get(f"/api/reviews/{ID}").json()
    assert detail["state"] == {"done": {"0/x.py": 1}, "notes": {"0/x.py": {"new:1": "fix this"}}}
    listed2 = {r["id"]: r for r in client.get("/api/reviews").json()["reviews"]}
    assert listed2[ID]["reviewed_count"] == 1 and listed2[ID]["note_count"] == 1
    assert client.patch("/api/reviews/20200101-000000-abcd1234/state", headers=headers, json={}).status_code == 404
    assert client.patch("/api/reviews/bad-id/state", headers=headers, json={}).status_code == 400
