# Ghost Train Hunter: architecture

The single source of truth for the design. Where code and this document disagree, fix one of them in
the same change.

Status (2026-12-11, final): built, checked and recorded; the cloud services were torn down after the recording (D18). Design: `docs/specs/2026-12-11-ghost-train-hunter-design.md`; ghost rules: `docs/ghost-definition.md`; build plan: `docs/plans/2026-12-11-build-plan.md`.

## 1. Problem and audience

CTA rail riders, transit advocates and CTA service planners. Core question: which CTA rail lines, at
which times, deliver the least of the service they promise, and is it getting better or worse?

## 2. Data sources

| Source | How it is obtained | Size or rate | Role |
| --- | --- | --- | --- |
| CTA GTFS-realtime VehiclePositions | Polled over HTTPS every 30 s with a free CTA key (D3) | about 80 KB per poll (bus and rail; rail kept), about 2,900 polls a day | What ran, today (the stream) |
| `cta-realtime-archive` (public, not run by CTA) | Daily Parquet files over HTTPS (D2) | 7 files, 2026-12-04 (partial) to 12-10, about 67 MB | What ran, last week |
| CTA GTFS static schedule | Public zip from CTA | about 51 MB zipped; `stop_times` is millions of rows | What was promised |

The proposal's Train Tracker and Customer Alerts feeds were replaced or dropped (D3, D4). The hard parts and how
each is handled are in the README ("Data") and `docs/ghost-definition.md`.

## 3. Pipeline

| Stage | Tool | Job, and why it fits |
| --- | --- | --- |
| Ingest | Python collector (`ghost.collector`, `ghost.stream`) | Polls the feed every 30 s and processes each poll as it arrives: a Parquet part, a `feed_health` document, per-trip upserts and, every 10th poll, the live ghost cells. Small and restartable (a supervisor restarts it). |
| Store, files | Parquet | The archive and the live parts share one columnar schema, so every engine reads both in place. |
| Store, documents | MongoDB Atlas | Per-trip and per-poll documents with unique keys, upserted as the stream arrives; TTL keeps raw positions for 24 h. Fits small, keyed, constantly updated records and the MCP server reads it. |
| Transform and query | DuckDB (`sql/`) | Joins the schedule to what ran, window functions for first sightings and headways, the hour cells and ghost rates. Fits files queried in place with no load step. |
| Stream processing | Spark Structured Streaming (`ghost.spark_stream`) | Reads the Parquet parts as a file stream as they arrive (or the archive, a day per micro-batch) and keeps observed trips per (service date, trip) in its state store, first sighting by the same order as `sql/observed_trips.sql`; per line and day it equals DuckDB (D19). Local mode, the same code a cluster would run. |
| Second path | MQL in Atlas (`ghost.mql`) | The same weekly ghost rate from the documents ("ask it twice", D8). |
| Serve | FastAPI + React on Cloud Run | The findings, today's live ghost cells and the question panel; scaled to zero (D16). |
| AI step | Claude Haiku 5.5 over the read-only MongoDB MCP server | Answers questions from Atlas; its demo answer is checked against DuckDB (D15, D17). |

## 4. Data model and contracts

- **Raw positions (Parquet):** the archive's 15-column schema (`ghost.feed.POSITIONS_SCHEMA`), one file per day in
  `data/archive/`, and the collector's 10-minute parts in `data/live/positions/YYYY-MM-DD/`. Not committed.
- **DuckDB views** (`sql/`, registered by `ghost.duck.connect()`): positions, polls, scheduled_trips,
  observed_trips (first sighting per (service_date, trip_id)), outage_windows, trip_status, hour_cells,
  ghost_rates, match_rate, headway_gaps.
- **Atlas `ghost_train`:** `feed_health` (one doc per poll: fetch_ts, ok, rail_vehicles, by_route; unique
  fetch_ts), `observed_trips` (unique (service_date, trip_id); first_seen/last_seen, polls, route_id, direction_id,
  start_time set on insert), `scheduled_trips` (unique (service_date, trip_id); 2026-12-04..11),
  `positions_live` (TTL 24 h). About 6 MB.
- **`app/findings.json`:** the aggregates the web app shows (shape in the plan's Task 3), written by
  `ghost.findings.write_findings`; `twice` holds both paths' weekly rates.

## 5. Ghost detection

Count-based, exact rules in `docs/ghost-definition.md` (D9, D10). SQL path: `src/ghost/duck.py` registers one
DuckDB view per file in `sql/` (positions, polls, scheduled_trips, observed_trips, outage_windows, trip_status,
hour_cells, ghost_rates, match_rate) over the raw Parquet and GTFS. A feed outage excludes the hour cells it
touches; a late train still ran (realtime `start_time` is its scheduled start); a train with another day's trip id
still counts in its own hour. Weekly rates 2026-12-05..10 (SQL): Blue 12.6 %, Brn 11.7 %, G 7.3 %, Org 5.5 %,
P 4.7 %, Pink 3.0 %, Red 7.9 %, Y 17.0 % (caveat, D11).

## 6. Checks

- **Ask it twice (D8):** the weekly ghost rate per line from DuckDB SQL over the raw files equals, to 6 decimals and
  in integer counts, the rate from the archive replayed through the collector's code into Atlas plus an MQL
  aggregation (`uv run python -m ghost.twice`: all 8 equal).
- **Hand checks:** three ghost cells rebuilt from the raw files match `hour_cells` exactly (Brown 12-08 7 AM 16/8/8,
  Red 12-05 11 PM 6/2/4, Blue 12-10 9 PM 8/4/4; scheduled/ran/ghosts), in the EDA notebook.
- **Spark equals DuckDB (D19):** observed trips per (service date, line) from the Spark stream equal DuckDB's
  `observed_trips` in all 48 cells for 2026-12-05..10 (9,838 trips), and trip for trip over the whole archive
  (10,694 trips, same line and first-seen time): `uv run --extra spark python -m ghost.spark_stream --source archive --check`.
- **Match rate:** realtime trip ids found in the schedule on their service date, per line per day (diagnostic,
  D9).

## 7. Serving and demo

One container on Cloud Run (`Dockerfile`: a Node stage builds the React front end in `app/web`; the Python stage runs
FastAPI with the read-only MongoDB MCP server installed). It scales to zero.

| Endpoint | What it returns |
| --- | --- |
| `GET /api/findings` | `app/findings.json` (DuckDB results for 2026-12-05..10) |
| `GET /api/config` | the deck origins allowed to drive the page, and the 4 question cards |
| `GET /api/live` | today's live ghost cells from Atlas `live_ghosts`, summed per line, plus the latest `feed_health` (cached 30 s; 503 when Atlas is down) |
| `POST /api/ask` | the agent's answer as server-sent events (`tool`, `text`, `done`, `error`); needs the `X-Ask-Token` header, capped per hour |

**The agent** (`src/ghost/agent.py`) is a hand-written tool loop: it lists the MCP server's tools, hides the
connection and admin ones, and lets Claude Haiku 5.5 (effort `xhigh`, adaptive thinking) call them for up to 8
rounds, then answer in under 120 words. Every run has deadlines (60 s per tool call, 150 s overall), so it always
ends with an answer or a calm error. The MCP server runs `--readOnly` on a database user that can only read
`ghost_train`.

**Demo mode** (`app/web/src/demo.ts`): the page shows one panel at a time. A slide deck that embeds it in an iframe
sends `postMessage` commands (`show` a panel, `ask` a card, `reset`, and the ask `token`); the page answers `ready`
and `answer-done`. Messages from origins not in `DECK_ORIGINS` are ignored. The token is kept in memory only.

## 8. Decision log

Each entry: number, date, the decision, why, and whether it is locked.

| # | Date | Decision | Why | Locked |
| --- | --- | --- | --- | --- |
| D1 | 2026-12-11 | **No Google Cloud Pub/Sub.** The poller writes each Train Tracker snapshot straight to MongoDB Atlas as it arrives. This departs from the proposal, which put Pub/Sub between the poller and storage. | Pub/Sub is not one of the course tools that count toward the required three (MongoDB Atlas with Atlas Search, Spark, Kubernetes on GKE, DuckDB, Claude with the MongoDB MCP server). The streaming requirement is met by processing the live feed as it arrives, whatever carries it. Dropping it removes a cloud project and two services from a same-day build. | Yes |
| D2 | 2026-12-11 | **History from the public `cta-realtime-archive` (7 daily Parquet files from 2026-12-04) plus our own live stream.** | The archive's rows carry `trip_id`, which joins the GTFS schedule, so ghosts are counted trip by trip over a week (weekday and weekend); our stream alone would give one day and no trend. | Yes |
| D3 | 2026-12-11 | **The live feed is CTA's GTFS-realtime VehiclePositions** (its own key, `CTA_GTFS_RT_KEY`), not the Train Tracker API. | Same columns as the archive, with `trip_id`: one ghost method for history and live. Train Tracker stays the fallback. | Yes |
| D4 | 2026-12-11 | **The three counted tools are DuckDB, MongoDB Atlas, and Claude with the MongoDB MCP server.** Dropped from the proposal: Supabase, the Customer Alerts feed, the live map, ghost buses, Atlas Search. Spark and Kubernetes are not used (Spark amended by D19: Structured Streaming, local). | The brief names the tools that count; DuckDB covers the SQL side of "ask it twice". Everything dropped is an extra no requirement needs. ~70 MB a week fits one machine. | Yes |
| D5 | 2026-12-11 | **Findings and the demo live in a web app embedded in the deck**; each teleprompter Next press drives a real (not replayed) demo step. EDA stays in a notebook. | Easiest to present for a solo recording; the notebook is where EDA is graded. | Yes |
| D6 | 2026-12-11 | **The agent is Claude Haiku 5.5 at effort `xhigh`**, querying Atlas through the read-only MongoDB MCP server. | Counts under the strict reading of the brief's tool list (a Qwen agent would not); under a cent a question. | Yes |
| D7 | 2026-12-11 | **The app runs on Cloud Run in a new GCP project; the collector runs on the lead's Mac** as a detached, self-restarting process (`scripts/collector-supervise.sh`). | Cloud Run hosts the embedded app; the collector needs no cloud. A launchd job cannot read `~/Documents` under macOS privacy rules, so it runs detached instead. | No |
| D8 | 2026-12-11 | **"Ask it twice" runs down two independent paths:** one DuckDB SQL query over the raw files, and the archive replayed through the collector's own stream code into Atlas, then an MQL aggregation. | Otherwise the two numbers would agree by construction. | No |
| D9 | 2026-12-11 | **Ghost rates are count-based**: per (service date, line, direction, start hour), ghosts = max(0, scheduled − trains that ran), each realtime trip counted once at its first sighting, whatever its trip id. Per-trip matching stays as a diagnostic (`trip_status`, `match_rate`). Exact rules: `docs/ghost-definition.md`. | The feed sometimes labels running trains with another day's trip ids (G on Sat 12-05: 58.8 % of ids matched; Blue on Mon 12-07: 88.9 %), which per-trip matching counts as ghosts (G Saturday read 45 %; count-based 9.6 %). Cost: a ghost and an extra train in the same hour cancel, so the rate is a lower bound. Nguyen's call. | Yes |
| D10 | 2026-12-11 | **Coverage rule:** only trips whose scheduled window touches the polled period count, and a trip not wholly inside it is excluded (its cell excluded whole). | Without it the whole GTFS calendar, the hours before the archive starts and the rest of today would count as ghosts. Exclusion depends on the schedule only, so it cannot bias the rate. | No |
| D11 | 2026-12-11 | **Yellow is reported with a caveat**, not dropped: 34 % of Dempster-origin trips have no rows against 1.4 % from Howard, a feed coverage gap on the Skokie branch rather than missing trains. | Honest and costs nothing; the caveat travels in `findings.json` and on the slide. | No |
| D12 | 2026-12-11 | **Headway gaps** (the window-function query): one busy station per line and direction; an arrival is the first position row matched to a scheduled arrival by ASOF join with a 3-minute lead; gaps that touch an outage are dropped; vehicle `1000` (one id the feed uses on every line) is left out. | Simple and explainable; a late train can be matched slightly off, which only blurs the tail. | No |
| D13 | 2026-12-11 | **The thin-poll outage rule stays although it never fires this week** (max 19 trips running at a poll with < 10 vehicles; threshold 20). Both real outages (240 s on 12-09, 330 s on 12-10) are gaps. Both paths implement it and a unit test pins it. | It guards the live day and any future week; removing it would change the definition for no gain. | No |
| D14 | 2026-12-11 | **The app's API and the deck contract are fixed in one place** before the backend and front end were built in parallel: `/api/live` is built from `live_ghosts` (per-line sums plus the latest cells), and a rehearsal token may only come in the URL fragment (`#token=`), never the query string. | Two builders could not drift; a query string lands in request logs. | No |
| D15 | 2026-12-11 | **The agent is our own tool loop**, not a framework: Anthropic SDK + the `mcp` stdio client, deadlines on every step, connection tools hidden. | Small, testable with fakes, and it cannot hang on stage. | No |
| D16 | 2026-12-11 | **Hosting:** Cloud Run in its own project, **always scaled to zero** (minimum instances 0, recording included; the lead's rule), maximum 1. The talk's deck runs on a plain Cloud Run address without a password for the recording only, so the ask token it hands the app is public while it is up: the hourly cap (30) bounds the cost, and the token is rotated when the deck is taken down. | Free tier and trial credits only; the cap and the short window keep the risk to cents. | No |
| D17 | 2026-12-11 | **The demo question is card 2** (Blue Line, Sunday 2026-12-06): a fixed past day, so the agent's answer can be checked against DuckDB on stage (328 scheduled, 69 never ran, 21.0 % in both). | The AI step's output is checked, not trusted. | No |
| D18 | 2026-12-11 | **Everything in the cloud was torn down after the talk was recorded** (about 9 PM CT): the app and deck services, their images, secrets and build storage; the collector was stopped. The Atlas data stays. | Nothing must keep running or billing after the recording, and the deck's address was visible in the video. The app redeploys from this repository (README, step 8). | No |
| D19 | 2026-12-11 | **Spark Structured Streaming added as a fourth class tool** (amends D4, with Nguyen's approval, after the instructor's note asked for streaming through Spark): `ghost.spark_stream` reads the collector's Parquet parts as a file stream (or replays the archive a day per micro-batch) and computes observed trips per line and day, checked equal to DuckDB. Local mode; pyspark is an optional extra (`spark`), so the app image is unchanged. Added after the talk was recorded, so it is not in the recording. | Streaming through Spark is what the course looks for; keeping it to the observed-trips step (with an exact check) adds the tool without touching the checked ghost numbers. | No |

## 9. Open items

-
