"""The stream processor: turns one poll's rows into the documents the collector writes to Atlas.

PURE (no I/O, no clock): the same code processes the live feed and, for the MQL side of "ask it twice",
replays the archive's rail rows poll by poll.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone


def service_date_of(row: dict) -> str | None:
    """The row's service date, `start_date` (YYYYMMDD) as "YYYY-MM-DD"; None if missing or malformed."""
    d = row.get("start_date")
    if not d or len(d) != 8 or not d.isdigit():
        return None
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def _first_sighting_order(row: dict) -> tuple:
    """Sort key: vehicle_id, route_id, direction_id, start_time ascending, nulls last (as the SQL's ORDER BY)."""
    return tuple((row.get(k) is None, row.get(k) or (0 if k == "direction_id" else ""))
                 for k in ("vehicle_id", "route_id", "direction_id", "start_time"))


@dataclass
class PollResult:
    health: dict
    trip_updates: list[dict] = field(default_factory=list)
    positions: list[dict] = field(default_factory=list)


def process_poll(fetch_ts: int, ok: bool, rows: list[dict]) -> PollResult:
    """Build the feed_health document, the observed_trips updates and the positions_live documents for one poll.

    `rows` are the CHANGED rows (after ChangeFilter), not every vehicle in the feed. So `rail_vehicles`
    counts vehicles that reported something new this poll, and a trip's `seen_ts` updates only on polls where its
    vehicle moved or re-reported. A trip whose vehicle sits still is still observed: its first row was always kept,
    and observation means "appeared at least once on its service date". `last_seen` therefore means "last new
    report", which is what the archive's rows can reproduce exactly on replay.

    Rows are first sorted by (vehicle_id, route_id, direction_id, start_time), string order, nulls last, the SQL
    first-sighting order; within the poll a trip's first row then wins (route_id, direction_id, start_time,
    vehicle_id). So live polls (feed order) and the replay place a trip's first sighting the same way
    (docs/ghost-definition.md).

    A failed poll is `ok=False, rows=[]`: a health document with zero vehicles and nothing else.
    """
    rows = sorted(rows, key=_first_sighting_order)
    ts = datetime.fromtimestamp(fetch_ts, timezone.utc)
    by_route: dict[str, int] = {}
    vehicles_by_route: dict[str, set] = {}
    for row in rows:
        vehicles_by_route.setdefault(row["route_id"], set()).add(row["vehicle_id"])
    by_route = {r: len(v) for r, v in sorted(vehicles_by_route.items())}
    health = {
        "fetch_ts": int(fetch_ts),
        "ts": ts,
        "ok": bool(ok),
        "rail_vehicles": len({row["vehicle_id"] for row in rows}),
        "by_route": by_route,
    }

    trips: dict[tuple[str, str], dict] = {}
    for row in rows:
        sd, trip_id = service_date_of(row), row.get("trip_id")
        if not sd or not trip_id or (sd, trip_id) in trips:
            continue
        trips[(sd, trip_id)] = {
            "service_date": sd,
            "trip_id": trip_id,
            "route_id": row["route_id"],
            "direction_id": row.get("direction_id"),
            "start_time": row.get("start_time"),
            "vehicle_id": row["vehicle_id"],
            "seen_ts": int(fetch_ts),
        }

    positions = [{**row, "ts": ts} for row in rows]
    return PollResult(health=health, trip_updates=list(trips.values()), positions=positions)
