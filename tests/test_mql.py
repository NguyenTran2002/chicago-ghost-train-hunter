"""The MQL path's pure parts: the pipeline built as data, the replay's poll grouping and the batched trip updates."""
import pyarrow as pa
import pyarrow.parquet as pq

from ghost.feed import POSITIONS_SCHEMA
from ghost.load_atlas import iter_polls
from ghost.mql import ghost_rate_pipeline
from ghost.store import merge_trip_updates
from ghost.stream import process_poll


def _stages(pipeline, name):
    """Every stage named `name`, at any depth (inside $lookup and $facet sub-pipelines too)."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == name:
                    found.append(v)
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(pipeline)
    return found


def test_pipeline_excludes_gap_windows():
    p = ghost_rate_pipeline("2026-12-05", "2026-12-10")
    windows = _stages(p, "$setWindowFields")
    assert windows, "gap windows come from $setWindowFields over feed_health"
    shifts = _stages(windows, "$shift")
    assert {s["by"] for s in shifts} >= {-1, 1}  # the poll before and the poll after
    assert all(s["output"] == "$fetch_ts" for s in shifts)
    assert any(isinstance(g, list) and 120 in g for g in _stages(p, "$gt"))  # a gap is > 120 s between polls
    lookups = {lk["from"] for lk in _stages(p, "$lookup")}
    assert {"scheduled_trips", "observed_trips"} <= lookups
    # the schedule is read for the analysis window only (the (service_date, route_id) index)
    assert "2026-12-05" in str(p) and "2026-12-10" in str(p)
    assert _stages(p, "$group")[-1]["_id"] == "$route_id"


def test_pipeline_flags_thin_polls():
    p = ghost_rate_pipeline("2026-12-05", "2026-12-10")
    (facet,) = _stages(p, "$facet")
    thin = facet["thin"]
    assert thin[0] == {"$match": {"rail_vehicles": {"$lt": 10}}}       # fewer than 10 rail vehicles...
    running = thin[1]["$lookup"]
    assert running["from"] == "scheduled_trips"
    cond = running["pipeline"][0]["$match"]["$expr"]["$and"]
    assert {"$lte": ["$sched_start_ts", "$$ts"]} in cond and {"$gte": ["$sched_end_ts", "$$ts"]} in cond  # inclusive
    assert thin[2] == {"$match": {"running.n": {"$gte": 20}}}           # ...while 20 or more trips are running
    assert thin[3]["$project"]["start"] == {"$ifNull": ["$prev_ts", "$fetch_ts"]}
    assert thin[3]["$project"]["end"] == {"$ifNull": ["$next_ts", "$fetch_ts"]}


def _row(fetch_ts, mode, vehicle_id, trip_id=None, route_id="Red", start_time="10:00:00", direction_id=1):
    base = {name: None for name in POSITIONS_SCHEMA.names}
    base.update(fetch_ts=fetch_ts, feed_ts=fetch_ts, mode=mode, route_id=route_id, vehicle_id=vehicle_id,
                trip_id=trip_id, start_date="20261205", start_time=start_time, direction_id=direction_id,
                lat=41.0, lon=-87.0, vehicle_ts=fetch_ts)
    return base


def test_iter_polls_keeps_bus_only_polls_and_sorts_rail_rows(tmp_path):
    rows = [
        _row(60, "rail", "591", "T1"), _row(60, "rail", "1000", "T1", start_time="10:05:00"),
        _row(60, "bus", "8001", "B"), _row(30, "bus", "8001", "B"),          # poll 30 has only a bus row
        _row(90, "rail", "812", "T2", route_id="22"),                       # not a rail line: dropped
    ]
    pq.write_table(pa.Table.from_pylist(rows, schema=POSITIONS_SCHEMA), tmp_path / "a.parquet")
    polls = list(iter_polls([tmp_path / "a.parquet"]))
    assert [ts for ts, _ in polls] == [30, 60, 90]
    assert polls[0][1] == [] and polls[2][1] == []
    assert [r["vehicle_id"] for r in polls[1][1]] == ["1000", "591"]  # string order: '1000' < '591'


def test_merged_updates_equal_sequential_writes():
    a = process_poll(30, True, [_row(30, "rail", "591", "T1", start_time="10:00:00")])
    b = process_poll(60, True, [_row(60, "rail", "1000", "T1", start_time="10:05:00", direction_id=0),
                                _row(60, "rail", "700", "T2")])
    merged = {(m["service_date"], m["trip_id"]): m for m in merge_trip_updates([a, b])}
    t1 = merged[("2026-12-05", "T1")]
    # $setOnInsert fields from the first sighting, $min/$max over the batch, $inc by the polls seen, $set the last
    assert (t1["route_id"], t1["direction_id"], t1["start_time"]) == ("Red", 1, "10:00:00")
    assert (t1["first_seen"], t1["last_seen"], t1["polls"], t1["vehicle_id"]) == (30, 60, 2, "1000")
    assert merged[("2026-12-05", "T2")]["polls"] == 1


def test_atlas_safe_drops_the_message_and_the_chain():
    import pytest
    from pymongo.errors import ServerSelectionTimeoutError

    from ghost.store import AtlasError, atlas_safe

    @atlas_safe
    def boom():
        raise ServerSelectionTimeoutError("host-a.example:27017: timed out")

    with pytest.raises(AtlasError) as info:
        boom()
    assert str(info.value) == "atlas: ServerSelectionTimeoutError code=None"
    assert info.value.__context__ is None and info.value.__cause__ is None
