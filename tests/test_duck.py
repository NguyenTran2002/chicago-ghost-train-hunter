"""The DuckDB ghost core (SQL path) against tiny hand-made fixtures.

The fixture GTFS (tests/fixtures/gtfs/) schedules, on Saturday 2026-12-05: Red trips S_SEEN, S_GHOST, S_GAP (inside a
10-minute poll gap), S_OWL (24:30-25:10), Blue S_LATE (seen 40 minutes after its end) and ten Green trips G01..G10
(G01 overlaps the gap, G02 and G03 are never seen), each alone in its hour cell (service date, line, direction, start
hour), and on Sunday 12-06 one Pink trip SU_OWL (00:20-00:50, never seen). A weekday trip W_DAY is removed on Monday 12-07 by a type-2 exception and X_ADDED is added that day by a type-1
exception. Positions are generated here: a bus heartbeat every 30 s from 09:00 on 12-05 to 02:00 on 12-06 (bus rows
prove the feed was up; they are not rail positions), with no polls from 12:10 to 12:20, plus one rail row per
observed trip, carrying the trip's scheduled start as the realtime start_time (as the CTA feed does).
"""
from datetime import date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import ghost.duck

from ghost.config import CHICAGO
from ghost.duck import connect, weekly_ghost_rate_sql
from ghost.feed import POSITIONS_SCHEMA

GTFS = Path(__file__).parent / "fixtures" / "gtfs"


def ct(y, mo, d, h, mi=0) -> int:
    return int(datetime(y, mo, d, h, mi, tzinfo=CHICAGO).timestamp())


HEARTBEAT_START = ct(2026, 12, 5, 9)
HEARTBEAT_END = ct(2026, 12, 6, 2)
GAP = (ct(2026, 12, 5, 12, 10), ct(2026, 12, 5, 12, 20))  # last poll before, first poll after

# (trip_id, route_id, direction_id, realtime start_time, seen at): one rail row each, start_date 20261205
SEEN = [
    ("S_SEEN", "Red", 1, "10:00:00", ct(2026, 12, 5, 10, 5)),
    ("S_LATE", "Blue", 0, "13:00:00", ct(2026, 12, 5, 14, 10)),
    ("S_OWL", "Red", 0, "24:30:00", ct(2026, 12, 6, 0, 40)),
] + [
    (f"G{i:02d}", "G", 0 if i <= 5 else 1, f"{14 + i}:00:00", ct(2026, 12, 5, 14 + i, 10) if i < 10 else ct(2026, 12, 6, 0, 10))
    for i in range(4, 11)
]
# a train whose trip_id is not in trips.txt, in the same cell as the never-seen S_GHOST (Red, direction 0, 11:00)
UNMATCHED = ("96", "Red", 0, "11:00:00", ct(2026, 12, 5, 11, 30))


def row(fetch_ts, mode, route_id, vehicle_id, trip_id, direction_id=0, start_time=None, start_date="20261205"):
    return {
        "fetch_ts": fetch_ts, "feed_ts": fetch_ts - 3, "mode": mode, "route_id": route_id,
        "vehicle_id": vehicle_id, "label": None, "trip_id": trip_id, "start_date": start_date,
        "start_time": start_time, "direction_id": direction_id, "lat": 41.88, "lon": -87.63, "bearing": None,
        "vehicle_ts": fetch_ts - 5, "stop_id": None,
    }


def write_positions(root: Path, extra: tuple = ()) -> list[str]:
    """An 'archive' day file (heartbeat + the 12-05 rail rows) and a 'live' part (the after-midnight rows).
    `extra` adds rail trains, same tuple shape as SEEN."""
    heartbeat = [
        row(t, "bus", "22", "8001", "BUS-TRIP")
        for t in range(HEARTBEAT_START, HEARTBEAT_END + 1, 30)
        if not GAP[0] < t < GAP[1]
    ]
    rail = [row(t, "rail", r, f"9{i:02d}", trip, d, st) for i, (trip, r, d, st, t) in enumerate(SEEN + list(extra))]
    midnight = ct(2026, 12, 6, 0)
    archive = [x for x in heartbeat + rail if x["fetch_ts"] < midnight]
    live = [x for x in heartbeat + rail if x["fetch_ts"] >= midnight]
    (root / "archive").mkdir(parents=True)
    (root / "live" / "2026-12-06").mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(archive, schema=POSITIONS_SCHEMA), root / "archive" / "2026-12-05.parquet")
    pq.write_table(pa.Table.from_pylist(live, schema=POSITIONS_SCHEMA), root / "live" / "2026-12-06" / "part-1.parquet")
    return [
        str(root / "archive" / "*.parquet"),
        str(root / "live" / "*" / "*.parquet"),
        str(root / "empty" / "*.parquet"),  # a glob with no files must be tolerated
    ]


@pytest.fixture
def con(tmp_path):
    return connect(gtfs_dir=GTFS, positions_globs=write_positions(tmp_path))


def status_of(con, trip_id) -> str:
    return con.execute("SELECT status FROM trip_status WHERE trip_id = ?", [trip_id]).fetchone()[0]


def cell(con, route_id, direction_id, start_hour, service_date="2026-12-05"):
    """(scheduled, ran, ghosts, extra, excluded) of one hour cell, or None if the cell is not in hour_cells."""
    return con.execute(
        "SELECT scheduled, ran, ghosts, extra, excluded FROM hour_cells "
        "WHERE service_date = CAST(? AS DATE) AND route_id = ? AND direction_id = ? AND start_hour = ?",
        [service_date, route_id, direction_id, start_hour],
    ).fetchone()


def test_calendar_dates_remove_and_add(con):
    on_1207 = {r[0] for r in con.execute(
        "SELECT trip_id FROM scheduled_trips WHERE service_date = DATE '2026-12-07'").fetchall()}
    on_1208 = {r[0] for r in con.execute(
        "SELECT trip_id FROM scheduled_trips WHERE service_date = DATE '2026-12-08'").fetchall()}
    assert on_1207 == {"X_ADDED"}  # W_DAY removed by the type-2 exception, X_ADDED added by type 1
    assert on_1208 == {"W_DAY"}
    # bus trips never enter the rail schedule
    assert con.execute("SELECT count(*) FROM scheduled_trips WHERE trip_id = 'BUS1'").fetchone()[0] == 0


def test_after_midnight_trip_stays_on_service_date(con):
    # the fixture calendar runs all month: pick the instance that runs in the night of 12-05 to 12-06
    got = con.execute(
        "SELECT service_date, sched_start_ts, sched_end_ts, day_type FROM scheduled_trips "
        "WHERE trip_id = 'S_OWL' AND sched_start_ts BETWEEN ? AND ?",
        [ct(2026, 12, 6, 0), ct(2026, 12, 6, 12)],
    ).fetchall()
    assert got == [(date(2026, 12, 5), ct(2026, 12, 6, 0, 30), ct(2026, 12, 6, 1, 10), "saturday")]


def test_ghost_observed_excluded(con):
    assert con.execute("SELECT start_ts, end_ts FROM outage_windows").fetchall() == [GAP]
    assert cell(con, "Red", 1, 10) == (1, 1, 0, 0, False)  # S_SEEN ran
    assert cell(con, "Red", 0, 11) == (1, 0, 1, 0, False)  # S_GHOST never seen: a ghost
    assert cell(con, "Red", 1, 12) == (1, 0, 1, 0, True)   # S_GAP inside the gap: the cell is excluded...
    red = con.execute("SELECT ghosts, excluded FROM ghost_rates WHERE grain = 'line' AND route_id = 'Red'").fetchone()
    assert red == (1, 1)  # ...so its shortfall never counts as a ghost
    # the per-trip diagnostic agrees
    assert (status_of(con, "S_SEEN"), status_of(con, "S_GHOST"), status_of(con, "S_GAP")) == (
        "observed", "ghost", "excluded")


def test_late_trip_is_observed(con):
    assert cell(con, "Blue", 0, 13) == (1, 1, 0, 0, False)  # placed by its start_time, though seen after its end
    assert status_of(con, "S_LATE") == "observed"


def test_unmatched_realtime_trip_counts_as_ran_in_its_cell(tmp_path):
    base = connect(gtfs_dir=GTFS, positions_globs=write_positions(tmp_path / "a"))
    extra = connect(gtfs_dir=GTFS, positions_globs=write_positions(tmp_path / "b", extra=(UNMATCHED,)))
    assert cell(base, "Red", 0, 11) == (1, 0, 1, 0, False)
    assert cell(extra, "Red", 0, 11) == (1, 1, 0, 0, False)  # the mislabelled train cancels S_GHOST's ghost
    others = ("SELECT * FROM hour_cells WHERE NOT (service_date = DATE '2026-12-05' AND route_id = 'Red' "
              "AND direction_id = 0 AND start_hour = 11) ORDER BY ALL")
    assert extra.execute(others).fetchall() == base.execute(others).fetchall()  # and changes no other cell
    got = extra.execute(
        "SELECT observed_ids, matched_ids FROM match_rate WHERE service_date = DATE '2026-12-05' AND route_id = 'Red'"
    ).fetchone()
    assert got == (3, 2)  # S_SEEN and S_OWL (seen after midnight, start_date 12-05) match; '96' does not


def test_extra_trains_do_not_offset_other_cells(tmp_path):
    trains = (
        ("X1", "G", 0, "16:10:00", ct(2026, 12, 5, 16, 15)),  # two trains in G02's 16:00 cell (1 scheduled)
        ("X2", "G", 0, "16:40:00", ct(2026, 12, 5, 16, 45)),
        ("X3", "G", 0, "15:00:00", ct(2026, 12, 5, 15, 5)),   # a train in an hour with nothing scheduled
    )
    con = connect(gtfs_dir=GTFS, positions_globs=write_positions(tmp_path, extra=trains))
    assert cell(con, "G", 0, 16) == (1, 2, 0, 1, False)
    assert cell(con, "G", 0, 17) == (1, 0, 1, 0, False)  # G03's ghost in the next hour stays
    assert cell(con, "G", 0, 15) is None  # cells with trains but nothing scheduled are dropped
    got = con.execute(
        "SELECT scheduled, observed, ghosts, excluded, extra FROM ghost_rates WHERE grain = 'line' AND route_id = 'G'"
    ).fetchone()
    assert got == (9, 8, 1, 1, 1)


def test_ghost_rate_formula(con):
    got = con.execute(
        "SELECT scheduled, observed, ghosts, excluded, extra, ghost_rate FROM ghost_rates "
        "WHERE grain = 'line' AND route_id = 'G'"
    ).fetchone()
    # 10 scheduled; 1 excluded cell of 1 trip (G01, in the gap); 2 short (G02, G03) -> 2 / 9
    assert got[:5] == (9, 7, 2, 1, 0)
    assert got[5] == pytest.approx(2 / 9)
    assert weekly_ghost_rate_sql(con, "2026-12-05", "2026-12-05")["G"] == round(2 / 9, 6)


def test_trip_id_counted_once_at_first_sighting(tmp_path):
    # S_SEEN is first seen on Red (direction 1, 10:00) at 10:05; a later row from another vehicle repeats the same id
    # on G (direction 0, 16:00), the cell of the never-seen G02. The id counts only where it was first seen.
    repeat = (("S_SEEN", "G", 0, "16:00:00", ct(2026, 12, 5, 16, 20)),)
    con = connect(gtfs_dir=GTFS, positions_globs=write_positions(tmp_path, extra=repeat))
    assert cell(con, "Red", 1, 10) == (1, 1, 0, 0, False)
    assert cell(con, "G", 0, 16) == (1, 0, 1, 0, False)  # G02 is still a ghost
    got = con.execute(
        "SELECT route_id, direction_id, start_time FROM observed_trips WHERE trip_id = 'S_SEEN'").fetchall()
    assert got == [("Red", 1, "10:00:00")]


def test_line_grain_equals_weekly_function(con, tmp_path, monkeypatch):
    def line_grain(c):
        rows = c.execute("SELECT route_id, ghost_rate FROM ghost_rates WHERE grain = 'line' ORDER BY route_id").fetchall()
        return {route: round(rate, 6) for route, rate in rows if rate is not None}

    # default window (12-05..12-10): SU_OWL's Sunday ghost is inside it
    assert line_grain(con) == weekly_ghost_rate_sql(con)
    assert weekly_ghost_rate_sql(con)["Pink"] == 1.0
    # a window that ends on 12-05 leaves out the scheduled, non-excluded Sunday trip: ghost_rates must follow
    monkeypatch.setattr(ghost.duck, "ANALYSIS_END", "2026-12-05")
    narrow = connect(gtfs_dir=GTFS, positions_globs=write_positions(tmp_path / "narrow"))
    assert line_grain(narrow) == weekly_ghost_rate_sql(narrow, "2026-12-05", "2026-12-05")
    assert "Pink" not in line_grain(narrow)
    assert narrow.execute("SELECT count(*) FROM hour_cells WHERE route_id = 'Pink'").fetchone()[0] == 1  # unfiltered


def test_sunday_trips_scheduled(con):
    got = con.execute(
        "SELECT service_date, day_type, sched_start_ts FROM scheduled_trips WHERE trip_id = 'SU_OWL' "
        "AND service_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-12'"
    ).fetchall()
    assert got == [(date(2026, 12, 6), "sunday", ct(2026, 12, 6, 0, 20))]


def test_thin_poll_excludes_cell(tmp_path):
    """20 G trips run 10:00-11:00 and one runs 14:00-14:30. Polls every 30 s from 09:00 to 16:00 carry 12 rail
    vehicles, except a thin poll at 10:30 (3 vehicles, 20 trips running: an outage) and one at 14:15 (3 vehicles,
    1 trip running: not an outage)."""
    gtfs = tmp_path / "gtfs"
    gtfs.mkdir()
    (gtfs / "calendar.txt").write_text(
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "SA,0,0,0,0,0,1,0,20261205,20261205\n")
    (gtfs / "calendar_dates.txt").write_text("service_id,date,exception_type\nSA,20261226,2\n")
    trips = [f"T{i:02d}" for i in range(20)] + ["U1"]
    (gtfs / "trips.txt").write_text(
        "route_id,service_id,trip_id,direction_id\n" + "".join(f"G,SA,{t},0\n" for t in trips))
    times = {t: ("10:00:00", "11:00:00") for t in trips[:20]} | {"U1": ("14:00:00", "14:30:00")}
    (gtfs / "stop_times.txt").write_text(
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        + "".join(f"{t},{a},{a},1,1\n{t},{b},{b},2,2\n" for t, (a, b) in times.items()))
    thin = {ct(2026, 12, 5, 10, 30), ct(2026, 12, 5, 14, 15)}
    rows = [
        row(t, "rail", "Red", f"8{v:02d}", f"RUN{v}", 1, "09:00:00")
        for t in range(ct(2026, 12, 5, 9), ct(2026, 12, 5, 16) + 1, 30)
        for v in range(3 if t in thin else 12)
    ]
    (tmp_path / "pos").mkdir()
    pq.write_table(pa.Table.from_pylist(rows, schema=POSITIONS_SCHEMA), tmp_path / "pos" / "2026-12-05.parquet")
    con = connect(gtfs_dir=gtfs, positions_globs=[str(tmp_path / "pos" / "*.parquet")])
    t = ct(2026, 12, 5, 10, 30)
    assert con.execute("SELECT start_ts, end_ts FROM outage_windows").fetchall() == [(t - 30, t + 30)]
    assert cell(con, "G", 0, 10) == (20, 0, 20, 0, True)   # the cell is excluded, its 20 shortfalls are no ghosts
    assert cell(con, "G", 0, 14) == (1, 0, 1, 0, False)    # the thin poll with 1 trip running excludes nothing
