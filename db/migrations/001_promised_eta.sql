-- Kickoff data-layer change: store the ETA promised to the customer, and support a new
-- query pattern ("orders that arrived 10+ minutes later than promised, by zone and time").
--
-- Why this adapts without a rewrite:
--   * ADD COLUMN with no default is a catalog-only change in PostgreSQL: no table rewrite,
--     no lock held for long, existing queries and the feature table are untouched.
--   * The new query gets one PARTIAL index that holds only late orders (~3% of rows),
--     so it costs little space and does not slow inserts of on-time orders much.
-- Safe to run more than once.

ALTER TABLE orders
    ADD COLUMN IF NOT EXISTS promised_min NUMERIC(5, 1)
        CHECK (promised_min BETWEEN 5 AND 240);

COMMENT ON COLUMN orders.promised_min IS
    'Minutes promised to the customer when the order was placed (model prediction); NULL if none was shown';

-- Q5: late orders by zone in a time range (ops dashboard).
CREATE INDEX IF NOT EXISTS idx_orders_late_zone_ts
    ON orders (zone, order_ts)
    WHERE delivery_min > promised_min + 10;

ANALYZE orders;
