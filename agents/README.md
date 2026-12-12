# How Claude was used, and how it was controlled

This project was built by one person working with Claude Code (Anthropic's coding agent) in a single day.
Claude wrote most of the code. This folder shows the instructions, skills, guard rails and review loop that
kept that work correct and safe. Nguyen made every product decision, approved every phase, and is responsible
for every line, query and number.

## What is in this folder

| File | What it is |
| --- | --- |
| `orchestrator-CLAUDE.md` | The instructions every Claude Code session read first: roles, rules, priorities and when to stop and ask. A copy of the private workspace's `CLAUDE.md`, with private paths, accounts and hosts removed |
| `../CLAUDE.md` | The instructions for any agent working inside this repository: the no-secrets rule, the CTA key rule, the data-licence rule, "check the numbers" |
| `hooks/settings.json`, `hooks/git-guard.py`, `hooks/repo-sync.sh` | Claude Code hooks that enforce rules in code rather than in prose (below) |
| `build-ledger.md` | The orchestrator's running log of the build: every task, which model did it, each review, each fix round, and every ruling with its cost if wrong |
| `example-task-6/` | One full loop for one task: the brief the implementer got, the independent review it received, and the re-review after the fix round |

## The setup: one orchestrator, many short-lived subagents

- **The orchestrator** is the main Claude Code session (Claude Opus 5.5, in both build sessions). It plans, writes the briefs, reads
  the reviews, decides, and is the only agent that commits and pushes, by explicit path, after a leak scan. It
  does not write product code itself.
- **Implementer subagents** each get one task brief and nothing else: the files they may touch, the
  interfaces they must honour, the tests to write first, and the exact values to use. They never commit, never
  create branches or worktrees, and never start other agents. Each writes a report file when done.
- **Reviewer subagents** are fresh agents that did not write the code. Each gets the brief, the implementer's
  report and the full diff, and returns two verdicts: does it meet the spec, and is it good code. Findings are
  ranked Critical, Important or Minor.
- **Fix loop:** any Critical or Important finding goes back to the same implementer, then a scoped re-review
  checks only the fix. Minor findings are fixed or "parked" with a written ruling in the ledger.
- **Model per job:** Opus for logic that shapes results and for review; Opus at extra-high (`xhigh`) effort for
  visual work (the app's front end, the deck); Sonnet for mechanical work and small re-reviews. In all, about 37
  Opus and 21 Sonnet subagent runs. Haiku runs only inside the product (the web app's question-answering
  agent). The ledger records which model did each task.
- **Sessions in waves:** the build ran in back-to-back sessions that share no memory. Each wave ended by
  writing a hand-off note (state, last commit, next task, open questions), so the next session started from
  files, not from conversation.

## Skills used

Claude Code skills are packaged instructions an agent loads for a kind of task. Counted from the two build
sessions' transcripts, this build used:

| Skill | Used for |
| --- | --- |
| `superpowers:brainstorming` | Turning the proposal into the approved design (`docs/specs/2026-12-11-ghost-train-hunter-design.md`) before any code, and the talk's design |
| `superpowers:writing-plans` | The build plan (`docs/plans/2026-12-11-build-plan.md`): nine tasks, each with files, interfaces, failing tests first, and checks |
| `superpowers:subagent-driven-development` | Running the plan: one implementer per task, a review per task, the fix loop, and the ledger (`build-ledger.md`) |
| `claude-api` | Checking current model ids and the Anthropic SDK before writing the web app's agent (`src/ghost/agent.py`) |

Each task brief puts the failing tests first, and no task counts as done until its tests, its numbers or its
deployed result are checked.

## Rules the agents followed (summary of `orchestrator-CLAUDE.md`)

- **No secrets, ever,** in code, notebooks, outputs, docs, slides, commit messages or the recording. Values
  live only in the git-ignored `.env`. The staged diff is leak-scanned before every commit.
- **The CTA key travels in a query string,** so request URLs are never logged or raised.
- **Work directly on `main`:** no branches, worktrees or pull requests; pull `--ff-only` first, push after
  every commit. Subagents never commit.
- **Decisions go in the decision log** (`ARCHITECTURE.md`); a locked decision changes only with Nguyen's
  approval and a new entry. Departures from the proposal are logged there too.
- **Stop and ask Nguyen** before deploys of the talk, changing a locked decision, any new kind of paid call,
  or anything needing his accounts or money. Free tiers only; never add a payment method; Cloud Run always
  scales to zero.
- **Check the numbers:** every headline figure is checked against the source, and the key number is computed
  two independent ways that must agree ("ask it twice": DuckDB SQL and MongoDB MQL agree on all 8 lines).
- **Priority order:** what makes the talk easy to present, then every requirement of the brief, then nothing
  extra.

## Guard rails enforced in code (hooks)

Claude Code hooks run on every tool call or session start, so these rules do not depend on the agent
remembering them:

- `git-guard.py` (before every shell command or agent launch): denies creating or switching branches,
  creating worktrees, pushing anywhere but `main`, opening pull requests, and worktree-isolated agents.
- `repo-sync.sh` (at session start): fetches from GitHub and tells the session whether `main` is in sync, so
  no session builds on stale code.

## The AI inside the product

The web app's "Ask the Ghost Hunter" panel is a separate, much narrower agent: Claude Haiku 5.5 in a tool loop
written by hand (`src/ghost/agent.py`), over the MongoDB MCP server in read-only mode with a read-only database
user. Its system prompt (`system_prompt()` in that file) names the database, the collections, their fields and
the ghost definition. It is capped in tool rounds, time per call, total time and questions per hour, and its
answers are checked against DuckDB (the demo question: 328 trips scheduled and 69 that never ran on the Blue
Line on Sunday, December 6, match DuckDB exactly).

## Evidence of control, in short

- 10 build tasks, each with a brief, an independent review and a ledger entry (`build-ledger.md`).
- Reviews changed the product. Two examples from `example-task-6/`: the agent had no overall deadline, which
  could hang a question forever, so time limits were added; and the token was passed in the URL query string,
  where it would have been logged, so the design moved it to the URL fragment, which never reaches the server.
- One agent mistake is recorded openly: a subagent ran the collector's `--help`, which started a second
  collector for three polls. Its duplicate file was quarantined and the counts were re-checked (ledger, last
  lines).
