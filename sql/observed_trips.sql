-- observed_trips: every (service date, trip_id) seen at least once in the rail positions.
-- The service date is the realtime start_date (YYYYMMDD), not the clock date, so an owl trip seen after
-- midnight counts for the day it was scheduled on.
-- route_id, direction_id and start_time come from the FIRST sighting: the row with the lowest fetch_ts, ties broken
-- by the lowest vehicle_id (then route_id, direction_id, start_time, only to stay deterministic). The stream
-- mirrors this with $setOnInsert when rows are replayed in (fetch_ts, vehicle_id) order. vehicle_id is a string,
-- so ties break in string order ('1000' < '591'), not numeric order.
WITH rows AS (
    SELECT CAST(try_strptime(start_date, '%Y%m%d') AS DATE) AS service_date,
           trip_id, route_id, CAST(direction_id AS INTEGER) AS direction_id, start_time, fetch_ts,
           row_number() OVER (
               PARTITION BY start_date, trip_id
               ORDER BY fetch_ts, vehicle_id, route_id, direction_id, start_time
           ) AS nth
    FROM positions
    WHERE trip_id IS NOT NULL AND trip_id <> '' AND try_strptime(start_date, '%Y%m%d') IS NOT NULL
)
SELECT service_date,
       trip_id,
       any_value(route_id) FILTER (WHERE nth = 1) AS route_id,
       min(fetch_ts) AS first_seen,
       max(fetch_ts) AS last_seen,
       any_value(direction_id) FILTER (WHERE nth = 1) AS direction_id,
       any_value(start_time) FILTER (WHERE nth = 1) AS start_time
FROM rows
GROUP BY service_date, trip_id
