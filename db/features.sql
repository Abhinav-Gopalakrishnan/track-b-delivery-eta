-- Feature table built with window functions.
-- Leakage rule: every history feature uses only rows strictly BEFORE the current order.
--   * per-rider and per-restaurant frames end at "1 PRECEDING", ordered by (order_ts, order_id)
--   * per-zone and city frames cover a past time range and EXCLUDE GROUP (the current order
--     and any order placed in the same second), matching the API's "order_ts < now" lookup
--   * zone load features use prep_time_min (the quoted prep time, known at order time)
--   * the recent-delay feature only averages orders placed 2 to 4 hours earlier, which have
--     been delivered by now (deliveries over 2 hours are rare; see docs/limitations.md)
-- Rider and restaurant features are NULL when the data has no rider or restaurant id.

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
    o.active_orders::float8 AS active_orders,
    o.weather,
    o.traffic,
    o.vehicle_type,
    o.zone,
    o.is_festival::float8 AS is_festival,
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
    CASE WHEN o.rider_id IS NOT NULL THEN AVG(o.delivery_min) OVER (
        PARTITION BY o.rider_id ORDER BY o.order_ts, o.order_id
        ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING
    ) END::float8 AS rider_avg_delivery_prev20,
    CASE WHEN o.rider_id IS NOT NULL THEN COUNT(*) OVER (
        PARTITION BY o.rider_id ORDER BY o.order_ts, o.order_id
        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    ) END::float8 AS rider_orders_prev,
    CASE WHEN o.rider_id IS NOT NULL THEN AVG(o.delivery_min) OVER (
        PARTITION BY o.rider_id ORDER BY o.order_ts
        RANGE BETWEEN INTERVAL '7 days' PRECEDING AND CURRENT ROW EXCLUDE GROUP
    ) END::float8 AS rider_avg_delivery_7d,
    CASE WHEN o.restaurant_id IS NOT NULL THEN AVG(o.delivery_min) OVER (
        PARTITION BY o.restaurant_id ORDER BY o.order_ts, o.order_id
        ROWS BETWEEN 50 PRECEDING AND 1 PRECEDING
    ) END::float8 AS restaurant_avg_delivery_prev50,
    COUNT(*) OVER (
        PARTITION BY o.zone ORDER BY o.order_ts
        RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND CURRENT ROW EXCLUDE GROUP
    )::float8 AS zone_orders_last_hour,
    AVG(o.prep_time_min) OVER (
        PARTITION BY o.zone ORDER BY o.order_ts
        RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND CURRENT ROW EXCLUDE GROUP
    )::float8 AS zone_avg_prep_last_hour,
    COUNT(*) OVER (
        ORDER BY o.order_ts
        RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND CURRENT ROW EXCLUDE GROUP
    )::float8 AS city_orders_last_hour,
    AVG(o.delivery_min) OVER (
        PARTITION BY o.zone ORDER BY o.order_ts
        RANGE BETWEEN INTERVAL '4 hours' PRECEDING AND INTERVAL '2 hours' PRECEDING
    )::float8 AS zone_avg_delivery_2_4h_ago,
    o.delivery_min::float8 AS delivery_min
FROM orders o;

ALTER TABLE order_features ADD PRIMARY KEY (order_id);
-- The training extract filters by time; same reasoning as brin_orders_ts.
CREATE INDEX brin_order_features_ts ON order_features USING brin (order_ts);
ANALYZE order_features;
