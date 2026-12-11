-- headway_gaps: the wait between consecutive trains at one station per line and direction, observed against
-- scheduled, over the analysis window. Two window functions (LAG) do the work:
--   1. over each vehicle's rows: a train "arrives" when its stop_id becomes the station's (the feed's stop_id is
--      the stop a train is heading to, so this is when it leaves the station before). A trip id relabelled
--      mid-run is not a second arrival. Vehicle 1000 is left out: an id the feed uses on all eight lines, with
--      start times that are in no schedule and rows that sit at one stop for hours.
--   2. over the arrivals at the station, by realtime service date (start_date), in time order: obs_gap.
-- sched_gap is the gap in force: the latest scheduled arrival (stop_times) no more than 3 minutes after the observed
-- one (ASOF; the observed moment is when the train leaves the station before, a minute or two ahead of its
-- arrival), minus the scheduled arrival before it (LAG). ratio = obs_gap / sched_gap: 1 is on schedule, 2 a
-- doubled wait.
-- A gap that overlaps a feed outage is dropped: it would measure the feed, not the trains.
-- The stations are platforms (a platform's stop_id serves one direction), busy and well reported: on Wed 12-09,
-- 90 % or more of the day's scheduled trips were seen heading to each (Brown 84-86 %; Yellow's southbound
-- Oakton platform 67 %, the Skokie feed gap).
WITH stations (route_id, stop_id, station, heading) AS (
    VALUES ('Red', '30109', 'Jackson', 'Howard-bound'), ('Red', '30110', 'Jackson', '95th-bound'),
           ('Blue', '30095', 'Grand', 'O''Hare-bound'), ('Blue', '30096', 'Grand', 'Forest Park-bound'),
           ('Brn', '30155', 'Sedgwick', 'Kimball-bound'), ('Brn', '30156', 'Sedgwick', 'Loop-bound'),
           ('G', '30080', 'Roosevelt', 'Harlem-bound'), ('G', '30081', 'Roosevelt', 'South Side-bound'),
           ('Org', '30215', 'Halsted', 'Loop-bound'), ('Org', '30216', 'Halsted', 'Midway-bound'),
           ('P', '30078', 'Noyes', 'Linden-bound'), ('P', '30079', 'Noyes', 'Howard-bound'),
           ('Pink', '30199', 'Polk', 'Loop-bound'), ('Pink', '30200', 'Polk', '54th/Cermak-bound'),
           ('Y', '30297', 'Oakton-Skokie', 'Dempster-bound'), ('Y', '30298', 'Oakton-Skokie', 'Howard-bound')
),
sched AS (
    SELECT s.route_id, x.stop_id, s.service_date,
           CAST(epoch(timezone('America/Chicago', CAST(s.service_date AS TIMESTAMP))) AS BIGINT)
               + CAST(split_part(t, ':', 1) AS INTEGER) * 3600 + CAST(split_part(t, ':', 2) AS INTEGER) * 60
               + CAST(split_part(t, ':', 3) AS INTEGER) AS sched_ts
    FROM (SELECT trip_id, stop_id,
                 coalesce(nullif(trim(arrival_time), ''), nullif(trim(departure_time), '')) AS t
          FROM gtfs_stop_times
          WHERE stop_id IN (SELECT stop_id FROM stations)) AS x
    JOIN scheduled_trips AS s USING (trip_id)
    JOIN stations AS st ON st.route_id = s.route_id AND st.stop_id = x.stop_id
    WHERE x.t IS NOT NULL
      AND s.service_date BETWEEN (SELECT start_date FROM analysis_window) AND (SELECT end_date FROM analysis_window)
),
sched_gaps AS (
    SELECT *, sched_ts - lag(sched_ts) OVER (PARTITION BY route_id, stop_id, service_date ORDER BY sched_ts)
                  AS sched_gap
    FROM sched
),
vehicle_rows AS (
    SELECT route_id, stop_id, start_date, trip_id, fetch_ts,
           lag(stop_id) OVER (PARTITION BY vehicle_id ORDER BY fetch_ts) AS prev_stop
    FROM positions
    WHERE vehicle_id <> '1000'
),
arrivals AS (
    SELECT v.route_id, v.stop_id, CAST(try_strptime(v.start_date, '%Y%m%d') AS DATE) AS service_date, v.trip_id,
           v.fetch_ts AS arrival_ts
    FROM vehicle_rows AS v
    JOIN stations AS st USING (route_id, stop_id)
    WHERE v.prev_stop IS DISTINCT FROM v.stop_id
),
obs_gaps AS (
    SELECT *, lag(arrival_ts) OVER (PARTITION BY route_id, stop_id, service_date ORDER BY arrival_ts) AS prev_ts
    FROM arrivals
    WHERE service_date BETWEEN (SELECT start_date FROM analysis_window) AND (SELECT end_date FROM analysis_window)
)
SELECT o.route_id, st.station, st.heading, o.stop_id, o.service_date, o.trip_id, o.prev_ts, o.arrival_ts,
       o.arrival_ts - o.prev_ts AS obs_gap,
       g.sched_gap,
       CAST(o.arrival_ts - o.prev_ts AS DOUBLE) / g.sched_gap AS ratio
FROM obs_gaps AS o
ASOF JOIN sched_gaps AS g
    ON g.route_id = o.route_id AND g.stop_id = o.stop_id AND g.service_date = o.service_date
   AND o.arrival_ts + 180 >= g.sched_ts
JOIN stations AS st ON st.route_id = o.route_id AND st.stop_id = o.stop_id
WHERE o.prev_ts IS NOT NULL AND g.sched_gap > 0
  AND NOT EXISTS (SELECT 1 FROM outage_windows AS w WHERE o.prev_ts < w.end_ts AND o.arrival_ts > w.start_ts)
