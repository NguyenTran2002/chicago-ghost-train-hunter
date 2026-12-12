#!/usr/bin/env python3
"""PreToolUse guard: every repo a session here touches works directly on main (chicago-ghost-train-hunter/ and
presentation/; root CLAUDE.md, "Rules"). Denies creating or switching to branches, creating worktrees,
pushing to a branch other than main, opening pull requests, and worktree-isolated agents or
sessions. Nguyen can still run any of these himself in a terminal; this only stops Claude.

Standard library only, so it runs on plain python3 without the project's uv environment."""

import json
import os
import re
import shlex
import sys

SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "\n"}
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
BRANCH_READ_ONLY = {
    "-d", "-D", "--delete", "-l", "--list", "-a", "--all", "-r", "--remotes", "--show-current",
    "-v", "-vv", "--verbose", "--contains", "--no-contains", "--merged", "--no-merged",
    "--points-at", "-u", "--set-upstream-to", "--unset-upstream", "--column", "--no-column",
}
BRANCH_CREATE_OR_RENAME = {"-c", "-C", "--copy", "-m", "-M", "--move", "-f", "--force"}


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            f"Blocked by the git guard (.claude/hooks/git-guard.py): {reason}. This workspace "
            "works directly on main, in one checkout, with no branches, worktrees or pull "
            "requests (root CLAUDE.md, section Rules). Do the work on main instead; if it truly needs a "
            "branch or worktree, stop and ask Nguyen, who can run the command himself."
        ),
    }}))
    sys.exit(0)


def segments(command: str) -> list[list[str]]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    out, current = [], []
    for token in lexer:
        if token in SEPARATORS or set(token) <= set(";&|()"):
            if current:
                out.append(current)
            current = []
        else:
            current.append(token)
    if current:
        out.append(current)
    return out


REDIRECT = re.compile(r"^\d*(>>?|<)&?")


def flag_names(args: list[str]) -> set[str]:
    return {a.split("=", 1)[0] for a in args if a.startswith("-")}


def positionals(args: list[str]) -> list[str]:
    """Non-option arguments, without shell redirections (`2>/dev/null`, `> out.txt`)."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        m = REDIRECT.match(a)
        if m:
            skip = m.end() == len(a)  # a bare operator: its target is the next token
            continue
        if not a.startswith("-"):
            out.append(a)
    return out


def check_git(args: list[str]) -> str | None:
    i = 0
    while i < len(args) and args[i].startswith("-"):  # global options before the subcommand
        i += 2 if args[i] in GIT_OPTS_WITH_VALUE else 1
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1:]
    flags = flag_names(rest)

    if sub == "worktree" and rest[:1] == ["add"]:
        return "`git worktree add` creates a worktree"
    if sub == "branch":
        if flags & BRANCH_CREATE_OR_RENAME:
            return "`git branch` with -c/-C/-m/-M/-f copies, renames or force-creates a branch"
        if not flags & BRANCH_READ_ONLY and positionals(rest):
            return f"`git branch {positionals(rest)[0]}` creates a branch"
    if sub == "checkout" and flags & {"-b", "-B", "--orphan"}:
        return "`git checkout -b` creates a branch"
    if sub == "switch":
        if flags & {"-c", "-C", "--create", "--force-create", "--orphan", "--detach", "-d"}:
            return "`git switch` would create a branch or leave main"
        names = positionals(rest)
        if names and names[0] not in ("main", "-"):
            return f"`git switch {names[0]}` leaves main"
    if sub == "push":
        for spec in positionals(rest)[1:]:
            if ":" in spec:
                dest = spec.split(":", 1)[1].removeprefix("+")
                if dest and dest not in ("main", "refs/heads/main") and not dest.startswith("refs/tags/"):
                    return f"`git push {spec}` pushes to a branch other than main"
    return None


def check_bash(command: str) -> str | None:
    try:
        segs = segments(command)
    except ValueError:  # unbalanced quotes: fall back to a plain text match
        for pattern, why in [
            (r"\bworktree\s+add\b", "`git worktree add` creates a worktree"),
            (r"\bcheckout\s+(-b|-B|--orphan)\b", "`git checkout -b` creates a branch"),
            (r"\bswitch\s+(-c|-C|--create|--force-create)\b", "`git switch -c` creates a branch"),
            (r"\bgh\s+pr\s+create\b", "`gh pr create` opens a pull request"),
        ]:
            if re.search(pattern, command):
                return why
        return None
    # Newlines are plain whitespace to shlex, so one segment can hold several commands: check every
    # git or gh in it, each with the arguments up to the next one.
    for seg in segs:
        starts = [j for j, t in enumerate(seg) if os.path.basename(t) in ("git", "gh")]
        for n, j in enumerate(starts):
            args = seg[j + 1:starts[n + 1] if n + 1 < len(starts) else len(seg)]
            if os.path.basename(seg[j]) == "gh":
                if args[:2] == ["pr", "create"]:
                    return "`gh pr create` opens a pull request"
            else:
                why = check_git(args)
                if why:
                    return why
    return None


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return
    tool = event.get("tool_name", "")
    data = event.get("tool_input") or {}
    if tool == "Bash":
        why = check_bash(str(data.get("command", "")))
        if why:
            deny(why)
    elif tool == "EnterWorktree":
        deny("EnterWorktree moves this session into a git worktree")
    elif tool == "Agent" and data.get("isolation") == "worktree":
        deny('an agent with isolation "worktree" works in its own git worktree')
    elif tool == "mcp__ccd_session__start_session" and data.get("use_worktree") is True:
        deny("a session started with use_worktree works in its own git worktree")


if __name__ == "__main__":
    main()
