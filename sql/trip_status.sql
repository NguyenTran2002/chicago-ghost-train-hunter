-- trip_status: a DIAGNOSTIC, per trip and by trip_id (the headline rates are count-based: hour_cells and
-- ghost_rates). It feeds hour_cells' scheduled counts and exclusions, the EDA's traced ghosts and match checks.
-- One row per scheduled trip whose window touches the polled period, with its status:
--   excluded  its scheduled window [sched_start_ts, sched_end_ts] overlaps an outage window, or is not
--             wholly inside the polled period (before the first poll or after the last one), whether or
--             not it was seen: exclusion depends on the schedule only, never on the outcome;
--   observed  seen at least once on its service date (matched on service date AND trip_id, so a late
--             trip still counts);
--   ghost     scheduled, fully covered by polls, never seen.
WITH coverage AS (
    SELECT min(fetch_ts) AS first_ts, max(fetch_ts) AS last_ts FROM polls
)
SELECT s.service_date, s.trip_id, s.route_id, s.direction_id, s.start_hour, s.day_type,
       CASE
           WHEN s.sched_start_ts < c.first_ts OR s.sched_end_ts > c.last_ts
                OR EXISTS (SELECT 1 FROM outage_windows AS w
                           WHERE s.sched_start_ts < w.end_ts AND s.sched_end_ts > w.start_ts)
               THEN 'excluded'
           WHEN o.trip_id IS NOT NULL THEN 'observed'
           ELSE 'ghost'
       END AS status
FROM scheduled_trips AS s
CROSS JOIN coverage AS c
LEFT JOIN observed_trips AS o ON o.service_date = s.service_date AND o.trip_id = s.trip_id
WHERE s.sched_end_ts >= c.first_ts AND s.sched_start_ts <= c.last_ts
