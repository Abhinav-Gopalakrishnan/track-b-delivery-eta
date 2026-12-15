-- Schema for Track B. Re-runnable: drops and recreates everything.
-- Design: three small dimension tables + one orders fact table.
-- Why split instead of one wide table: rider vehicle and restaurant zone are facts about
-- the rider/restaurant, not the order, so storing them once lets foreign keys catch
-- bad ids. The ML code reads one wide view (order_features), so modelling stays simple.

DROP TABLE IF EXISTS order_features CASCADE;
DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS riders CASCADE;
DROP TABLE IF EXISTS restaurants CASCADE;
DROP TABLE IF EXISTS zones CASCADE;

CREATE TABLE zones (
    zone              TEXT PRIMARY KEY,
    congestion_factor NUMERIC(4, 2) NOT NULL CHECK (congestion_factor > 0)
);

CREATE TABLE restaurants (
    restaurant_id INTEGER PRIMARY KEY,
    zone          TEXT NOT NULL REFERENCES zones (zone)
);

CREATE TABLE riders (
    rider_id     INTEGER PRIMARY KEY,
    home_zone    TEXT NOT NULL REFERENCES zones (zone),
    vehicle_type TEXT NOT NULL
        CHECK (vehicle_type IN ('bicycle', 'scooter', 'motorcycle', 'ev_scooter'))
);

-- order_ts is local time (IST) without a time zone: every order is in one city.
-- Nullable columns are values that real exports sometimes miss; the model handles NULLs.
-- delivery_min is NULL for orders still in flight (the API reads these as history).
CREATE TABLE orders (
    order_id      BIGINT PRIMARY KEY,
    order_ts      TIMESTAMP NOT NULL,
    restaurant_id INTEGER NOT NULL REFERENCES restaurants (restaurant_id),
    rider_id      INTEGER NOT NULL REFERENCES riders (rider_id),
    zone          TEXT NOT NULL REFERENCES zones (zone),
    distance_km   NUMERIC(5, 2) NOT NULL CHECK (distance_km > 0 AND distance_km <= 50),
    prep_time_min SMALLINT CHECK (prep_time_min BETWEEN 1 AND 120),
    weather       TEXT CHECK (weather IN ('sunny', 'cloudy', 'rainy', 'stormy', 'foggy')),
    traffic       TEXT CHECK (traffic IN ('low', 'medium', 'high', 'jam')),
    rider_rating  NUMERIC(2, 1) CHECK (rider_rating BETWEEN 1 AND 5),
    active_orders SMALLINT NOT NULL CHECK (active_orders BETWEEN 0 AND 10),
    delivery_min  NUMERIC(5, 1) CHECK (delivery_min BETWEEN 5 AND 240)
);
