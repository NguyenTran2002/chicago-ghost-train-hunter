"""Live ghost cells: today's count-based ghosts (docs/ghost-definition.md) from the running collector's Atlas data.

`live_ghost_cells` and `outage_windows` are pure; `detect_live_ghosts` does the few queries and replaces the day's
`live_ghosts` documents. Errors carry only the exception class (see `atlas_safe`).
"""
from datetime import date, datetime, timedelta

import pyarrow.compute as pc
import pyarrow.parquet as pq
from pymongo import ReplaceOne

from ghost.config import CHICAGO, DATA_DIR
from ghost.store import atlas_safe

GAP_SECONDS = 120
THIN_VEHICLES = 10
THIN_RUNNING = 20
GRACE_SECONDS = 900
FAR = 2**62


def outage_windows(polls: list[tuple[int, int]], scheduled: list[dict]) -> list[tuple[int, int]]:
    """Merged outage windows from (fetch_ts, rail_vehicles) polls (ok polls): gaps over 120 s (poll before -> poll
    after) and thin polls (< 10 rail vehicles while >= 20 scheduled trips run: previous poll -> next poll)."""
    polls = sorted(polls)
    windows = []
    for i, (ts, rail) in enumerate(polls):
        prev_ts = polls[i - 1][0] if i else None
        next_ts = polls[i + 1][0] if i + 1 < len(polls) else None
        if prev_ts is not None and ts - prev_ts > GAP_SECONDS:
            windows.append((prev_ts, ts))
        if rail < THIN_VEHICLES:
            running = sum(1 for s in scheduled if s["sched_start_ts"] <= ts <= s["sched_end_ts"])
            if running >= THIN_RUNNING:
                windows.append((prev_ts if prev_ts is not None else ts, next_ts if next_ts is not None else ts))
    merged: list[list[int]] = []
    for s, e in sorted(windows):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def _hour_end_ts(service_date: str, start_hour: int) -> int:
    midnight = datetime.combine(date.fromisoformat(service_date), datetime.min.time(), tzinfo=CHICAGO)
    return int(midnight.timestamp()) + (start_hour + 1) * 3600


def live_ghost_cells(scheduled: list[dict], observed: list[dict], outages: list[tuple[int, int]], now_ts: int,
                     grace_s: int = GRACE_SECONDS) -> list[dict]:
    """One doc per cell (service_date, route_id, direction_id, start_hour) whose hour ended at least grace_s ago and
    that no outage touches (a scheduled trip's window overlapping an outage excludes the whole cell).
    `observed` are first-sighting dicts {route_id, direction_id, start_time}; a missing start_time or direction is
    not placed. ghosts = max(0, scheduled - ran)."""
    cells: dict[tuple, dict] = {}
    for t in scheduled:
        key = (t["service_date"], t["route_id"], t["direction_id"], t["start_hour"])
        c = cells.setdefault(key, {"scheduled": 0, "excluded": False})
        c["scheduled"] += 1
        if any(t["sched_start_ts"] < e and t["sched_end_ts"] > s for s, e in outages):
            c["excluded"] = True
    ran: dict[tuple[str, int, int], int] = {}
    for o in observed:
        st, d = o.get("start_time"), o.get("direction_id")
        if not st or d is None:
            continue
        k = (o["route_id"], d, int(st.split(":")[0]) % 24)
        ran[k] = ran.get(k, 0) + 1
    out = []
    for (sd, route, d, hour), c in sorted(cells.items()):
        if c["excluded"] or _hour_end_ts(sd, hour) + grace_s > now_ts:
            continue
        r = ran.get((route, d, hour), 0)
        out.append({"service_date": sd, "route_id": route, "direction_id": d, "start_hour": hour,
                    "scheduled": c["scheduled"], "ran": r, "ghosts": max(0, c["scheduled"] - r)})
    return out


def first_sighting_start_times(rows: list[dict], best: dict | None = None) -> dict[str, str | None]:
    """trip_id -> start_time of its first sighting: min fetch_ts, ties by min vehicle_id in string order.
    `best` (trip_id -> ((fetch_ts, vehicle_id), start_time)) lets calls accumulate over several batches of rows."""
    best = {} if best is None else best
    for r in rows:
        k = (r["fetch_ts"], str(r["vehicle_id"]))
        if r["trip_id"] not in best or k < best[r["trip_id"]][0]:
            best[r["trip_id"]] = (k, r.get("start_time"))
    return {t: v for t, (_, v) in best.items()}


# Parquet parts are immutable once renamed, so each is read once per process: service_date -> (parts read, best map)
_PARTS_CACHE: dict[str, tuple[set[str], dict]] = {}


def _parquet_start_times(service_date: str) -> dict[str, str | None]:
    """First-sighting start times from the day's live Parquet parts, reading only parts not read before."""
    done, best = _PARTS_CACHE.setdefault(service_date, (set(), {}))
    folder = DATA_DIR / "live" / "positions" / service_date
    for part in sorted(folder.glob("part-*.parquet")):
        if part.name in done:
            continue
        tbl = pq.read_table(part, columns=["fetch_ts", "vehicle_id", "trip_id", "start_time"])
        tbl = tbl.filter(pc.is_valid(tbl["trip_id"]))
        first_sighting_start_times(tbl.to_pylist(), best)
        done.add(part.name)  # only after a clean read, so a failed part is retried
    return {t: v for t, (_, v) in best.items()}


@atlas_safe
def detect_live_ghosts(db, service_date: str, now_ts: int, log=print) -> int:
    """Compute today's live ghost cells and replace the day's `live_ghosts` documents; returns the cell count."""
    midnight = int(datetime.combine(date.fromisoformat(service_date), datetime.min.time(), tzinfo=CHICAGO).timestamp())
    end_of_day = int(datetime.combine(date.fromisoformat(service_date) + timedelta(days=1), datetime.min.time(),
                                      tzinfo=CHICAGO).timestamp())
    scheduled = list(db.scheduled_trips.find({"service_date": service_date}, {"_id": 0}))
    polls = [(h["fetch_ts"], h["rail_vehicles"]) for h in db.feed_health.find(
        {"ok": True, "fetch_ts": {"$gte": midnight, "$lt": end_of_day}}, {"_id": 0, "fetch_ts": 1, "rail_vehicles": 1})]
    if not polls or not scheduled:
        return 0
    first_ts, last_ts = min(p[0] for p in polls), max(p[0] for p in polls)
    # coverage (D10): a trip not wholly inside the polled period excludes its cell
    outages = outage_windows(polls, scheduled) + [(0, first_ts), (last_ts, FAR)]
    obs_docs = list(db.observed_trips.find(
        {"service_date": service_date}, {"_id": 0, "trip_id": 1, "route_id": 1, "direction_id": 1, "start_time": 1,
                                       "first_seen": 1}))
    fallback = None
    observed, unplaced = [], 0
    for o in obs_docs:
        st = o.get("start_time")
        if not st:
            if fallback is None:
                try:
                    fallback = _parquet_start_times(service_date)
                except Exception:
                    fallback = {}
            st = fallback.get(o["trip_id"])
        if not st:
            # A trip first seen at or before the day's first poll started before the polled period; its cell is
            # excluded by the coverage rule anyway, so it cannot cause a false ghost.
            if o.get("first_seen", FAR) > first_ts:
                unplaced += 1
            continue
        observed.append({"route_id": o["route_id"], "direction_id": o.get("direction_id"), "start_time": st})
    if unplaced:
        # an unplaced train would show as a false ghost: keep the previous documents
        log(f"live ghosts: {unplaced} trips without a start_time, write skipped")
        return -1
    cells = live_ghost_cells(scheduled, observed, outages, now_ts)
    key = ("service_date", "route_id", "direction_id", "start_hour")
    if cells:
        db.live_ghosts.bulk_write(
            [ReplaceOne({k: c[k] for k in key}, {**c, "computed_at": now_ts}, upsert=True) for c in cells],
            ordered=False)
    keep = {tuple(c[k] for k in key[1:]) for c in cells}
    stale = [d["_id"] for d in db.live_ghosts.find({"service_date": service_date}, {"route_id": 1, "direction_id": 1,
                                                                                 "start_hour": 1})
             if (d["route_id"], d["direction_id"], d["start_hour"]) not in keep]
    if stale:
        db.live_ghosts.delete_many({"_id": {"$in": stale}})
    return len(cells)
