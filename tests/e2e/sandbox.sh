#!/usr/bin/env bash
# End-to-end sandbox for agent-session-manager: fake HOME, throwaway git repos with local
# upstreams, stub CLIs, fake odoo-bin, and asmqa_* PostgreSQL databases. Nothing outside
# $ASM_E2E_DIR is written, and only databases named asmqa_* are created or dropped.
#
#   tests/e2e/sandbox.sh up        create everything and start the app on 127.0.0.1:$ASM_E2E_PORT
#   tests/e2e/sandbox.sh restart   restart the app (after a code change)
#   tests/e2e/sandbox.sh down      stop processes and drop asmqa_* databases (keeps files)
#   tests/e2e/sandbox.sh wipe      down + delete $ASM_E2E_DIR
#   source tests/e2e/sandbox.sh env   (bash) only export the sandbox environment
#
# Settings (env): ASM_E2E_DIR (default ${TMPDIR:-/tmp}/asm-e2e-$USER), ASM_E2E_PORT (8799),
# ASM_E2E_REAL_ODOO=/path/to/odoo adds a "real-master" runner version pointing at a real
# checkout, read-only (never used by the upgrade pipeline).
# Strict mode only when executed, not when sourced into an interactive shell.
[[ "${BASH_SOURCE[0]}" == "$0" ]] && set -uo pipefail

APP="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
E2E="$APP/tests/e2e"
QA="${ASM_E2E_DIR:-${TMPDIR:-/tmp}/asm-e2e-$USER}"
PORT="${ASM_E2E_PORT:-8799}"
REAL_HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"
FAKE_HOME="$QA/home"
R="$QA/repos"
U="$QA/remotes"

export_env() {
    # Real databases stay hidden from the app.
    local real_dbs
    real_dbs=$(psql -d postgres -XAt -c "select datname from pg_database where not datistemplate and datname not like 'asmqa\_%'" 2>/dev/null | paste -sd, -)
    export ASM_E2E_DIR="$QA"
    export HOME="$FAKE_HOME"
    export KUSH_WORKSPACE_DIR="$R"
    export GIT_HELPER_ROOT="$R"
    export GIT_HELPER_PATH="$QA/bin/git-helper.sh"
    export KUSH_SNIPPETS_FILE="$QA/config/snippets.json"
    export KUSH_ODOO_VERSIONS_FILE="$QA/config/odoo_versions.json"
    export KUSH_ODOO_PROFILES_FILE="$QA/config/odoo_profiles.json"
    export KUSH_PG_EXCLUDE_DBS="${real_dbs}${real_dbs:+,}asmqa_hidden_excl"
    export GIT_CONFIG_GLOBAL="$FAKE_HOME/.gitconfig"
    export GIT_CONFIG_NOSYSTEM=1
    export TMPDIR="$QA/tmp"
    # A real odoo-bin needs the user's site-packages (read-only).
    [[ -n "${ASM_E2E_REAL_ODOO:-}" ]] && export PYTHONUSERBASE="$REAL_HOME/.local"
    # Stub CLIs shadow gh, gemini, agy and claude so the app never calls the real ones.
    export PATH="$QA/bin:/usr/local/bin:/usr/bin:/bin"
    unset ANTIGRAVITY_LS_ADDRESS ANTIGRAVITY_CSRF_TOKEN KUSH_MODULES XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME
}

start_server() {
    (
        export_env
        cd "$QA/tmp"
        nohup "$APP/venv/bin/uvicorn" core.app:app --app-dir "$APP" --host 127.0.0.1 --port "$PORT" \
            > "$QA/logs/server.log" 2>&1 &
        echo $! > "$QA/logs/server.pid"
    )
    for _ in $(seq 20); do
        curl -fs -o /dev/null "http://127.0.0.1:$PORT/api/modules" && break
        sleep 0.5
    done
    curl -s -o /dev/null -w "app on http://127.0.0.1:$PORT -> HTTP %{http_code}\n" "http://127.0.0.1:$PORT/api/modules"
}

stop_pidfile() {
    local f="$QA/logs/$1" pid
    [[ -f "$f" ]] || return 0
    pid=$(cat "$f")
    if kill -0 "$pid" 2>/dev/null; then
        echo "stopping $1 pid=$pid: $(ps -o args= -p "$pid")"
        kill "$pid"
    fi
    rm -f "$f"
}

mk_upstream() {  # name
    git init -q "$U/$1"
    (cd "$U/$1" && echo "# $1" > README.md && mkdir -p addons && echo x > addons/.keep && git add . && git commit -qm "init $1")
}

mkdb_ver() {  # name, base latest_version ('' = not an Odoo DB)
    [[ "$1" == asmqa_* ]] || { echo "refusing to create $1"; return 1; }
    createdb "$1" || return
    [[ -n "$2" ]] && psql -d "$1" -Xq -c "create table ir_module_module(name varchar, latest_version varchar); insert into ir_module_module values ('base', '$2');"
}

cmd_up() {
    if [[ -e "$QA" && ! -f "$QA/.asm-e2e-sandbox" ]]; then
        echo "refusing: $QA exists and is not an e2e sandbox"; exit 1
    fi
    if [[ -f "$QA/.asm-e2e-sandbox" && -d "$R" ]]; then
        echo "sandbox already set up in $QA (run '$0 wipe' first for a fresh one)"; start_server; return
    fi
    mkdir -p "$QA"/{home,repos,remotes,logs,shots,bin,tmp,config}
    touch "$QA/.asm-e2e-sandbox" "$FAKE_HOME/.asm-e2e-sandbox"

    # Stub CLIs: log the call, fail.
    for b in gh gemini agy claude; do
        printf '#!/usr/bin/env bash\necho "$(date +%%s) %s $*" >> "%s/logs/stub-cli-calls.log"\nexit 1\n' "$b" "$QA" > "$QA/bin/$b"
        chmod +x "$QA/bin/$b"
    done
    local helper="${GIT_HELPER_PATH:-$REAL_HOME/Workspace/git-helper.sh}"
    if [[ -f "$helper" ]]; then cp "$helper" "$QA/bin/git-helper.sh" && chmod +x "$QA/bin/git-helper.sh"
    else echo "note: git-helper.sh not found ($helper); Git app jobs will fail"; fi

    export_env
    cat > "$FAKE_HOME/.gitconfig" <<EOF
[user]
    name = ASM E2E Sandbox
    email = asm-e2e@example.invalid
[init]
    defaultBranch = master
[advice]
    detachedHead = false
EOF

    # A live PID the seeded "active" Claude session points at.
    setsid sleep 86400 >/dev/null 2>&1 &
    echo $! > "$QA/logs/holder.pid"

    # Sessions, plans, skills.
    mkdir -p "$FAKE_HOME/.config/agent-session-manager"
    /usr/bin/python3 "$E2E/seed_sessions.py" "$FAKE_HOME" "$(cat "$QA/logs/holder.pid")"

    # Git repos. Upstreams are plain local repos; nothing is pushed anywhere else.
    mk_upstream alpha
    (cd "$U/alpha" && git checkout -qb feat-gone && echo g > gone.txt && git add . && git commit -qm "gone branch" \
        && git checkout -q master && echo 1 > a.txt && git add . && git commit -qm "upstream c1")
    git clone -q "$U/alpha" "$R/alpha"
    (cd "$R/alpha" && git branch -q --track feat-gone origin/feat-gone \
        && git checkout -qb master-feat-x && echo f > feat.txt && git add . && git commit -qm "feature commit" && git checkout -q master)
    (cd "$U/alpha" && git branch -qD feat-gone && echo 2 > b.txt && git add . && git commit -qm "upstream c2 (needs fetch+pull)")
    mk_upstream beta
    git clone -q "$U/beta" "$R/beta"
    (cd "$R/beta" && echo s >> README.md && git stash -q && echo dirty >> README.md)
    # Fake odoo with 17.0/18.0 branches and the stub odoo-bin, for the runner and the upgrade pipeline.
    mk_upstream odoo
    cp "$E2E/odoo-bin-stub.py" "$U/odoo/odoo-bin" && chmod +x "$U/odoo/odoo-bin"
    (cd "$U/odoo" && git add odoo-bin && git commit -qm "stub odoo-bin" && git branch -q 17.0 && git branch -q 18.0 \
        && git checkout -q 18.0 && echo 18 > version.txt && git add . && git commit -qm "18.0 marker" && git checkout -q master)
    git clone -q -b 17.0 "$U/odoo" "$R/odoo"
    git clone -q -b 17.0 "$U/odoo" "$R/odoo-17wt"
    git clone -q -b 18.0 "$U/odoo" "$R/odoo-18wt"
    mk_upstream enterprise
    (cd "$U/enterprise" && git branch -q 17.0 && git branch -q 18.0)
    git clone -q -b 17.0 "$U/enterprise" "$R/enterprise"
    mkdir -p "$R/upgrade-util/src" "$R/upgrade/migrations"
    (cd "$R/upgrade-util" && git init -q && git commit -q --allow-empty -m init)
    (cd "$R/upgrade" && git init -q && git commit -q --allow-empty -m init)
    git -C "$R/alpha" worktree add -q "$R/alpha-wt1" -b wt-branch-1

    # App config files.
    echo '[]' > "$QA/config/snippets.json"
    echo '{"profiles": []}' > "$QA/config/odoo_profiles.json"
    echo '{"test_prepare": {"exit": 0, "sleep": 1}, "update": {"exit": 0, "sleep": 1}, "test_check": {"exit": 0, "sleep": 1}, "default": {"exit": 0, "sleep": 2}}' \
        > "$QA/config/stub_control.json"
    local ver='"python_bin": "/usr/bin/python3", "default_http_port": 8891, "default_gevent_port": 8892'
    local real=""
    if [[ -n "${ASM_E2E_REAL_ODOO:-}" ]]; then
        real=",
 {\"id\": \"real-master\", \"label\": \"Real checkout (read-only, runner only)\", \"family\": \"master\", \"odoo_path\": \"$ASM_E2E_REAL_ODOO\", \"addons_paths\": [\"$ASM_E2E_REAL_ODOO/addons\"], \"python_bin\": \"/usr/bin/python3\", \"default_http_port\": 8899, \"default_gevent_port\": 8898}"
    fi
    cat > "$QA/config/odoo_versions.json" <<EOF
{"versions": [
 {"id": "17.0", "label": "Fake 17.0 (checkout)", "family": "17.0", "odoo_path": "$R/odoo", "addons_paths": ["$R/odoo/addons", "$R/enterprise"], $ver},
 {"id": "18.0", "label": "Fake 18.0 (checkout)", "family": "18.0", "odoo_path": "$R/odoo", "addons_paths": ["$R/odoo/addons", "$R/enterprise"], $ver},
 {"id": "17.0-wt", "label": "Fake 17.0 worktree", "family": "17.0", "odoo_path": "$R/odoo-17wt", "addons_paths": ["$R/odoo-17wt/addons"], $ver},
 {"id": "18.0-wt", "label": "Fake 18.0 worktree", "family": "18.0", "odoo_path": "$R/odoo-18wt", "addons_paths": ["$R/odoo-18wt/addons"], $ver},
 {"id": "19.0", "label": "Preview-only 19.0", "family": "19.0", "odoo_path": "$QA/nonexistent/odoo19", "addons_paths": [], $ver},
 {"id": "20.0", "label": "Preview-only 20.0", "family": "20.0", "odoo_path": "$QA/nonexistent/odoo20", "addons_paths": [], $ver}$real
]}
EOF

    # PostgreSQL: asmqa_* only.
    mkdb_ver asmqa_base ""
    mkdb_ver asmqa_v17 "17.0.1.3"
    mkdb_ver asmqa_v18 "18.0.1.3"
    mkdb_ver asmqa_saas183 "saas~18.3.1.3"
    mkdb_ver asmqa_v19 "19.0.1.3"
    mkdb_ver asmqa_saas192 "saas~19.2.1.3"
    mkdb_ver asmqa_master_x "saas~19.4.1.3"
    mkdb_ver asmqa_upg_src "17.0.1.3"
    mkdb_ver asmqa_victim "17.0.1.3"

    start_server
}

cmd_down() {
    [[ -f "$QA/.asm-e2e-sandbox" ]] || { echo "no sandbox at $QA"; return 0; }
    stop_pidfile server.pid
    stop_pidfile holder.pid
    # Stub odoo-bin runs started by the app from the sandbox repos.
    pgrep -af "odoo-bin .*($QA/repos|asmqa_)" | while read -r pid args; do
        [[ "$args" == *"$QA"* || "$args" == *asmqa_* ]] || continue
        echo "stopping run pid=$pid"; kill "$pid" 2>/dev/null
    done
    sleep 1
    for db in $(psql -d postgres -XAt -c "select datname from pg_database where datname like 'asmqa\_%'"); do
        [[ "$db" == asmqa_* ]] || { echo "skip unexpected $db"; continue; }
        dropdb --if-exists --force "$db" && echo "dropped $db"
    done
    echo "remaining asmqa databases: $(psql -l | grep -c ' asmqa_')"
}

case "${1:-}" in
    env) export_env; return 0 2>/dev/null || exit 0 ;;
    up) cmd_up ;;
    restart) stop_pidfile server.pid; sleep 1; start_server ;;
    down) cmd_down ;;
    wipe)
        cmd_down
        if [[ -f "$QA/.asm-e2e-sandbox" ]]; then rm -rf "$QA" && echo "wiped $QA"; fi
        ;;
    *) sed -n '2,15p' "$0"; exit 2 ;;
esac
