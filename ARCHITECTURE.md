# Ghost Train Hunter: architecture

The single source of truth for the design. Where code and this document disagree, fix one of them in
the same change.

Status: design approved 2026-12-11 (`docs/specs/2026-12-11-ghost-train-hunter-design.md`); sections below are filled in as each part is built. Until then the design doc is the reference.

## 1. Problem and audience

CTA rail riders, transit advocates and CTA service planners. Core question: which CTA rail lines, at
which times, deliver the least of the service they promise, and is it getting better or worse?

## 2. Data sources

| Source | How it is obtained | Size or rate | Role |
| --- | --- | --- | --- |
| CTA Train Tracker API (Locations, Arrivals) | Polled with a free developer key | TBD | What actually ran (the stream) |
| CTA GTFS schedule | Public zip download | TBD | What was promised |
| CTA Customer Alerts API | Polled, no key | TBD | Whether a ghost was announced |

## 3. Pipeline

TBD: ingest, store, transform, query, serve. Each tool with one clear job and a sentence on why it fits.

## 4. Data model and contracts

TBD.

## 5. Ghost detection

Count-based, exact rules in `docs/ghost-definition.md` (D9, D10). SQL path: `src/ghost/duck.py` registers one
DuckDB view per file in `sql/` (positions, polls, scheduled_trips, observed_trips, outage_windows, trip_status,
hour_cells, ghost_rates, match_rate) over the raw Parquet and GTFS. A feed outage excludes the hour cells it
touches; a late train still ran (realtime `start_time` is its scheduled start); a train with another day's trip id
still counts in its own hour. Weekly rates 2026-12-05..10 (SQL): Blue 12.6 %, Brn 11.7 %, G 7.3 %, Org 5.5 %,
P 4.7 %, Pink 3.0 %, Red 7.9 %, Y 17.0 % (caveat, D11).

## 6. Checks

TBD: numbers checked against the source; the key number computed two ways.

## 7. Serving and demo

TBD.

## 8. Decision log

Each entry: number, date, the decision, why, and whether it is locked.

| # | Date | Decision | Why | Locked |
| --- | --- | --- | --- | --- |
| D1 | 2026-12-11 | **No Google Cloud Pub/Sub.** The poller writes each Train Tracker snapshot straight to MongoDB Atlas as it arrives. This departs from the proposal, which put Pub/Sub between the poller and storage. | Pub/Sub is not one of the course tools that count toward the required three (MongoDB Atlas with Atlas Search, Spark, Kubernetes on GKE, DuckDB, Claude with the MongoDB MCP server). The streaming requirement is met by processing the live feed as it arrives, whatever carries it. Dropping it removes a cloud project and two services from a same-day build. | Yes |
| D2 | 2026-12-11 | **History from the public `cta-realtime-archive` (7 daily Parquet files from 2026-12-04) plus our own live stream.** | The archive's rows carry `trip_id`, which joins the GTFS schedule, so ghosts are counted trip by trip over a week (weekday and weekend); our stream alone would give one day and no trend. | Yes |
| D3 | 2026-12-11 | **The live feed is CTA's GTFS-realtime VehiclePositions** (its own key, `CTA_GTFS_RT_KEY`), not the Train Tracker API. | Same columns as the archive, with `trip_id`: one ghost method for history and live. Train Tracker stays the fallback. | Yes |
| D4 | 2026-12-11 | **The three counted tools are DuckDB, MongoDB Atlas, and Claude with the MongoDB MCP server.** Dropped from the proposal: Supabase, the Customer Alerts feed, the live map, ghost buses, Atlas Search. Spark and Kubernetes are not used. | The brief names the tools that count; DuckDB covers the SQL side of "ask it twice". Everything dropped is an extra no requirement needs. ~70 MB a week fits one machine. | Yes |
| D5 | 2026-12-11 | **Findings and the demo live in a web app embedded in the deck**; each teleprompter Next press drives a real (not replayed) demo step. EDA stays in a notebook. | Easiest to present for a solo recording; the notebook is where EDA is graded. | Yes |
| D6 | 2026-12-11 | **The agent is Claude Haiku 5.5 at effort `xhigh`**, querying Atlas through the read-only MongoDB MCP server. | Counts under the strict reading of the brief's tool list (a Qwen agent would not); under a cent a question. | Yes |
| D7 | 2026-12-11 | **The app runs on Cloud Run in a new GCP project; the collector runs on the lead's Mac** as a detached, self-restarting process (`scripts/collector-supervise.sh`). | Cloud Run hosts the embedded app; the collector needs no cloud. A launchd job cannot read `~/Documents` under macOS privacy rules, so it runs detached instead. | No |
| D8 | 2026-12-11 | **"Ask it twice" runs down two independent paths:** one DuckDB SQL query over the raw files, and the archive replayed through the collector's own stream code into Atlas, then an MQL aggregation. | Otherwise the two numbers would agree by construction. | No |
| D9 | 2026-12-11 | **Ghost rates are count-based**: per (service date, line, direction, start hour), ghosts = max(0, scheduled − trains that ran), each realtime trip counted once at its first sighting, whatever its trip id. Per-trip matching stays as a diagnostic (`trip_status`, `match_rate`). Exact rules: `docs/ghost-definition.md`. | The feed sometimes labels running trains with another day's trip ids (G on Sat 12-05: 58.8 % of ids matched; Blue on Mon 12-07: 88.9 %), which per-trip matching counts as ghosts (G Saturday read 45 %; count-based 9.6 %). Cost: a ghost and an extra train in the same hour cancel, so the rate is a lower bound. Nguyen's call. | Yes |
| D10 | 2026-12-11 | **Coverage rule:** only trips whose scheduled window touches the polled period count, and a trip not wholly inside it is excluded (its cell excluded whole). | Without it the whole GTFS calendar, the hours before the archive starts and the rest of today would count as ghosts. Exclusion depends on the schedule only, so it cannot bias the rate. | No |
| D11 | 2026-12-11 | **Yellow is reported with a caveat**, not dropped: 34 % of Dempster-origin trips have no rows against 1.4 % from Howard, a feed coverage gap on the Skokie branch rather than missing trains. | Honest and costs nothing; the caveat travels in `findings.json` and on the slide. | No |

## 9. Open items

-
