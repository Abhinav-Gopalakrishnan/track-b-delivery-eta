-- Stretch: monthly range partitioning of the order history.
-- Built as a separate table (orders_by_month) so the main pipeline does not depend on it.
-- Why months: training/validation/test splits are time ranges, reports ask for date ranges
-- (e.g. festival season), and old months can be archived with DETACH PARTITION
-- instead of a slow DELETE.

DROP TABLE IF EXISTS orders_by_month CASCADE;

CREATE TABLE orders_by_month (
    LIKE orders INCLUDING DEFAULTS INCLUDING CONSTRAINTS
) PARTITION BY RANGE (order_ts);

-- One partition per month that the data covers.
DO $$
DECLARE
    m DATE := (SELECT date_trunc('month', min(order_ts))::date FROM orders);
    stop DATE := (SELECT (date_trunc('month', max(order_ts)) + INTERVAL '1 month')::date FROM orders);
BEGIN
    WHILE m < stop LOOP
        EXECUTE format(
            'CREATE TABLE orders_by_month_%s PARTITION OF orders_by_month
                 FOR VALUES FROM (%L) TO (%L)',
            to_char(m, 'YYYY_MM'), m, (m + INTERVAL '1 month')::date
        );
        m := (m + INTERVAL '1 month')::date;
    END LOOP;
END $$;

-- Rows outside the known months land here instead of failing the insert.
CREATE TABLE orders_by_month_default PARTITION OF orders_by_month DEFAULT;

INSERT INTO orders_by_month SELECT * FROM orders;

-- Primary key must include the partition key in PostgreSQL.
ALTER TABLE orders_by_month ADD PRIMARY KEY (order_id, order_ts);
CREATE INDEX ON orders_by_month (zone, order_ts);
ANALYZE orders_by_month;

-- Archiving a month (not run here):
--   ALTER TABLE orders_by_month DETACH PARTITION orders_by_month_2025_01;  -- oldest month
--   then dump orders_by_month_2025_01 to Parquet/cold storage and drop it.
