import pyarrow as pa
import pytest
import requests
from google.transit import gtfs_realtime_pb2

from ghost import feed
from ghost.feed import POSITIONS_SCHEMA, ChangeFilter, FeedError, fetch_feed, parse_rail_rows


def make_feed(entities, header_ts=1765470000) -> bytes:
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.header.gtfs_realtime_version = "2.0"
    msg.header.timestamp = header_ts
    for i, e in enumerate(entities):
        ent = msg.entity.add()
        ent.id = str(i)
        v = ent.vehicle
        v.trip.route_id = e["route_id"]
        if e.get("trip_id"):
            v.trip.trip_id = e["trip_id"]
        if e.get("start_date"):
            v.trip.start_date = e["start_date"]
        if "direction_id" in e:
            v.trip.direction_id = e["direction_id"]
        v.vehicle.id = e["vehicle_id"]
        v.position.latitude = e.get("lat", 41.878)
        v.position.longitude = e.get("lon", -87.63)
        v.timestamp = e.get("vehicle_ts", 1765469990)
    return msg.SerializeToString()


def test_parse_keeps_rail_only():
    body = make_feed([
        {"route_id": "66", "vehicle_id": "8001"},
        {"route_id": "Red", "vehicle_id": "812", "trip_id": "T1", "start_date": "20261211", "direction_id": 1},
    ])
    rows = parse_rail_rows(body, 1765470030)
    assert len(rows) == 1
    row = rows[0]
    assert row["mode"] == "rail" and row["route_id"] == "Red" and row["vehicle_id"] == "812"
    assert list(row) == POSITIONS_SCHEMA.names
    assert row["fetch_ts"] == 1765470030 and row["feed_ts"] == 1765470000
    assert row["direction_id"] == 1 and row["trip_id"] == "T1"
    assert row["label"] is None and row["bearing"] is None and row["stop_id"] is None


def test_parse_rejects_xml_error_body():
    body = b'<?xml version="1.0"?><VehiclePositions><errCd>101</errCd></VehiclePositions>'
    with pytest.raises(FeedError):
        parse_rail_rows(body, 0)


def test_parse_rejects_garbage():
    with pytest.raises(FeedError):
        parse_rail_rows(b"\xff\xfe not protobuf", 0)


def test_change_filter_drops_unchanged():
    f = ChangeFilter()
    e = {"route_id": "Blue", "vehicle_id": "101", "lat": 41.9, "lon": -87.7, "vehicle_ts": 100}
    assert len(f.keep(parse_rail_rows(make_feed([e]), 1))) == 1
    assert f.keep(parse_rail_rows(make_feed([e]), 2)) == []
    moved = {**e, "lat": 41.91}
    assert len(f.keep(parse_rail_rows(make_feed([moved]), 3))) == 1


def test_fetch_error_hides_url(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("https://x/y?key=SECRET")

    monkeypatch.setattr(feed.requests, "get", boom)
    with pytest.raises(FeedError) as info:
        fetch_feed("SECRET")
    ex = info.value
    chain = []
    while ex is not None:
        chain.append(ex)
        ex = ex.__cause__ or ex.__context__
    assert len(chain) == 1  # raised `from None`: nothing chained
    for e in chain:
        for text in (str(e), repr(e)):
            assert "SECRET" not in text and "https://" not in text


def test_fetch_rejects_xml_200(monkeypatch):
    class Resp:
        status_code = 200
        headers = {"Content-Type": "text/xml"}
        content = b'<?xml version="1.0"?><VehiclePositions><errCd>101</errCd></VehiclePositions>'

    monkeypatch.setattr(feed.requests, "get", lambda *a, **k: Resp())
    with pytest.raises(FeedError) as info:
        fetch_feed("k")
    assert info.value.status == 200


def test_positions_schema_matches_archive():
    expected = [
        ("fetch_ts", pa.int64()), ("feed_ts", pa.int64()), ("mode", pa.string()), ("route_id", pa.string()),
        ("vehicle_id", pa.string()), ("label", pa.string()), ("trip_id", pa.string()),
        ("start_date", pa.string()), ("start_time", pa.string()), ("direction_id", pa.int8()),
        ("lat", pa.float64()), ("lon", pa.float64()), ("bearing", pa.float32()), ("vehicle_ts", pa.int64()),
        ("stop_id", pa.string()),
    ]
    assert len(POSITIONS_SCHEMA) == 15
    assert [(f.name, f.type) for f in POSITIONS_SCHEMA] == expected
