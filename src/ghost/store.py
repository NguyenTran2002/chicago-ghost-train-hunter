"""MongoDB Atlas side of the collector: schema contracts, indexes and per-poll writes."""
from pymongo.errors import OperationFailure
from pymongo import ASCENDING, UpdateOne
from pymongo.database import Database
from pymongo.errors import CollectionInvalid

from ghost.stream import PollResult

POSITIONS_TTL_SECONDS = 86400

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
}


def _update_validator(db: Database, name: str, opts: dict) -> None:
    """collMod needs dbAdmin, which the pipeline user (readWrite) does not have on Atlas (error 8000).
    The validator is set when the collection is created, so a refused update leaves it in place."""
    try:
        db.command({"collMod": name, **opts})
    except OperationFailure:
        pass


def ensure_schema(db: Database) -> None:
    """Create (or update) the three live collections with strict $jsonSchema validators, and their indexes."""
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
    db.positions_live.create_index([("ts", ASCENDING)], expireAfterSeconds=POSITIONS_TTL_SECONDS)


def write_poll(db: Database, result: PollResult) -> None:
    """Write one poll: health (upsert on fetch_ts, so a replay or restart is idempotent), trip upserts, positions."""
    h = result.health
    db.feed_health.replace_one({"fetch_ts": h["fetch_ts"]}, h, upsert=True)
    if result.trip_updates:
        ops = [
            UpdateOne(
                {"service_date": u["service_date"], "trip_id": u["trip_id"]},
                {
                    "$min": {"first_seen": u["seen_ts"]},
                    "$max": {"last_seen": u["seen_ts"]},
                    "$inc": {"polls": 1},
                    "$setOnInsert": {"route_id": u["route_id"], "direction_id": u["direction_id"]},
                    "$set": {"vehicle_id": u["vehicle_id"]},
                },
                upsert=True,
            )
            for u in result.trip_updates
        ]
        db.observed_trips.bulk_write(ops, ordered=False)
    if result.positions:
        # Copies: insert_many adds _id to the dicts it is given.
        db.positions_live.insert_many([dict(p) for p in result.positions], ordered=False)
