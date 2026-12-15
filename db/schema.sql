-- Schema for Track B. Re-runnable: drops and recreates everything.
--
-- Design: one orders table plus a zones lookup table.
-- * Every field the model uses is a fact about the order at the moment it was placed
--   (traffic, weather, the rider's rating and vehicle at that time), so it lives on the order.
-- * No rider or restaurant tables: the data has no rider or restaurant attributes, only ids.
--   Tables holding nothing but ids would add joins and protect nothing; a foreign key to
--   them would also reject the first order of every new rider. rider_id and restaurant_id
--   are plain columns, indexed for the queries that use them (db/indexes.sql).
-- * zones is a lookup table so a misspelt zone cannot slip in: the loader fills it with the
--   distinct zones of the data, and orders.zone references it.
-- * Allowed values of weather, traffic and vehicle_type come from the dataset config;
--   load.py adds them as CHECK constraints (chk_orders_<column>) right after this file.

DROP TABLE IF EXISTS order_features CASCADE;
DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS zones CASCADE;

CREATE TABLE zones (
    zone TEXT PRIMARY KEY CHECK (zone ~ '^[a-z0-9_]+$')
);

-- order_ts is local time without a time zone: every order is in one city.
-- Nullable columns are values that real exports sometimes miss; the model handles NULLs.
-- delivery_min is NULL for orders still in flight and for the unlabelled test file.
CREATE TABLE orders (
    order_id      BIGINT PRIMARY KEY,
    order_ts      TIMESTAMP NOT NULL,
    rider_id      BIGINT CHECK (rider_id > 0),
    restaurant_id BIGINT CHECK (restaurant_id > 0),
    zone          TEXT NOT NULL REFERENCES zones (zone),
    distance_km   NUMERIC(5, 2) NOT NULL CHECK (distance_km > 0 AND distance_km <= 50),
    prep_time_min NUMERIC(5, 1) CHECK (prep_time_min BETWEEN 1 AND 120),
    weather       TEXT,
    traffic       TEXT,
    rider_rating  NUMERIC(2, 1) CHECK (rider_rating BETWEEN 1 AND 5),
    active_orders SMALLINT CHECK (active_orders BETWEEN 0 AND 10),
    vehicle_type  TEXT,
    is_festival   SMALLINT CHECK (is_festival IN (0, 1)),
    delivery_min  NUMERIC(5, 1) CHECK (delivery_min BETWEEN 5 AND 240)
);
