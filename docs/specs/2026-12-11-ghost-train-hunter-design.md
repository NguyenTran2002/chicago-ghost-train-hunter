# Ghost Train Hunter: design

Date: 2026-12-11. Status: draft for approval. Due the same day, 11:59 PM CT.

This is the build design. Once approved, its decisions move into `ARCHITECTURE.md` (sections and decision log),
which stays the single source of truth. Calls marked **(Claude's call)** were made in the design conversation
without the project lead deciding them; they can be overruled.

## 1. Intent

**The problem.** Chicago rail riders plan around the CTA's published schedule, but some scheduled trips never run
("ghost trains"). Nobody gives riders, transit advocates or CTA planners a line-by-line, hour-by-hour measure of
how much promised service goes missing.

**The core question.** Which CTA rail lines, at which times, deliver the least of the service they promise, and
is it getting better or worse? Along the way: rush hour, late night or weekend?

**What the work is for.** A graded final project (ADSP 32030): a public GitHub repo, a zip of the materials, and
a ~10-minute recorded talk with demos. It is graded on a 200-point rubric (`Brief.md`, kept outside this repo).

**Priorities, in order** (set by the project lead):

1. **Easiest to present.** The lead records alone. Everything the talk shows lives in one web experience: the
   deck, a teleprompter on a second laptop, and the product embedded in the deck, where each Next press on the
   teleprompter drives the next demo step. The lead only presses Next.
2. **Meet every brief requirement.**
3. **Don't overbuild.** Nothing beyond what (1) and (2) need.

## 2. Goals, non-goals, anti-goals

**Goals**

- A working end-to-end pipeline: ingest (live feed + archive + schedule) → store → transform → query → serve.
- A trip-level ghost rate by line, direction, hour of day and day, over the archived week plus today.
- Findings shown visually in a web app; a Claude agent answering questions over the MongoDB MCP server; the key
  number computed twice (DuckDB SQL and MongoDB MQL) and shown to agree.
- A scripted, click-Next demo that makes **real** live calls (not a replay), embedded in the deck.

**Non-goals (cut as extras no rubric line needs)**

| Cut | Was in | Why it goes |
| --- | --- | --- |
| Google Cloud Pub/Sub | Proposal | Decision D1: not a counted tool; the collector writes straight to storage |
| Supabase Postgres | Proposal | DuckDB is the SQL side of "ask it twice" and is a counted tool |
| Customer Alerts feed ("announced or silent?") | Proposal | A sub-question; no rubric line requires it |
| Live map | Proposal | Charts carry the findings |
| Ghost buses | Proposal (stretch) | Stretch goal |
| Atlas Search | Proposal (stretch) | "Search *or* streaming": streaming covers it |
| Spark, Kubernetes | Course wish list | ~70 MB of Parquet a week fits one machine; the README says why in one paragraph |
| Qwen / OpenRouter agent | Discussed | Only *Claude* with the MongoDB MCP server is on the brief's counted list |

**Anti-goals (failure even if it "works")**

- Any key, password, connection string, account email or cloud project id in the repo, the zip, the slides or the
  recording.
- A ghost count inflated by feed outages, or by trip ids that don't match the schedule.
- A demo that needs the lead to type, switch windows or recover from an error during the take.
- Raw CTA data committed to the repo.

## 3. Constraints

- **Deadline:** 11:59 PM CT today. Work starts ~noon.
- **Free tiers and trial credits only.** Never add a payment method or upgrade an account.
- **Atlas:** a shared free M0 cluster (512 MB total). Ghost Train's database `ghost_train` stays under ~350 MB.
  One Atlas Search index slot is left (not used). Users already exist and are verified: a read-write pipeline user
  (`MONGODB_URI`) and a read-only MCP user (`MONGODB_URI_READONLY`), both scoped to `ghost_train`. The cluster's
  network access list already allows any address, so Cloud Run can reach it.
- **CTA terms** (Developer License Agreement): use must help riders or promote transit; caching allowed; no
  redistribution of raw data; no implied CTA endorsement. Credit line on anything showing data.
- **Public repo:** no secrets or private identifiers, ever (`CLAUDE.md`).
- **Brief's counted tools:** MongoDB Atlas (incl. Atlas Search), Spark, Kubernetes on GKE, DuckDB, Claude with the
  MongoDB MCP server. We use three: **DuckDB, MongoDB Atlas, Claude with the MongoDB MCP server.** Under the looser
  "systems from three course weeks" reading (course slide), the stack also spans weeks 2–3 (Cloud Run), 4–5
  (MongoDB), 6–7 (event-driven streaming ingestion) and 8–10 (an MCP agent).

## 4. Approaches considered

| Approach | Trade-off | Verdict |
| --- | --- | --- |
| **A. Archive week + own live stream** | A third-party archive gives 7 days of history with `trip_id` (joins the schedule), so ghosts are counted trip by trip; our stream meets the streaming rule and drives the live demo | **Picked** by the lead |
| B. Own stream only (the proposal) | One Friday of data, count-based inference, no trend: weak EDA and findings | Rejected |

| Live feed | Trade-off | Verdict |
| --- | --- | --- |
| **CTA GTFS-realtime VehiclePositions** | Same columns as the archive (it is the archive's source), carries `trip_id`; one ghost method for history and live | **Picked**; key obtained |
| Train Tracker Locations API | Run numbers, no `trip_id`; would need a second, rougher method | Fallback only |

| Findings surface | Trade-off | Verdict |
| --- | --- | --- |
| Notebook only | Cheapest, but the demo becomes window-switching | Rejected (priority 1) |
| **Web app embedded in the deck + EDA notebook** | One more component, but the talk becomes press-Next | **Picked** by the lead |

| Agent model | Trade-off | Verdict |
| --- | --- | --- |
| **Claude Haiku 5.5, effort `xhigh`** | Counts under the strict reading; under a cent a question | **Picked** by the lead |
| Qwen via OpenRouter | Cheaper, but fails the strict "Claude with the MongoDB MCP server" reading | Rejected |

## 5. Data sources

| Source | How obtained | Size / rate | Role |
| --- | --- | --- | --- |
| CTA GTFS-realtime VehiclePositions | `https://transitdata.transitchicago.com/GtfsRealtime/VehiclePositions.pb?key=…`, polled every 30 s over HTTPS. Its own free CTA key, `CTA_GTFS_RT_KEY` (the Train Tracker key is rejected by this feed); verified working 2026-12-11 | ~80 KB per poll (bus + rail); rate measured on day one and reported | What ran, today (the stream) |
| `cta-realtime-archive` (public GitHub repo [SamEhrlich/cta-realtime-archive](https://github.com/SamEhrlich/cta-realtime-archive), unaffiliated with CTA, data used under CTA's terms) | Daily Parquet files over HTTPS (`https://raw.githubusercontent.com/SamEhrlich/cta-realtime-archive/main/positions/YYYY/MM/YYYY-MM-DD.parquet`) | 7 files, 2026-12-04 (partial, from ~2:40 PM CT) to 12-10, ~67 MB total, bus + rail, 30 s sampling, rows only on change | What ran, last week |
| CTA GTFS static schedule | Public zip from CTA's developer site | Republished every week or two; `stop_times` is millions of rows (rail a subset) | What was promised |

**Hard parts, and how each is handled**

- **Trip ids may not join.** The realtime `trip_id` should join `trips.txt`. EDA measures the match rate per line
  and day first. If it is low on some line, that line falls back to the count method (scheduled trips vs distinct
  observed vehicles per line, direction and hour) and the findings say so.
- **An outage is not a ghost.** A poll that fails, or a system-wide drop in rail vehicles while trips are
  scheduled, marks an outage window. Trips scheduled inside it are excluded from both numerator and denominator.
  The archive's own gaps (failed polls leave holes) are detected the same way from its `fetch_ts`.
- **Late is not ghost.** A trip counts as observed if its `trip_id` appears at any time on its service date, so a
  late train is never a ghost.
- **The schedule moves.** Each service date uses the schedule that was in force (`calendar.txt` +
  `calendar_dates.txt`). If one downloaded GTFS version does not cover Dec 4–11, EDA says which days are covered
  and the analysis is limited to them.
- **GTFS times past 24:00** (late-night trips) belong to the previous service date.

## 6. Pipeline and tools

```
CTA GTFS-rt ──(collector, every 30 s)──► Atlas: positions_live (TTL), observed_trips, feed_health
                                   └───► local Parquet parts (same schema as the archive)
Archive Parquet (7 days) ──┐
Today's Parquet parts ─────┼──► DuckDB: scheduled vs observed, ghost rates, EDA ──► findings.json ──► web app
GTFS static zip ───────────┘                      │
                                                   └─► loader ──► Atlas: scheduled_trips, observed_trips (week)
Atlas ◄── MongoDB MCP server (read-only) ◄── Claude Haiku 5.5 agent ◄── web app chat ◄── deck (press Next)
```

| Tool | Job | Why it fits |
| --- | --- | --- |
| **DuckDB** | Reads Parquet and the GTFS text files in place; computes the history, the ghost rates and the EDA; first side of "ask it twice" | Columnar files queried in place; no server; the week fits one machine |
| **MongoDB Atlas** | Live store the collector writes as the feed arrives; per-trip documents for the week; `$jsonSchema` contracts; MQL side of "ask it twice" | Documents fit one-observation-per-trip upserts and the agent's ad-hoc queries |
| **Claude Haiku 5.5 + MongoDB MCP server** | Answers plain-English questions by querying Atlas through the read-only MCP server; its answers are checked against DuckDB | The brief's AI step; read-only by construction |

Supporting, not counted: Python (`uv`), FastAPI, a small React front end, Cloud Run for hosting.

**Collector** (runs on the lead's Mac under `caffeinate` from as early as possible until the recording is done)
**(Claude's call)**: polls VehiclePositions every 30 s, keeps rail only, and on each poll:

1. appends rows to a local Parquet part in the archive's exact schema (so DuckDB treats today like any archived day);
2. writes one `feed_health` document (poll time, ok/failed, rail vehicle count);
3. upserts one `observed_trips` document per `(service_date, trip_id)` (first seen, last seen, line, direction,
   vehicle, poll count);
4. inserts raw rail positions into `positions_live` with a TTL index (≈24 h) so Atlas stays inside budget;
5. processes the stream as it arrives: when a scheduled trip's start time passes plus a grace period and its
   `trip_id` has not appeared, it is written to `live_ghosts` as a candidate (cleared if it appears later that
   day). This is what makes the feed *processed* as it arrives, not just stored.

Errors never log the request URL (the key rides in it). The collector survives transient failures and records them
in `feed_health`.

**Atlas collections** (all in `ghost_train`, writes checked by `$jsonSchema`)

| Collection | One document per | Size estimate |
| --- | --- | --- |
| `scheduled_trips` | rail trip per service date (line, direction, scheduled start/end, service date) | ~20–25k for 8 days |
| `observed_trips` | observed rail trip per service date | similar |
| `feed_health` | poll | ~2,900 per day |
| `positions_live` | raw rail position, expires after ~24 h | bounded by the TTL |
| `live_ghosts` | candidate missing trip today | small |

Indexes on the fields the ghost queries filter and join on (`service_date`, `route_id`, `trip_id`); one query's
`explain` output is shown for performance (with hosts redacted).

## 7. Ghost definition and the key number

> **Amended 2026-12-11 13:00 (D9, D10):** ghosts are now counted per hour cell (scheduled − trains that ran), not
> by matching trip ids, because the feed mislabels some trains' ids. The binding rules are in
> `docs/ghost-definition.md`. The per-trip text below is kept as history.

- **Scheduled:** rail trips active on a service date per the GTFS calendar.
- **Observed:** a scheduled `trip_id` seen at least once in the positions for that service date.
- **Excluded:** trips whose scheduled window overlaps an outage window.
- **Ghost rate** = ghosts ÷ scheduled (after exclusions), by line, direction, scheduled start hour, day, and
  weekday vs weekend.
- **Ask it twice:** the ghost rate per line over the archived week, computed down two independent paths that share
  only the raw inputs, and must agree exactly. The app shows both. **(Claude's call)**
  - *SQL path:* one DuckDB query over the raw Parquet and the GTFS text files: calendar → scheduled trips, positions →
    observed trips, poll gaps → outage windows, then the join and the rates.
  - *MQL path:* a Python loader (no DuckDB) writes `scheduled_trips` from the GTFS files; the archive's rail rows are
    **replayed through the collector's own stream-processing code**, producing `observed_trips` and `feed_health`
    exactly as the live stream does. An MQL aggregation then derives outage windows from `feed_health`, excludes,
    `$lookup`s and groups. Raw positions for the week are not loaded (too big for the budget); only per-trip and
    per-poll documents are.
  - If the two disagree, the difference is investigated and explained, never forced.
- **Checked against the source:** a handful of flagged ghosts are traced by hand to the raw feed (no rows for that
  `trip_id`) and the schedule (it was scheduled), shown in the notebook.
- **Complex queries shown:** the schedule-to-observation join, aggregations by line × hour, a window function
  (`LAG`) for the gap between consecutive trains at a station vs the scheduled gap, and the MQL pipeline.

## 8. EDA notebook

One notebook (`notebooks/eda.ipynb`) run with DuckDB: shape and row counts per day and line; poll gaps and
outage windows; distributions (trains in service by hour, observations per trip); missing values; outliers (trips
seen only once, vehicles with jumps); the trip-id match rate; and "what surprised us". Its charts are exported as
images for the deck. Outputs are scrubbed of hosts and ids before commit.

## 9. The web app

**What it shows** (one page, built for a 16:9 frame inside the deck):

- **Findings:** ghost rate by line; a line × hour heat map; weekday vs weekend; day by day over the week (better or
  worse?); the "ask it twice" pair (SQL number next to MQL number). Precomputed by DuckDB into `findings.json`.
- **Today, live:** trips scheduled so far, seen, and current ghost candidates, read from Atlas.
- **Ask the Ghost Hunter:** a chat panel with 3–4 example question cards. The answer streams in, and the panel
  shows which MCP tool calls Claude made (for example "aggregate on observed_trips").

**Agent** **(Claude's call on mechanics)**: FastAPI backend runs the MongoDB MCP server over stdio
(`mongodb-mcp-server`, read-only, connection string from the environment) and exposes its tools to Claude Haiku 5.5
(`output_config.effort: "xhigh"`) in a tool-use loop, streaming to the browser. The system prompt describes the
collections and the ghost definition. Billed to the lead's Anthropic key.

**Demo mode:** the app accepts `postMessage` commands from the deck's origin only (for example
`{type: "demo", action: "ask", card: 1}`, `{action: "show", panel: "twice"}`). The deck sends one per Next press, so
a press can "click" a question card and the real agent run follows. Prior art: the NACK Inc talk's live embeds
(cue controller in its deck).

**Hosting:** Cloud Run in a **new GCP project** (lead's decision), created by Claude; the lead picks which billing
account it links to (no payment method is added; free tier and trial credits only). Secrets (read-only Atlas URI,
Anthropic key, the ask token) are set as Cloud Run secrets or environment, never in the image or repo.

**Access** **(Claude's call)**: no login cookie, because an iframe on another site loses third-party cookies in
Safari and newer Chrome. The findings and live panel are public (CTA data, nothing secret). The only costly
endpoint, the agent, requires an ask token: the deck (itself behind its password) hands the token to the iframe by
`postMessage` on load, and the app sends it as a header. The agent endpoint also has a small hourly cap. The
`postMessage` allowlist is the deck's deployed origin, set by environment at deploy time.

## 10. Presentation (separate private repo)

The deck and teleprompter come from the existing presentation platform (`presentation/`, adapted). Its own spec
will cover the deck changes: the one-prefix route, one speaker, the embed slide(s) and the Next-press cues to the
app. The product repo only provides the app and its `postMessage` contract (section 9). Slides use EDA images and
numbers exported as files.

## 11. Repository and running

The README states the problem, the architecture diagram (Mermaid), the data sources and terms, and how to run each
stage (`uv run …`): fetch GTFS, fetch the archive, run the collector, build the DuckDB results, load Atlas, run the
app, connect the MCP server from Claude Code ("Ask it in plain English"). `.env.example` lists every variable by name.
A small MCP launcher script reads the connection string from `.env`. Data stays out of git (`data/`, `*.parquet`).

## 12. Build order (for the plan)

This plan covers the product repo. The deck work has its own spec and plan in `presentation/` and runs in parallel.
Time boxes **(Claude's call)**: collector live by ~1 PM; analysis and `findings.json` by ~4 PM; app deployed by
~7 PM; product frozen ~8:30 PM; recording 9–11 PM; zip, leak scan and submit by 11:30 PM. If something slips, the
order of cuts is: the live panel, then the window-function query, then extra charts; never the three tools, ask it
twice, or the demo.


1. Collector live (first: every hour it is off is stream data lost).
2. GTFS + archive download; DuckDB scheduled vs observed; trip-id match check (the go/no-go for the trip method).
3. EDA notebook; ghost rates; `findings.json`.
4. Atlas loader, `$jsonSchema`, indexes, MQL ghost rate; check SQL = MQL.
5. Web app (findings, live panel, agent, demo mode); deploy to Cloud Run.
6. README with diagram; leak scan; push.
7. Deck and teleprompter (in parallel from step 2 in `presentation/`); record; zip; submit.

## 13. Left to the builder

File layout inside the repo; chart library; exact grace period and outage thresholds (justified in EDA); the TTL
length within the Atlas budget; the agent's system prompt wording and the example questions (drawn from the
findings); the app's look (consistent with the deck's).

## 14. Risks

| Risk | Fallback |
| --- | --- |
| No usable billing account for the new GCP project within the rules | Host on a project that already has one (the lead decides); never add a payment method |
| Realtime `trip_id`s don't match the static schedule | Count method per line/direction/hour for affected lines, stated in findings |
| GTFS version doesn't cover the archived week | Analyse the days it covers; say so |
| Collector stops (Mac sleeps, network) | `feed_health` shows the gap; outages are excluded, not counted |
| Agent run fails during a take | Re-record the take; the question cards are fixed so takes are repeatable |
| Atlas budget | TTL on raw positions; per-trip documents are small |
