"""The GTFS schedule in plain Python (csv only, no DuckDB): the MQL path's copy of `sql/scheduled_trips.sql`.

"Ask it twice" (D8) needs a second, independent reading of the schedule, so this module re-implements the rules of
docs/ghost-definition.md from the text files instead of reusing the SQL view:
- a trip runs on a service date when its service_id is active per `calendar` (day of week, inside start..end)
  minus `calendar_dates` exception 2, plus exception 1;
- its start is the min over its stop_times of departure (falling back to arrival), its end the max of arrival
  (falling back to departure), as seconds after midnight; times >= 24:00 stay on their service date;
- epoch = midnight America/Chicago on the service date + those seconds; start_hour = (start // 3600) % 24.
"""
import csv
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from ghost.config import CHICAGO, RAIL_ROUTES

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _rows(path: Path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        yield from csv.DictReader(f)


def _ymd(s: str) -> date:
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def _secs(hms: str) -> int:
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def _time(row: dict, first: str, fallback: str) -> str | None:
    """The trimmed `first` time, else the trimmed `fallback`, else None (empty strings count as missing)."""
    return (row.get(first) or "").strip() or (row.get(fallback) or "").strip() or None


@lru_cache(maxsize=4)
def _static(gtfs_dir: str):
    """Parse the four files once per directory: calendar, exceptions, rail trips and each rail trip's bounds."""
    d = Path(gtfs_dir)
    calendar = [(r["service_id"], _ymd(r["start_date"]), _ymd(r["end_date"]), [r[day] for day in _DAYS])
                for r in _rows(d / "calendar.txt")]
    exceptions = [(r["service_id"], _ymd(r["date"]), r["exception_type"]) for r in _rows(d / "calendar_dates.txt")]
    trips = {r["trip_id"]: (r["route_id"], r["service_id"], int(r["direction_id"]))
             for r in _rows(d / "trips.txt") if r["route_id"] in RAIL_ROUTES}
    bounds: dict[str, list[int]] = {}
    for r in _rows(d / "stop_times.txt"):
        trip_id = r["trip_id"]
        if trip_id not in trips:
            continue
        dep = _time(r, "departure_time", "arrival_time")
        if dep is None:
            continue
        dep_s, arr_s = _secs(dep), _secs(_time(r, "arrival_time", "departure_time"))
        b = bounds.get(trip_id)
        if b is None:
            bounds[trip_id] = [dep_s, arr_s]
        else:
            b[0] = min(b[0], dep_s)
            b[1] = max(b[1], arr_s)
    return calendar, exceptions, trips, bounds


def active_services(gtfs_dir: Path, service_date: str) -> set[str]:
    """The service_ids running on `service_date` (YYYY-MM-DD)."""
    calendar, exceptions, _, _ = _static(str(gtfs_dir))
    day = date.fromisoformat(service_date)
    active = {sid for sid, start, end, flags in calendar if start <= day <= end and flags[day.weekday()] == "1"}
    active -= {sid for sid, d, kind in exceptions if d == day and kind == "2"}
    active |= {sid for sid, d, kind in exceptions if d == day and kind == "1"}
    return active


def scheduled_trips_py(gtfs_dir: Path, service_date: str) -> list[dict]:
    """Every rail trip scheduled on `service_date` (YYYY-MM-DD), the fields of the SQL `scheduled_trips` view:
    service_date (str), trip_id, route_id, direction_id, sched_start_ts, sched_end_ts, start_hour, day_type.
    Sorted by trip_id."""
    _, _, trips, bounds = _static(str(gtfs_dir))
    services = active_services(gtfs_dir, service_date)
    day = date.fromisoformat(service_date)
    midnight = int(datetime(day.year, day.month, day.day, tzinfo=CHICAGO).timestamp())
    day_type = {5: "saturday", 6: "sunday"}.get(day.weekday(), "weekday")
    out = []
    for trip_id in sorted(trips):
        route_id, service_id, direction_id = trips[trip_id]
        if service_id not in services or trip_id not in bounds:
            continue
        start_s, end_s = bounds[trip_id]
        out.append({
            "service_date": service_date,
            "trip_id": trip_id,
            "route_id": route_id,
            "direction_id": direction_id,
            "sched_start_ts": midnight + start_s,
            "sched_end_ts": midnight + end_s,
            "start_hour": start_s // 3600 % 24,
            "day_type": day_type,
        })
    return out
