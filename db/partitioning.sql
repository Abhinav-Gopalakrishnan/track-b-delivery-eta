-- Stretch: monthly range partitioning of the order history.
-- Built as a separate table (orders_by_month) so the main pipeline does not depend on it.
-- Why months: training/validation/test splits are time ranges, reports ask for date ranges
-- (e.g. festival season), and old months can be archived with DETACH PARTITION
-- instead of a slow DELETE.

DROP TABLE IF EXISTS orders_by_month CASCADE;

CREATE TABLE orders_by_month (
    LIKE orders INCLUDING DEFAULTS INCLUDING CONSTRAINTS
) PARTITION BY RANGE (order_ts);

DO $$
DECLARE
    m DATE := DATE '2025-01-01';
BEGIN
    WHILE m < DATE '2026-01-01' LOOP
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
--   ALTER TABLE orders_by_month DETACH PARTITION orders_by_month_2025_01;
--   then dump orders_by_month_2025_01 to Parquet/cold storage and drop it.
