-- ghost_rates: the count-based ghost rate per line at five grains (one GROUPING SETS pass over hour_cells),
-- over the analysis window only (the one-row analysis_window table, from config): its line grain is the headline.
-- grain: line | line_hour | line_direction | day | day_type; the columns a grain does not use are NULL.
-- Sums run over cells that are NOT excluded; ghosts are summed from the cells, never recomputed at a coarser grain
-- (an extra train in one hour never offsets a missing one in another).
--   scheduled = sum of scheduled (non-excluded cells)   observed = scheduled - ghosts
--   excluded  = sum of scheduled over excluded cells     extra    = sum of extra (non-excluded cells)
--   ghost_rate = ghosts / scheduled; NULL when nothing is left after exclusions
WITH sums AS (
    SELECT GROUPING(start_hour, direction_id, service_date, day_type) AS g,
           route_id, start_hour, direction_id, service_date, day_type,
           CAST(coalesce(sum(scheduled) FILTER (WHERE NOT excluded), 0) AS BIGINT) AS scheduled,
           CAST(coalesce(sum(ghosts) FILTER (WHERE NOT excluded), 0) AS BIGINT) AS ghosts,
           CAST(coalesce(sum(scheduled) FILTER (WHERE excluded), 0) AS BIGINT) AS excluded,
           CAST(coalesce(sum(extra) FILTER (WHERE NOT excluded), 0) AS BIGINT) AS extra
    FROM hour_cells
    WHERE service_date BETWEEN (SELECT start_date FROM analysis_window) AND (SELECT end_date FROM analysis_window)
    GROUP BY GROUPING SETS (
        (route_id),
        (route_id, start_hour),
        (route_id, direction_id),
        (route_id, service_date),
        (route_id, day_type)
    )
)
SELECT CASE g WHEN 15 THEN 'line' WHEN 7 THEN 'line_hour' WHEN 11 THEN 'line_direction'
              WHEN 13 THEN 'day' WHEN 14 THEN 'day_type' END AS grain,
       route_id, start_hour, direction_id, service_date, day_type,
       scheduled,
       scheduled - ghosts AS observed,
       ghosts,
       excluded,
       ghosts / nullif(scheduled, 0) AS ghost_rate,
       extra
FROM sums
