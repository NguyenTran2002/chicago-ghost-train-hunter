-- scheduled_trips: every rail trip active on each service date, per calendar + calendar_dates.
-- calendar_dates: exception_type 1 adds the service on that date, 2 removes it.
-- Start/end are the min/max stop_times of the trip; times >= 24:00:00 stay on their service date, so the
-- epoch is service-date midnight in America/Chicago plus the seconds (an owl trip at 24:30 on 12-05 is
-- 00:30 on 12-06 CT). start_hour is the clock hour of the scheduled start (0..23).
WITH cal AS (
    SELECT service_id,
           CAST(strptime(start_date, '%Y%m%d') AS DATE) AS start_d,
           CAST(strptime(end_date, '%Y%m%d') AS DATE) AS end_d,
           [monday, tuesday, wednesday, thursday, friday, saturday, sunday] AS days
    FROM gtfs_calendar
),
by_calendar AS (
    SELECT c.service_id, CAST(g.d AS DATE) AS service_date
    FROM cal AS c, generate_series(c.start_d, c.end_d, INTERVAL 1 DAY) AS g(d)
    WHERE c.days[isodow(g.d)] = '1'
),
exceptions AS (
    SELECT service_id, CAST(strptime(date, '%Y%m%d') AS DATE) AS service_date, exception_type
    FROM gtfs_calendar_dates
),
active AS (
    SELECT service_id, service_date FROM by_calendar
    EXCEPT
    SELECT service_id, service_date FROM exceptions WHERE exception_type = '2'
    UNION
    SELECT service_id, service_date FROM exceptions WHERE exception_type = '1'
),
rail_trips AS (
    SELECT trip_id, route_id, service_id, CAST(direction_id AS INTEGER) AS direction_id
    FROM gtfs_trips
    WHERE route_id IN (SELECT route_id FROM rail_routes)
),
stop_secs AS (
    SELECT trip_id,
           CAST(split_part(dep, ':', 1) AS INTEGER) * 3600 + CAST(split_part(dep, ':', 2) AS INTEGER) * 60
               + CAST(split_part(dep, ':', 3) AS INTEGER) AS dep_s,
           CAST(split_part(arr, ':', 1) AS INTEGER) * 3600 + CAST(split_part(arr, ':', 2) AS INTEGER) * 60
               + CAST(split_part(arr, ':', 3) AS INTEGER) AS arr_s
    FROM (
        SELECT trip_id,
               coalesce(nullif(trim(departure_time), ''), nullif(trim(arrival_time), '')) AS dep,
               coalesce(nullif(trim(arrival_time), ''), nullif(trim(departure_time), '')) AS arr
        FROM gtfs_stop_times
        WHERE trip_id IN (SELECT trip_id FROM rail_trips)
    )
    WHERE dep IS NOT NULL
),
bounds AS (
    SELECT trip_id, min(dep_s) AS start_s, max(arr_s) AS end_s
    FROM stop_secs
    GROUP BY trip_id
)
SELECT a.service_date,
       t.trip_id,
       t.route_id,
       t.direction_id,
       CAST(epoch(timezone('America/Chicago', CAST(a.service_date AS TIMESTAMP))) AS BIGINT) + b.start_s
           AS sched_start_ts,
       CAST(epoch(timezone('America/Chicago', CAST(a.service_date AS TIMESTAMP))) AS BIGINT) + b.end_s
           AS sched_end_ts,
       CAST(b.start_s // 3600 % 24 AS INTEGER) AS start_hour,
       CASE isodow(a.service_date) WHEN 6 THEN 'saturday' WHEN 7 THEN 'sunday' ELSE 'weekday' END AS day_type
FROM active AS a
JOIN rail_trips AS t USING (service_id)
JOIN bounds AS b USING (trip_id)
