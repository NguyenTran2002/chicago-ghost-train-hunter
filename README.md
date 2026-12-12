# Ghost Train Hunter

Catching the CTA trains that are scheduled but never show up.

## The problem

Chicago rail riders plan around the published timetable, but some scheduled trains never run. Riders,
transit advocates and CTA service planners have no easy way to see which lines, at which hours, deliver the
least of the service they promise, or whether that is getting better or worse.

Ghost Train Hunter compares what CTA **promised** (the GTFS schedule) with what **ran** (live and archived
train positions) and counts the difference: a *ghost* is a scheduled trip that never ran. The rate is
reported by line, direction, hour and day type. A good answer tells a rider which line to distrust at which
hour, and tells a planner where the gap between timetable and service is widest.

The exact counting rules (outage windows, the coverage rule, why the rate is a lower bound) are in
[`docs/ghost-definition.md`](docs/ghost-definition.md); every design decision is logged in
[`ARCHITECTURE.md`](ARCHITECTURE.md).

## Architecture

```mermaid
flowchart LR
    RT["CTA GTFS-realtime<br/>VehiclePositions"] -->|"collector, every 30 s"| ATLAS_LIVE["Atlas: positions_live (TTL),<br/>observed_trips, feed_health, live_ghosts"]
    RT -->|"collector"| PARTS["Local Parquet parts<br/>(archive schema)"]
    ARCH["cta-realtime-archive<br/>7 daily Parquet files"] --> DUCK
    PARTS --> DUCK
    PARTS -->|"files as they arrive"| SPARK["Spark Structured Streaming:<br/>observed trips per line and day"]
    ARCH -->|"replayed, a day per batch"| SPARK
    SPARK -.->|"checked equal"| DUCK
    GTFS["CTA GTFS static zip"] --> DUCK
    DUCK["DuckDB: scheduled vs ran,<br/>ghost rates, EDA"] --> FIND["app/findings.json"]
    DUCK -->|"loader (load_atlas)"| ATLAS_WEEK["Atlas: scheduled_trips,<br/>observed_trips (the week)"]
    ATLAS_LIVE --- ATLAS_WEEK
    FIND --> APP["Web app on Cloud Run<br/>(FastAPI + React)"]
    ATLAS_LIVE --> APP
    ATLAS_WEEK --> MCP["MongoDB MCP server<br/>(read-only)"]
    MCP --> AGENT["Claude Haiku 5.5 agent"]
    AGENT --> APP
    MCP --> CC["Claude Code<br/>(ask in plain English)"]
```

| Tool | Job |
| --- | --- |
| **DuckDB** | Reads the Parquet and GTFS files in place (`sql/`); computes the history, the ghost rates and the EDA; one side of "ask it twice". |
| **MongoDB Atlas** | The live store the collector writes as the feed arrives; per-trip documents for the week; the MQL side of "ask it twice". |
| **Spark (Structured Streaming)** | Reads the collector's Parquet parts as a file stream as they arrive (or replays the archive a day per micro-batch) and keeps observed trips per line and day in Spark's state store; checked equal to DuckDB, trip for trip. |
| **Claude + MongoDB MCP server** | Answers plain-English questions by querying Atlas through a read-only MCP server (Claude Haiku 5.5 inside the web app; Claude Code from your terminal). |

Supporting: Python with `uv`, FastAPI, a small React front end, Cloud Run for hosting the app. The collector runs
on one machine, outside the cloud.

## Data

Data comes from the Chicago Transit Authority's developer feeds under the CTA Developer License Agreement,
plus a public archive of the same feed. Raw data is not redistributed in this repository (`data/` is
git-ignored); the commands below fetch it.

| Source | How it is obtained | Size and rate | Role |
| --- | --- | --- | --- |
| CTA GTFS-realtime VehiclePositions | Polled over HTTPS every 30 s with a free CTA key (`CTA_GTFS_RT_KEY`) | about 80 KB per poll (bus and rail; the collector keeps rail), about 2,900 polls a day | What ran, today (the stream) |
| [`cta-realtime-archive`](https://github.com/SamEhrlich/cta-realtime-archive) (public, not run by CTA) | Daily Parquet files over HTTPS | 7 files, 2026-12-04 (partial) to 12-10, about 67 MB, bus and rail, 30 s sampling, rows only when a vehicle changes | What ran, last week |
| CTA GTFS static schedule | Public zip from CTA | about 51 MB zipped; `stop_times` is millions of rows | What was promised |

The week is about 67 MB, so the "bigger than one computer" rule is met by the streaming requirement instead:
the collector processes the live feed as it arrives (see "Why one machine is enough").

Hard parts and how they are handled:

- **Trip ids do not always join the schedule.** The feed sometimes labels a running train with another day's
  trip id. Ghosts are therefore counted per (service date, line, direction, start hour) cell as scheduled minus
  trains that ran, not by matching ids (D9). Per-trip matching stays as a diagnostic (`match_rate`).
- **An outage is not a ghost.** Gaps between polls and thin polls define outage windows; trips scheduled inside
  one are excluded from numerator and denominator.
- **Late is not ghost.** A late train still ran: it is placed by its scheduled start.
- **Coverage.** Only trips wholly inside the polled period count, so the hours before the archive starts are
  not mistaken for ghosts.

*Data provided by Chicago Transit Authority.*

## Setup

```bash
uv sync                       # Python 3.11+, all commands run through uv
cp .env.example .env          # then fill in the values (the file is git-ignored; names only are committed)
```

`.env` variables: `CTA_GTFS_RT_KEY` (collector), `MONGODB_URI` and `MONGODB_URI_READONLY` and `MONGODB_DB`
(Atlas: a read-write user for the pipeline, a read-only one for Claude), `ANTHROPIC_API_KEY` (the agent),
`ASK_TOKEN`, `DECK_ORIGINS`, `ASK_CAP_PER_HOUR` (the web app).

## How to run each stage

1. **Fetch the schedule and the archive** (skips files already on disk):

   ```bash
   uv run python -c "from ghost.fetch import fetch_gtfs, fetch_archive; fetch_gtfs(); fetch_archive(['2026-12-04','2026-12-05','2026-12-06','2026-12-07','2026-12-08','2026-12-09','2026-12-10'])"
   ```

2. **Run the live collector** (polls every 30 s until stopped; writes Parquet parts under `data/live/` and the
   Atlas collections; Ctrl-C or SIGTERM flushes the last part). It has no `--help`: running it starts it.

   ```bash
   uv run python -m ghost.collector
   sh scripts/collector-supervise.sh   # optional: restart it 10 s after any exit; pid in data/collector.pid
   ```

3. **EDA and ghost rates (DuckDB).** The notebook builds every EDA chart and the deck figures in `docs/figures/`;
   the findings file is what the web app serves.

   ```bash
   uv run jupyter nbconvert --to notebook --execute --inplace notebooks/eda.ipynb
   uv run python -m ghost.findings        # writes app/findings.json
   ```

4. **Load Atlas** (the schedule for 2026-12-04..11, and the archive replayed through the collector's own code):

   ```bash
   uv run python -m ghost.load_atlas
   ```

5. **Ask it twice** (the weekly ghost rate per line from DuckDB SQL and from Atlas MQL must agree):

   ```bash
   uv run python -m ghost.twice
   ```

6. **Spark Structured Streaming** (optional extra; needs Java 17+). Replays the archive as a stream, one day-file
   per micro-batch, and checks the observed trips per line and day against DuckDB (48 of 48 cells equal for
   2026-12-05..10, 9,838 trips); `--source live` follows the collector's new parts every 30 s.

   ```bash
   uv run --extra spark python -m ghost.spark_stream --source archive --check
   uv run --extra spark python -m ghost.spark_stream --source live
   ```

7. **Web app, locally** (needs the `.env` values for Atlas, Anthropic and `ASK_TOKEN`; the React front end is
   built once):

   ```bash
   (cd app/web && npm ci && npm run build)
   uv run uvicorn ghost.app:app --port 8080
   ```

8. **Docker / Cloud Run.** The `Dockerfile` builds the front end, installs the read-only MongoDB MCP server and
   runs the app on `$PORT`. Secrets come from the environment at run time, never the image.

   ```bash
   docker build -t ghost-hunter .
   docker run --rm -p 8080:8080 --env-file .env ghost-hunter
   ```

   On Cloud Run it is one container scaled to zero in `<your-project>`.

9. **Tests:** `uv run pytest` (add `--extra spark` to include the Spark tests).

## Ask it in plain English

Claude Code can query the same Atlas data through the read-only MongoDB MCP server. Copy
[`.mcp.json.example`](.mcp.json.example) to `.mcp.json` at the repo root, make sure `MONGODB_URI_READONLY` is in
`.env`, and start Claude Code in the repo. The launcher
[`scripts/mcp-mongodb-readonly.sh`](scripts/mcp-mongodb-readonly.sh) loads the connection string from `.env`,
passes it by environment (never as an argument), and runs `mongodb-mcp-server@3.5.0 --readOnly`. Node must be
installed. When Claude Code calls a MongoDB tool it uses `connectionId: "preconfigured"`. Then ask:

- "Which line has the most ghost trains so far today?"
- "On Sunday, December 6, how many Blue Line trips were scheduled, and how many never ran?"
- "Over December 5 to 10, which line lost the largest share of its scheduled trips?"

The web app's agent does the same (Claude Haiku 5.5, a hand-written tool loop in `src/ghost/agent.py`), and its
answers can be checked against DuckDB: the Blue Line Sunday question above comes out at 328 scheduled and 69
never ran (21.0 %) both ways.

## Findings

Service dates 2026-12-05 to 12-10, 10,345 scheduled rail trips, 948 of them ghosts (9.2 %), after excluding
trips inside feed outages. Weekly ghost rate per line (`app/findings.json`):

| Line | Ghost rate | Ghosts / scheduled |
| --- | --- | --- |
| Yellow (caveat below) | 17.0 % | 165 / 972 |
| Blue | 12.6 % | 279 / 2,210 |
| Brown | 11.7 % | 107 / 917 |
| Red | 7.9 % | 178 / 2,265 |
| Green | 7.3 % | 104 / 1,418 |
| Orange | 5.5 % | 43 / 780 |
| Purple | 4.7 % | 52 / 1,109 |
| Pink | 3.0 % | 20 / 674 |

![Ghost rate by line](docs/figures/ghost-rate-by-line.png)

**Yellow caveat.** Yellow's rate is mostly a feed coverage gap on the Skokie branch, not missing trains: 34 % of
Dempster-origin trips have no rows in CTA's realtime feed, against 1.4 % of those from Howard.

![Yellow feed gap](docs/figures/yellow-feed-gap.png)

The rate is a lower bound: a ghost and an extra train in the same hour cell cancel. Weekend rates differ from
weekday ones by line (Blue 10.1 % weekdays, 15.3 % Saturday, 21.0 % Sunday). More figures are in
[`docs/figures/`](docs/figures/).

## Why one machine is enough

The week of history is about 67 MB of Parquet and the live stream adds about 80 KB per poll, of which only the
rail rows are kept. DuckDB queries the columnar files in place with no server, so the whole analysis runs on a
laptop in seconds. The stream is the "real time" half of the brief: the collector processes each poll as it
arrives (Parquet part, `feed_health`, per-trip upserts, live ghost candidates) rather than in a batch, and Atlas
holds raw positions only for 24 h (TTL), so storage stays bounded (about 6 MB). Spark Structured Streaming runs
in local mode (`local[*]`, D19): the same job and the same file-stream source would run unchanged on a cluster
(for example on GKE) if the history grew past one machine, but at this size a cluster would add cost and nothing
else.

## How Claude built this

Claude Code wrote most of this code under one orchestrating session, with a fresh subagent per task and an
independent review of every task before the orchestrator committed it. The instructions, skills, hooks and the
build ledger that controlled them are in [`agents/`](agents/README.md); `CLAUDE.md` holds the rules for any agent
working in this repository.

## Repository map

`src/ghost/` pipeline and app code; `sql/` DuckDB views; `notebooks/eda.ipynb` EDA; `app/` findings file and
React front end; `docs/` design, ghost definition, plans, figures; `tests/`; `scripts/` collector and MCP
launchers; `agents/` how the AI agents that built it were instructed and checked.

*Data provided by Chicago Transit Authority.*
