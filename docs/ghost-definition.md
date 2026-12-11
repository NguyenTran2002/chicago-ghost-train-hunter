# The ghost definition, exactly

Both paths copy this, the DuckDB SQL path (`sql/`) and the MongoDB MQL path (`src/ghost/mql.py`). The weekly
per-line rate must come out identical on both. Decision log: D9 (count-based) and D10 (coverage rule) in
`ARCHITECTURE.md`.

## Inputs

- **fetch_ts** is in epoch seconds (archive values are multiples of 30).
- **Polls** are the distinct `fetch_ts` values over **all** modes, because a poll with only bus rows still proves
  the feed answered. Six archive polls have only bus rows, and a replay must still emit them.
- **rail_vehicles** is the number of distinct rail `vehicle_id`s with a row at that poll. Rows are written only on
  change, so this counts the rail vehicles that reported something new. It is the same definition as
  `feed_health.rail_vehicles` in `ghost.stream.process_poll`.
- **Scheduled trips** are the rail trips active on a service date per `calendar` (day of week) minus
  `calendar_dates` type 2, plus type 1.
  - Start and end come from the min and max of `stop_times`: departure for the start, arrival for the end, each
    falling back to the other.
  - Epoch = midnight America/Chicago on the service date + seconds. Times ≥ 24:00 stay on their service date (the
    CTA feed has none).
  - `start_hour` = (start seconds // 3600) % 24. `day_type` (weekday | saturday | sunday) comes from the service
    date.

## Outages and coverage

- **Outage windows:**
  1. A **gap**: two consecutive polls more than 120 s apart. The window runs from the poll before to the poll
     after.
  2. A **thin poll**: `rail_vehicles` < 10 while 20 or more scheduled trips are running
     (`sched_start_ts <= fetch_ts <= sched_end_ts`). The window runs from the previous poll to the next.

  Overlapping or touching windows are merged.
- **Coverage (D10):** only trips whose scheduled window touches the polled period `[first poll, last poll]` are
  counted.
- **A trip is excluded** when its window overlaps an outage (open overlap: `sched_start < end AND sched_end >
  start`) or is not wholly inside the polled period. Exclusion depends on the schedule only, so it cannot bias the
  rate.

## Count-based ghosts (D9)

- **Cell** = (service_date, route_id, direction_id, start_hour).
  - `scheduled` = the scheduled trips in the cell.
  - The cell is **excluded** as a whole if any of those trips is excluded.
- **ran** = the number of realtime trips (service_date from `start_date`, trip_id) whose **first sighting** falls
  in the cell. It counts them whether or not the id is in the schedule, because the feed sometimes labels a train
  with another day's trip id. Each trip counts **once**.
  - **First sighting** is the row with the minimum `fetch_ts`, ties broken by the minimum `vehicle_id` in
    **string** order (`'1000' < '591'`). Its `route_id`, `direction_id` and the hour of its `start_time` (% 24)
    place the trip.
  - A first sighting with a null `start_time` or a null `direction_id` is not placed (none occur in the data).
- **ghosts** = max(0, scheduled − ran) and **extra** = max(0, ran − scheduled), per cell. Only cells with at least
  one scheduled trip are kept.
- **Rates** sum over non-excluded cells. ghosts = Σ cell ghosts (never recomputed at a coarser grain) and
  ghost_rate = ghosts / scheduled. An extra train in one hour never offsets a missing one in another. Because a
  ghost and an extra train in the same cell cancel, the rate is a lower bound.
- **Analysis window:** service dates 2026-12-05 to 2026-12-10 (`ANALYSIS_START` and `ANALYSIS_END` in
  `config.py`).

## MQL mirror notes

- Replay the archive in (`fetch_ts`, `vehicle_id`) order, through `process_poll`, which must carry `start_time`.
  Per-trip documents `$setOnInsert` `route_id`, `direction_id` and `start_time`, so they keep the first sighting.
- Within one poll, a trip's first row in row order wins, so sort each poll's rows by `vehicle_id`.
