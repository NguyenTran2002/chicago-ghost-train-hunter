"""The ghost core, MQL path: one aggregation over the replayed `feed_health`, `scheduled_trips` and `observed_trips`.

It copies docs/ghost-definition.md step by step, independently of the SQL in `sql/`:
1. polls: the `feed_health` documents of polls that answered (ok); $setWindowFields + $shift give each poll the
   poll before and after, and the polled period [first poll, last poll];
2. outage windows: gaps (consecutive polls > 120 s apart: poll before -> poll after) and thin polls (< 10 rail
   vehicles while >= 20 scheduled trips run: the previous poll -> the next), merged when they overlap or touch;
3. scheduled trips of the service dates start..end that touch the polled period; a trip is excluded when its window
   overlaps an outage (open overlap) or is not wholly inside the polled period;
4. cells (service_date, route_id, direction_id, start_hour): scheduled, excluded if any trip is; `ran` = realtime
   trips whose first sighting (route_id, direction_id, hour of start_time % 24) falls in the cell ($lookup to
   observed_trips); ghosts = max(0, scheduled - ran);
5. per line over the cells that are not excluded: sum of ghosts and of scheduled.
"""
from pymongo.database import Database

from ghost.config import ANALYSIS_END, ANALYSIS_START
from ghost.store import atlas_safe

GAP_SECONDS = 120
THIN_VEHICLES = 10
THIN_RUNNING = 20
TZ = "America/Chicago"
# A trip running at time t started on its service date's CT day or up to two days before (times past 24:00).
SERVICE_LOOKBACK_SECONDS = 2 * 86400


def _ct_date(ts_expr) -> dict:
    """The America/Chicago calendar date (YYYY-MM-DD) of an epoch-seconds expression."""
    return {"$dateToString": {"format": "%Y-%m-%d", "date": {"$toDate": {"$multiply": [ts_expr, 1000]}},
                              "timezone": TZ}}


def _merge_windows(windows_expr) -> dict:
    """Merge overlapping or touching {start, end} windows (sorted by start, then end), like the SQL's merge."""
    merged = {
        "$reduce": {
            "input": {"$sortArray": {"input": windows_expr, "sortBy": {"start": 1, "end": 1}}},
            "initialValue": {"done": [], "cur": None},
            "in": {
                "$cond": [
                    {"$and": [{"$ne": ["$$value.cur", None]}, {"$lte": ["$$this.start", "$$value.cur.end"]}]},
                    {"done": "$$value.done",
                     "cur": {"start": "$$value.cur.start", "end": {"$max": ["$$value.cur.end", "$$this.end"]}}},
                    {"done": {"$cond": [{"$eq": ["$$value.cur", None]}, "$$value.done",
                                        {"$concatArrays": ["$$value.done", ["$$value.cur"]]}]},
                     "cur": "$$this"},
                ]
            },
        }
    }
    return {"$let": {"vars": {"m": merged},
                     "in": {"$cond": [{"$eq": ["$$m.cur", None]}, "$$m.done",
                                      {"$concatArrays": ["$$m.done", ["$$m.cur"]]}]}}}


def _start_hour_of_start_time() -> dict:
    """(integer hour of start_time) % 24; null when start_time is missing or its hour is not an integer."""
    hour = {"$convert": {"input": {"$arrayElemAt": [{"$split": ["$start_time", ":"]}, 0]}, "to": "int",
                         "onError": None, "onNull": None}}
    return {"$mod": [hour, 24]}


def thin_running_lookup() -> dict:
    """$lookup adding `running: [{n}]`, the scheduled trips running at the poll (sched_start <= fetch_ts <=
    sched_end); empty when none run."""
    return {"$lookup": {
        "from": "scheduled_trips",
        "let": {"ts": "$fetch_ts"},
        "pipeline": [
            {"$match": {"$expr": {"$and": [
                {"$gte": ["$service_date", _ct_date({"$subtract": ["$$ts", SERVICE_LOOKBACK_SECONDS]})]},
                {"$lte": ["$service_date", _ct_date("$$ts")]},
                {"$lte": ["$sched_start_ts", "$$ts"]},
                {"$gte": ["$sched_end_ts", "$$ts"]},
            ]}}},
            {"$count": "n"},
        ],
        "as": "running",
    }}


def ghost_rate_pipeline(start: str, end: str) -> list[dict]:
    """The aggregation (run on `feed_health`) giving, per line, the ghosts and scheduled trips summed over the
    non-excluded hour cells of service dates start..end (inclusive, YYYY-MM-DD). One document per line:
    {_id: route_id, ghosts, scheduled}."""
    polls = [
        {"$match": {"ok": True}},
        {"$setWindowFields": {
            "sortBy": {"fetch_ts": 1},
            "output": {
                "prev_ts": {"$shift": {"output": "$fetch_ts", "by": -1}},
                "next_ts": {"$shift": {"output": "$fetch_ts", "by": 1}},
            },
        }},
    ]
    thin_running = thin_running_lookup()
    outages = [
        {"$facet": {
            "coverage": [{"$group": {"_id": None, "first_ts": {"$min": "$fetch_ts"}, "last_ts": {"$max": "$fetch_ts"}}}],
            "gaps": [
                {"$match": {"$expr": {"$gt": [{"$subtract": ["$fetch_ts", "$prev_ts"]}, GAP_SECONDS]}}},
                {"$project": {"_id": 0, "start": "$prev_ts", "end": "$fetch_ts"}},
            ],
            "thin": [
                {"$match": {"rail_vehicles": {"$lt": THIN_VEHICLES}}},
                thin_running,
                {"$match": {"running.n": {"$gte": THIN_RUNNING}}},
                {"$project": {"_id": 0, "start": {"$ifNull": ["$prev_ts", "$fetch_ts"]},
                              "end": {"$ifNull": ["$next_ts", "$fetch_ts"]}}},
            ],
        }},
        {"$project": {
            "first_ts": {"$first": "$coverage.first_ts"},
            "last_ts": {"$first": "$coverage.last_ts"},
            "windows": _merge_windows({"$concatArrays": ["$gaps", "$thin"]}),
        }},
    ]
    overlaps_outage = {"$anyElementTrue": [{"$map": {
        "input": "$$windows", "as": "w",
        "in": {"$and": [{"$lt": ["$sched_start_ts", "$$w.end"]}, {"$gt": ["$sched_end_ts", "$$w.start"]}]},
    }}]}
    cells = [
        {"$lookup": {
            "from": "scheduled_trips",
            "let": {"first": "$first_ts", "last": "$last_ts", "windows": "$windows"},
            "pipeline": [
                {"$match": {"service_date": {"$gte": start, "$lte": end}}},
                # coverage (D10): the trip's window touches the polled period
                {"$match": {"$expr": {"$and": [{"$gte": ["$sched_end_ts", "$$first"]},
                                               {"$lte": ["$sched_start_ts", "$$last"]}]}}},
                {"$set": {"excluded": {"$or": [{"$lt": ["$sched_start_ts", "$$first"]},
                                               {"$gt": ["$sched_end_ts", "$$last"]},
                                               overlaps_outage]}}},
                {"$group": {
                    "_id": {"service_date": "$service_date", "route_id": "$route_id",
                            "direction_id": "$direction_id", "start_hour": "$start_hour"},
                    "scheduled": {"$sum": 1},
                    "excluded": {"$max": "$excluded"},
                }},
            ],
            "as": "cells",
        }},
        {"$unwind": "$cells"},
        {"$replaceWith": {"$mergeObjects": ["$cells._id", {"scheduled": "$cells.scheduled",
                                                           "excluded": "$cells.excluded"}]}},
        {"$match": {"excluded": False}},  # rates sum over non-excluded cells only
        {"$lookup": {
            "from": "observed_trips",
            "let": {"sd": "$service_date", "route": "$route_id", "dir": "$direction_id", "hour": "$start_hour"},
            "pipeline": [
                {"$match": {"$expr": {"$and": [{"$eq": ["$service_date", "$$sd"]}, {"$eq": ["$route_id", "$$route"]}]}}},
                {"$match": {"$expr": {"$and": [{"$eq": ["$direction_id", "$$dir"]},
                                               {"$eq": [_start_hour_of_start_time(), "$$hour"]}]}}},
                {"$count": "n"},
            ],
            "as": "ran",
        }},
        {"$set": {"ran": {"$ifNull": [{"$first": "$ran.n"}, 0]}}},
        {"$set": {"ghosts": {"$max": [0, {"$subtract": ["$scheduled", "$ran"]}]}}},
        {"$group": {"_id": "$route_id", "ghosts": {"$sum": "$ghosts"}, "scheduled": {"$sum": "$scheduled"}}},
        {"$sort": {"_id": 1}},
    ]
    return polls + outages + cells


@atlas_safe
def weekly_ghost_rate_mql(db: Database, start: str = ANALYSIS_START, end: str = ANALYSIS_END) -> dict[str, float]:
    """Count-based ghost rate per line over service dates start..end (inclusive), rounded to 6 places in Python
    (as weekly_ghost_rate_sql does). A line with nothing left after exclusions is left out."""
    rows = db.feed_health.aggregate(ghost_rate_pipeline(start, end))
    return {r["_id"]: round(r["ghosts"] / r["scheduled"], 6) for r in rows if r["scheduled"]}


# --- explain ---------------------------------------------------------------------------------------------------

# serverInfo and friends name the server; queryPlanner repeats the executed plan (stages are read from executionStats)
_SKIP = {"serverInfo", "command", "serverParameters", "$clusterTime", "operationTime", "signature", "queryPlanner"}


def _summarize(explain: dict) -> dict:
    """Stage names, documents and keys examined, returned and ms from an executionStats explain; nothing else
    (the raw output also names the server, which never leaves this function)."""
    stages, pipeline_stages, stats = [], [], []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in _SKIP:
                    continue
                if k == "stage" and isinstance(v, str) and (not stages or stages[-1] != v):
                    stages.append(v)
                if k == "executionStats" and isinstance(v, dict):
                    stats.append(v)
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    if isinstance(explain.get("stages"), list):
        pipeline_stages = [next(iter(s)) for s in explain["stages"] if isinstance(s, dict) and s]
    walk({k: v for k, v in explain.items() if k not in _SKIP})
    top = stats[0] if stats else {}
    return {
        "pipeline_stages": pipeline_stages,
        "plan_stages": stages,
        "docs_examined": max((s.get("totalDocsExamined", 0) for s in stats), default=None),
        "keys_examined": max((s.get("totalKeysExamined", 0) for s in stats), default=None),
        "n_returned": top.get("nReturned"),
        "ms": top.get("executionTimeMillis"),
    }


@atlas_safe
def explain_summary(db: Database, service_date: str = "2026-12-08", route_id: str = "Red") -> dict:
    """executionStats of one ghost query, the per-cell `ran` count behind the pipeline's observed_trips $lookup
    (one service date and line, grouped into direction x start-hour cells), with the (service_date, route_id) index
    and with a forced collection scan. Returns only stage names, docs/keys examined, returned and ms."""
    pipeline = [
        {"$match": {"service_date": service_date, "route_id": route_id}},
        {"$group": {"_id": {"direction_id": "$direction_id", "start_hour": _start_hour_of_start_time()},
                    "ran": {"$sum": 1}}},
    ]
    out = {"query": f"observed_trips ran per cell, service_date={service_date}, route_id={route_id}"}
    for label, hint in (("with_index", {"service_date": 1, "route_id": 1}), ("without_index", {"$natural": 1})):
        raw = db.command("explain", {"aggregate": "observed_trips", "pipeline": pipeline, "cursor": {}, "hint": hint},
                         verbosity="executionStats")
        out[label] = _summarize(raw)
    return out
