#!/usr/bin/env bash
# run.sh for development: restarts when the code changes.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/run.sh" --reload "$@"
