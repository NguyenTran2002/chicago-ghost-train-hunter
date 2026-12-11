-- hour_cells: the count-based ghost core. A cell is (service_date, route_id, direction_id, start_hour).
--   scheduled  trip_status rows in the cell (trips whose window touches the polled period)
--   ran        realtime trips placed in the cell, WHETHER OR NOT their trip_id is in the schedule: the
--              feed sometimes labels a running train with another day's trip_id, and that must not make a ghost
--   ghosts     max(0, scheduled - ran);  extra = max(0, ran - scheduled)
--   excluded   true if any scheduled trip in the cell is excluded (outage overlap or not wholly inside the polled
--              period): schedule-only, so it cannot bias the rate
-- ran counts realtime trips (service_date, trip_id) ONCE, in the cell of their first sighting (observed_trips:
-- route_id, direction_id and start_time of the row with the lowest fetch_ts, then the lowest vehicle_id in string
-- order); start_hour = hour of that start_time % 24 (the trip's scheduled start). A trip whose first-sighting
-- start_time is null or has no integer hour, or whose first-sighting direction_id is NULL, cannot be placed and is
-- not counted. Only cells with at least one scheduled trip are kept.
WITH placed AS (
    SELECT service_date, route_id, direction_id,
           try_cast(split_part(start_time, ':', 1) AS INTEGER) % 24 AS start_hour
    FROM observed_trips
    WHERE try_cast(split_part(start_time, ':', 1) AS INTEGER) IS NOT NULL AND direction_id IS NOT NULL
),
ran AS (
    SELECT service_date, route_id, direction_id, start_hour, count(*) AS ran
    FROM placed
    GROUP BY ALL
),
sched AS (
    SELECT service_date, route_id, direction_id, start_hour,
           any_value(day_type) AS day_type,
           count(*) AS scheduled,
           bool_or(status = 'excluded') AS excluded
    FROM trip_status
    GROUP BY service_date, route_id, direction_id, start_hour
)
SELECT s.service_date, s.route_id, s.direction_id, s.start_hour, s.day_type,
       s.scheduled,
       coalesce(r.ran, 0) AS ran,
       greatest(0, s.scheduled - coalesce(r.ran, 0)) AS ghosts,
       greatest(0, coalesce(r.ran, 0) - s.scheduled) AS extra,
       s.excluded
FROM sched AS s
LEFT JOIN ran AS r USING (service_date, route_id, direction_id, start_hour)
