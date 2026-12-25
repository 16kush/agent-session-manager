#!/usr/bin/env bash
# git-helper.sh — run common git maintenance on every repo inside the Workspace.
#
# Usage: ./tools/git-helper.sh [options] <command> [command...]
#
# Commands:
#   status    One-line summary per repo (branch, dirty, ahead/behind, stashes, gone branches)
#   fetch     git fetch --all --prune in every repo (in parallel). From the remotes full of
#             other people's branches (odoo-dev, and origin in upgrade) only: yours, their
#             forward-ports, and branches you have locally. Other saved ones are removed.
#   pull      Fast-forward the checked-out branch (only if clean) AND every local
#             branch that tracks a same-named upstream and is strictly behind
#             (e.g. master, 19.0, saas-19.x) — no checkout needed, never merges/rebases.
#   cleanup   Delete local branches whose upstream is gone (merged/closed PRs),
#             prune stale worktrees. Asks for confirmation unless -y.
#   rebase    Rebase every feature branch (local commits only, never pushes) on
#             origin/<target>. Target = PR base branch (via gh) → version prefix
#             in the branch name (19.0-…, saas-19.3-…, 19.2-… → saas-19.2) → master.
#             Conflicts are aborted and the branch is left untouched.
#   checkout BRANCH [VERSION]
#             Switch every repo to BRANCH where it exists (local, odoo-dev or origin;
#             GitHub is asked when it isn't fetched, and only that branch is fetched).
#             With -o / -e, create it in odoo / enterprise when missing, from
#             origin/VERSION if given (19.0, saas-19.4, 19.4, master), else the version
#             prefix of BRANCH (saas-19.4-foo → saas-19.4), else the version of the
#             branch currently checked out in that repo.
#   gc        git gc --auto + remote prune (cheap housekeeping)
#   all       fetch + pull + cleanup + status   (rebase is NOT included)
#
# Options:
#   -r NAME   Only act on this repo (repeatable), e.g. -r odoo -r enterprise
#   -n        Dry run: show what would happen, change nothing
#   -y        Don't ask for confirmation in cleanup
#   -o        checkout: create the branch in odoo if it doesn't exist
#   -e        checkout: create the branch in enterprise if it doesn't exist
#   -b BRANCH Only rebase this branch (repeatable)
#   -m N      rebase: skip branches with more than N commits to replay (default 50)
#   -d DEPTH  Search depth for repos (default 2)
#   -h        Help
#
# Examples:
#   ./tools/git-helper.sh status
#   ./tools/git-helper.sh all
#   ./tools/git-helper.sh -r odoo -r enterprise fetch pull
#   ./tools/git-helper.sh -n cleanup
#   ./tools/git-helper.sh fetch rebase
#   ./tools/git-helper.sh checkout master-my-feature-<handle>          # switch where it exists
#   ./tools/git-helper.sh checkout master-my-feature-<handle> -o -e    # + create from current version
#   ./tools/git-helper.sh checkout saas-19.4-fix-foo-<handle> 19.4 -o  # + create from origin/saas-19.4
#   ./tools/git-helper.sh -r odoo -b master-my-feature-<handle> rebase

set -uo pipefail

ROOT="${GIT_HELPER_ROOT:-$HOME/Workspace}"
DEPTH=2
DRY_RUN=0
ASSUME_YES=0
ONLY=()
BRANCHES=()
MAX_COMMITS=50
CREATE_IN=()
MINE_ONLY=(odoo/odoo-dev enterprise/odoo-dev upgrade/origin)   # <repo>/<remote> to fetch only my branches from
STABLE_RE='^(main|master|[0-9]+\.[0-9]+|saas-[0-9]+\.[0-9]+)$'

if [[ -t 1 ]]; then
    B=$'\e[1m'; R=$'\e[31m'; G=$'\e[32m'; Y=$'\e[33m'; C=$'\e[36m'; D=$'\e[2m'; N=$'\e[0m'
else
    B=; R=; G=; Y=; C=; D=; N=
fi

log()  { printf '%s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
ok()   { printf '  %s✔%s %s\n' "$G" "$N" "$*"; }
warn() { printf '  %s!%s %s\n' "$Y" "$N" "$*"; }
err()  { printf '  %s✘%s %s\n' "$R" "$N" "$*"; }
hdr()  { printf '\n%s▶ %s%s\n' "$B$C" "$*" "$N"; }
did()  { (( DRY_RUN )) || ok "$@"; }   # after run: nothing was done in a dry run
run()  { if (( DRY_RUN )); then printf '  %s[dry-run]%s %s\n' "$D" "$N" "$*"; else "$@"; fi; }

usage() { sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

# ---------------------------------------------------------------- discovery
discover_repos() {
    local dir name
    while IFS= read -r dir; do
        dir="$(dirname "$dir")"
        name="$(basename "$dir")"
        if (( ${#ONLY[@]} )); then
            [[ " ${ONLY[*]} " == *" $name "* ]] || continue
        fi
        printf '%s\n' "$dir"
    done < <(find "$ROOT" -mindepth 2 -maxdepth "$((DEPTH + 1))" -name .git \
                -not -path '*/node_modules/*' 2>/dev/null | sort)
}

is_clean() { [[ -z "$(git -C "$1" status --porcelain --untracked-files=no)" ]]; }

# ---------------------------------------------------------------- commands
cmd_status() {
    hdr "Status"
    printf '  %s%-14s %-40s %-7s %-14s %-7s %s%s\n' "$B" REPO BRANCH STATE SYNC STASH GONE "$N"
    local repo name branch state sync stash gone ab
    for repo in "${REPOS[@]}"; do
        name="$(basename "$repo")"
        branch="$(git -C "$repo" branch --show-current)"; branch="${branch:-(detached)}"
        if is_clean "$repo"; then state="${G}clean${N}  "; else state="${Y}dirty${N}  "; fi
        if ab="$(git -C "$repo" rev-list --left-right --count '@{u}...HEAD' 2>/dev/null)"; then
            read -r behind ahead <<<"$ab"
            sync="↑$ahead ↓$behind"
        else
            sync="no upstream    "
        fi
        stash="$(git -C "$repo" stash list | wc -l)"
        gone="$(git -C "$repo" for-each-ref --format='%(upstream:track)' refs/heads | grep -c '\[gone\]')"
        printf '  %-14s %-40s %s %-18s %-7s %s\n' "$name" "${branch:0:40}" "$state" "$sync" "$stash" "$gone"
    done
}

# The suffix of my branches when only mine are fetched from this remote, else nothing.
mine_only() {
    local handle
    [[ " ${MINE_ONLY[*]} " == *" $(basename "$1")/$2 "* ]] || return 1
    handle="$(git -C "$1" config --get odoo.handle)"
    [[ "$handle" =~ ^[A-Za-z0-9_]+$ ]] && echo "$handle"
}

# A trailing * because git refuses to fetch at all when an exact name is gone from the remote.
refspec() { echo "+refs/heads/$2:refs/remotes/$1/$2"; }

# Limit what is fetched from a remote to my branches. Changes nothing if the remote can't be read.
# Leaves the names in $3 (one per line, * at the start or end as wildcard).
limit_remote() {
    local repo="$1" remote="$2" names="$3" handle="$4" br up line all
    all="$(git -C "$repo" ls-remote --heads "$remote" | sed 's#.*refs/heads/##')"
    [[ -n "$all" ]] || { echo "can't read the branches of $remote"; return 1; }
    {
        echo "*-$handle"
        [[ "$remote" == origin ]] && grep -E "$STABLE_RE" <<<"$all"
        grep -E -- "-$handle-[0-9]+-fw\$" <<<"$all" | sed 's/$/*/'
        while read -r br; do
            up="$br"
            if [[ "$(git -C "$repo" config --get "branch.$br.remote")" == "$remote" ]]; then
                up="$(git -C "$repo" config --get "branch.$br.merge")"; up="${up#refs/heads/}"
            elif ! grep -qxF -- "$br" <<<"$all"; then
                continue
            fi
            [[ "$up" =~ $STABLE_RE || "$up" == *"-$handle" ]] || echo "$up*"
        done < <(git -C "$repo" for-each-ref --format='%(refname:lstrip=2)' refs/heads)
    } | sort -u >"$names"
    (( DRY_RUN )) && return
    local want=()
    while read -r line; do want+=("$(refspec "$remote" "$line")"); done <"$names"
    [[ "$(printf '%s\n' "${want[@]}")" == "$(git -C "$repo" config --get-all "remote.$remote.fetch")" ]] && return
    git -C "$repo" config --replace-all "remote.$remote.fetch" "${want[0]}" || return 1
    for line in "${want[@]:1}"; do git -C "$repo" config --add "remote.$remote.fetch" "$line" || return 1; done
}

# Remove the saved copies of branches that are not in the names file. Local branches are never touched.
drop_others() {
    local repo="$1" remote="$2" names="$3" drop count
    drop="$(git -C "$repo" for-each-ref --format='%(refname:lstrip=3)' "refs/remotes/$remote" | awk '
        NR == FNR { if (/^\*/) suffix = substr($0, 2); else if (/\*$/) start[substr($0, 1, length($0) - 1)]; else exact[$0]; next }
        $0 == "HEAD" || $0 in exact || substr($0, length($0) - length(suffix) + 1) == suffix { next }
        { for (s in start) if (index($0, s) == 1) next; print }' "$names" -)"
    [[ -n "$drop" ]] || return 0
    count="$(wc -l <<<"$drop")"
    if (( DRY_RUN )); then echo "would remove $count saved branches of others from $remote"; return; fi
    sed "s#^#delete refs/remotes/$remote/#" <<<"$drop" | git -C "$repo" update-ref --stdin \
        && echo "removed $count saved branches of others from $remote"
}

fetch_repo() {
    local repo="$1" tmp="$2" remote handle limited=()
    while read -r remote; do
        handle="$(mine_only "$repo" "$remote")" || continue
        limit_remote "$repo" "$remote" "$tmp/$remote" "$handle" || return 1
        limited+=("$remote")
    done < <(git -C "$repo" remote)
    if (( DRY_RUN )); then echo "[dry-run] git fetch --all --prune"
    else git -C "$repo" fetch --all --prune --quiet || return 1; fi
    for remote in "${limited[@]}"; do drop_others "$repo" "$remote" "$tmp/$remote" || return 1; done
}

cmd_fetch() {
    hdr "Fetch (my branches and the version branches, prune) — parallel"
    local tmp repo pids=() names=()
    tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' RETURN
    for repo in "${REPOS[@]}"; do
        name="$(basename "$repo")"
        mkdir -p "$tmp/$name"
        ( fetch_repo "$repo" "$tmp/$name" >"$tmp/$name.log" 2>&1 ) &
        pids+=("$!"); names+=("$name")
    done
    local i
    for i in "${!pids[@]}"; do
        if wait "${pids[$i]}"; then ok "${names[$i]}"; else err "${names[$i]} — fetch failed:"; fi
        sed 's/^/      /' "$tmp/${names[$i]}.log"
    done
}

cmd_pull() {
    hdr "Pull (fast-forward only)"
    local repo name current br up behind ahead
    for repo in "${REPOS[@]}"; do
        name="$(basename "$repo")"
        log "  ${B}$name${N}"
        current="$(git -C "$repo" branch --show-current)"

        # Every local branch tracking a same-named upstream branch
        while read -r br up tree; do
            [[ -z "$up" || "${up#*/}" != "$br" ]] && continue
            git -C "$repo" rev-parse -q --verify "refs/remotes/$up" >/dev/null || continue
            read -r behind ahead < <(git -C "$repo" rev-list --left-right --count "$up...$br")
            (( behind == 0 )) && continue
            if (( ahead > 0 )); then
                warn "$br diverged from $up (↑$ahead ↓$behind) — skipped"
                continue
            fi
            if [[ "$br" == "$current" ]]; then
                if ! is_clean "$repo"; then
                    warn "$br (checked out) has local changes — skipped, ↓$behind"
                    continue
                fi
                run git -C "$repo" merge --ff-only --quiet "$up" && did "$br ↓$behind (checked out)"
            elif [[ -n "$tree" ]]; then
                # moving the branch would leave that worktree on the old files, looking full of changes
                warn "$br is checked out in $tree — skipped, ↓$behind"
            else
                run git -C "$repo" update-ref "refs/heads/$br" "refs/remotes/$up" \
                    && did "$br ↓$behind"
            fi
        done < <(git -C "$repo" for-each-ref --format='%(refname:short) %(upstream:short) %(worktreepath)' refs/heads)
    done
}

cmd_cleanup() {
    hdr "Cleanup"
    local repo name current gone br answer
    for repo in "${REPOS[@]}"; do
        name="$(basename "$repo")"
        log "  ${B}$name${N}"
        current="$(git -C "$repo" branch --show-current)"
        run git -C "$repo" worktree prune

        mapfile -t gone < <(git -C "$repo" for-each-ref \
            --format='%(refname:short) %(upstream:track)' refs/heads \
            | awk '$2=="[gone]"{print $1}' | grep -vxF "$current")
        if (( ${#gone[@]} == 0 )); then ok "no branches with a deleted upstream"; continue; fi

        info "Branches whose upstream is gone:"
        for br in "${gone[@]}"; do
            info "  - $br ${D}($(git -C "$repo" log -1 --format='%h %cr: %s' "$br" | cut -c1-70))${N}"
        done
        if (( DRY_RUN )); then info "${D}[dry-run] would delete ${#gone[@]} branch(es)${N}"; continue; fi
        if (( ! ASSUME_YES )); then
            read -r -p "  Delete these ${#gone[@]} branch(es) in $name? [y/N] " answer </dev/tty
            [[ "$answer" =~ ^[Yy]$ ]] || { info "skipped"; continue; }
        fi
        for br in "${gone[@]}"; do
            # -D: Odoo PRs are squash/rebase-merged so -d would refuse.
            # The last SHA is printed so it can be restored: git branch <name> <sha>
            local sha; sha="$(git -C "$repo" rev-parse --short "$br")"
            git -C "$repo" branch -D --quiet "$br" && ok "deleted $br ${D}(was $sha)${N}"
        done
    done
}

cmd_gc() {
    hdr "Housekeeping (gc --auto, remote prune, worktree)"
    local repo
    for repo in "${REPOS[@]}"; do
        run git -C "$repo" worktree prune
        run git -C "$repo" remote prune origin 2>/dev/null
        run git -C "$repo" gc --auto --quiet && did "$(basename "$repo")"
    done
}

repo_slug() {   # git@github.com:odoo/odoo.git → odoo/odoo
    git -C "$1" remote get-url origin 2>/dev/null \
        | sed -E 's#^(git@github\.com:|https://github\.com/)##; s#\.git$##'
}

has_origin_branch() { git -C "$1" rev-parse -q --verify "refs/remotes/origin/$2" >/dev/null; }

# 19.2 → saas-19.2, 19.0 → 19.0, saas-19.4 / master unchanged
normalize_version() {
    if [[ "$1" =~ ^[0-9]+\.([0-9]+)$ ]] && (( BASH_REMATCH[1] != 0 )); then echo "saas-$1"; else echo "$1"; fi
}

# Prints "<base> <source>" for a feature branch.
detect_base() {
    local repo="$1" br="$2" slug="$3" base=""
    # 1. Target branch of the PR made from this branch
    if [[ -n "$slug" ]] && command -v gh >/dev/null; then
        base="$(gh pr list -R "$slug" --head "$br" --state all --limit 1 \
                  --json baseRefName -q '.[0].baseRefName // empty' 2>/dev/null </dev/null)"
        if [[ -n "$base" ]] && has_origin_branch "$repo" "$base"; then echo "$base PR"; return; fi
    fi
    # 2. Version prefix in the branch name (first one wins: 20.0-19.0-…-fw → 20.0)
    if [[ "$br" =~ ^(master|saas-[0-9]+\.[0-9]+|[0-9]+\.[0-9]+)- ]]; then
        base="$(normalize_version "${BASH_REMATCH[1]}")"
        if has_origin_branch "$repo" "$base"; then echo "$base name"; return; fi
    fi
    # 3. Default
    echo "master default"
}

cmd_rebase() {
    hdr "Rebase feature branches on origin/<target>"
    local repo name current slug br track base src todo old label dir wt rebased
    for repo in "${REPOS[@]}"; do
        name="$(basename "$repo")"
        log "  ${B}$name${N}"
        current="$(git -C "$repo" branch --show-current)"
        slug="$(repo_slug "$repo")"
        wt=""; rebased=()

        while read -r -u 3 br track; do
            [[ "$br" =~ $STABLE_RE ]] && continue
            [[ "$track" == "[gone]" ]] && continue          # handled by cleanup
            if (( ${#BRANCHES[@]} )) && [[ " ${BRANCHES[*]} " != *" $br "* ]]; then continue; fi

            read -r base src < <(detect_base "$repo" "$br" "$slug")
            if ! has_origin_branch "$repo" "$base"; then warn "$br: no origin/$base here — skipped"; continue; fi
            if git -C "$repo" merge-base --is-ancestor "origin/$base" "$br"; then
                ok "$br already on origin/$base ${D}($src)${N}"; continue
            fi
            todo="$(git -C "$repo" rev-list --count --no-merges "origin/$base..$br")"
            label="$br → origin/$base ${D}(target from $src, $todo commit(s))${N}"
            if (( todo > MAX_COMMITS )); then
                warn "$label — more than $MAX_COMMITS commits, skipped (wrong target? override with -m)"; continue
            fi
            if (( DRY_RUN )); then info "${D}[dry-run]${N} $label"; continue; fi

            old="$(git -C "$repo" rev-parse --short "$br")"
            if [[ "$br" == "$current" ]]; then
                if ! is_clean "$repo"; then warn "$br is checked out with local changes — skipped"; continue; fi
                dir="$repo"
            else
                # Use one throw-away worktree per repo so your checkout is never touched
                if [[ -z "$wt" ]]; then
                    wt="$(mktemp -d "${TMPDIR:-/tmp}/git-helper-$name.XXXXXX")"
                    info "${D}creating temporary worktree (one-time per repo)…${N}"
                    git -C "$repo" worktree add --quiet --detach "$wt" "origin/$base" >/dev/null 2>&1 \
                        || { err "could not create worktree"; rm -rf "$wt"; wt=""; break; }
                fi
                dir="$wt"
                if ! git -C "$dir" checkout --quiet "$br" >/dev/null 2>&1; then
                    warn "$br is checked out in another worktree — skipped"; continue
                fi
            fi

            if git -C "$dir" rebase --quiet "origin/$base" >/dev/null 2>&1; then
                ok "$label ${D}(was $old)${N}"; rebased+=("$br")
            else
                git -C "$dir" rebase --abort >/dev/null 2>&1
                err "$label — conflicts, aborted (branch unchanged; rebase it by hand)"
            fi
        done 3< <(git -C "$repo" for-each-ref --format='%(refname:short) %(upstream:track)' refs/heads)

        if [[ -n "$wt" ]]; then
            git -C "$repo" worktree remove --force "$wt" && rm -rf "$wt"
        fi
        if (( ${#rebased[@]} )); then
            info "${D}Pushed copies are now outdated. To update them:${N}"
            # Never suggest force-pushing to the official repo when a dev fork exists
            local push_remote=origin
            git -C "$repo" remote | grep -qx odoo-dev && push_remote=odoo-dev
            for br in "${rebased[@]}"; do info "${D}  git -C $repo push --force-with-lease $push_remote $br${N}"; done
            info "${D}Undo one: git -C $repo branch -f <branch> <was-sha>${N}"
        fi
    done
}

# Fetch one branch that isn't saved here yet, and keep following it.
# Returns 0 with $remote set, 1 when no remote has it, 2 when a remote can't be read.
fetch_branch() {
    local repo="$1" br="$2" r code handle
    for r in odoo-dev origin; do
        git -C "$repo" remote get-url "$r" >/dev/null 2>&1 || continue
        git -C "$repo" ls-remote --exit-code "$r" "refs/heads/$br" >/dev/null 2>&1; code=$?
        (( code == 2 )) && continue
        (( code == 0 )) || return 2
        if handle="$(mine_only "$repo" "$r")" && [[ "$br" != *"-$handle" ]] \
           && ! git -C "$repo" config --get-all "remote.$r.fetch" | grep -qxF -- "$(refspec "$r" "$br*")"; then
            run git -C "$repo" config --add "remote.$r.fetch" "$(refspec "$r" "$br*")"
        fi
        run git -C "$repo" fetch --quiet "$r" "$(refspec "$r" "$br")" || return 2
        remote="$r"; return 0
    done
    return 1
}

cmd_checkout() {
    local br="$1" want="${2:-}" repo name current remote base src
    [[ -n "$br" ]] || { echo "Usage: checkout BRANCH [VERSION]"; exit 1; }
    [[ -n "$want" ]] && want="$(normalize_version "$want")"
    hdr "Checkout $br${want:+ (new branches from origin/$want)}"
    for repo in "${REPOS[@]}"; do
        name="$(basename "$repo")"
        current="$(git -C "$repo" branch --show-current)"
        if [[ "$current" == "$br" ]]; then ok "$name: already on $br"; continue; fi

        # Find where the branch exists: local first, then dev fork, then origin
        remote=""
        if ! git -C "$repo" show-ref -q --verify "refs/heads/$br"; then
            for r in odoo-dev origin; do
                if git -C "$repo" show-ref -q --verify "refs/remotes/$r/$br"; then remote="$r"; break; fi
            done
            if [[ -z "$remote" ]]; then
                fetch_branch "$repo" "$br"
                (( $? == 2 )) && { err "$name: can't ask GitHub whether $br exists — skipped"; continue; }
            fi
            if [[ -z "$remote" && " ${CREATE_IN[*]} " != *" $name "* ]]; then
                info "${D}$name: no branch $br — left on ${current:-detached HEAD}${N}"; continue
            fi
        fi
        if ! is_clean "$repo"; then warn "$name: uncommitted changes — skipped (commit or stash first)"; continue; fi

        if git -C "$repo" show-ref -q --verify "refs/heads/$br"; then
            run git -C "$repo" switch --quiet "$br" && did "$name: switched to $br"
        elif [[ -n "$remote" ]]; then
            run git -C "$repo" switch --quiet -c "$br" --track "$remote/$br" \
                && did "$name: switched to $br ${D}(tracking $remote/$br)${N}"
        else
            if [[ -n "$want" ]]; then
                base="$want"; src="given"
            elif [[ "$br" =~ ^(master|saas-[0-9]+\.[0-9]+|[0-9]+\.[0-9]+)- ]] \
                 && has_origin_branch "$repo" "$(normalize_version "${BASH_REMATCH[1]}")"; then
                base="$(normalize_version "${BASH_REMATCH[1]}")"; src="from branch name"
            elif [[ -z "$current" ]]; then
                err "$name: detached HEAD, can't tell the version — pass one: checkout $br <version>"; continue
            elif [[ "$current" =~ $STABLE_RE ]]; then
                base="$current"; src="checked out"
            else
                read -r base src < <(detect_base "$repo" "$current" "$(repo_slug "$repo")")
                src="version of $current, from $src"
            fi
            if ! has_origin_branch "$repo" "$base"; then err "$name: origin/$base doesn't exist (run fetch?)"; continue; fi
            # --no-track: don't let a later plain 'git push' target the official repo
            run git -C "$repo" switch --quiet --no-track -c "$br" "origin/$base" \
                && did "$name: created $br from origin/$base ${D}($src)${N}"
        fi
    done
}

# ---------------------------------------------------------------- main
# Options may appear anywhere (e.g. "checkout foo -e"), so parse in a loop
ARGS=()
while (( $# )); do
[[ "$1" == "--help" ]] && usage 0
OPTIND=1
while getopts ":r:d:b:m:noeyh" opt; do
    case "$opt" in
        o) CREATE_IN+=(odoo) ;;
        e) CREATE_IN+=(enterprise) ;;
        r) ONLY+=("$OPTARG") ;;
        d) DEPTH="$OPTARG" ;;
        b) BRANCHES+=("$OPTARG") ;;
        m) MAX_COMMITS="$OPTARG" ;;
        n) DRY_RUN=1 ;;
        y) ASSUME_YES=1 ;;
        h) usage 0 ;;
        *) usage 1 ;;
    esac
done
shift $((OPTIND - 1))
if (( $# )); then ARGS+=("$1"); shift; fi
done
set -- "${ARGS[@]}"
(( $# )) || set -- status

mapfile -t REPOS < <(discover_repos)
if (( ${#REPOS[@]} == 0 )); then echo "No git repositories found under $ROOT"; exit 1; fi
log "${D}Workspace: $ROOT — ${#REPOS[@]} repo(s): $(for r in "${REPOS[@]}"; do printf '%s ' "$(basename "$r")"; done)${N}"
(( DRY_RUN )) && log "${Y}DRY RUN — nothing will be changed${N}"

while (( $# )); do
    cmd="$1"; shift
    case "$cmd" in
        checkout)
            br="${1:-}"; (( $# )) && shift
            ver=""
            if (( $# )) && [[ "$1" =~ ^(master|saas-[0-9]+\.[0-9]+|[0-9]+\.[0-9]+)$ ]]; then ver="$1"; shift; fi
            cmd_checkout "$br" "$ver" ;;
        status)  cmd_status ;;
        fetch)   cmd_fetch ;;
        pull)    cmd_pull ;;
        cleanup) cmd_cleanup ;;
        gc)      cmd_gc ;;
        rebase)  cmd_rebase ;;
        all)     cmd_fetch; cmd_pull; cmd_cleanup; cmd_status ;;
        *)       echo "Unknown command: $cmd"; usage 1 ;;
    esac
done
