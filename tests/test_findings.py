"""findings.json (the numbers the web app shows) and the headway window function, on the Task 2 fixtures."""
import json
from datetime import datetime

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ghost.duck import connect, weekly_ghost_rate_sql
from ghost.feed import POSITIONS_SCHEMA
from ghost.findings import CREDIT, build_findings, write_findings
from test_duck import GTFS, ct, row, write_positions

ROW_KEYS = {
    "by_line": {"route_id", "scheduled", "observed", "ghosts", "excluded", "extra", "ghost_rate"},
    "by_line_hour": {"route_id", "hour", "ghost_rate", "scheduled"},
    "by_day": {"service_date", "route_id", "ghost_rate"},
    "by_day_type": {"day_type", "route_id", "ghost_rate"},
    "match_rate": {"route_id", "rate"},
    "headway": {"route_id", "p50_ratio", "p90_ratio"},
    "caveats": {"route_id", "note"},
}


@pytest.fixture
def con(tmp_path):
    return connect(gtfs_dir=GTFS, positions_globs=write_positions(tmp_path))


def test_findings_shape(con, tmp_path):
    f = build_findings(con)
    assert set(f) == {"generated_at", "window", "by_line", "by_line_hour", "by_day", "by_day_type", "match_rate",
                      "headway", "caveats", "twice", "credit"}
    datetime.fromisoformat(f["generated_at"])
    assert f["window"] == {"from": "2026-12-05", "to": "2026-12-10"}
    for key, keys in ROW_KEYS.items():
        assert isinstance(f[key], list), key
        for r in f[key]:
            assert set(r) == keys, key
    weekly = weekly_ghost_rate_sql(con)
    assert {r["route_id"]: r["ghost_rate"] for r in f["by_line"]} == weekly
    g = next(r for r in f["by_line"] if r["route_id"] == "G")
    assert (g["scheduled"], g["observed"], g["ghosts"], g["excluded"], g["extra"]) == (9, 7, 2, 1, 0)
    assert f["twice"] == {"sql": weekly, "mql": None}
    assert {r["day_type"] for r in f["by_day_type"]} <= {"weekday", "saturday", "sunday"}
    assert {r["service_date"] for r in f["by_day"]} == {"2026-12-05", "2026-12-06"}
    assert any(r["route_id"] == "Y" for r in f["caveats"])
    assert f["credit"] == CREDIT == "Data provided by Chicago Transit Authority"
    path = tmp_path / "app" / "findings.json"
    write_findings(path, con=con)
    assert json.loads(path.read_text())["by_line"] == f["by_line"]


def test_headway_ratio(tmp_path):
    """Jackson (Red, 30109) is scheduled every 10 minutes from 10:00 to 10:30. Trains are first seen heading to it at
    09:59, 10:09 and 10:29 (the 10:20 train never shows): gaps of 10 and 20 minutes against a scheduled 10."""
    gtfs = tmp_path / "gtfs"
    gtfs.mkdir()
    (gtfs / "calendar.txt").write_text(
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "SA,0,0,0,0,0,1,0,20261205,20261205\n")
    (gtfs / "calendar_dates.txt").write_text("service_id,date,exception_type\nSA,20261226,2\n")
    trips = ["T1", "T2", "T3", "T4"]
    (gtfs / "trips.txt").write_text(
        "route_id,service_id,trip_id,direction_id\n" + "".join(f"Red,SA,{t},1\n" for t in trips))
    (gtfs / "stop_times.txt").write_text(
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        + "".join(f"{t},09:5{i}:00,09:5{i}:00,30107,1\n{t},10:{i}0:00,10:{i}0:00,30109,2\n"
                  for i, t in enumerate(trips)))
    polls = [row(t, "bus", "22", "8001", "BUS") for t in range(ct(2026, 12, 5, 9), ct(2026, 12, 5, 12) + 1, 30)]
    rail = [
        row(ct(2026, 12, 5, 9, 58), "rail", "Red", "801", "T1", 1, "10:00:00") | {"stop_id": "30107"},
        row(ct(2026, 12, 5, 9, 59), "rail", "Red", "801", "T1", 1, "10:00:00") | {"stop_id": "30109"},
        row(ct(2026, 12, 5, 10, 9), "rail", "Red", "802", "T2", 1, "10:10:00") | {"stop_id": "30109"},
        row(ct(2026, 12, 5, 10, 9) + 30, "rail", "Red", "802", "T2", 1, "10:10:00") | {"stop_id": "30109"},
        row(ct(2026, 12, 5, 10, 29), "rail", "Red", "804", "T4", 1, "10:30:00") | {"stop_id": "30109"},
    ]
    (tmp_path / "pos").mkdir()
    pq.write_table(pa.Table.from_pylist(polls + rail, schema=POSITIONS_SCHEMA), tmp_path / "pos" / "a.parquet")
    con = connect(gtfs_dir=gtfs, positions_globs=[str(tmp_path / "pos" / "*.parquet")])
    got = con.execute("SELECT obs_gap, sched_gap, ratio FROM headway_gaps ORDER BY arrival_ts").fetchall()
    assert got == [(600, 600, 1.0), (1200, 600, 2.0)]
    headway = build_findings(con)["headway"]
    assert headway == [{"route_id": "Red", "p50_ratio": 1.5, "p90_ratio": 1.9}]
