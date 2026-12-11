-- outage_windows(start_ts, end_ts): spans with no usable feed. Two rules, then overlapping spans merge:
--   1. a gap: consecutive polls more than 120 s apart -> (the poll before, the poll after);
--   2. a thin poll: fewer than 10 rail vehicles while at least 20 scheduled trips are running
--      -> (the poll before it, the poll after it).
-- A window is the open interval between two polls that did answer.
WITH p AS (
    SELECT fetch_ts, rail_vehicles,
           lag(fetch_ts) OVER (ORDER BY fetch_ts) AS prev_ts,
           lead(fetch_ts) OVER (ORDER BY fetch_ts) AS next_ts
    FROM polls
),
running AS (
    SELECT p.fetch_ts, count(s.trip_id) AS scheduled_running
    FROM p
    LEFT JOIN scheduled_trips AS s ON p.fetch_ts BETWEEN s.sched_start_ts AND s.sched_end_ts
    WHERE p.rail_vehicles < 10
    GROUP BY p.fetch_ts
),
spans AS (
    SELECT prev_ts AS start_ts, fetch_ts AS end_ts
    FROM p
    WHERE fetch_ts - prev_ts > 120
    UNION ALL
    SELECT coalesce(p.prev_ts, p.fetch_ts), coalesce(p.next_ts, p.fetch_ts)
    FROM p
    JOIN running AS r USING (fetch_ts)
    WHERE r.scheduled_running >= 20
),
flagged AS (
    SELECT start_ts, end_ts,
           CASE WHEN start_ts <= max(end_ts) OVER (
                    ORDER BY start_ts, end_ts ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
                THEN 0 ELSE 1 END AS starts_new
    FROM spans
),
grouped AS (
    SELECT start_ts, end_ts,
           sum(starts_new) OVER (ORDER BY start_ts, end_ts ROWS UNBOUNDED PRECEDING) AS grp
    FROM flagged
)
SELECT min(start_ts) AS start_ts, max(end_ts) AS end_ts
FROM grouped
GROUP BY grp
ORDER BY start_ts
