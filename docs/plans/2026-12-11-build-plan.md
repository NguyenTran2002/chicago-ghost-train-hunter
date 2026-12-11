# Ghost Train Hunter Build Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the product side of Ghost Train Hunter: ghost rates over the archived week (DuckDB), the same number
again in Atlas (MQL), a live stream with live ghost candidates, and a web app with findings, a live panel and a
Claude agent over the MongoDB MCP server, deployed on Cloud Run and drivable from the deck.

**Architecture:** One Python package `ghost` (`src/ghost/`) holds the collector, the DuckDB SQL path, the Atlas
loader and MQL path, and the FastAPI app with the agent. A Vite + React front end in `app/web/` is built into
static files the FastAPI app serves. One container on Cloud Run.

**Tech Stack:** Python ≥3.11 via `uv`, DuckDB, pyarrow, pymongo, gtfs-realtime-bindings, FastAPI + uvicorn,
anthropic SDK, `mcp` Python SDK (stdio client) launching `mongodb-mcp-server@3.5.0`, React + TypeScript + Vite,
pytest, vitest.

**Spec:** `docs/specs/2026-12-11-ghost-train-hunter-design.md` (read it with this plan).

## Global Constraints

- Public repo: no keys, passwords, tokens, connection strings, account emails, cloud project ids or numbers,
  service-account emails or private hosts in code, docs, notebook outputs, figures or commit messages.
- The CTA key rides in the query string: never log or raise a request URL.
- No raw CTA data in git (`data/` is ignored). Aggregates (`findings.json`, figures) may be committed.
- Credit line "Data provided by Chicago Transit Authority" on anything that shows data.
- All Python through `uv run`. Implementers never run git commands that write; the orchestrator commits by path.
- Work on `main` in the one checkout: no branches, no worktrees.
- Rail lines: `Red, Blue, Brn, G, Org, P, Pink, Y`.
- **Analysis window:** service dates **2026-12-05 to 2026-12-10** (six full archived days: Sat, Sun, Mon–Thu).
  2026-12-04 is partial (archive starts ~2:40 PM CT) and is used in EDA only; 2026-12-11 is the live day.
- Agent model `claude-haiku-5-5`, `output_config.effort: "xhigh"`, adaptive thinking; billed to the lead's
  Anthropic key. Never a Fable model for any subagent.
- Atlas database `ghost_train` stays under ~350 MB. The pipeline user cannot run `collMod` (Atlas error 8000).
- GTFS static: `https://www.transitchicago.com/downloads/sch_data/google_transit.zip` (51 MB, last modified
  2026-11-10). Archive: `https://raw.githubusercontent.com/SamEhrlich/cta-realtime-archive/main/positions/2026/12/2026-12-DD.parquet`.

## Review Focus

1. **A feed gap mid-day** (collector stopped, archive poll failures): trips scheduled inside the gap are
   *excluded*, never ghosts. Tests in Tasks 2 and 4.
2. **A realtime `trip_id` absent from the schedule, or another day's id** (the feed does this: G on Sat 12-05
   carried weekday ids): counted as a train that ran in its own hour cell, shown as "unmatched" in the match-rate
   EDA, never a ghost. Test in Task 2 (`test_unmatched_realtime_trip_counts_as_ran_in_its_cell`).

**Ghost rates are count-based (D9, 2026-12-11 13:00):** per cell (service_date, route_id, direction_id,
start_hour), ghosts = max(0, scheduled − ran), each realtime trip id counted once, in the cell of its first
sighting (min fetch_ts, ties by min vehicle_id in string order). A cell touching an outage or the edge of the
polled period is excluded whole. The exact definitions both paths copy: `docs/ghost-definition.md`.
3. **After-midnight trips** (GTFS `25:10:00`, realtime `start_date` of the previous day) belong to the previous
   service date. Tests in Tasks 2 and 4.
4. **Agent failure or an unanswerable question** (MCP server down, Anthropic error, off-topic or write request):
   the stream ends with an `error` or a plain answer, the UI shows a calm message, never a stack trace. Test in
   Task 6.
5. **A `postMessage` from an unlisted origin, or `/api/ask` without the token:** ignored / 401. Tests in Tasks 6
   and 7.

---

### Task 1: Live collector — DONE (commit `52c38f1`)

Running detached via `scripts/collector-supervise.sh` (pid in `data/collector.pid`, log `data/logs/collector.log`).

**Produces (used by Tasks 4 and 5):** `ghost.feed.POSITIONS_SCHEMA`, `ghost.feed.ChangeFilter`,
`ghost.stream.process_poll(fetch_ts: int, ok: bool, rows: list[dict]) -> PollResult(health, trip_updates, positions)`,
`ghost.stream.service_date_of(row) -> str | None`, `ghost.store.ensure_schema(db)`,
`ghost.store.write_poll(db, result)`; Atlas collections `feed_health`, `observed_trips`, `positions_live`;
Parquet parts `data/live/positions/YYYY-MM-DD/part-*.parquet`.

---

### Task 2: Data fetch and the DuckDB ghost core (SQL path) — DONE (commit `7450e0d`)

As built (supersedes the text below where they differ): count-based rates per `docs/ghost-definition.md`; extra
views `polls` and `hour_cells` (service_date, route_id, direction_id, start_hour, day_type, scheduled, ran, ghosts,
extra, excluded); `ghost_rates` gains `extra` and covers only the analysis window (`analysis_window` table from
`config.ANALYSIS_START/END`); `trip_status` is a per-trip ID diagnostic; `observed_trips` carries the first
sighting's route_id, direction_id, start_time. Match rate: every line ≥ 92 % over the week; G Sat 12-05 58.8 % and
Blue Mon 12-07 88.9 % (feed mislabelled trip ids, which is why D9). Weekly SQL rates: Blue 0.126244, Brn 0.116685,
G 0.073343, Org 0.055128, P 0.046889, Pink 0.029674, Red 0.078587, Y 0.169753. Yellow caveat: 34 % of Dempster-origin
trips have no rows vs 1.4 % from Howard (a feed coverage gap, not change-only writing).

#### Original Task 2 text

**Files:**
- Create: `src/ghost/fetch.py`, `src/ghost/duck.py`, `sql/scheduled_trips.sql`, `sql/observed_trips.sql`,
  `sql/outage_windows.sql`, `sql/trip_status.sql`, `sql/ghost_rates.sql`, `sql/match_rate.sql`
- Test: `tests/test_duck.py` with tiny fixtures in `tests/fixtures/gtfs/` and generated Parquet

**Interfaces:**
- Consumes: `POSITIONS_SCHEMA` (Task 1); Parquet under `data/archive/` and `data/live/positions/`.
- Produces:
  - `fetch_gtfs(dest: Path = DATA_DIR / "gtfs") -> Path` (download and unzip; skip if present)
  - `fetch_archive(dates: list[str], dest: Path = DATA_DIR / "archive") -> list[Path]` (skip existing)
  - `connect(gtfs_dir: Path | None = None, positions_globs: list[str] | None = None) -> duckdb.DuckDBPyConnection`
    — registers views from the `sql/` files in dependency order:
    - `positions` (rail rows, archive ∪ live parts, same schema)
    - `scheduled_trips(service_date DATE, trip_id, route_id, direction_id, sched_start_ts BIGINT, sched_end_ts BIGINT, start_hour INT, day_type)` — trips active per `calendar` + `calendar_dates` (type 1 adds, 2 removes) on rail routes; start/end from min/max `stop_times`; times ≥ 24:00 stay on their service date; epoch from service-date midnight America/Chicago + seconds; `day_type` in `weekday|saturday|sunday`
    - `observed_trips(service_date, trip_id, route_id, first_seen, last_seen)` — from `positions`, service date from `start_date`
    - `polls(fetch_ts, rail_vehicles)` and `outage_windows(start_ts, end_ts)` — a window where consecutive `fetch_ts` differ by > **120 s**, or where `rail_vehicles` < **10** while ≥ 20 scheduled trips are active
    - `trip_status(service_date, trip_id, route_id, direction_id, start_hour, day_type, status)` — `status` ∈ `observed | ghost | excluded`; `excluded` when `[sched_start_ts, sched_end_ts]` overlaps an outage window
    - `ghost_rates` — by `route_id` (and a `grain` column for `line | line_hour | line_direction | day | day_type`): `scheduled, observed, ghosts, excluded, ghost_rate = ghosts / (scheduled - excluded)`
    - `match_rate(service_date, route_id, observed_ids, matched_ids, rate)`
  - `weekly_ghost_rate_sql(con, start="2026-12-05", end="2026-12-10") -> dict[str, float]` (route_id → rate, rounded to 6 places) — the SQL side of "ask it twice"

- [x] **Step 1: Write failing tests** in `tests/test_duck.py` against the fixtures:
  - `test_calendar_dates_remove_and_add` — a trip removed by a type-2 exception is not scheduled; one added by type 1 is.
  - `test_after_midnight_trip_stays_on_service_date` — `stop_times` 24:30–25:10 on 2026-12-05 → `service_date` 2026-12-05, `sched_start_ts` = epoch of 2026-12-06 00:30 CT.
  - `test_ghost_observed_excluded` — three scheduled trips: one seen → `observed`; one never seen → `ghost`; one never seen but inside a 10-minute poll gap → `excluded`.
  - `test_late_trip_is_observed` — seen 40 minutes after its scheduled end → `observed`.
  - `test_unmatched_realtime_trip_not_counted` — a realtime `trip_id` absent from `trips.txt` changes no `ghost_rates` number and shows in `match_rate` as unmatched.
  - `test_ghost_rate_formula` — 10 scheduled, 1 excluded, 2 ghosts → 2/9.
- [x] **Step 2:** `uv run pytest tests/test_duck.py -q` → fails (module missing).
- [x] **Step 3:** Implement `fetch.py`, `duck.py` and the `sql/` files (one view per file; `duck.py` reads and executes them).
- [x] **Step 4:** `uv run pytest -q` → all pass.
- [x] **Step 5: Real data and the go/no-go.** Run `fetch_gtfs()` and `fetch_archive` for 2026-12-04 to 12-10, then report (orchestrator reads it): the `match_rate` per line per day, the GTFS `calendar` coverage of 12-04 to 12-11, row counts per day, the outage windows found, and `weekly_ghost_rate_sql`. **Gate: if any line's match rate is below 90 %, stop and report before building anything more.**
- [x] **Step 6: Commit** (orchestrator): `git add src/ghost/fetch.py src/ghost/duck.py sql tests/test_duck.py tests/fixtures pyproject.toml uv.lock`

---

### Task 3: EDA notebook, findings and figures — DONE (commit `bbf78c4`)

As built: extra helper modules `src/ghost/eda.py` (the notebook's queries) and `src/ghost/charts.py` (the look and
the six figures); `findings.json` has `twice.mql` filled. Headway: one station per line and direction, arrival by
ASOF match with a 3-minute lead, gaps during outages dropped, vehicle `1000` (one id used on all lines) left out.
Review approved; parked polish (optional, cheap, do it while building the deck): `line-by-hour.png` title omits
Green's dark late-evening cells; "never ran" / "one wait in ten is twice" slightly overclaim (headway tails can be
feed gaps); the notebook text says `mql` is null though `findings.json` now has it; `by_line_hour` includes cells
under 12 trips that the figure hides.

#### Original Task 3 text

**Files:**
- Create: `notebooks/eda.ipynb`, `src/ghost/findings.py`, `sql/headway_gaps.sql`, `app/findings.json`, `docs/figures/*.png`

**Interfaces:**
- Consumes: `connect()`, the views and `weekly_ghost_rate_sql` (Task 2).
- Produces: `build_findings(con) -> dict` and `write_findings(path=Path("app/findings.json"))`. Shape:
  `{generated_at, window: {from, to}, by_line: [{route_id, scheduled, observed, ghosts, excluded, extra, ghost_rate}], by_line_hour: [{route_id, hour, ghost_rate, scheduled}], by_day: [{service_date, route_id, ghost_rate}], by_day_type: [{day_type, route_id, ghost_rate}], match_rate: [{route_id, rate}], headway: [{route_id, p50_ratio, p90_ratio}], caveats: [{route_id, note}], twice: {sql: {route_id: rate}, mql: null}, credit: "Data provided by Chicago Transit Authority"}` — all from `ghost_rates` (count-based, `docs/ghost-definition.md`); `caveats` carries the Yellow feed-coverage note (Dempster-origin trips missing from the feed).
- `sql/headway_gaps.sql`: a window function (`LAG` over arrivals at one station per line and direction) giving
  observed gap ÷ scheduled gap.

- [x] **Step 1:** Write `findings.py` with a test `tests/test_findings.py::test_findings_shape` (fixture connection from Task 2 tests; asserts every key above and that `by_line` rates equal `weekly_ghost_rate_sql`).
- [x] **Step 2:** `uv run pytest tests/test_findings.py -q` → fail, implement, pass.
- [x] **Step 3:** Notebook sections: data shape (rows per day and line), poll gaps and outage windows, distributions (trains in service by hour, observations per trip), missing values per column, outliers (trips seen once, position jumps), trip-id match rate, ghost rates (by line, line × hour heat map, day by day, weekday vs weekend), headway gaps, "what surprised us" (the feed labelling trains with another day's trip ids, e.g. G on Sat 12-05, which is why the rate is count-based; Yellow's Dempster coverage gap), and a hand check: three ghost cells traced to the raw positions (fewer trains than scheduled) and to `trips.txt` (scheduled). Run top to bottom with `uv run jupyter nbconvert --execute --to notebook --inplace notebooks/eda.ipynb`.
- [x] **Step 4:** Export the deck figures to `docs/figures/` (PNG, 16:9-friendly, credit line on each). Write `app/findings.json`.
- [x] **Step 5:** Scrub check: `grep -nE "mongodb|@|/Users/" notebooks/eda.ipynb` finds nothing private.
- [x] **Step 6: Commit** (orchestrator): notebook, `findings.py`, `sql/headway_gaps.sql`, `app/findings.json`, `docs/figures`, test.

---

### Task 4: Atlas loader, archive replay and the MQL path — DONE (commit `c2b6478`)

As built: SQL and MQL agree exactly on all 8 lines (`uv run python -m ghost.twice`). `store.py` gained
`merge_trip_updates`, `write_polls` (batched) and `atlas_safe` (pymongo errors → `AtlasError` with class and code
only); `process_poll` sorts rows by vehicle_id and carries `start_time`. Replay: 18,367 polls in 66 s, idempotent
(skips polls already in `feed_health`); `ghost_train` ≈ 6 MB. Collector restarted on this code 13:52 CT. The thin-poll
rule never fires this week (max 19 trips running at a < 10-vehicle poll on both paths), so both real outages are gaps.
Parked review minors: trips are written before health, so a failed trip write drops that poll's health doc (a
conservative gap); `polls` can over-count after a crash mid-batch (nothing reads it); no test of write order or
upsert operators; schedule dates hard-coded 12-04..12-11.

#### Original Task 4 text

**Files:**
- Create: `src/ghost/gtfs_py.py`, `src/ghost/load_atlas.py`, `src/ghost/mql.py`, `src/ghost/twice.py`
- Modify: `src/ghost/stream.py` (trip updates carry `start_time`; within a poll a trip's first row in row order
  wins), `src/ghost/store.py` (`write_poll` gains `positions: bool = True`; `$setOnInsert` `start_time` with
  route_id/direction_id; validator allows `start_time`)
- Test: `tests/test_gtfs_py.py`, `tests/test_mql.py` (pure parts; pipeline built as data and asserted on)

**Interfaces:**
- Consumes: `process_poll`, `write_poll`, `ensure_schema` (Task 1); `data/gtfs`, `data/archive` (Task 2);
  `weekly_ghost_rate_sql` (Task 2); the definition in `docs/ghost-definition.md` (binding, count-based).
- Produces:
  - `scheduled_trips_py(gtfs_dir: Path, service_date: str) -> list[dict]` — **plain Python (csv), no DuckDB**, same
    fields and rules as the SQL `scheduled_trips` view
  - `load_scheduled(db, gtfs_dir, dates: list[str]) -> int` — collection `scheduled_trips` with a `$jsonSchema`
    validator, unique index `(service_date, trip_id)`, index `(service_date, route_id)`; idempotent upserts
  - `replay_archive(db, paths: list[Path]) -> int` — ALL rows grouped by `fetch_ts` (bus-only polls still emit a
    `feed_health` poll), each group's rail rows sorted by `vehicle_id` (string) through
    `process_poll(fetch_ts, True, rows)` then `write_poll(db, result, positions=False)`, in `fetch_ts` order
  - `ghost_rate_pipeline(start: str, end: str) -> list[dict]` (the MQL aggregation as data: gap windows from
    `feed_health` via `$setWindowFields` + `$shift` (> 120 s), thin polls, coverage, exclusion, then cells:
    scheduled per cell, `$lookup` to `observed_trips` first-sighting cells, ghosts = max(0, scheduled − ran),
    `$group` by route) and `weekly_ghost_rate_mql(db, start, end) -> dict[str, float]` (rounded to 6 places)
  - `twice_report(con, db) -> list[dict]` — per line: sql, mql, equal (bool); writes `twice.mql` into
    `app/findings.json` if it exists
  - `explain_summary(db) -> dict` — `executionStats` of one ghost query with and without the index: stage names,
    docs examined, ms; no hosts
- [x] **Step 1: Failing tests:** `test_scheduled_trips_py_matches_sql_on_fixture` (same rows as Task 2's view on the
  shared fixture); `test_after_midnight_py`; `test_process_poll_keeps_first_row_start_time`;
  `test_pipeline_excludes_gap_windows` (asserts the pipeline contains the `$setWindowFields`/`$shift` gap stage
  with threshold 120 s and the `$lookup`).
- [x] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** Run → pass.
- [x] **Step 5: Real run:** `load_scheduled` for 2026-12-04 to 12-11, `replay_archive` for the archive files, then
  `twice_report`. **Every line must agree exactly**; if not, find and explain the difference (never force it).
  Note `feed_health` and `observed_trips` also hold the live collector's 12-11 documents (written since ~12:21 CT
  without `start_time`); they sit outside the window but affect the polled period's end, as the live Parquet parts
  do on the SQL side. Report sizes of the `ghost_train` collections (must stay under ~350 MB) and the
  `explain_summary`.
- [x] **Step 6: Commit** (orchestrator). The orchestrator then restarts the collector so live trips carry
  `start_time`.

---

### Task 5: Live ghost cells in the stream — DONE (commit `f66e6d6`)

As built: `live_ghost_cells` reports a cell only when its hour ended ≥ 15 min ago AND (coverage rule) all its
trips lie inside the polled period, so a cell appears ~1–2.5 h after its hour starts: **the live panel needs an
empty-state message** and fills from ~4 PM CT. Cells are upserted (`ReplaceOne`) and stale ones deleted; a cycle
with unplaceable trips keeps the previous cells; trips first seen at the day's first poll are ignored (their cells
are outside coverage). Collector restarted on it 13:59 CT; it logs `live ghost cells: N` every 10th poll.
Parked minors: yesterday's late cells are not finalized after midnight; no failure-path test of the collector call.

#### Original Task 5 text

**Files:**
- Create: `src/ghost/live.py`; Test: `tests/test_live.py`
- Modify: `src/ghost/collector.py` (call every 10th poll), `src/ghost/store.py` (`live_ghosts` collection and
  index in `ensure_schema`)

**Interfaces:**
- Consumes: Atlas `scheduled_trips` (Task 4, includes 2026-12-11), `observed_trips` (with `start_time` only for trips first
  seen after the 13:52 CT restart; for 12-11 docs from before it, take `start_time` from the live Parquet parts
  `data/live/positions/2026-12-11/` first sighting, or skip and say so),
  `feed_health`; the count-based definition in `docs/ghost-definition.md`.
- Produces: `live_ghost_cells(scheduled: list[dict], observed: list[dict], outages: list[tuple[int, int]],
  now_ts: int, grace_s: int = 900) -> list[dict]` (pure: one doc per cell whose hour ended at least `grace_s` ago and
  that no outage touches: `{service_date, route_id, direction_id, start_hour, scheduled, ran, ghosts}`) and
  `detect_live_ghosts(db, service_date: str, now_ts: int) -> int` (replaces that day's `live_ghosts` docs).
- [x] **Step 1: Failing tests:** a cell whose hour is not yet over (+ grace) is not reported; a past cell with 3
  scheduled and 2 ran reports 1 ghost; an extra train in another cell doesn't offset it; a cell touched by an outage
  is not reported.
- [x] **Step 2–4:** fail → implement → pass.
- [x] **Step 5:** Orchestrator restarts the collector (`kill -TERM "$(cat data/collector.pid)"`, relaunch the
  supervisor detached) and checks the log and `live_ghosts`.
- [x] **Step 6: Commit** (orchestrator).

---

### Task 6: App backend and the agent — DONE (commit `bcf3564`)

**Files:**
- Create: `src/ghost/agent.py`, `src/ghost/app.py`, `Dockerfile`, `.dockerignore`
- Test: `tests/test_app.py`, `tests/test_agent.py`
- Modify: `pyproject.toml` (fastapi, uvicorn, anthropic, mcp, httpx for tests)

**Interfaces:**
- Consumes: `app/findings.json` (Task 3), Atlas read-only (`MONGODB_URI_READONLY`), `live_ghosts` (Task 5).
- Produces (HTTP, used by Task 7):
  - `GET /api/findings` → `findings.json`
  - `GET /api/live` → `{service_date, now_ts, by_line: [{route_id, scheduled_so_far, observed, candidates}], updated_ts}` (cached 30 s)
  - `GET /api/config` → `{deck_origins: [...], cards: [{id, question}]}` (`DECK_ORIGINS` env, comma-separated; cards fixed in code, 3–4, drawn from the findings)
  - `POST /api/ask` body `{question: str}` header `X-Ask-Token` (env `ASK_TOKEN`) → `text/event-stream` of JSON events `{"type":"tool","name":str,"summary":str}`, `{"type":"text","delta":str}`, `{"type":"done"}`, `{"type":"error","message":str}`; 401 without/with wrong token; 429 above `ASK_CAP_PER_HOUR` (default 30) per instance
  - `/` and assets: the built front end from `app/web/dist`
  - `run_agent(question: str, *, client=None, mcp_session=None) -> AsyncIterator[dict]` in `agent.py`: stdio MCP client to `npx -y mongodb-mcp-server@3.5.0 --readOnly` with `MDB_MCP_CONNECTION_STRING` from `MONGODB_URI_READONLY` in the child env only; tools listed from the server become Claude tools; manual streaming tool loop, `claude-haiku-5-5`, effort `xhigh`, at most 8 tool rounds, tool results truncated to 20 000 chars; every tool call gets `connectionId: "preconfigured"` if the tool takes one; system prompt names the database, the collections and their fields, and the ghost definition (spec §7), and tells it to answer in ≤ 120 words with the numbers it found.
- [x] **Step 1: Failing tests:** `test_ask_requires_token` (401), `test_ask_rate_cap` (429 after cap), `test_findings_served`, `test_config_lists_origins`, `test_agent_loop_with_fakes` (fake client returns one tool_use then text; fake MCP session returns a result; events are tool → text → done), `test_agent_error_event` (fake MCP raises → one `error` event, no traceback text).
- [x] **Step 2–4:** fail → implement → pass.
- [x] **Step 5:** Local real check (one question, < 1 cent): `uv run uvicorn ghost.app:app` and `curl -N` `/api/ask` with the token; report the event sequence (no secrets).
- [x] **Step 6:** `Dockerfile`: Python 3.12 slim + Node 20 (for `npx`), pre-install `mongodb-mcp-server@3.5.0`, `uv sync --frozen --no-dev`, copy `app/web/dist` and `app/findings.json`, run uvicorn on `$PORT`. `docker build` succeeds locally (if Docker is available; otherwise Cloud Build in Task 8).
- [x] **Step 7: Commit** (orchestrator).

---

### Task 7: App front end and demo mode — DONE (commit `fb52bcf`)

**Files:**
- Create: `app/web/` (Vite + React + TS): `src/App.tsx`, `src/panels/Findings.tsx`, `src/panels/Live.tsx`, `src/panels/Ask.tsx`, `src/demo.ts`, `src/api.ts`, `src/styles.css`; Test: `app/web/src/demo.test.ts`

**Interfaces:**
- Consumes: Task 6 HTTP API.
- Produces the deck contract (copy exactly into the presentation spec):
  - deck → app (`window.postMessage`), all with `source: "ghost-deck"`: `{type:"token", token}`, `{type:"show", panel:"findings"|"heatmap"|"days"|"twice"|"live"|"ask"}`, `{type:"ask", card: number}`, `{type:"reset"}`
  - app → deck (`window.parent.postMessage`), `source: "ghost-app"`: `{type:"ready"}`, `{type:"answer-done", card}`
  - messages from origins not in `/api/config.deck_origins` are ignored; with no parent frame the app is fully usable by mouse.
- [x] **Step 1: Failing tests** (vitest) for `demo.ts`: `ignores unlisted origin`, `ask message clicks the card` (calls the ask handler with card 2's question), `token message stores token in memory only` (not localStorage).
- [x] **Step 2–4:** fail → implement → pass (`npm test`).
- [x] **Step 5:** Build the page: one 16:9 page; Findings (ghost rate by line bars, line × hour heat map, day-by-day lines, weekday/Sat/Sun), "Ask it twice" panel (SQL vs MQL per line with a ✓), Live panel (polls `/api/live` every 30 s), Ask panel (cards, streamed answer, tool-call chips). Look: the deck's paper look (lead's decision: reuse NACK Inc's design guide `deck/LOOK.md` and tokens `web/src/theme.css` from the NACK Inc talk app, path in the orchestrator's brief), with Ghost Train's own single accent, the proposal's amber, instead of NACK's accents; CTA credit line visible. `npm run build` → `app/web/dist`.
- [x] **Step 6:** Screenshot check at 1920×1080 and 1280×720 in a browser; report what it looks like.
- [x] **Step 7: Commit** (orchestrator; `dist/` is ignored, built in the image).

---

### Task 8: Deploy to Cloud Run — DONE (`a84fef7`; Node 22 build stage, `.gcloudignore`)

- [x] Create a new GCP project (generic id; never written into the repo), link the billing account the lead chose, enable Cloud Run, Cloud Build, Artifact Registry, Secret Manager.
- [x] Secrets: `MONGODB_URI_READONLY`, `ANTHROPIC_API_KEY`, `ASK_TOKEN` (fresh random). Env: `DECK_ORIGINS`, `ASK_CAP_PER_HOUR`.
- [x] Build with Cloud Build, deploy (`--max-instances 1`, `--min-instances 0`, allow unauthenticated: the agent is token-gated).
- [x] Check `/api/findings`, `/api/live`, one real `/api/ask`; check for leftovers after any failed create.
- [x] Record the URL and project in `notes/handoff.md` (private), never in the repo.

---

### Task 9: README, MCP launcher, leak scan — Sonnet

**Files:**
- Modify: `README.md`, `.env.example` (add `CTA_GTFS_RT_KEY`, `ASK_TOKEN`, `ASK_CAP_PER_HOUR`, `DECK_ORIGINS`)
- Create: `scripts/mcp-mongodb-readonly.sh`, `.mcp.json.example`

- [ ] README: the problem and audience; the architecture diagram (Mermaid, matching spec §6); data sources with size/rate and terms; how to run each stage (`uv run python -m ghost.collector`, fetch, `connect`/notebook, `load_atlas`, `twice`, app, Docker); "Ask it in plain English" (Claude Code + the MCP launcher, example questions); findings summary with two figures; "why one machine is enough"; credit line.
- [ ] Leak scan of the repo (adapt the course toolkit's `leakscan.sh`, patterns built at run time from `.env`, never written to a tracked file); zero hits.
- [ ] **Commit** (orchestrator).

---

### Parallel track: presentation (separate repo, separate spec and plan)

Starts after Task 2's go/no-go. Adapts `presentation/` (one prefix, one speaker, the look), adds the embed
slide(s) using Task 7's contract with cues on Next presses, writes the script, deploys behind the password. Needs
its own spec first (the platform's rule) and the lead's answers on the look and the gateway path.

## Execution order and time boxes

Task 2 → (Task 3 ∥ Task 4) → Task 5 → (Task 6 ∥ Task 7) → Task 8 → Task 9. Collector already live. Targets:
Task 2 by ~2:30 PM; Tasks 3–4 by ~4:30 PM; Tasks 5–7 by ~7 PM; Task 8 by ~7:30 PM; product frozen ~8:30 PM;
recording 9–11 PM; submit by 11:30 PM. Cut order if late: Task 5, then the headway query, then extra charts.
