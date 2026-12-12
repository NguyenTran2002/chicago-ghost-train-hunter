"""Spark Structured Streaming over the collector's Parquet parts: observed trips per line per service day.

The collector writes each 30-second poll as a Parquet part under `data/live/positions/<service-date>/`; a week of
the same rows sits in `data/archive/<date>.parquet`. This job reads those files as a file-stream source, so each
micro-batch picks up only the files that arrived since the last one, and keeps a running aggregate in Spark's
state store.

It is the streaming twin of `sql/observed_trips.sql` (DuckDB):
- the same filter as DuckDB's `positions` view: `mode = 'rail'`, `route_id` in `ghost.config.RAIL_ROUTES`;
- the same `observed_trips` rules: `trip_id` not null and not empty, `start_date` parses as `yyyyMMdd` (the
  service date), one row per (service date, trip_id);
- the same first sighting: `min_by(route_id, struct(fetch_ts, vehicle_id, route_id, direction_id, start_time))`
  is the row the SQL numbers 1 (`ORDER BY fetch_ts, vehicle_id, route_id, direction_id, start_time`; vehicle_id
  is a string, so '1000' < '591'), and `min(fetch_ts)` is `first_seen`.

Each micro-batch (output mode `complete`) rolls the whole aggregate up to (service_date, route_id, observed_trips)
and overwrites `data/spark/observed_by_line/` as Parquet. `--check` compares that with DuckDB on the same files.

Run (needs the `spark` extra and Java 17+):
    uv run --extra spark python -m ghost.spark_stream --source archive --once   # replay the archive, a day per batch
    uv run --extra spark python -m ghost.spark_stream --source archive --check  # replay, then compare with DuckDB
    uv run --extra spark python -m ghost.spark_stream --source live             # follow new parts every 30 s (Ctrl-C)
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

import pyarrow as pa
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from ghost.config import DATA_DIR, RAIL_ROUTES
from ghost.feed import POSITIONS_SCHEMA

OUT_DIR = DATA_DIR / "spark" / "observed_by_line"
# source name -> (path Spark watches, maxFilesPerTrigger, the same files as DuckDB globs)
SOURCES = {
    "archive": (str(DATA_DIR / "archive"), 1, [str(DATA_DIR / "archive" / "*.parquet")]),
    "live": (str(DATA_DIR / "live" / "positions" / "*"), 50, [str(DATA_DIR / "live" / "positions" / "*" / "*.parquet")]),
}
_SPARK_TYPES = {pa.int64(): T.LongType(), pa.int8(): T.ByteType(), pa.string(): T.StringType(),
                pa.float64(): T.DoubleType(), pa.float32(): T.FloatType()}


def build_spark() -> SparkSession:
    """A local SparkSession: all cores, no UI, 4 shuffle partitions, UTC."""
    spark = (SparkSession.builder.master("local[*]").appName("ghost-spark-stream")
             .config("spark.ui.enabled", "false")
             .config("spark.sql.shuffle.partitions", "4")
             .config("spark.sql.session.timeZone", "UTC")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    return spark


def spark_schema() -> T.StructType:
    """POSITIONS_SCHEMA as a Spark StructType (a file-stream source needs an explicit schema)."""
    return T.StructType([T.StructField(f.name, _SPARK_TYPES[f.type], True) for f in POSITIONS_SCHEMA])


def observed_trips_stream(spark: SparkSession, path: str, max_files_per_trigger: int) -> DataFrame:
    """A streaming DataFrame of observed trips: service_date, trip_id, route_id (first sighting), first_seen."""
    raw = spark.readStream.schema(spark_schema()).option("maxFilesPerTrigger", max_files_per_trigger).parquet(path)
    service_date = F.try_to_date(F.col("start_date"), "yyyyMMdd")
    rows = (raw.where((F.col("mode") == "rail") & F.col("route_id").isin(sorted(RAIL_ROUTES)))
            .where(F.col("trip_id").isNotNull() & (F.col("trip_id") != ""))
            .withColumn("service_date", service_date)
            .where(F.col("service_date").isNotNull()))
    # struct ordering puts a null field first where DuckDB's ORDER BY puts it last; rail rows always carry these
    # fields, and the trip-level check over the whole archive is exact.
    first = F.struct("fetch_ts", "vehicle_id", "route_id", "direction_id", "start_time")
    return (rows.groupBy("service_date", "trip_id")
            .agg(F.min_by("route_id", first).alias("route_id"), F.min("fetch_ts").alias("first_seen")))


def _resolve(source: str) -> tuple[str, int, list[str]]:
    """A named source, or any directory of Parquet parts (one file per micro-batch, used by the tests)."""
    if source in SOURCES:
        return SOURCES[source]
    return source, 1, [str(Path(source) / "*.parquet")]


def run(source: str = "archive", *, once: bool = True, out_dir: Path | str = OUT_DIR) -> None:
    """Start the streaming query. once=True: process every file there now, then stop (the checkpoint is cleared
    first, so a rerun replays from scratch). once=False: poll for new files every 30 s until Ctrl-C."""
    path, max_files, _ = _resolve(source)
    out_dir = Path(out_dir)
    checkpoint = out_dir.parent / "_checkpoints" / (source if source in SOURCES else "custom")
    if once and checkpoint.exists():
        shutil.rmtree(checkpoint)
    spark = build_spark()
    started = time.monotonic()

    def write_batch(batch: DataFrame, batch_id: int) -> None:
        by_line = (batch.groupBy("service_date", "route_id").agg(F.count("*").alias("observed_trips"))
                   .orderBy("service_date", "route_id"))
        rows = by_line.collect()  # small: one row per (date, line)
        by_line.write.mode("overwrite").parquet(str(out_dir))
        trips = sum(r.observed_trips for r in rows)
        print(f"batch {batch_id}: {len(rows)} (date, line) cells, {trips} trips so far "
              f"({time.monotonic() - started:.0f} s)", flush=True)

    writer = (observed_trips_stream(spark, path, max_files).writeStream.outputMode("complete")
              .foreachBatch(write_batch).option("checkpointLocation", str(checkpoint)))
    writer = writer.trigger(availableNow=True) if once else writer.trigger(processingTime="30 seconds")
    query = writer.start()
    try:
        query.awaitTermination()
    except KeyboardInterrupt:
        query.stop()


def check(out_dir: Path | str = OUT_DIR, start: str = "2026-12-05", end: str = "2026-12-10", *,
          positions_globs: list[str] | None = None, gtfs_dir: Path | None = None) -> bool:
    """Compare Spark's per-(date, line) counts with DuckDB's observed_trips on the same files. Prints a table per
    line (summed over start..end) and returns True only if every (date, line) count is equal."""
    from ghost.duck import connect  # DuckDB path, imported here so the streaming job does not need it

    globs = positions_globs if positions_globs is not None else SOURCES["archive"][2]
    con = connect(gtfs_dir=gtfs_dir, positions_globs=globs)
    window = [start, end]
    duck = con.execute(
        "SELECT CAST(service_date AS VARCHAR), route_id, count(*) FROM observed_trips "
        "WHERE service_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) GROUP BY ALL", window).fetchall()
    spark = con.execute(
        "SELECT CAST(service_date AS VARCHAR), route_id, CAST(observed_trips AS BIGINT) "
        "FROM read_parquet(?) WHERE service_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        [str(Path(out_dir) / "*.parquet"), *window]).fetchall()
    duck_cells = {(d, r): n for d, r, n in duck}
    spark_cells = {(d, r): n for d, r, n in spark}
    cells = sorted(set(duck_cells) | set(spark_cells))
    differ = [c for c in cells if duck_cells.get(c, 0) != spark_cells.get(c, 0)]

    print(f"observed trips per line, {start}..{end}")
    print(f"{'line':<6} {'Spark':>8} {'DuckDB':>8}  match")
    for line in sorted({r for _, r in cells}):
        s = sum(n for (_, r), n in spark_cells.items() if r == line)
        d = sum(n for (_, r), n in duck_cells.items() if r == line)
        ok = not any(c[1] == line for c in differ)
        print(f"{line:<6} {s:>8} {d:>8}  {'yes' if ok else 'NO'}")
    print(f"total  {sum(spark_cells.values()):>8} {sum(duck_cells.values()):>8}")
    print(f"{len(cells)} (date, line) cells compared, {len(differ)} differ")
    for d, r in differ:
        print(f"  differs: {d} {r}: Spark {spark_cells.get((d, r), 0)}, DuckDB {duck_cells.get((d, r), 0)}")
    return bool(cells) and not differ


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", choices=sorted(SOURCES), default="archive")
    parser.add_argument("--once", action="store_true", help="process what is there now, then stop")
    parser.add_argument("--check", action="store_true", help="implies --once; compare with DuckDB, exit 1 on a mismatch")
    parser.add_argument("--start", help="first service date the check compares (default: 2026-12-05 archive, 2026-12-11 live)")
    parser.add_argument("--end", help="last service date the check compares (default: 2026-12-10 archive, 2026-12-11 live)")
    args = parser.parse_args(argv)
    default = ("2026-12-05", "2026-12-10") if args.source == "archive" else ("2026-12-11", "2026-12-11")
    run(args.source, once=args.once or args.check)
    if args.check:
        ok = check(start=args.start or default[0], end=args.end or default[1], positions_globs=SOURCES[args.source][2])
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
