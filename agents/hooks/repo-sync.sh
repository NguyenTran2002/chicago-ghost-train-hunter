#!/usr/bin/env bash
# SessionStart hook: is chicago-ghost-train-hunter/ the authoritative code? (root CLAUDE.md, "First, every session")
# Fetches; fast-forwards main when it is only behind and clean; reports anything else to Claude
# (additionalContext) and to Nguyen (systemMessage). Never fails the session: always exits 0.
set -u

root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
repo="$root/chicago-ghost-train-hunter"
g() { git -C "$repo" "$@"; }

emit() { # $1: context for Claude; $2: message shown to the user ("" for none)
  jq -n --arg ctx "$1" --arg msg "$2" '
    {hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $ctx}}
    + (if $msg == "" then {} else {systemMessage: $msg} end)'
}

if [ ! -d "$repo/.git" ]; then
  emit "chicago-ghost-train-hunter sync check: no git repository at $repo. Stop and tell Nguyen." \
       "chicago-ghost-train-hunter sync check: no repository at $repo"
  exit 0
fi

# Before the GitHub repo exists there is nothing to compare with: report the local state only.
if ! g remote get-url origin >/dev/null 2>&1; then
  emit "chicago-ghost-train-hunter sync check: no GitHub remote yet (local only). Branch $(g branch --show-current), HEAD $(g log -1 --format='%h %s' 2>/dev/null || echo 'none'), $(g status --porcelain | wc -l | tr -d ' ') changed path(s). Creating the public GitHub repo is Nguyen's call (notes/handoff.md)." ""
  exit 0
fi

fetch_note=""
if ! GIT_TERMINAL_PROMPT=0 GIT_HTTP_LOW_SPEED_LIMIT=1000 GIT_HTTP_LOW_SPEED_TIME=10 \
     g fetch --prune --quiet origin 2>/dev/null; then
  fetch_note=" (fetch failed, so this compares with the last fetched origin/main, which may be old)"
fi

branch=$(g branch --show-current)
read -r ahead behind < <(g rev-list --left-right --count main...origin/main 2>/dev/null || echo "? ?")
dirty=$(g status --porcelain | wc -l | tr -d ' ')

# Behind only, on a clean main: fast-forward (the documented remedy), then re-measure.
ff_note=""
if [ "$branch" = "main" ] && [ "$ahead" = "0" ] && [ "$behind" != "0" ] && [ "$behind" != "?" ] \
   && [ "$dirty" = "0" ]; then
  if g merge --ff-only --quiet origin/main 2>/dev/null; then
    ff_note="Fast-forwarded main by $behind commit(s) to $(g rev-parse --short HEAD)."
    read -r ahead behind < <(g rev-list --left-right --count main...origin/main)
  fi
fi

problems=()
[ "$branch" = "main" ] || problems+=("checked out on '${branch:-a detached HEAD}', not main")
if [ "$ahead" = "?" ]; then
  problems+=("main or origin/main is missing")
else
  [ "$ahead" = "0" ] || problems+=("main is $ahead commit(s) ahead of origin/main (not pushed)")
  [ "$behind" = "0" ] || problems+=("main is $behind commit(s) behind origin/main")
fi
if [ "$dirty" != "0" ]; then
  files=$(g status --porcelain | head -5 | sed 's/^/  /')
  problems+=("$dirty uncommitted or untracked path(s):"$'\n'"$files")
fi
worktrees=$(g worktree list | sed -n '2,$p')
[ -z "$worktrees" ] || problems+=("extra worktree(s):"$'\n'"$(printf '%s\n' "$worktrees" | sed 's/^/  /')")
others=$(g for-each-ref --format='%(refname:short)' refs/heads refs/remotes \
         | grep -v -x -e main -e origin/main -e origin/HEAD -e origin | tr '\n' ' ' | sed 's/ $//')
[ -z "$others" ] || problems+=("other branches: $others")

head=$(g log -1 --format='%h %s')
if [ ${#problems[@]} -eq 0 ]; then
  ctx="chicago-ghost-train-hunter sync check (SessionStart hook): OK$fetch_note. main = origin/main at $head; clean; one worktree; no other branches."
  [ -z "$ff_note" ] || ctx="$ctx $ff_note"
  msg=""
  [ -z "$ff_note" ] || msg="chicago-ghost-train-hunter: $ff_note"
  [ -z "$fetch_note" ] || msg="chicago-ghost-train-hunter sync check could not fetch from GitHub; local main may be stale."
  emit "$ctx" "$msg"
else
  list=$(printf -- '- %s\n' "${problems[@]}")
  ctx="chicago-ghost-train-hunter sync check (SessionStart hook): NOT IN SYNC$fetch_note. HEAD is $head.
$list
Per the root CLAUDE.md: stop and tell Nguyen before reading, quoting or changing code in chicago-ghost-train-hunter/.${ff_note:+ $ff_note}"
  emit "$ctx" "⚠ chicago-ghost-train-hunter is not in sync with GitHub:
$list"
fi
exit 0
