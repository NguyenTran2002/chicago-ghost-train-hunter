"""MongoDB Atlas side of the collector: schema contracts, indexes and per-poll writes."""
import functools
from pymongo import ASCENDING, ReplaceOne, UpdateOne
from pymongo.database import Database
from pymongo.errors import CollectionInvalid, OperationFailure, PyMongoError

from ghost.stream import PollResult

POSITIONS_TTL_SECONDS = 86400


class AtlasError(RuntimeError):
    """A pymongo failure reduced to its class name and code (pymongo messages can name the cluster's hosts)."""


def atlas_safe(fn):
    """Re-raise any PyMongoError from `fn` as an AtlasError carrying only the class name and code. Raised outside
    the except block, so neither __cause__ nor __context__ holds the original error."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        failure = None
        try:
            return fn(*args, **kwargs)
        except PyMongoError as ex:
            failure = f"atlas: {type(ex).__name__} code={getattr(ex, 'code', None)}"
        raise AtlasError(failure)
    return wrapper

_STR = {"bsonType": "string"}
_STR_N = {"bsonType": ["string", "null"]}
_INT = {"bsonType": ["int", "long"]}
_INT_N = {"bsonType": ["int", "long", "null"]}
_NUM_N = {"bsonType": ["double", "int", "long", "null"]}

VALIDATORS = {
    "feed_health": {
        "bsonType": "object",
        "required": ["fetch_ts", "ts", "ok", "rail_vehicles", "by_route"],
        "properties": {
            "fetch_ts": _INT,
            "ts": {"bsonType": "date"},
            "ok": {"bsonType": "bool"},
            "rail_vehicles": {**_INT, "minimum": 0},
            "by_route": {"bsonType": "object", "additionalProperties": _INT},
        },
    },
    "observed_trips": {
        "bsonType": "object",
        "required": ["service_date", "trip_id", "route_id", "vehicle_id", "first_seen", "last_seen", "polls"],
        "properties": {
            "service_date": {"bsonType": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
            "trip_id": _STR,
            "route_id": _STR,
            "direction_id": _INT_N,
            "start_time": _STR_N,
            "vehicle_id": _STR,
            "first_seen": _INT,
            "last_seen": _INT,
            "polls": {**_INT, "minimum": 1},
        },
    },
    "positions_live": {
        "bsonType": "object",
        "required": ["fetch_ts", "ts", "mode", "route_id", "vehicle_id", "lat", "lon"],
        "properties": {
            "fetch_ts": _INT,
            "ts": {"bsonType": "date"},
            "feed_ts": _INT_N,
            "mode": {"enum": ["rail"]},
            "route_id": _STR,
            "vehicle_id": _STR,
            "label": _STR_N,
            "trip_id": _STR_N,
            "start_date": _STR_N,
            "start_time": _STR_N,
            "direction_id": _INT_N,
            "lat": {"bsonType": ["double", "int"]},
            "lon": {"bsonType": ["double", "int"]},
            "bearing": _NUM_N,
            "vehicle_ts": _INT_N,
            "stop_id": _STR_N,
        },
    },
    "live_ghosts": {
        "bsonType": "object",
        "required": ["service_date", "route_id", "direction_id", "start_hour", "scheduled", "ran", "ghosts"],
        "properties": {
            "service_date": {"bsonType": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
            "route_id": _STR,
            "direction_id": _INT,
            "start_hour": {**_INT, "minimum": 0, "maximum": 23},
            "scheduled": {**_INT, "minimum": 1},
            "ran": {**_INT, "minimum": 0},
            "ghosts": {**_INT, "minimum": 0},
            "computed_at": _INT,
        },
    },
}


def _update_validator(db: Database, name: str, opts: dict) -> None:
    """collMod needs dbAdmin, which the pipeline user (readWrite) does not have on Atlas (error 8000).
    The validator is set when the collection is created, so a refused update leaves it in place."""
    try:
        db.command({"collMod": name, **opts})
    except OperationFailure:
        pass


def ensure_schema(db: Database) -> None:
    """Create (or update) the live collections with strict $jsonSchema validators, and their indexes."""
    existing = set(db.list_collection_names())
    for name, schema in VALIDATORS.items():
        opts = {"validator": {"$jsonSchema": schema}, "validationLevel": "strict", "validationAction": "error"}
        if name in existing:
            _update_validator(db, name, opts)
        else:
            try:
                db.create_collection(name, **opts)
            except CollectionInvalid:  # created concurrently
                _update_validator(db, name, opts)
    db.observed_trips.create_index([("service_date", ASCENDING), ("trip_id", ASCENDING)], unique=True)
    db.observed_trips.create_index([("service_date", ASCENDING), ("route_id", ASCENDING)])
    db.feed_health.create_index([("fetch_ts", ASCENDING)], unique=True)
    db.live_ghosts.create_index([("service_date", ASCENDING), ("route_id", ASCENDING), ("direction_id", ASCENDING),
                                 ("start_hour", ASCENDING)], unique=True)
    db.positions_live.create_index([("ts", ASCENDING)], expireAfterSeconds=POSITIONS_TTL_SECONDS)


def merge_trip_updates(results: list[PollResult]) -> list[dict]:
    """Fold the trip updates of consecutive polls (in poll order) into one update per (service_date, trip_id).

    Applying the merged update gives the same document as applying each poll's update in order:
    $setOnInsert fields (route_id, direction_id, start_time) from the trip's first poll, so the first sighting wins;
    first_seen = $min, last_seen = $max, polls = $inc by the number of polls, vehicle_id = $set by the last poll.
    """
    merged: dict[tuple[str, str], dict] = {}
    for result in results:
        for u in result.trip_updates:
            key = (u["service_date"], u["trip_id"])
            m = merged.get(key)
            if m is None:
                merged[key] = {
                    "service_date": u["service_date"], "trip_id": u["trip_id"], "route_id": u["route_id"],
                    "direction_id": u["direction_id"], "start_time": u.get("start_time"),
                    "vehicle_id": u["vehicle_id"], "first_seen": u["seen_ts"], "last_seen": u["seen_ts"], "polls": 1,
                }
            else:
                m["first_seen"] = min(m["first_seen"], u["seen_ts"])
                m["last_seen"] = max(m["last_seen"], u["seen_ts"])
                m["polls"] += 1
                m["vehicle_id"] = u["vehicle_id"]
    return list(merged.values())


def write_polls(db: Database, results: list[PollResult], positions: bool = True) -> None:
    """Write consecutive polls (in poll order) in a few round trips: the merged trip upserts first, then the health
    documents (upsert on fetch_ts), then the positions. Health goes after the trips so a poll whose health document
    exists has had its trip updates applied (the replay resumes by skipping those polls)."""
    if not results:
        return
    trips = merge_trip_updates(results)
    if trips:
        ops = [
            UpdateOne(
                {"service_date": m["service_date"], "trip_id": m["trip_id"]},
                {
                    "$min": {"first_seen": m["first_seen"]},
                    "$max": {"last_seen": m["last_seen"]},
                    "$inc": {"polls": m["polls"]},
                    "$setOnInsert": {"route_id": m["route_id"], "direction_id": m["direction_id"],
                                     "start_time": m["start_time"]},
                    "$set": {"vehicle_id": m["vehicle_id"]},
                },
                upsert=True,
            )
            for m in trips
        ]
        # One update per trip, so order cannot change a document; ordered anyway (it stops at the first error).
        db.observed_trips.bulk_write(ops, ordered=True)
    db.feed_health.bulk_write(
        [ReplaceOne({"fetch_ts": r.health["fetch_ts"]}, r.health, upsert=True) for r in results], ordered=True)
    if positions:
        docs = [dict(p) for r in results for p in r.positions]  # copies: insert_many adds _id to its dicts
        if docs:
            db.positions_live.insert_many(docs, ordered=False)


def write_poll(db: Database, result: PollResult, positions: bool = True) -> None:
    """Write one poll: trip upserts, health (upsert on fetch_ts, so a replay or restart is idempotent), positions.
    The archive replay passes positions=False (raw positions are never loaded into Atlas from the archive)."""
    write_polls(db, [result], positions=positions)
