"""Live ghost cells: the pure cell logic and the Parquet start_time fallback."""
from datetime import datetime

from ghost.config import CHICAGO
from ghost.live import first_sighting_start_times, live_ghost_cells, outage_windows

DAY = "2026-12-11"
MIDNIGHT = int(datetime(2026, 12, 11, tzinfo=CHICAGO).timestamp())


def _sched(n, hour=8, route="Red", direction=0):
    s = MIDNIGHT + hour * 3600
    return [{"service_date": DAY, "trip_id": f"{route}{direction}{hour}-{i}", "route_id": route,
             "direction_id": direction, "start_hour": hour, "sched_start_ts": s + i * 60,
             "sched_end_ts": s + i * 60 + 3000} for i in range(n)]


def _obs(n, hour=8, route="Red", direction=0):
    return [{"route_id": route, "direction_id": direction, "start_time": f"{hour:02d}:{i:02d}:00"} for i in range(n)]


NOW = MIDNIGHT + 12 * 3600


def test_cell_not_yet_over_is_not_reported():
    # hour 8 ends at 09:00; at 09:10 the 900 s grace has not passed
    assert live_ghost_cells(_sched(3), _obs(2), [], MIDNIGHT + 9 * 3600 + 600) == []


def test_past_cell_reports_ghost():
    cells = live_ghost_cells(_sched(3), _obs(2), [], NOW)
    assert cells == [{"service_date": DAY, "route_id": "Red", "direction_id": 0, "start_hour": 8,
                      "scheduled": 3, "ran": 2, "ghosts": 1}]


def test_extra_train_in_another_cell_does_not_offset():
    cells = live_ghost_cells(_sched(3), _obs(2) + _obs(5, hour=9), [], NOW)
    assert len(cells) == 1 and cells[0]["ghosts"] == 1


def test_outage_touching_cell_drops_it():
    s = _sched(3)
    assert live_ghost_cells(s, _obs(2), [(s[0]["sched_start_ts"] + 100, s[0]["sched_start_ts"] + 200)], NOW) == []
    # an outage elsewhere in time leaves it
    assert len(live_ghost_cells(s, _obs(2), [(0, 10)], NOW)) == 1


def test_outage_windows_gaps_thin_and_merge():
    polls = [(100, 20), (130, 20), (400, 20), (430, 5), (460, 20)]
    sched = [{"sched_start_ts": 0, "sched_end_ts": 1000}] * 20
    assert outage_windows(polls, sched) == [(130, 460)]  # touching windows merge
    assert outage_windows(polls, []) == [(130, 400)]  # thin poll with < 20 scheduled running is no outage


def test_first_sighting_start_times_min_fetch_then_vehicle_string():
    rows = [
        {"trip_id": "t1", "fetch_ts": 20, "vehicle_id": "1", "start_time": "09:00:00"},
        {"trip_id": "t1", "fetch_ts": 10, "vehicle_id": "591", "start_time": "08:00:00"},
        {"trip_id": "t1", "fetch_ts": 10, "vehicle_id": "1000", "start_time": "07:00:00"},  # '1000' < '591'
        {"trip_id": "t2", "fetch_ts": 10, "vehicle_id": "5", "start_time": None},
    ]
    assert first_sighting_start_times(rows) == {"t1": "07:00:00", "t2": None}


# --- detect_live_ghosts against a tiny in-memory fake of the collections it touches ---------------------------

class _Coll:
    def __init__(self, docs=()):
        self.docs = [dict(d, _id=i) for i, d in enumerate(docs)]

    def find(self, flt=None, proj=None):
        flt = flt or {}
        out = []
        for d in self.docs:
            if all(_match(d.get(k), v) for k, v in flt.items()):
                out.append(dict(d))
        return out

    def bulk_write(self, ops, ordered=True):
        for op in ops:
            hit = [d for d in self.docs if all(d.get(k) == v for k, v in op._filter.items())]
            if hit:
                hit[0].clear()
                hit[0].update(op._doc, _id=id(hit[0]))
            else:
                self.docs.append(dict(op._doc, _id=len(self.docs) + 1000 + id(op) % 997))

    def delete_many(self, flt):
        ids = set(flt["_id"]["$in"])
        self.docs = [d for d in self.docs if d["_id"] not in ids]


def _match(val, cond):
    if isinstance(cond, dict):
        return all((val >= v if k == "$gte" else val < v if k == "$lt" else False) for k, v in cond.items())
    return val == cond


class _Db:
    def __init__(self, scheduled, observed, polls):
        self.scheduled_trips = _Coll(scheduled)
        self.observed_trips = _Coll(observed)
        self.feed_health = _Coll(polls)
        self.live_ghosts = _Coll()


def _db(n_obs, obs_extra=()):
    polls = [{"fetch_ts": MIDNIGHT + t, "ok": True, "rail_vehicles": 50} for t in range(7 * 3600, 14 * 3600, 30)]
    obs = [dict(o, service_date=DAY, trip_id=f"o{i}") for i, o in enumerate(_obs(n_obs) + list(obs_extra))]
    return _Db(_sched(3), obs, polls)


def test_second_call_replaces_stale_cells():
    from ghost.live import detect_live_ghosts
    db = _db(2)
    assert detect_live_ghosts(db, DAY, NOW) == 1
    assert [d["ghosts"] for d in db.live_ghosts.docs] == [1]
    db.observed_trips = _db(3).observed_trips  # the missing train showed up
    assert detect_live_ghosts(db, DAY, NOW) == 1
    assert [d["ghosts"] for d in db.live_ghosts.docs] == [0]
    db.live_ghosts.docs.append({"_id": "stale", "service_date": DAY, "route_id": "Blue", "direction_id": 1,
                                "start_hour": 3, "scheduled": 1, "ran": 0, "ghosts": 1})
    detect_live_ghosts(db, DAY, NOW)
    assert [d["route_id"] for d in db.live_ghosts.docs] == ["Red"]


def test_unplaced_trip_keeps_previous_docs(monkeypatch):
    import ghost.live as live
    db = _db(2)
    assert live.detect_live_ghosts(db, DAY, NOW) == 1
    before = [dict(d) for d in db.live_ghosts.docs]
    db.observed_trips.docs.append({"_id": "x", "service_date": DAY, "trip_id": "late", "route_id": "Red",
                                   "direction_id": 0, "start_time": None, "first_seen": MIDNIGHT + 8 * 3600})
    monkeypatch.setattr(live, "_parquet_start_times", lambda sd: {})
    logs = []
    assert live.detect_live_ghosts(db, DAY, NOW, log=logs.append) == -1
    assert db.live_ghosts.docs == before and "1 trips" in logs[0]
    monkeypatch.setattr(live, "_parquet_start_times", lambda sd: (_ for _ in ()).throw(OSError("x")))
    assert live.detect_live_ghosts(db, DAY, NOW, log=logs.append) == -1
    assert db.live_ghosts.docs == before


def test_unplaced_trip_first_seen_at_first_poll_is_ignored(monkeypatch):
    import ghost.live as live
    db = _db(2)
    first = min(p["fetch_ts"] for p in db.feed_health.docs)
    db.observed_trips.docs.append({"_id": "x", "service_date": DAY, "trip_id": "early", "route_id": "Red",
                                   "direction_id": 0, "start_time": None, "first_seen": first})
    monkeypatch.setattr(live, "_parquet_start_times", lambda sd: {})
    assert live.detect_live_ghosts(db, DAY, NOW) >= 0
