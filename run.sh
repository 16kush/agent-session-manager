#!/usr/bin/env bash
# Start Agent Session Manager; the first start also installs what it needs into ./venv.
#
#   ./run.sh                  start and open the browser
#   ./run.sh --reload         the same for development: restart when the code changes
#   ./run.sh review-hooks …   turn the Review page on or off (install | uninstall | status)
#
# Settings (environment): PORT (8765), LOG_LEVEL (info), ASM_PYTHON (the Python to use),
# ASM_OPEN=0 to not open the browser, ASM_OPEN=1 to open it even when no terminal is attached.
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PORT="${PORT:-8765}"
VENV="$DIR/venv"
INSTALLED="$VENV/.installed-requirements"

say() { echo "agent-session-manager: $*"; }
die() { echo "agent-session-manager: $*" >&2; exit 1; }
python_ok() { "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; }

find_python() {
    local name
    if [[ -n "${ASM_PYTHON:-}" ]]; then
        python_ok "$ASM_PYTHON" || die "ASM_PYTHON=$ASM_PYTHON is not a working Python 3.11 or newer."
        PYTHON="$ASM_PYTHON"
        return
    fi
    for name in python3 python3.14 python3.13 python3.12 python3.11; do
        if python_ok "$name"; then PYTHON="$name"; return; fi
    done
    case "$(uname -s)" in
        Darwin) die "needs Python 3.11 or newer. Install it with: brew install python" ;;
        *) die "needs Python 3.11 or newer. On Ubuntu or Debian: sudo apt install python3 python3-venv (older releases: https://www.python.org/downloads/)" ;;
    esac
}

install_packages() {
    # A venv that was copied, or whose Python was removed, does not start any more.
    if [[ -d "$VENV" ]] && ! python_ok "$VENV/bin/python"; then
        say "the Python in $VENV does not work any more, setting it up again"
        find_python
        "$PYTHON" -m venv --clear "$VENV" || die "could not set up $VENV."
    elif [[ ! -d "$VENV" ]]; then
        find_python
        say "first start: setting up $VENV (this happens once)"
        if ! "$PYTHON" -m venv "$VENV"; then
            rm -rf "$VENV"
            die "could not create $VENV. On Ubuntu or Debian: sudo apt install python3-venv, then run this again."
        fi
    fi
    cmp -s "$DIR/requirements.txt" "$INSTALLED" && return
    say "installing the packages of requirements.txt (a minute or two on a slow connection)"
    if "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r "$DIR/requirements.txt"; then
        cp "$DIR/requirements.txt" "$INSTALLED"
    elif "$VENV/bin/python" -c 'import fastapi, uvicorn, httpx' 2>/dev/null; then
        say "could not update the packages (offline?), starting with the ones already there"
    else
        die "could not install the packages. Check the internet connection and run this again."
    fi
}

if [[ "${1:-}" == review-hooks ]]; then
    find_python
    shift
    exec "$PYTHON" "$DIR/tools/review_hook.py" "$@"
fi

RELOAD=()
if [[ "${1:-}" == --reload ]]; then
    RELOAD=(--reload --reload-dir "$DIR/core" --reload-dir "$DIR/modules")
elif [[ $# -gt 0 ]]; then
    die "unknown argument: $1 (see the top of run.sh)"
fi

install_packages
OPEN="${ASM_OPEN:-}"
if [[ -z "$OPEN" ]]; then
    if [[ -t 1 ]]; then OPEN=1; else OPEN=0; fi
fi

case "$("$VENV/bin/python" "$DIR/tools/launch.py" state "$PORT")" in
    ours)
        say "already running on http://127.0.0.1:$PORT"
        if [[ "$OPEN" == 1 ]]; then "$VENV/bin/python" "$DIR/tools/launch.py" open "$PORT"; fi
        exit 0 ;;
    other) die "port $PORT is used by another program. Choose another one: PORT=8766 ./run.sh" ;;
esac

if [[ "$OPEN" == 1 ]]; then "$VENV/bin/python" "$DIR/tools/launch.py" open "$PORT" & fi
say "http://127.0.0.1:$PORT (Ctrl+C stops it)"
# python -m: the scripts in venv/bin hold the path the venv was made at, so they break when the folder moves.
exec "$VENV/bin/python" -m uvicorn core.app:app --host 127.0.0.1 --port "$PORT" --app-dir "$DIR" \
    --log-level "${LOG_LEVEL:-info}" ${RELOAD[@]+"${RELOAD[@]}"}
