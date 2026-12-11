-- polls: one row per poll (distinct fetch_ts) seen in ANY mode: the archive's bus rows prove the feed
-- answered even when no rail vehicle reported something new. rail_vehicles counts the distinct rail
-- vehicles with a row at that poll. Rows are written only when a vehicle's (vehicle_ts, lat, lon) changes,
-- so this is "rail vehicles that reported something new", the same definition as feed_health.rail_vehicles
-- in the stream processor (ghost.stream.process_poll).
SELECT fetch_ts,
       count(DISTINCT vehicle_id) FILTER (
           WHERE mode = 'rail' AND route_id IN (SELECT route_id FROM rail_routes)
       ) AS rail_vehicles
FROM raw_positions
GROUP BY fetch_ts
