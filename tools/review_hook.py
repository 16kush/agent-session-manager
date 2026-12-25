#!/usr/bin/env python3
"""Records what one answer of Claude Code changed in your repositories, for the Review page.

  review_hook.py install      add the hooks to Claude Code's settings (shows them and asks first; --yes to not ask)
  review_hook.py uninstall    take them out again
  review_hook.py status       say whether they are there

Claude Code itself calls these two:
  track    before a tool that can write: note the state of the repository; after it: that it ended
  finish   at the end of an answer: compare, save the diff, show a notification (click it to open the page)

Only repositories inside your code folder count. Two chats, or a chat and you, can work in one checkout: a change
belongs to this chat when it edited the file with a tool, or when the file was written while one of its commands ran.
Everything stays on this computer, for 30 days. `"review_notify": false` in config.json turns the notification off.
"""

from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

APP = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(APP), str(APP / "tools")]
from core.settings import load_settings  # noqa: E402
from core.workspace import own_reviews_dir, reviews_dir, workspace_root  # noqa: E402

KEEP_DAYS = 30
MAX_FILE = 1_000_000
MAX_FILES = 400
EDITS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
SECRET_FILE = re.compile(r"(^|/)(\.env(\..*)?|id_(rsa|ed25519|ecdsa)[^/]*|credentials[^/]*\.json|\.netrc|\.pgpass|[^/]*\.(pem|key|p12))$")


def git(repo, *args, text=True):
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.quotepath=off", "-C", str(repo), *args],
        capture_output=True, text=text, errors="replace" if text else None, timeout=50,
    )


def lines(repo, *args):
    done = git(repo, *args)
    return [x for x in done.stdout.split("\0" if "-z" in args else "\n") if x] if done.returncode == 0 else []


def head_of(repo):
    done = git(repo, "rev-parse", "--verify", "-q", "HEAD")
    return done.stdout.strip() if done.returncode == 0 else EMPTY_TREE


def git_dir(repo):
    dot = repo / ".git"
    if dot.is_dir():
        return dot
    try:
        return repo / dot.read_text().strip().removeprefix("gitdir: ")  # a worktree or submodule
    except OSError:
        return dot


def repo_of(path):
    """The repository inside the code folder that holds the path, or None."""
    if not path:
        return None
    root = workspace_root()
    path = Path(os.path.realpath(path))
    for folder in (path, *path.parents):
        if folder != root and root not in folder.parents:
            return None
        if (folder / ".git").exists():
            return folder
    return None


def dirty(repo):
    """Paths that differ from HEAD or that git doesn't know, renames as two paths."""
    return {x[3:] for x in lines(repo, "status", "--porcelain", "-z", "-uall", "--no-renames")}


def reflog(repo):
    try:
        return (git_dir(repo) / "logs/HEAD").read_text(errors="replace").splitlines()
    except OSError:
        return []


def content(path):
    try:
        if path.is_symlink():
            return os.readlink(path).encode()
        return path.read_bytes() if path.is_file() and path.stat().st_size <= MAX_FILE else None
    except OSError:
        return None


# ------------------------------------------------------------------ while the answer runs

def turn_dir(sid):
    return own_reviews_dir() / ".turns" / re.sub(r"[^\w-]", "", sid)


def log(turn, **entry):
    with open(turn / "log.jsonl", "a") as handle:
        handle.write(json.dumps(entry) + "\n")


def base_dir(turn, repo):
    return turn / "base" / f"{hashlib.sha1(str(repo).encode()).hexdigest()[:10]}"


def snapshot(turn, repo):
    """Note HEAD and copy the files that are changed already, once per answer and repository."""
    folder = base_dir(turn, repo)
    if (folder / "state.json").exists():
        return
    folder.mkdir(parents=True, exist_ok=True)
    state = {"repo": str(repo), "head": head_of(repo), "reflog": len(reflog(repo)), "dirty": {}}
    names = [x for x in sorted(dirty(repo)) if not SECRET_FILE.search(x)]
    for i, name in enumerate(names[:MAX_FILES * 2]):
        data = content(repo / name)
        state["dirty"][name] = i if data is not None else None
        if data is not None:
            (folder / str(i)).write_bytes(data)
    (folder / "state.json").write_text(json.dumps(state))


def repos_of_command(command, cwd):
    """Where a command can write: its folder, and repositories whose path it names."""
    named = re.findall(r"(?<![\w.])(?:~|/)[\w./+@-]+", command)[:40]
    return {repo_of(cwd), *(repo_of(os.path.expanduser(x)) for x in named)} - {None}


def track(data):
    event, tool, sid = data.get("hook_event_name"), data.get("tool_name"), data.get("session_id")
    if not sid or tool not in (*EDITS, "Bash"):
        return
    given = data.get("tool_input") or {}
    turn = turn_dir(sid)
    if event != "PreToolUse":
        if tool == "Bash" and turn.is_dir() and not given.get("run_in_background"):
            log(turn, end=data.get("tool_use_id"), at=time.time())
        return
    if tool == "Bash":
        repos = repos_of_command(given.get("command") or "", data.get("cwd"))
        entry = {"start": data.get("tool_use_id"), "at": time.time()}
    else:
        path = given.get("file_path") or given.get("notebook_path")
        repos = {repo_of(path)} - {None}
        entry = {"edit": os.path.realpath(path)} if path else {}
    if not repos:
        return
    turn.mkdir(parents=True, exist_ok=True)
    own_reviews_dir().chmod(0o700)  # it holds copies of your code
    with open(turn / ".lock", "w") as lock:  # tools of one answer can run side by side
        fcntl.flock(lock, fcntl.LOCK_EX)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda repo: snapshot(turn, repo), repos))
    if "at" in entry:
        entry["at"] = time.time()  # what happened while the snapshot was taken is not this command's
    log(turn, **entry)


# ------------------------------------------------------------------ at the end of the answer

def read_log(turn, now):
    edits, starts, windows = set(), {}, []
    try:
        entries = [json.loads(x) for x in (turn / "log.jsonl").read_text().splitlines()]
    except OSError:
        return edits, windows
    for e in entries:
        if "edit" in e:
            edits.add(e["edit"])
        elif "start" in e:
            starts[e["start"]] = e["at"]
        elif e.get("end") in starts:
            windows.append((starts.pop(e["end"]), e["at"]))
    return edits, windows + [(at, now) for at in starts.values()]  # still running in the background


def target(repo):
    """The branch the work goes to, to tell own changes from what a rebase or pull brought in."""
    version = re.match(r"(saas-)?\d+\.\d+", git(repo, "branch", "--show-current").stdout)
    names = [f"origin/{version[0]}"] if version else []
    for name in (*names, "origin/HEAD", "origin/main", "origin/master"):
        if git(repo, "rev-parse", "--verify", "-q", name).returncode == 0:
            return name
    return "HEAD"


def segments(state, moved):
    """[(from, to, only commits)]: one per stay on a branch; `to` None is the files as they are now."""
    found, start, last, plain = [], state["head"], state["head"], True
    for new, action in moved:
        if action.startswith("checkout: moving"):
            if last != start:
                found.append((start, last, plain))
            start, plain = new, True
        elif not re.match(r"commit\b", action):
            plain = False
        last = new
    return [*found, (start, None, plain)], last


def committed(repo, start, end, plain):
    """Paths the commits between two heads changed, without what came from others through a rebase or pull."""
    if start == end:
        return set()
    changed = set(lines(repo, "diff", "--name-only", "-z", "--no-renames", start, end))
    if plain:
        return changed
    own = set()
    for head in (start, end):
        base = git(repo, "merge-base", target(repo), head).stdout.strip()
        own |= set(lines(repo, "diff", "--name-only", "-z", "--no-renames", base, head)) if base else changed
    return changed & own


def patch(files):
    """One patch for {path: (before, after)}, made by git so that renames and binary files show as usual."""
    with tempfile.TemporaryDirectory() as tmp:
        for side in ("a", "b"):
            (Path(tmp) / side).mkdir()
        for name, both in files.items():
            for side, data in zip(("a", "b"), both):
                if data is not None:
                    path = Path(tmp, side, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
        done = subprocess.run(
            ["git", "-c", "core.quotepath=off", "-c", "core.autocrlf=false", "diff", "--no-index", "--no-prefix",
             "--no-color", "--no-ext-diff", "-M", "-U8", "a", "b"],
            cwd=tmp, capture_output=True, timeout=50,
        )
        return done.stdout.decode(errors="replace")


def file_at(repo, commit, name):
    shown = git(repo, "show", f"{commit}:{name}", text=False)
    return shown.stdout if shown.returncode == 0 else None


def written_at(path):
    """When a file was written; for a deleted one, when its folder changed."""
    try:
        return path.lstat().st_mtime
    except OSError:
        return next(p for p in path.parents if p.exists()).stat().st_mtime


def compare(folder, state, edits, windows):
    repo = Path(state["repo"])
    moved = []
    for line in reflog(repo)[state["reflog"]:]:
        head, _, action = line.partition("\t")
        stamp = re.search(r"> (\d+) [+-]\d{4}$", head)  # whole seconds
        if stamp and any(int(start) <= int(stamp[1]) <= end + 1 for start, end in windows):
            moved.append((head.split(" ")[1], action))
    parts, skipped = [], 0
    stays, last = segments(state, moved)
    for start, end, plain in stays:
        now = end is None
        end = end or last
        in_commits = committed(repo, start, end, plain)
        changed_now = dirty(repo) if now else set()
        files = {}
        for name in sorted(in_commits | (changed_now | set(state["dirty"]) if now else set())):
            if SECRET_FILE.search(name):
                continue
            path = repo / name
            if name in state["dirty"] and (start == state["head"] or name in changed_now):
                kept = state["dirty"][name]
                before = content(folder / str(kept)) if kept is not None else None
            else:
                before = file_at(repo, start, name)
            after = content(path) if now else file_at(repo, end, name)
            if before == after:
                continue
            if name not in in_commits and os.path.realpath(path) not in edits:
                touched = written_at(path)
                if not any(a - 0.05 <= touched <= b + 0.05 for a, b in windows):
                    skipped += 1
                    continue
            files[name] = (before, after)
        if files:
            parts.append({
                "repo": repo.name, "path": str(repo),
                "branch": (git(repo, "branch", "--show-current").stdout.strip() or f"@{last[:9]}") if now else "",
                "is_worktree": (repo / ".git").is_file(),
                "commits": lines(repo, "log", "--format=%h %s", "-n", "20", f"{start}..{end}",
                                 *([] if plain else ["--not", target(repo)])) if start != EMPTY_TREE else [],
                "uncommitted": bool(set(files) & changed_now), "rebased": not plain,
                "files": len(files), "patch": patch(dict(list(files.items())[:MAX_FILES])),
            })
    return parts, skipped


def text_of(message):
    given = (message or {}).get("content")
    if isinstance(given, list):
        given = " ".join(x.get("text") or "" for x in given if isinstance(x, dict) and x.get("type", "text") == "text")
    if not isinstance(given, str):
        return ""
    return " ".join(re.sub(r"<system-reminder>.*?</system-reminder>", " ", given, flags=re.S).split())


def answer_context(transcript):
    """(what was asked, how the answer ends), from the end of the chat's transcript."""
    try:
        with open(transcript, "rb") as handle:
            handle.seek(max(0, os.path.getsize(transcript) - 20_000_000))
            tail = handle.read().splitlines()
    except (OSError, TypeError):
        return "", ""
    summary = ""
    for raw in reversed(tail):
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("isSidechain") or entry.get("isMeta"):
            continue
        if entry.get("type") == "assistant" and not summary:
            summary = text_of(entry.get("message"))[:500]
        elif entry.get("type") == "user" and (entry.get("origin") or {}).get("kind", "human") == "human":
            asked = text_of(entry.get("message"))
            if asked:
                return asked[:300], summary
    return "", summary


def clean_up(folder, now):
    for old in [*folder.glob("*.json"), *(folder / ".turns").glob("*")]:
        if now - old.stat().st_mtime > KEEP_DAYS * 86400:
            shutil.rmtree(old, ignore_errors=True) if old.is_dir() else old.unlink(missing_ok=True)


def finish(data):
    """Save the review of this answer. Returns it, or None when nothing changed."""
    sid = data.get("session_id")
    turn = turn_dir(sid) if sid else None
    if not turn or not turn.is_dir():
        return None
    now = time.time()
    parts, skipped = [], 0
    try:
        edits, windows = read_log(turn, now)
        for path in sorted((turn / "base").glob("*/state.json")):
            state = json.loads(path.read_text())
            if Path(state["repo"], ".git").exists():
                found, left_out = compare(path.parent, state, edits, windows)
                parts += found
                skipped += left_out
    finally:
        shutil.rmtree(turn, ignore_errors=True)
    folder = own_reviews_dir()
    clean_up(folder, now)
    if not parts:
        return None
    name = base = time.strftime("%Y%m%d-%H%M%S-", time.localtime(now)) + re.sub(r"\W", "", sid)[:8]
    count = 1
    while (folder / f"{name}.json").exists():
        count += 1
        name = f"{base}-{count}"
    asked, summary = answer_context(data.get("transcript_path"))
    review = {"id": name, "session": sid, "created": int(now), "question": asked, "summary": summary, "skipped": skipped, "parts": parts}
    temporary = folder / f".{name}.tmp"
    temporary.touch(mode=0o600)
    temporary.write_text(json.dumps(review))
    temporary.replace(folder / f"{name}.json")
    if load_settings().get("review_notify", True) and shutil.which("notify-send"):
        subprocess.Popen(
            [sys.executable, "-I", __file__, "notify", name],
            start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    return review


# ------------------------------------------------------------------ telling the person

def show(name):
    """Open the review in the browser, and start the console first when it isn't running."""
    import webbrowser

    import launch

    port = int(os.environ.get("PORT") or 8765)
    if launch.port_state(port) == "free":
        subprocess.Popen(
            [str(APP / "run.sh")], env={**os.environ, "ASM_OPEN": "0"}, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 30
        while launch.port_state(port) != "ours" and time.monotonic() < deadline:
            time.sleep(0.25)
    webbrowser.open(f"http://127.0.0.1:{port}/#review/{name}")


def notify(name):
    review = json.loads((own_reviews_dir() / f"{name}.json").read_text())
    count = {}
    for part in review["parts"]:
        count[part["repo"]] = count.get(part["repo"], 0) + part["files"]
    changed = ", ".join(f"{repo}: {n} file{'s' if n > 1 else ''}" for repo, n in count.items())
    asked = review["question"][:120].replace("&", "&amp;").replace("<", "&lt;")
    done = subprocess.run(
        ["notify-send", "-a", "Agent Session Manager", "-A", "default=Review", f"Changed {changed}", asked],
        capture_output=True, text=True, timeout=1800,
    )
    if done.stdout.strip() == "default":
        show(name)


# ------------------------------------------------------------------ Claude Code's settings

def claude_settings_file():
    folder = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return (Path(folder).expanduser() if folder else Path.home() / ".claude") / "settings.json"


def is_ours(hook):
    return isinstance(hook, dict) and "tools/review_hook.py" in str(hook.get("command", ""))


def our_hooks():
    def entry(action, matcher=None):
        command = shlex.join([sys.executable, "-I", str(APP / "tools" / "review_hook.py"), action])
        group = {"hooks": [{"type": "command", "command": command, "timeout": 60}]}
        return {"matcher": matcher, **group} if matcher else group

    return {
        "PreToolUse": entry("track", "|".join(("Bash", *EDITS))),
        "PostToolUse": entry("track", "Bash"),
        "PostToolUseFailure": entry("track", "Bash"),
        "Stop": entry("finish"),
    }


def without_ours(settings):
    """A copy of the settings without our hooks; everything else stays as it is."""
    settings = json.loads(json.dumps(settings))
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return settings
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            continue
        kept = []
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if isinstance(inner, list) and any(is_ours(h) for h in inner):
                group["hooks"] = [h for h in inner if not is_ours(h)]
                if not group["hooks"]:
                    continue
            kept.append(group)
        if kept or not groups:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del settings["hooks"]
    return settings


def read_claude_settings(path):
    if not path.exists():
        return {}
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"{path} could not be read ({exc}). Nothing was changed.") from exc
    if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
        raise SystemExit(f"{path} does not look like Claude Code settings. Nothing was changed.")
    return settings


def write_claude_settings(path, settings):
    """Keep a copy, then replace the file in one step. A link stays a link."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = 0o600
    if path.exists():
        mode = path.stat().st_mode & 0o777
        backup = path.with_name(f"{path.name}.before-review-hooks-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
        print(f"Copy of the old settings: {backup}")
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def agreed(question, yes):
    if yes:
        return True
    if not sys.stdin.isatty():
        raise SystemExit("Run this in a terminal, or add --yes. Nothing was changed.")
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def install(yes=False):
    if reviews_dir() != own_reviews_dir():
        raise SystemExit(f"Something else already writes reviews to {reviews_dir()}, so these hooks are not needed.")
    path = claude_settings_file()
    current = read_claude_settings(path)
    settings, added = without_ours(current), our_hooks()
    for event, group in added.items():
        settings.setdefault("hooks", {}).setdefault(event, []).append(group)
    if settings == current:
        print("The review hooks are already there.")
        return
    print(f"This adds four hooks to {path}. What is in it now stays.\n")
    print(json.dumps({"hooks": added}, indent=2), "\n")
    if not agreed("Add them?", yes):
        print("Nothing was changed.")
        return
    write_claude_settings(path, settings)
    print("Done. Chats you start from now on show their changes on the Review page.")


def uninstall(yes=False):
    path = claude_settings_file()
    current = read_claude_settings(path)
    settings = without_ours(current)
    if settings == current:
        print("The review hooks are not there.")
    elif agreed(f"Take the review hooks out of {path}?", yes):
        write_claude_settings(path, settings)
        print(f"Done. Reviews saved so far stay in {own_reviews_dir()}.")
    else:
        print("Nothing was changed.")


def status():
    settings = read_claude_settings(claude_settings_file())
    print("The review hooks are " + ("on." if without_ours(settings) != settings else "off. Turn them on with: ./run.sh review-hooks install"))


def main(argv):
    action, rest = (argv or ["help"])[0], argv[1:]
    if action in ("track", "finish"):
        try:
            {"track": track, "finish": finish}[action](json.load(sys.stdin))
        except Exception as exc:  # a review is a convenience, never in the way of a tool
            print(f"review_hook: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 0
    if action == "notify" and len(rest) == 1:
        notify(rest[0])
        return 0
    if action in ("install", "uninstall") and rest in ([], ["--yes"]):
        {"install": install, "uninstall": uninstall}[action](yes=bool(rest))
        return 0
    if action == "status" and not rest:
        status()
        return 0
    print(__doc__)
    return 0 if action in ("help", "-h", "--help") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
