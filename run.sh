#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
exec "$DIR/venv/bin/uvicorn" core.app:app --host 127.0.0.1 --port "${PORT:-8765}" --app-dir "$DIR" --log-level "${LOG_LEVEL:-info}"
