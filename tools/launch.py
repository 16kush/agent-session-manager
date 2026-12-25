"""Helper of run.sh: `state <port>` prints free, ours or other; `open <port>` waits for the app and opens it."""

import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
import webbrowser

WAIT_SECONDS = 30


def port_state(port: int) -> str:
    """Whether nothing, this app, or another program listens on the port."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return "free"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/modules", timeout=5) as answer:
            return "ours" if "modules" in json.load(answer) else "other"
    except (OSError, ValueError, TypeError, urllib.error.URLError):
        return "other"


def open_when_ready(port: int) -> bool:
    if sys.platform == "linux" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False  # over ssh, say: there is no browser to open
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if port_state(port) == "ours":
            return webbrowser.open(f"http://127.0.0.1:{port}")
        time.sleep(0.25)
    return False


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("state", "open") or not argv[1].isdigit():
        print(__doc__, file=sys.stderr)
        return 2
    if argv[0] == "state":
        print(port_state(int(argv[1])))
        return 0
    return 0 if open_when_ready(int(argv[1])) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
