"""Load the MQL side of "ask it twice" (D8) into Atlas: the schedule and the archived week.

- `load_scheduled`: the plain-Python schedule (`ghost.gtfs_py`) as `scheduled_trips` documents.
- `replay_archive`: the archive Parquet replayed through the live collector's own code, poll by poll
  (`ghost.stream.process_poll`, then the `ghost.store` writes), so `feed_health` and `observed_trips` hold exactly
  what the collector would have written had it run all week. Raw positions are not loaded (positions=False).

Run: `uv run python -m ghost.load_atlas` (prints counts and timings only, never a connection string or host).
"""
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pymongo import ASCENDING, MongoClient, ReplaceOne
from pymongo.database import Database
from pymongo.errors import CollectionInvalid

from ghost.config import DATA_DIR, RAIL_ROUTES, env, load_env
from ghost.feed import POSITIONS_SCHEMA
from ghost.gtfs_py import scheduled_trips_py
from ghost.store import AtlasError, atlas_safe, ensure_schema, write_polls
from ghost.stream import process_poll

SCHEDULE_DATES = [f"2026-12-{d:02d}" for d in range(4, 12)]
BATCH_POLLS = 2880  # one day of 30 s polls per bulk write

SCHEDULED_VALIDATOR = {
    "bsonType": "object",
    "required": ["service_date", "trip_id", "route_id", "direction_id", "sched_start_ts", "sched_end_ts",
                 "start_hour", "day_type"],
    "properties": {
        "service_date": {"bsonType": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "trip_id": {"bsonType": "string"},
        "route_id": {"enum": sorted(RAIL_ROUTES)},
        "direction_id": {"bsonType": ["int", "long"]},
        "sched_start_ts": {"bsonType": ["int", "long"]},
        "sched_end_ts": {"bsonType": ["int", "long"]},
        "start_hour": {"bsonType": ["int", "long"], "minimum": 0, "maximum": 23},
        "day_type": {"enum": ["weekday", "saturday", "sunday"]},
    },
}


@atlas_safe
def atlas_db() -> Database:
    """The `MONGODB_DB` database through the pipeline user (`MONGODB_URI`, from `.env`)."""
    load_env()
    client = MongoClient(env("MONGODB_URI"), serverSelectionTimeoutMS=10000, appname="ghost-load")
    return client[env("MONGODB_DB")]


@atlas_safe
def load_scheduled(db: Database, gtfs_dir: Path, dates: list[str]) -> int:
    """Upsert the scheduled rail trips of `dates` into `scheduled_trips` (keyed on service_date, trip_id, so a
    re-run replaces instead of duplicating). The validator is set at create time: the pipeline user cannot collMod.
    Returns the number of trips loaded."""
    if "scheduled_trips" not in db.list_collection_names():
        try:
            db.create_collection("scheduled_trips", validator={"$jsonSchema": SCHEDULED_VALIDATOR},
                                 validationLevel="strict", validationAction="error")
        except CollectionInvalid:  # created concurrently
            pass
    db.scheduled_trips.create_index([("service_date", ASCENDING), ("trip_id", ASCENDING)], unique=True)
    db.scheduled_trips.create_index([("service_date", ASCENDING), ("route_id", ASCENDING)])
    total = 0
    for service_date in dates:
        trips = scheduled_trips_py(gtfs_dir, service_date)
        if trips:
            db.scheduled_trips.bulk_write(
                [ReplaceOne({"service_date": t["service_date"], "trip_id": t["trip_id"]}, t, upsert=True)
                 for t in trips], ordered=False)
        total += len(trips)
    return total


def iter_polls(paths: list[Path]) -> Iterator[tuple[int, list[dict]]]:
    """Yield (fetch_ts, rail rows) for every poll in the files, in fetch_ts order.

    A poll is a distinct fetch_ts over ALL modes (a bus-only poll still proves the feed answered, so it yields an
    empty row list). Rail rows are mode 'rail' on a rail line, sorted by (vehicle_id, route_id, direction_id,
    start_time) in string order with nulls last, the SQL first-sighting order, so process_poll's "first row wins"
    keeps the first sighting.
    """
    names = POSITIONS_SCHEMA.names
    all_ts, rail_parts = [], []
    for path in paths:
        t = pq.read_table(path, columns=names).select(names).cast(POSITIONS_SCHEMA)
        all_ts.append(t.column("fetch_ts"))
        is_rail = pc.and_(pc.equal(t.column("mode"), "rail"),
                          pc.is_in(t.column("route_id"), value_set=pa.array(sorted(RAIL_ROUTES))))
        rail_parts.append(t.filter(pc.fill_null(is_rail, False)))
    if not all_ts:
        return
    polls = np.unique(pa.chunked_array([c for ts in all_ts for c in ts.chunks], pa.int64()).drop_null().to_numpy())
    rail = pa.concat_tables(rail_parts)
    keys = ["fetch_ts", "vehicle_id", "route_id", "direction_id", "start_time"]
    order = pc.sort_indices(rail, sort_keys=[(k, "ascending", "at_end") for k in keys])
    rail = rail.take(order).combine_chunks()
    rail_ts = rail.column("fetch_ts").to_numpy()
    for ts in polls:
        lo, hi = np.searchsorted(rail_ts, ts, "left"), np.searchsorted(rail_ts, ts, "right")
        yield int(ts), rail.slice(lo, hi - lo).to_pylist()


@atlas_safe
def replay_archive(db: Database, paths: list[Path], batch_polls: int = BATCH_POLLS) -> int:
    """Replay the archive through the collector's code: each poll -> process_poll(fetch_ts, True, rail rows) ->
    the store's writes with positions=False, in fetch_ts order, `batch_polls` polls per bulk write
    (`write_polls` merges their trip updates with the same $setOnInsert/$min/$max/$inc result as one write per poll).

    Idempotent and resumable: polls whose feed_health document already exists are skipped, and each batch writes its
    trip updates before its health documents, so an existing health document means its trips were applied
    (re-running never adds to `polls` twice; only a crash inside a batch's two writes could). Returns polls written.
    """
    ensure_schema(db)
    existing = {d["fetch_ts"] for d in db.feed_health.find({}, {"_id": 0, "fetch_ts": 1})}
    written, batch = 0, []
    for fetch_ts, rows in iter_polls(paths):
        if fetch_ts in existing:
            continue
        batch.append(process_poll(fetch_ts, True, rows))
        if len(batch) >= batch_polls:
            write_polls(db, batch, positions=False)
            written += len(batch)
            batch = []
    if batch:
        write_polls(db, batch, positions=False)
        written += len(batch)
    return written


def main(argv: list[str]) -> None:
    try:
        _run()
    except AtlasError as ex:  # class and code only, never a host
        print(ex)
        sys.exit(1)


def _run() -> None:
    db = atlas_db()
    t0 = time.time()
    n = load_scheduled(db, DATA_DIR / "gtfs", SCHEDULE_DATES)
    print(f"scheduled_trips: {n} trips for {SCHEDULE_DATES[0]}..{SCHEDULE_DATES[-1]} in {time.time() - t0:.1f} s")
    t0 = time.time()
    paths = sorted((DATA_DIR / "archive").glob("*.parquet"))
    polls = replay_archive(db, paths)
    print(f"replay: {polls} polls written from {len(paths)} files in {time.time() - t0:.1f} s")


if __name__ == "__main__":
    main(sys.argv[1:])
