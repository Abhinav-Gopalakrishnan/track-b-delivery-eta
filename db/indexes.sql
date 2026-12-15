-- Every index here backs a query the system actually runs (see docs/data_model.md and
-- docs/query_plans.md for before/after plans). No index is added "just in case".

-- Q1 (API live feature): a rider's last 20 orders before a given time.
CREATE INDEX IF NOT EXISTS idx_orders_rider_ts
    ON orders (rider_id, order_ts DESC) INCLUDE (delivery_min);

-- Q2 (API live feature): a restaurant's last 50 orders before a given time.
CREATE INDEX IF NOT EXISTS idx_orders_restaurant_ts
    ON orders (restaurant_id, order_ts DESC) INCLUDE (delivery_min);

-- Q3 (API live features): orders in a zone during the last hour (load, quoted prep time)
-- and 2-4 hours ago (recent delivery times). INCLUDE makes both index-only.
CREATE INDEX IF NOT EXISTS idx_orders_zone_ts
    ON orders (zone, order_ts) INCLUDE (prep_time_min, delivery_min);

-- Q4 (training extract, reports, and the API's city-wide "orders in the last hour"):
-- orders in a time range. Rows are inserted in time order, so a BRIN index is tiny
-- (a few pages) and still skips most of the table.
CREATE INDEX IF NOT EXISTS brin_orders_ts
    ON orders USING brin (order_ts) WITH (pages_per_range = 32);

ANALYZE orders;
