"""The plain-Python schedule (MQL path) against the DuckDB `scheduled_trips` view on the shared GTFS fixture."""
from datetime import date, datetime
from pathlib import Path

from ghost.config import CHICAGO
from ghost.duck import connect
from ghost.gtfs_py import scheduled_trips_py

GTFS = Path(__file__).parent / "fixtures" / "gtfs"
FIELDS = ["service_date", "trip_id", "route_id", "direction_id", "sched_start_ts", "sched_end_ts", "start_hour",
          "day_type"]


def ct(y, mo, d, h, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=CHICAGO).timestamp())


def test_scheduled_trips_py_matches_sql_on_fixture():
    con = connect(gtfs_dir=GTFS, positions_globs=[])
    for day in range(1, 32):  # the whole fixture calendar (12-01..12-31), weekday/Saturday/Sunday and both exceptions
        sd = f"2026-12-{day:02d}"
        sql = con.execute(
            f"SELECT {', '.join(FIELDS)} FROM scheduled_trips WHERE service_date = CAST(? AS DATE) ORDER BY trip_id",
            [sd],
        ).fetchall()
        sql = [(r[0].isoformat(), *r[1:]) for r in sql]
        py = [tuple(t[f] for f in FIELDS) for t in sorted(scheduled_trips_py(GTFS, sd), key=lambda t: t["trip_id"])]
        assert py == sql, sd
    assert {t["trip_id"] for t in scheduled_trips_py(GTFS, "2026-12-07")} == {"X_ADDED"}
    assert {t["trip_id"] for t in scheduled_trips_py(GTFS, "2026-12-08")} == {"W_DAY"}


def test_after_midnight_py():
    owl = [t for t in scheduled_trips_py(GTFS, "2026-12-05") if t["trip_id"] == "S_OWL"]
    assert owl == [{
        "service_date": "2026-12-05", "trip_id": "S_OWL", "route_id": "Red", "direction_id": 0,
        "sched_start_ts": ct(2026, 12, 6, 0, 30), "sched_end_ts": ct(2026, 12, 6, 1, 10), "start_hour": 0,
        "day_type": "saturday",
    }]
    assert date.fromisoformat(owl[0]["service_date"]) == date(2026, 12, 5)
