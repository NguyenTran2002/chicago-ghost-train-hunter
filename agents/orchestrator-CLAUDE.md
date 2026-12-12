# Ghost Train Hunter (Final Project): orchestration root

> Public copy of the `CLAUDE.md` that every Claude Code session read first in the private workspace that holds
> this repository, the talk's deck and private notes. Private paths, account names, cloud ids and hosts are
> removed; the rules are unchanged. `../CLAUDE.md` holds the rules for agents working inside this repository.

This folder is Nguyen's private orchestration workspace for the ADSP 32030 (Scalable Data Systems & AI
Pipelines) final project, **Ghost Train Hunter**: stream live CTA train positions, compare them with the
published GTFS schedule, and measure "ghost" service (scheduled trains that never run) by line, direction and
hour. Solo project: Nguyen and Claude.

**Deadline: Friday 2026-12-11, 11:59 PM CT.** Work started that morning, from nothing: a speed run to a
finished product, a deck and a ~10-minute recorded talk.

**Start here:** read the private hand-off note (state, where the last session stopped, next steps), then the
reuse guide, then `ARCHITECTURE.md` (the design and the decision log: the single source of truth), the approved
design `docs/specs/2026-12-11-ghost-train-hunter-design.md` and the build plan
`docs/plans/2026-12-11-build-plan.md` (checkboxes show what is done). The course brief and the approved
proposal sit beside them.

## First, every session: is the repo in sync?

A SessionStart hook (`hooks/repo-sync.sh`) checks the product repo against GitHub and puts "sync check: OK",
"NOT IN SYNC" (with reasons) or "no GitHub remote yet" in your context. NOT IN SYNC: stop and tell Nguyen.
Later in a long session, or before briefing a subagent, run it yourself:
`git fetch --prune && git status -sb`.

## Session waves (2026-12-11): sessions share NO history

The build runs in back-to-back Claude Code sessions, each starting fresh with no memory of the others (so
**the rules that matter are in this file and in the hand-off note**):

| Wave | Window (CT) |
| --- | --- |
| 1 | until **2:30 PM**, then wrap |
| 2 | ~2:30 PM to **~7:00 PM**, then wrap |
| 3 | ~7:00 PM to submission (11:59 PM) |

**Wrap-up at the end of every wave** (start it ~15 minutes before the window ends; nothing may live only in
the conversation):

1. Let running subagents finish, or stop them; review and commit finished work by path; note anything
   half-done.
2. Tick the build plan's checkboxes; fill the `ARCHITECTURE.md` sections for what was built; log new
   decisions.
3. Rewrite the "Resume here" section of the hand-off note: the time, last commit, what is done, what is in
   progress (exact files), the next task, open questions for Nguyen, live resources (collector pid, URLs).
4. Leak-scan, commit, push; `git status -sb` shows a clean `main` = `origin/main`.
5. **Never stop the collector at a wrap** (it runs across waves; check it with
   `tail -3 data/logs/collector.log`).

## Working rules for this speed run (all sessions)

- **Priority order (Nguyen):** 1. whatever makes presenting easiest for him (he records alone; the deck, the
  teleprompter and a press-Next demo of the embedded app), 2. meet every requirement in the brief, 3. don't
  overbuild (no bells and whistles beyond 1 and 2). He is sleep deprived: anchor him on the requirements.
- **Orchestrate, don't implement:** the main session plans, briefs, reviews, commits by path and pushes;
  subagents write the code and never commit. Visual and taste work (slides, the look, the app's front end,
  charts) goes to Opus at effort xhigh; other subagents get the model that fits (Haiku or Sonnet for mechanical
  work, Opus for logic that shapes results). **Never use a Fable model, for any agent.**
- **Go-aheads:** do not start a new phase of the build without Nguyen's go-ahead when he is present; when he is
  away and a call is needed, take the recommended option, log it in the hand-off note and decision log, keep
  going.
- **Who pays:** Claude calls inside the product (the agent) bill Nguyen's Anthropic key in `.env`; ask before
  any new kind of paid call. Cloud: never add a payment method.
- **The proposal is changeable** as long as the brief is met; log every departure in the decision log.

## Layout

| Path | What it is |
| --- | --- |
| the product repo | **Public on GitHub** (this repository). Its own `CLAUDE.md` is public-facing. Commits use a GitHub noreply email |
| the presentation repo | The deck, teleprompter and export for the recorded talk. Local git only, never copied into the product repo |
| private notes | The hand-off note (state) and the reuse guide. Never copied into either repo |
| submission folder | What gets submitted: the zip, the deck PDF, the recording, the repo link |
| course brief, proposal | Course material. Stays private: it does not go in the public repo |
| `.claude/` | Hooks (sync check, git guard; copies in `hooks/`), dev-server config and the MongoDB MCP launcher |
| `.mcp.json` | The MongoDB MCP server for Claude Code (`mongodb`, v3.5.0, read-only): its launcher loads `MONGODB_URI_READONLY` from the repo's `.env`, so no secret is in any config. Every tool call needs `connectionId: "preconfigured"` |

## Rules

- **The product repo is public.** Nothing private enters it: no notes, no keys, passwords, tokens or
  connection strings, no account emails, cloud project ids or numbers, service-account emails or private
  hosts, in code, notebook outputs, screenshots or commit messages. The brief forbids the same in the zip, the
  slides and the recording. Scan before every push and before submitting.
- **Git runs inside a repo only.** The workspace root is not a repo.
- **Work directly on `main`, one checkout per repo.** No branches, worktrees or pull requests, for subagents
  too (say so in their briefs; never `isolation: "worktree"`). A PreToolUse guard (`hooks/git-guard.py`) denies
  them; never work around it. In the product repo: pull `--ff-only` first, push after every commit.
  Subagents never commit: the main session reviews, commits by explicit path and pushes.
- **Decisions go in the decision log** (`ARCHITECTURE.md`). Change a locked decision only with Nguyen's approval
  and a new entry.
- **Free tiers and trial credits only (the brief, in capitals): never upgrade a cloud account to billing or
  add a payment method.** Shut down what is no longer needed; check for leftovers after any failed create.
- **Run all Python through `uv run`.** Never print, log or commit keys. Check API details against current
  docs, not memory.
- **Test what the change can affect, nothing more.**
- **Keep the summaries true:** after any push that changes behavior, any deploy or any new decision, update
  the hand-off note in the same session.

## Presentation

A web deck plus a teleprompter, kept in sync through a small server, and a PPTX/PDF export. Nguyen records with
**two laptops**: one shares the deck, the other runs the teleprompter. So the presentation **must be
deployed**, not only run locally: on its plain Cloud Run URL, up only briefly for the recording, then torn
down.

- Changes to its script format, slide contract or export sections are written into a spec first.
- Git in the presentation repo: commit straight to `main`; stage explicit paths; never `git add -A`,
  `commit -a`, `stash`, `checkout`, `switch`, `reset` or `clean`.
- It is unrelated to the product's code: no imports across the two repos. Screenshots and numbers from the
  product enter the deck as files.

## Stop and ask Nguyen

- Before changing the product repo's visibility, settings or commit identity.
- Before deploying, opening, closing or tearing down the deck.
- Before anything that needs his accounts or money beyond ordinary development calls, and before a new kind of
  paid model call (say which account pays).
- Before changing a locked decision.
