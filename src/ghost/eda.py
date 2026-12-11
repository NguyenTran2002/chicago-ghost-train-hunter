"""The EDA notebook's queries (`notebooks/eda.ipynb`), each returning a pandas DataFrame.

They read the DuckDB views of `ghost.duck.connect()`. The hand check (`trace_cell`) deliberately does not: it goes back
to the raw GTFS text files and the raw positions, so it checks `hour_cells` rather than repeating it. Analysis only:
pandas is a dev dependency, and nothing in the app imports this module.
"""
import duckdb
import pandas as pd

from ghost.config import DATA_DIR
from ghost.feed import POSITIONS_SCHEMA

WINDOW = "service_date BETWEEN (SELECT start_date FROM analysis_window) AND (SELECT end_date FROM analysis_window)"
CT_DAY = "CAST(timezone('America/Chicago', to_timestamp(fetch_ts)) AS DATE)"
CT_TIME = "strftime(timezone('America/Chicago', to_timestamp({col})), '%m-%d %H:%M:%S')"
PHANTOM = "1000"  # an id the feed uses on all eight lines, with off-schedule start times (see `phantom_vehicle`)


def q(con: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> pd.DataFrame:
    return con.execute(sql, params or []).df()


# -- Data shape ------------------------------------------------------------------------------------------------------

def rows_per_day(con) -> pd.DataFrame:
    """Rows per clock day (Chicago time) and mode, plus rail rows per line and the number of polls."""
    per_line = ", ".join(f"count(*) FILTER (WHERE mode = 'rail' AND route_id = '{r}') AS {r}"
                         for r in ["Red", "Blue", "Brn", "G", "Org", "P", "Pink", "Y"])
    return q(con, f"""
        SELECT {CT_DAY} AS day,
               count(DISTINCT fetch_ts) AS polls,
               count(*) FILTER (WHERE mode = 'bus') AS bus_rows,
               count(*) FILTER (WHERE mode = 'rail') AS rail_rows,
               {per_line}
        FROM raw_positions
        GROUP BY ALL ORDER BY day""")


def schedule_per_day(con) -> pd.DataFrame:
    """Scheduled rail trips per service date (calendar + calendar_dates), by line."""
    return q(con, """
        SELECT service_date, day_type, route_id, count(*) AS trips
        FROM scheduled_trips
        WHERE service_date BETWEEN DATE '2026-12-04' AND DATE '2026-12-11'
        GROUP BY ALL ORDER BY service_date, route_id""")


# -- Poll gaps and outages --------------------------------------------------------------------------------------------

def poll_spacing(con) -> pd.DataFrame:
    """How far apart consecutive polls are (seconds), with how often each spacing occurs."""
    return q(con, """
        WITH p AS (SELECT fetch_ts - lag(fetch_ts) OVER (ORDER BY fetch_ts) AS gap FROM polls)
        SELECT gap AS seconds, count(*) AS n FROM p WHERE gap IS NOT NULL GROUP BY gap ORDER BY gap""")


def outages(con) -> pd.DataFrame:
    """The outage windows, in Chicago time."""
    return q(con, f"""
        SELECT {CT_TIME.format(col='start_ts')} AS starts, {CT_TIME.format(col='end_ts')} AS ends,
               end_ts - start_ts AS seconds,
               timezone('America/Chicago', to_timestamp(start_ts)) AS "start",
               timezone('America/Chicago', to_timestamp(end_ts)) AS "end"
        FROM outage_windows ORDER BY start_ts""")


def exclusions(con) -> pd.DataFrame:
    """Per service date in the window: hour cells and scheduled trips excluded (outages, edge of the polled period)."""
    return q(con, f"""
        SELECT service_date, count(*) AS cells, count(*) FILTER (WHERE excluded) AS excluded_cells,
               sum(scheduled) AS scheduled, coalesce(sum(scheduled) FILTER (WHERE excluded), 0) AS excluded_trips
        FROM hour_cells WHERE {WINDOW}
        GROUP BY ALL ORDER BY service_date""")


def vehicles_per_poll(con) -> pd.DataFrame:
    """Every poll: its time (Chicago) and the rail vehicles that reported something new."""
    return q(con, """
        SELECT timezone('America/Chicago', to_timestamp(fetch_ts)) AS time, rail_vehicles
        FROM polls ORDER BY fetch_ts""")


def vehicles_vs_running(con) -> pd.DataFrame:
    """Rail vehicles per poll, banded by how many scheduled trips were running then: the evidence behind the
    thin-poll rule (fewer than 10 vehicles while 20 or more trips run)."""
    return q(con, """
        WITH r AS (
            SELECT p.fetch_ts, any_value(p.rail_vehicles) AS vehicles, count(s.trip_id) AS running
            FROM polls AS p
            LEFT JOIN scheduled_trips AS s ON p.fetch_ts BETWEEN s.sched_start_ts AND s.sched_end_ts
            GROUP BY p.fetch_ts
        )
        SELECT CASE WHEN running < 20 THEN 'a. under 20' WHEN running < 60 THEN 'b. 20 to 59'
                    WHEN running < 100 THEN 'c. 60 to 99' ELSE 'd. 100 or more' END AS trips_running,
               count(*) AS polls, min(vehicles) AS min_vehicles,
               quantile_disc(vehicles, 0.01) AS p01, median(vehicles) AS median,
               count(*) FILTER (WHERE vehicles < 10) AS polls_under_10
        FROM r GROUP BY ALL ORDER BY trips_running""")


# -- Distributions -----------------------------------------------------------------------------------------------------

def trains_by_hour(con) -> pd.DataFrame:
    """Trains in service at half past each clock hour, averaged over the window's days of each day type: distinct
    rail vehicles with a row in the two minutes before (phantom left out) against scheduled trips running then."""
    return q(con, f"""
        WITH days AS (
            SELECT DISTINCT service_date, day_type FROM scheduled_trips WHERE {WINDOW}
        ),
        hours AS (
            SELECT d.service_date, d.day_type, h.hour,
                   CAST(epoch(timezone('America/Chicago', CAST(d.service_date AS TIMESTAMP))) AS BIGINT)
                       + h.hour * 3600 AS t0
            FROM days AS d, range(24) AS h(hour)
        ),
        seen AS (
            SELECT h.service_date, h.hour, count(DISTINCT p.vehicle_id) AS vehicles
            FROM hours AS h JOIN positions AS p ON p.fetch_ts > h.t0 + 1800 - 120 AND p.fetch_ts <= h.t0 + 1800
            WHERE p.vehicle_id <> '{PHANTOM}'
            GROUP BY ALL
        ),
        running AS (
            SELECT h.service_date, h.hour, count(*) AS scheduled
            FROM hours AS h JOIN scheduled_trips AS s ON h.t0 + 1800 BETWEEN s.sched_start_ts AND s.sched_end_ts
            GROUP BY ALL
        )
        SELECT h.day_type, h.hour, avg(coalesce(s.vehicles, 0)) AS vehicles_seen,
               avg(coalesce(r.scheduled, 0)) AS scheduled_running
        FROM hours AS h
        LEFT JOIN seen AS s USING (service_date, hour)
        LEFT JOIN running AS r USING (service_date, hour)
        GROUP BY ALL ORDER BY h.day_type, h.hour""")


def rows_per_trip(con) -> pd.DataFrame:
    """Rows per realtime trip (start_date, trip_id) in the window, by line (phantom left out)."""
    return q(con, f"""
        SELECT route_id, start_date, trip_id, count(*) AS rows
        FROM (SELECT *, CAST(try_strptime(start_date, '%Y%m%d') AS DATE) AS service_date FROM positions)
        WHERE {WINDOW} AND vehicle_id <> '{PHANTOM}'
        GROUP BY ALL""")


# -- Missing values and outliers ---------------------------------------------------------------------------------------

def missing_values(con) -> pd.DataFrame:
    """Null (or empty) values per column of the rail positions."""
    cols = [f.name for f in POSITIONS_SCHEMA]
    empty = lambda c, t: f" OR {c} = ''" if t == "string" else ""  # noqa: E731
    parts = ", ".join(
        f"count(*) FILTER (WHERE {f.name} IS NULL{empty(f.name, str(f.type))}) AS {f.name}" for f in POSITIONS_SCHEMA)
    wide = q(con, f"SELECT count(*) AS rows, {parts} FROM positions")
    rows = int(wide.loc[0, "rows"])
    out = pd.DataFrame({"column": cols, "missing": [int(wide.loc[0, c]) for c in cols]})
    out["share"] = (out["missing"] / rows).round(4)
    return out


def trips_seen_once(con) -> pd.DataFrame:
    """Realtime trips with a single row, per line."""
    return q(con, """
        WITH t AS (
            SELECT route_id, start_date, trip_id, count(*) AS rows FROM positions
            WHERE vehicle_id <> ? GROUP BY ALL
        )
        SELECT route_id, count(*) AS trips, count(*) FILTER (WHERE rows = 1) AS seen_once,
               round(count(*) FILTER (WHERE rows = 1) / count(*), 4) AS share
        FROM t GROUP BY ALL ORDER BY route_id""", [PHANTOM])


def zero_positions(con) -> pd.DataFrame:
    """Rows placed at latitude 0, longitude 0 ("null island"), per line."""
    return q(con, """
        SELECT route_id, count(*) AS rows, count(DISTINCT vehicle_id) AS vehicles
        FROM positions WHERE lat = 0 AND lon = 0 GROUP BY ALL ORDER BY route_id""")


def position_jumps(con, km: float = 2.0, secs: int = 60) -> pd.DataFrame:
    """Consecutive rows of the same vehicle more than `km` apart within `secs` seconds (over 120 km/h for a full
    minute; CTA trains top out near 90 km/h), per line. Null-island rows and the phantom are left out."""
    return q(con, """
        WITH r AS (
            SELECT route_id, vehicle_id, fetch_ts, lat, lon,
                   lag(lat) OVER w AS plat, lag(lon) OVER w AS plon, lag(fetch_ts) OVER w AS pts
            FROM positions WHERE vehicle_id <> ? AND NOT (lat = 0 AND lon = 0)
            WINDOW w AS (PARTITION BY vehicle_id ORDER BY fetch_ts)
        ),
        s AS (
            SELECT route_id,
                   111.2 * sqrt(pow(lat - plat, 2) + pow((lon - plon) * cos(radians(lat)), 2)) AS dist,
                   fetch_ts - pts AS gap
            FROM r WHERE pts IS NOT NULL
        )
        SELECT route_id, count(*) AS moves,
               count(*) FILTER (WHERE dist > ? AND gap <= ?) AS jumps,
               round(count(*) FILTER (WHERE dist > ? AND gap <= ?) / count(*), 4) AS share,
               round(max(dist) FILTER (WHERE gap <= ?), 1) AS longest_km
        FROM s GROUP BY ALL ORDER BY route_id""", [PHANTOM, km, secs, km, secs, secs])


def phantom_vehicle(con) -> pd.DataFrame:
    """Vehicle 1000 by line: rows, trip ids, and how many of its start times carry seconds (schedule starts are on
    the minute or half minute)."""
    return q(con, """
        SELECT route_id, count(*) AS rows, count(DISTINCT trip_id) AS trip_ids,
               count(DISTINCT start_time) FILTER (WHERE right(start_time, 2) NOT IN ('00', '30')) AS odd_start_times,
               count(DISTINCT start_time) AS start_times
        FROM positions WHERE vehicle_id = ? GROUP BY ALL ORDER BY rows DESC""", [PHANTOM])


# -- Trip-id matching and ghost rates ------------------------------------------------------------------------------------

def match_by_day(con) -> pd.DataFrame:
    """Share of realtime trip ids that join that day's schedule, per line and service date (window only)."""
    return q(con, f"SELECT service_date, route_id, observed_ids, matched_ids, rate FROM match_rate WHERE {WINDOW} "
                  "ORDER BY service_date, route_id")


def rates(con, grain: str) -> pd.DataFrame:
    """One grain of ghost_rates: line, line_hour, line_direction, day or day_type."""
    return q(con, "SELECT * EXCLUDE (grain) FROM ghost_rates WHERE grain = ? ORDER BY ALL", [grain])


def headway(con) -> pd.DataFrame:
    return q(con, "SELECT * FROM headway_gaps ORDER BY route_id, stop_id, arrival_ts")


# -- What surprised us -----------------------------------------------------------------------------------------------------

def id_vs_count(con) -> pd.DataFrame:
    """Per line and service date: the ghost rate trip-id matching would give (per-trip diagnostic, trip_status) next
    to the count-based rate (ghost_rates)."""
    return q(con, f"""
        WITH ids AS (
            SELECT service_date, route_id,
                   count(*) FILTER (WHERE status = 'ghost') AS id_ghosts,
                   count(*) FILTER (WHERE status <> 'excluded') AS id_trips
            FROM trip_status WHERE {WINDOW} GROUP BY ALL
        )
        SELECT i.service_date, i.route_id, i.id_ghosts / i.id_trips AS by_trip_id,
               r.ghost_rate AS count_based, r.ghosts, r.scheduled
        FROM ids AS i JOIN ghost_rates AS r ON r.grain = 'day' AND r.route_id = i.route_id
             AND r.service_date = i.service_date
        ORDER BY i.route_id, i.service_date""")


def unmatched_ids(con, service_date: str, route_id: str) -> pd.DataFrame:
    """Realtime trip ids of one line and date that do not join that date's schedule, by the days of the week their
    id is scheduled on in trips.txt + calendar.txt (or 'not in trips.txt')."""
    return q(con, """
        WITH unmatched AS (
            SELECT o.trip_id FROM observed_trips AS o
            LEFT JOIN scheduled_trips AS s ON s.service_date = o.service_date AND s.trip_id = o.trip_id
            WHERE o.service_date = CAST(? AS DATE) AND o.route_id = ? AND s.trip_id IS NULL
        ),
        id_days AS (
            SELECT t.trip_id,
                   CASE WHEN c.monday = '1' AND c.saturday = '0' THEN 'weekday'
                        WHEN c.saturday = '1' THEN 'saturday' WHEN c.sunday = '1' THEN 'sunday'
                        ELSE 'other' END AS scheduled_on
            FROM gtfs_trips AS t JOIN gtfs_calendar AS c USING (service_id)
        )
        SELECT coalesce(d.scheduled_on, 'not in trips.txt') AS id_is_scheduled_on, count(DISTINCT u.trip_id) AS ids
        FROM unmatched AS u LEFT JOIN id_days AS d USING (trip_id)
        GROUP BY ALL ORDER BY ids DESC""", [service_date, route_id])


def yellow_by_latitude(con, step: float = 0.002) -> pd.DataFrame:
    """Yellow rows (window, phantom left out) in latitude bands, north of Howard: where along the line the feed
    sees Yellow trains."""
    return q(con, f"""
        SELECT round(floor(lat / {step}) * {step}, 3) AS lat_band, count(*) AS rows
        FROM (SELECT *, CAST(try_strptime(start_date, '%Y%m%d') AS DATE) AS service_date FROM positions)
        WHERE route_id = 'Y' AND vehicle_id <> '{PHANTOM}' AND {WINDOW}
        GROUP BY ALL ORDER BY lat_band""")


# -- Hand check: a ghost cell traced to the raw files -------------------------------------------------------------------

def ghost_cells(con, route_id: str, n: int = 5) -> pd.DataFrame:
    """The cells of a line with the most ghosts and no extra trains (window, not excluded)."""
    return q(con, f"""
        SELECT service_date, route_id, direction_id, start_hour, scheduled, ran, ghosts
        FROM hour_cells WHERE {WINDOW} AND route_id = ? AND NOT excluded AND extra = 0 AND ghosts > 0
        ORDER BY ghosts DESC, service_date, direction_id, start_hour LIMIT ?""", [route_id, n])


def cell(con, service_date: str, route_id: str, direction_id: int, hour: int) -> pd.DataFrame:
    """One hour cell as `hour_cells` has it."""
    return q(con, """
        SELECT scheduled, ran, ghosts, extra, excluded FROM hour_cells
        WHERE service_date = CAST(? AS DATE) AND route_id = ? AND direction_id = ? AND start_hour = ?""",
             [service_date, route_id, direction_id, hour])


def trace_cell(con, service_date: str, route_id: str, direction_id: int, hour: int) -> dict[str, pd.DataFrame]:
    """One hour cell rebuilt from the raw files, without the ghost views:
    - `scheduled`: trips.txt trips of the line and direction whose service runs that date (calendar.txt and
      calendar_dates.txt) and whose first stop_times departure falls in the hour;
    - `ran`: realtime trips (raw positions) with that start_date, line, direction and start-time hour, with their rows;
    - `unseen`: each scheduled trip id that did not run under its own id, with its rows anywhere in the raw feed that
      service date (0 means the id never appeared at all)."""
    p = [service_date, route_id, direction_id, hour]
    scheduled = q(con, """
        WITH d AS (SELECT CAST(? AS DATE) AS day),
        active AS (
            SELECT c.service_id FROM gtfs_calendar AS c, d
            WHERE d.day BETWEEN CAST(strptime(c.start_date, '%Y%m%d') AS DATE)
                            AND CAST(strptime(c.end_date, '%Y%m%d') AS DATE)
              AND [c.monday, c.tuesday, c.wednesday, c.thursday, c.friday, c.saturday, c.sunday][isodow(d.day)] = '1'
            EXCEPT SELECT service_id FROM gtfs_calendar_dates, d
                   WHERE CAST(strptime(date, '%Y%m%d') AS DATE) = d.day AND exception_type = '2'
            UNION SELECT service_id FROM gtfs_calendar_dates, d
                  WHERE CAST(strptime(date, '%Y%m%d') AS DATE) = d.day AND exception_type = '1'
        ),
        trips AS (
            SELECT trip_id FROM gtfs_trips
            WHERE route_id = ? AND CAST(direction_id AS INTEGER) = ? AND service_id IN (SELECT service_id FROM active)
        ),
        first_stop AS (
            SELECT trip_id, arg_min(coalesce(nullif(departure_time, ''), arrival_time),
                                    CAST(stop_sequence AS INTEGER)) AS starts,
                   arg_min(stop_headsign, CAST(stop_sequence AS INTEGER)) AS headsign
            FROM gtfs_stop_times WHERE trip_id IN (SELECT trip_id FROM trips) GROUP BY trip_id
        )
        SELECT trip_id, starts, headsign FROM first_stop
        WHERE CAST(split_part(starts, ':', 1) AS INTEGER) % 24 = ?
        ORDER BY starts""", [service_date, route_id, direction_id, hour])
    ran = q(con, f"""
        SELECT trip_id, min(vehicle_id) AS vehicle, min(start_time) AS start_time, count(*) AS rows,
               {CT_TIME.format(col='min(fetch_ts)')} AS first_seen, {CT_TIME.format(col='max(fetch_ts)')} AS last_seen
        FROM raw_positions
        WHERE mode = 'rail' AND start_date = strftime(CAST(? AS DATE), '%Y%m%d') AND route_id = ?
          AND direction_id = ? AND CAST(split_part(start_time, ':', 1) AS INTEGER) % 24 = ?
          AND vehicle_id <> '{PHANTOM}'
        GROUP BY trip_id ORDER BY start_time""", p)
    missing = [t for t in scheduled["trip_id"] if t not in set(ran["trip_id"])]
    unseen = q(con, """
        SELECT s.trip_id, s.starts, s.headsign, count(r.trip_id) AS rows_in_feed_that_day
        FROM (SELECT unnest(?::VARCHAR[]) AS trip_id, unnest(?::VARCHAR[]) AS starts,
                     unnest(?::VARCHAR[]) AS headsign) AS s
        LEFT JOIN raw_positions AS r
               ON r.trip_id = s.trip_id AND r.start_date = strftime(CAST(? AS DATE), '%Y%m%d')
        GROUP BY ALL ORDER BY s.starts""",
        [missing,
         [scheduled.set_index("trip_id").loc[t, "starts"] for t in missing],
         [scheduled.set_index("trip_id").loc[t, "headsign"] for t in missing],
         service_date])
    return {"scheduled": scheduled, "ran": ran, "unseen": unseen}


def yellow_along_line(con, step_km: float = 0.2) -> dict[str, pd.DataFrame]:
    """Where along the Yellow line the feed sees its trains (window, phantom left out). Each row is placed at the
    nearest point of a Howard-to-Dempster shape (shapes.txt), in km from Howard, and split by the origin of its trip
    (`rows`: origin, km, rows). `stations`: the three stations' km along the same shape."""
    gtfs = DATA_DIR / "gtfs"
    shapes, stops = (str(gtfs / f).replace("'", "''") for f in ("shapes.txt", "stops.txt"))
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE yellow_shape AS
        WITH origin AS (
            SELECT t.shape_id, arg_min(x.stop_id, CAST(x.stop_sequence AS INTEGER)) AS first_stop
            FROM gtfs_trips AS t JOIN gtfs_stop_times AS x USING (trip_id)
            WHERE t.route_id = 'Y' GROUP BY t.trip_id, t.shape_id
        ),
        pick AS (SELECT shape_id FROM origin WHERE first_stop IN ('30175', '30176')
                 GROUP BY shape_id ORDER BY count(*) DESC LIMIT 1)
        SELECT CAST(shape_pt_lat AS DOUBLE) AS lat, CAST(shape_pt_lon AS DOUBLE) AS lon,
               CAST(shape_dist_traveled AS DOUBLE) * 0.0003048 AS km
        FROM read_csv('{shapes}', header = true, all_varchar = true)
        WHERE shape_id = (SELECT shape_id FROM pick)""")
    near = "arg_min(s.km, pow(p.lat - s.lat, 2) + pow((p.lon - s.lon) * 0.743, 2))"  # cos(42 deg) = 0.743
    rows = q(con, f"""
        WITH first_stop AS (
            SELECT trip_id, arg_min(stop_id, CAST(stop_sequence AS INTEGER)) AS stop_id FROM gtfs_stop_times
            WHERE trip_id IN (SELECT trip_id FROM gtfs_trips WHERE route_id = 'Y') GROUP BY trip_id
        ),
        p AS (
            SELECT row_number() OVER () AS id, lat, lon,
                   CASE WHEN f.stop_id IN ('30175', '30176') THEN 'Howard'
                        WHEN f.stop_id IN ('30026', '30027') THEN 'Dempster-Skokie'
                        ELSE 'not in trips.txt' END AS origin
            FROM (SELECT *, CAST(try_strptime(start_date, '%Y%m%d') AS DATE) AS service_date FROM positions)
            LEFT JOIN first_stop AS f USING (trip_id)
            WHERE route_id = 'Y' AND vehicle_id <> '{PHANTOM}' AND {WINDOW}
        ),
        placed AS (SELECT p.id, any_value(p.origin) AS origin, {near} AS km
                   FROM p, yellow_shape AS s GROUP BY p.id)
        SELECT origin, round(floor(km / {step_km}) * {step_km}, 2) AS km, count(*) AS rows
        FROM placed GROUP BY ALL ORDER BY origin, km""")
    stations = q(con, f"""
        WITH st AS (
            SELECT DISTINCT stop_name, CAST(stop_lat AS DOUBLE) AS lat, CAST(stop_lon AS DOUBLE) AS lon
            FROM read_csv('{stops}', header = true, all_varchar = true)
            WHERE stop_id IN ('40900', '41680', '40140')
        )
        SELECT p.stop_name AS station, {near} AS km FROM st AS p, yellow_shape AS s GROUP BY p.stop_name ORDER BY km""")
    return {"rows": rows, "stations": stations}
