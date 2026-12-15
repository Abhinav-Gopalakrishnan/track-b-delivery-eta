-- Feature table built with window functions.
-- Leakage rule: every history feature uses only rows strictly BEFORE the current order.
--   * per-rider and per-restaurant frames end at "1 PRECEDING", ordered by (order_ts, order_id)
--   * per-zone frames cover the previous hour and EXCLUDE GROUP (the current order and any
--     order placed in the same second), matching the API's "order_ts < now" lookup
--   * zone features use prep_time_min (the quoted prep time, known at order time),
--     never delivery_min of orders that may still be in flight.

DROP TABLE IF EXISTS order_features;

CREATE TABLE order_features AS
SELECT
    o.order_id,
    o.order_ts,
    o.rider_id,
    o.restaurant_id,
    o.distance_km::float8 AS distance_km,
    o.prep_time_min::float8 AS prep_time_min,
    o.rider_rating::float8 AS rider_rating,
    o.active_orders::int AS active_orders,
    o.weather,
    o.traffic,
    r.vehicle_type,
    o.zone,
    EXTRACT(HOUR FROM o.order_ts)::int AS hour,
    (EXTRACT(ISODOW FROM o.order_ts)::int - 1) AS dow,
    (EXTRACT(ISODOW FROM o.order_ts) >= 6)::int AS is_weekend,
    (EXTRACT(HOUR FROM o.order_ts) IN (12, 13, 19, 20, 21))::int AS is_peak,
    CASE
        WHEN o.distance_km < 2 THEN '0-2km'
        WHEN o.distance_km < 4 THEN '2-4km'
        WHEN o.distance_km < 7 THEN '4-7km'
        ELSE '7km+'
    END AS distance_band,
    AVG(o.delivery_min) OVER (
        PARTITION BY o.rider_id ORDER BY o.order_ts, o.order_id
        ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING
    )::float8 AS rider_avg_delivery_prev20,
    COUNT(*) OVER (
        PARTITION BY o.rider_id ORDER BY o.order_ts, o.order_id
        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    )::int AS rider_orders_prev,
    AVG(o.delivery_min) OVER (
        PARTITION BY o.restaurant_id ORDER BY o.order_ts, o.order_id
        ROWS BETWEEN 50 PRECEDING AND 1 PRECEDING
    )::float8 AS restaurant_avg_delivery_prev50,
    COUNT(*) OVER (
        PARTITION BY o.zone ORDER BY o.order_ts
        RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND CURRENT ROW EXCLUDE GROUP
    )::int AS zone_orders_last_hour,
    AVG(o.prep_time_min) OVER (
        PARTITION BY o.zone ORDER BY o.order_ts
        RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND CURRENT ROW EXCLUDE GROUP
    )::float8 AS zone_avg_prep_last_hour,
    o.delivery_min::float8 AS delivery_min
FROM orders o
JOIN riders r USING (rider_id);

ALTER TABLE order_features ADD PRIMARY KEY (order_id);
-- The training extract filters by time; same reasoning as brin_orders_ts.
CREATE INDEX brin_order_features_ts ON order_features USING brin (order_ts);
ANALYZE order_features;
