"""The ghost core, SQL path: DuckDB views over the raw Parquet positions and the GTFS text files.

`connect()` registers the raw sources here (they carry local paths) and then the logic, one view per file in
`sql/`, in dependency order. Every view is lazy: a query re-reads the files, so new live parts are picked up
(a glob that had no files at connect time is left out until the next connect).
"""
import glob
from pathlib import Path

import duckdb
import pyarrow as pa

from ghost.config import ANALYSIS_END, ANALYSIS_START, DATA_DIR, RAIL_ROUTES
from ghost.feed import POSITIONS_SCHEMA

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"
DEFAULT_GLOBS = [
    str(DATA_DIR / "archive" / "*.parquet"),
    str(DATA_DIR / "live" / "positions" / "*" / "*.parquet"),
]
# Dependency order: each view reads only the sources and the views before it.
VIEWS = ["polls", "scheduled_trips", "observed_trips", "outage_windows", "trip_status", "hour_cells", "ghost_rates",
         "match_rate", "headway_gaps"]
GTFS_FILES = ["trips", "stop_times", "calendar", "calendar_dates"]
_DUCK_TYPES = {pa.int64(): "BIGINT", pa.int8(): "TINYINT", pa.string(): "VARCHAR", pa.float64(): "DOUBLE",
               pa.float32(): "FLOAT"}


def _lit(value: str) -> str:
    """A SQL string literal. DuckDB cannot bind parameters inside CREATE VIEW, so paths are quoted instead."""
    return "'" + str(value).replace("'", "''") + "'"


def _raw_positions_sql(globs: list[str]) -> str:
    present = [g for g in globs if glob.glob(g)]  # DuckDB errors on a glob that matches nothing
    if present:
        files = ", ".join(_lit(g) for g in present)
        cols = ", ".join(f"CAST({f.name} AS {_DUCK_TYPES[f.type]}) AS {f.name}" for f in POSITIONS_SCHEMA)
        return f"SELECT {cols} FROM read_parquet([{files}], union_by_name = true)"
    cols = ", ".join(f"CAST(NULL AS {_DUCK_TYPES[f.type]}) AS {f.name}" for f in POSITIONS_SCHEMA)
    return f"SELECT {cols} WHERE false"


def connect(gtfs_dir: Path | None = None, positions_globs: list[str] | None = None) -> duckdb.DuckDBPyConnection:
    """An in-memory DuckDB connection with the ghost-core views registered."""
    gtfs_dir = Path(gtfs_dir) if gtfs_dir is not None else DATA_DIR / "gtfs"
    globs = list(positions_globs) if positions_globs is not None else DEFAULT_GLOBS
    con = duckdb.connect()
    con.execute("LOAD icu")  # time zones (America/Chicago) for the schedule's epochs
    con.execute("CREATE TABLE rail_routes (route_id VARCHAR)")
    con.executemany("INSERT INTO rail_routes VALUES (?)", [[r] for r in sorted(RAIL_ROUTES)])
    # the analysis window (one row): ghost_rates covers only these service dates
    con.execute("CREATE TABLE analysis_window (start_date DATE, end_date DATE)")
    con.execute("INSERT INTO analysis_window VALUES (CAST(? AS DATE), CAST(? AS DATE))", [ANALYSIS_START, ANALYSIS_END])
    for name in GTFS_FILES:  # all text: ids stay strings, so they join the realtime trip_id
        path = _lit(gtfs_dir / f"{name}.txt")
        con.execute(f"CREATE VIEW gtfs_{name} AS SELECT * FROM read_csv({path}, header = true, all_varchar = true)")
    # raw_positions: every mode (the archive also holds bus rows; they still prove a poll happened)
    con.execute(f"CREATE VIEW raw_positions AS {_raw_positions_sql(globs)}")
    con.execute(
        "CREATE VIEW positions AS SELECT * FROM raw_positions "
        "WHERE mode = 'rail' AND route_id IN (SELECT route_id FROM rail_routes)"
    )
    for view in VIEWS:
        con.execute(f"CREATE VIEW {view} AS {(SQL_DIR / f'{view}.sql').read_text()}")
    return con


def weekly_ghost_rate_sql(con: duckdb.DuckDBPyConnection, start: str = ANALYSIS_START,
                          end: str = ANALYSIS_END) -> dict[str, float]:
    """Count-based ghost rate per line over service dates start..end (inclusive): sum of ghosts / sum of
    scheduled over the hour cells that are not excluded (see sql/hour_cells.sql), rounded to 6 places in Python
    (so both paths of "ask it twice" round the same way). A line with nothing left after exclusions is left out."""
    rows = con.execute(
        """
        SELECT route_id,
               CAST(sum(ghosts) AS BIGINT) AS ghosts,
               CAST(sum(scheduled) AS BIGINT) AS scheduled
        FROM hour_cells
        WHERE NOT excluded AND service_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
        GROUP BY route_id
        ORDER BY route_id
        """,
        [start, end],
    ).fetchall()
    return {route: round(ghosts / scheduled, 6) for route, ghosts, scheduled in rows if scheduled}
