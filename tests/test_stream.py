from datetime import timezone

import pyarrow.parquet as pq

from ghost.feed import POSITIONS_SCHEMA
from ghost.parquet_sink import ParquetSink
from ghost.stream import process_poll, service_date_of


def row(**kw):
    base = {name: None for name in POSITIONS_SCHEMA.names}
    base.update(fetch_ts=1765470030, feed_ts=1765470000, mode="rail", route_id="Red", vehicle_id="812",
                lat=41.878, lon=-87.63, vehicle_ts=1765469990)
    base.update(kw)
    return base


def test_service_date_of():
    assert service_date_of({"start_date": "20261211"}) == "2026-12-11"
    assert service_date_of({"start_date": None}) is None


def test_process_poll_trip_updates_dedupe():
    rows = [
        row(vehicle_id="812", trip_id="T1", start_date="20261211", direction_id=1),
        row(vehicle_id="812", trip_id="T1", start_date="20261211", direction_id=1, lat=41.88),
        row(vehicle_id="901", route_id="Blue", trip_id=None, start_date="20261211"),
    ]
    r = process_poll(1765470030, True, rows)
    assert r.trip_updates == [{"service_date": "2026-12-11", "trip_id": "T1", "route_id": "Red",
                               "direction_id": 1, "start_time": None, "vehicle_id": "812",
                               "seen_ts": 1765470030}]
    assert r.health["rail_vehicles"] == 2
    assert r.health["by_route"] == {"Blue": 1, "Red": 1}
    assert r.health["ts"].tzinfo is not None and r.health["ts"].utcoffset() == timezone.utc.utcoffset(None)
    assert len(r.positions) == 3 and all("ts" in p for p in r.positions)


def test_process_poll_keeps_first_row_start_time():
    rows = [
        row(vehicle_id="1000", trip_id="T1", start_date="20261211", direction_id=0, start_time="10:05:00"),
        row(vehicle_id="591", trip_id="T1", start_date="20261211", direction_id=1, start_time="10:00:00"),
    ]
    (u,) = process_poll(1765470030, True, rows).trip_updates
    assert (u["start_time"], u["direction_id"], u["vehicle_id"]) == ("10:05:00", 0, "1000")  # first row wins


def test_process_poll_sorts_rows_by_vehicle_id():
    # live rows arrive in feed order; the first sighting is the lowest vehicle_id in STRING order ('1000' < '591')
    rows = [
        row(vehicle_id="591", trip_id="T1", start_date="20261211", direction_id=1, start_time="10:00:00"),
        row(vehicle_id="1000", trip_id="T1", start_date="20261211", direction_id=0, start_time="10:05:00"),
    ]
    (u,) = process_poll(1765470030, True, rows).trip_updates
    assert (u["vehicle_id"], u["direction_id"], u["start_time"]) == ("1000", 0, "10:05:00")


def test_process_poll_failed_poll():
    r = process_poll(1765470030, False, [])
    assert r.health["ok"] is False and r.health["rail_vehicles"] == 0
    assert r.trip_updates == [] and r.positions == []


def test_parquet_sink_roundtrip(tmp_path):
    sink = ParquetSink(tmp_path)
    assert sink.flush(1765470000) is None
    sink.add([row(direction_id=1, trip_id="T1")])
    path = sink.flush(1765470000)  # 2025-12-11 10:20 CST
    assert path.parent.name == "2025-12-11" and path.name.startswith("part-102000-")
    table = pq.read_table(path)
    assert table.schema.remove_metadata() == POSITIONS_SCHEMA and table.num_rows == 1
    assert not list(tmp_path.rglob("*.tmp"))
