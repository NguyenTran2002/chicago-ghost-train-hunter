-- match_rate: per realtime service date and line, how many distinct realtime trip_ids join a scheduled
-- trip on (service_date, trip_id). Unmatched ids never enter ghost_rates; this view shows how many there are.
SELECT o.service_date, o.route_id,
       count(*) AS observed_ids,
       count(s.trip_id) AS matched_ids,
       count(s.trip_id) / count(*) AS rate
FROM observed_trips AS o
LEFT JOIN scheduled_trips AS s ON s.service_date = o.service_date AND s.trip_id = o.trip_id
GROUP BY ALL
