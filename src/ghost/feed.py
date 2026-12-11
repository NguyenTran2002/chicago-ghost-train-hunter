"""Fetch and parse the CTA GTFS-realtime VehiclePositions feed (rail only).

The CTA key rides in the query string, so no error raised here may carry the request URL:
`requests` exceptions are caught and replaced (raised outside the except block, so nothing is chained) by a FeedError with a status and a short reason.
"""
import pyarrow as pa
import requests
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from ghost.config import FEED_URL, RAIL_ROUTES

# Same names, order and types as the public cta-realtime-archive daily files, so DuckDB reads both in one query.
POSITIONS_SCHEMA: pa.Schema = pa.schema([
    ("fetch_ts", pa.int64()),      # poll slot time, epoch seconds
    ("feed_ts", pa.int64()),       # feed header timestamp
    ("mode", pa.string()),         # "rail" here (the archive also has "bus")
    ("route_id", pa.string()),
    ("vehicle_id", pa.string()),   # rail run number
    ("label", pa.string()),
    ("trip_id", pa.string()),      # should join trips.txt in the static GTFS
    ("start_date", pa.string()),   # YYYYMMDD
    ("start_time", pa.string()),
    ("direction_id", pa.int8()),
    ("lat", pa.float64()),
    ("lon", pa.float64()),
    ("bearing", pa.float32()),
    ("vehicle_ts", pa.int64()),    # when the vehicle reported this position
    ("stop_id", pa.string()),
])


class FeedError(Exception):
    """A failed poll. Carries an HTTP status (or None) and a short reason; never the URL or key."""

    def __init__(self, status: int | None, reason: str):
        self.status = status
        self.reason = reason
        super().__init__(f"feed error (status={status}): {reason}")


def fetch_feed(key: str, timeout: float = 20) -> bytes:
    """GET the VehiclePositions feed and return the protobuf body. Raises FeedError on any failure."""
    failure = None
    try:
        r = requests.get(FEED_URL, params={"key": key}, timeout=timeout)
    except Exception as ex:  # requests errors carry the full URL (and so the key)
        failure = type(ex).__name__
    if failure is not None:
        # Raised outside the except block so neither __cause__ nor __context__ holds the original error.
        raise FeedError(None, failure)
    if r.status_code != 200:
        raise FeedError(r.status_code, "HTTP status")
    ctype = r.headers.get("Content-Type", "").lower()
    body = r.content
    # A bad key comes back as HTTP 200 with an XML error body.
    if "xml" in ctype or "html" in ctype or body.lstrip()[:1] == b"<":
        raise FeedError(r.status_code, f"non-protobuf body ({ctype or 'no content-type'})")
    if not body:
        raise FeedError(r.status_code, "empty body")
    return body


def _parse(body: bytes) -> gtfs_realtime_pb2.FeedMessage:
    if body.lstrip()[:1] == b"<":
        raise FeedError(None, "non-protobuf body")
    feed = gtfs_realtime_pb2.FeedMessage()
    try:
        feed.ParseFromString(body)
        parsed = True
    except (DecodeError, ValueError, TypeError):
        parsed = False
    if not parsed:
        raise FeedError(None, "protobuf parse failure")
    if not feed.HasField("header"):
        raise FeedError(None, "not a FeedMessage (no header)")
    return feed


def parse_rail_rows(body: bytes, fetch_ts: int) -> list[dict]:
    """One dict per rail vehicle entity, keyed by POSITIONS_SCHEMA names (archive conventions:
    empty strings and zero timestamps become None; lat/lon rounded to 6 places)."""
    feed = _parse(body)
    rows = []
    for e in feed.entity:
        if not e.HasField("vehicle"):
            continue
        v = e.vehicle
        route = v.trip.route_id
        if route not in RAIL_ROUTES:
            continue
        rows.append({
            "fetch_ts": fetch_ts,
            "feed_ts": feed.header.timestamp,
            "mode": "rail",
            "route_id": route,
            "vehicle_id": v.vehicle.id,
            "label": v.vehicle.label or None,
            "trip_id": v.trip.trip_id or None,
            "start_date": v.trip.start_date or None,
            "start_time": v.trip.start_time or None,
            "direction_id": v.trip.direction_id if v.trip.HasField("direction_id") else None,
            "lat": round(v.position.latitude, 6),
            "lon": round(v.position.longitude, 6),
            "bearing": v.position.bearing if v.position.HasField("bearing") else None,
            "vehicle_ts": v.timestamp or None,
            "stop_id": v.stop_id or None,
        })
    return rows


class ChangeFilter:
    """Keep a row only when the vehicle's (vehicle_ts, lat, lon) differs from its last kept row,
    the archive's rule (it keys on (mode, vehicle_id); we hold rail only, so vehicle_id suffices)."""

    def __init__(self) -> None:
        self._last: dict[str, tuple] = {}

    def keep(self, rows: list[dict]) -> list[dict]:
        kept = []
        for row in rows:
            seen = (row["vehicle_ts"], row["lat"], row["lon"])
            if self._last.get(row["vehicle_id"]) == seen:
                continue
            self._last[row["vehicle_id"]] = seen
            kept.append(row)
        return kept
