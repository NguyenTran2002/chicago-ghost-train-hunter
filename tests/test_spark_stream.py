"""The Spark Structured Streaming job (ghost.spark_stream) against tiny hand-made Parquet parts.

Skipped unless the `spark` extra is installed (`uv run --extra spark pytest tests/test_spark_stream.py`).
The parts are replayed one file per micro-batch, so a trip seen in part 1 and again in part 2 checks that the
streaming state keeps the FIRST sighting across batches, as sql/observed_trips.sql does.
"""
from pathlib import Path

import pytest

pytest.importorskip("pyspark")

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from ghost import spark_stream  # noqa: E402
from ghost.duck import connect  # noqa: E402
from ghost.feed import POSITIONS_SCHEMA  # noqa: E402

GTFS = Path(__file__).parent / "fixtures" / "gtfs"


def row(fetch_ts, route_id, vehicle_id, trip_id, start_date, mode="rail"):
    return {"fetch_ts": fetch_ts, "feed_ts": fetch_ts, "mode": mode, "route_id": route_id, "vehicle_id": vehicle_id,
            "label": None, "trip_id": trip_id, "start_date": start_date, "start_time": "08:00:00",
            "direction_id": 1, "lat": 41.9, "lon": -87.6, "bearing": 90.0, "vehicle_ts": fetch_ts, "stop_id": None}


PART_1 = [
    row(1000, "Red", "800", "T1", "20261205"),          # first sighting of T1: Red
    row(1000, "Blue", "591", "T2", "20261205"),         # tie on fetch_ts with the next row ...
    row(1000, "G", "1000", "T2", "20261205"),           # ... '1000' < '591' as strings: G wins
    row(1000, "22", "1234", "B1", "20261205", "bus"),   # bus: dropped
    row(1000, "Red", "801", "", "20261205"),            # empty trip_id: dropped
    row(1000, "Red", "802", None, "20261205"),          # null trip_id: dropped
    row(1000, "Blue", "803", "T9", "notadate"),         # bad start_date: dropped
    row(1000, "Xyz", "804", "T8", "20261205"),          # not a rail route: dropped
]
PART_2 = [
    row(1030, "Brn", "800", "T1", "20261205"),          # T1 again, later, on another route: Red still wins
    row(1030, "Blue", "805", "T3", "20261206"),         # a second service date
]
PART_3 = [
    row(1060, "Blue", "806", "T4", "20261206"),
    row(1060, "Blue", "805", "T3", "20261206"),         # T3 again: still one trip
]
EXPECTED = {("2026-12-05", "Red"): 1, ("2026-12-05", "G"): 1, ("2026-12-06", "Blue"): 2}


@pytest.fixture(scope="module")
def spark():
    session = spark_stream.build_spark()
    yield session
    session.stop()


@pytest.fixture
def parts(tmp_path):
    src = tmp_path / "positions"
    src.mkdir()
    for i, rows in enumerate([PART_1, PART_2, PART_3], start=1):
        pq.write_table(pa.Table.from_pylist(rows, schema=POSITIONS_SCHEMA), src / f"part-{i}.parquet")
    return src


def read_counts(out_dir: Path) -> dict[tuple[str, str], int]:
    table = pq.read_table(out_dir)
    return {(str(d), r): n for d, r, n in zip(table["service_date"].to_pylist(), table["route_id"].to_pylist(),
                                               table["observed_trips"].to_pylist())}


def test_schema_matches_positions_schema(spark):
    assert spark_stream.spark_schema().fieldNames() == POSITIONS_SCHEMA.names


def test_first_sighting_per_trip(spark, parts, tmp_path):
    rows = (spark_stream.observed_trips_stream(spark, str(parts), 1)
            .writeStream.format("memory").queryName("trips_test").outputMode("complete")
            .trigger(availableNow=True).start())
    rows.awaitTermination()
    got = {(str(r.service_date), r.trip_id): (r.route_id, r.first_seen)
           for r in spark.sql("SELECT * FROM trips_test").collect()}
    assert got == {("2026-12-05", "T1"): ("Red", 1000), ("2026-12-05", "T2"): ("G", 1000),
                   ("2026-12-06", "T3"): ("Blue", 1030), ("2026-12-06", "T4"): ("Blue", 1060)}


def test_run_once_counts_per_line(spark, parts, tmp_path):
    out = tmp_path / "spark" / "observed_by_line"
    spark_stream.run(str(parts), once=True, out_dir=out)
    assert read_counts(out) == EXPECTED
    # a rerun replays from scratch (the checkpoint is cleared) and gives the same answer
    spark_stream.run(str(parts), once=True, out_dir=out)
    assert read_counts(out) == EXPECTED


def test_matches_duckdb(spark, parts, tmp_path):
    out = tmp_path / "spark" / "observed_by_line"
    spark_stream.run(str(parts), once=True, out_dir=out)
    globs = [str(parts / "*.parquet")]
    duck = connect(gtfs_dir=GTFS, positions_globs=globs).execute(
        "SELECT CAST(service_date AS VARCHAR), route_id, count(*) FROM observed_trips GROUP BY ALL").fetchall()
    assert {(d, r): n for d, r, n in duck} == EXPECTED
    assert spark_stream.check(out, start="2026-12-05", end="2026-12-06", positions_globs=globs, gtfs_dir=GTFS)
