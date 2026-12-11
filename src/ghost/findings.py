"""The numbers the web app shows: `app/findings.json`, built from the DuckDB views over the analysis window.

Every ghost number comes from `ghost_rates` (count-based, `docs/ghost-definition.md`); the per-trip views
(`trip_status`, `match_rate`) only supply diagnostics: the trip-id match rate and the Yellow coverage caveat.
Rates are rounded to 6 places, as `weekly_ghost_rate_sql` rounds them, so both agree exactly.
"""
import json
from datetime import datetime
from pathlib import Path

import duckdb

from ghost.config import CHICAGO, REPO_ROOT
from ghost.duck import connect, weekly_ghost_rate_sql

CREDIT = "Data provided by Chicago Transit Authority"
FINDINGS_PATH = REPO_ROOT / "app" / "findings.json"
DAY_TYPES = ["weekday", "saturday", "sunday"]
# Yellow (Skokie Swift) terminals: a trip's first stop says where it started. Both platforms of each.
YELLOW_ORIGINS = {"30026": "Dempster-Skokie", "30027": "Dempster-Skokie", "30175": "Howard", "30176": "Howard"}


def _rate(x) -> float | None:
    return None if x is None else round(float(x), 6)


def _pct(share: float) -> str:
    return f"{share * 100:.0f} %" if share >= 0.1 else f"{share * 100:.1f} %"


def analysis_window(con: duckdb.DuckDBPyConnection) -> tuple[str, str]:
    start, end = con.execute("SELECT start_date, end_date FROM analysis_window").fetchone()
    return start.isoformat(), end.isoformat()


def origin_gap(con: duckdb.DuckDBPyConnection) -> dict[str, tuple[int, int]]:
    """Yellow trips over the analysis window by origin terminal: {origin: (trips not excluded, of them never seen
    by trip id)}. Per-trip, so a diagnostic: it shows where the feed loses Yellow trains."""
    rows = con.execute(
        """
        WITH yellow AS (SELECT trip_id FROM gtfs_trips WHERE route_id = 'Y'),
        first_stop AS (
            SELECT trip_id, arg_min(stop_id, CAST(stop_sequence AS INTEGER)) AS origin_stop
            FROM gtfs_stop_times
            WHERE trip_id IN (SELECT trip_id FROM yellow)
            GROUP BY trip_id
        )
        SELECT f.origin_stop,
               count(*) FILTER (WHERE t.status <> 'excluded') AS trips,
               count(*) FILTER (WHERE t.status = 'ghost') AS unseen
        FROM trip_status AS t
        JOIN first_stop AS f USING (trip_id)
        WHERE t.route_id = 'Y'
          AND t.service_date BETWEEN (SELECT start_date FROM analysis_window) AND (SELECT end_date FROM analysis_window)
        GROUP BY f.origin_stop
        """
    ).fetchall()
    out: dict[str, tuple[int, int]] = {}
    for stop, trips, unseen in rows:
        name = YELLOW_ORIGINS.get(stop, stop)
        t, u = out.get(name, (0, 0))
        out[name] = (t + trips, u + unseen)
    return out


def yellow_caveat(con: duckdb.DuckDBPyConnection) -> dict:
    gap = origin_gap(con)
    note = ("Yellow's rate is mostly a feed coverage gap on the Skokie branch, not missing trains: "
            "CTA's realtime feed rarely shows trains that start at Dempster-Skokie.")
    d, h = gap.get("Dempster-Skokie"), gap.get("Howard")
    if d and h and d[0] and h[0]:
        note = (f"Yellow's rate is mostly a feed coverage gap on the Skokie branch, not missing trains: "
                f"{_pct(d[1] / d[0])} of Dempster-origin trips have no rows in CTA's realtime feed, "
                f"against {_pct(h[1] / h[0])} of those from Howard.")
    return {"route_id": "Y", "note": note}


def build_findings(con: duckdb.DuckDBPyConnection) -> dict:
    """Everything the app's findings panels show, as plain JSON-ready values."""
    start, end = analysis_window(con)
    rows = con.execute(
        """
        SELECT grain, route_id, start_hour, service_date, day_type, scheduled, observed, ghosts, excluded, extra,
               ghost_rate
        FROM ghost_rates
        WHERE grain IN ('line', 'line_hour', 'day', 'day_type')
        ORDER BY grain, route_id, start_hour, service_date, day_type
        """
    ).fetchall()
    by_line, by_line_hour, by_day, by_day_type = [], [], [], []
    for grain, route, hour, day, day_type, scheduled, observed, ghosts, excluded, extra, rate in rows:
        if grain == "line":
            by_line.append({"route_id": route, "scheduled": scheduled, "observed": observed, "ghosts": ghosts,
                            "excluded": excluded, "extra": extra, "ghost_rate": _rate(rate)})
        elif grain == "line_hour":
            by_line_hour.append({"route_id": route, "hour": hour, "ghost_rate": _rate(rate), "scheduled": scheduled})
        elif grain == "day":
            by_day.append({"service_date": day.isoformat(), "route_id": route, "ghost_rate": _rate(rate)})
        else:
            by_day_type.append({"day_type": day_type, "route_id": route, "ghost_rate": _rate(rate)})
    by_line.sort(key=lambda r: (r["ghost_rate"] is None, -(r["ghost_rate"] or 0), r["route_id"]))
    by_day_type.sort(key=lambda r: (r["route_id"], DAY_TYPES.index(r["day_type"])))

    match = con.execute(
        """
        SELECT route_id, sum(matched_ids) / sum(observed_ids) AS rate
        FROM match_rate
        WHERE service_date BETWEEN (SELECT start_date FROM analysis_window) AND (SELECT end_date FROM analysis_window)
        GROUP BY route_id
        ORDER BY route_id
        """
    ).fetchall()
    headway = con.execute(
        """
        SELECT route_id, quantile_cont(ratio, 0.5) AS p50, quantile_cont(ratio, 0.9) AS p90
        FROM headway_gaps
        GROUP BY route_id
        ORDER BY route_id
        """
    ).fetchall()
    weekly = weekly_ghost_rate_sql(con, start, end)
    return {
        "generated_at": datetime.now(CHICAGO).isoformat(timespec="seconds"),
        "window": {"from": start, "to": end},
        "by_line": by_line,
        "by_line_hour": by_line_hour,
        "by_day": by_day,
        "by_day_type": by_day_type,
        "match_rate": [{"route_id": r, "rate": _rate(x)} for r, x in match],
        "headway": [{"route_id": r, "p50_ratio": round(p50, 3), "p90_ratio": round(p90, 3)} for r, p50, p90 in headway],
        "caveats": [yellow_caveat(con)],
        "twice": {"sql": weekly, "mql": None},
        "credit": CREDIT,
    }


def write_findings(path: Path = FINDINGS_PATH, con: duckdb.DuckDBPyConnection | None = None) -> dict:
    """Build the findings (on a fresh `connect()` unless a connection is given) and write them as JSON."""
    findings = build_findings(con if con is not None else connect())
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(findings, indent=1) + "\n")
    return findings


if __name__ == "__main__":
    write_findings()
