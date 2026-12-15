"""Create the schema and load the cleaned data, then build indexes and features."""

from __future__ import annotations

import pandas as pd

from delivery.config import settings
from delivery.db import connect, copy_frame, run_sql_file
from delivery.logs import get_logger

log = get_logger(__name__)

ORDER_COLUMNS = [
    "order_id", "order_ts", "restaurant_id", "rider_id", "zone", "distance_km",
    "prep_time_min", "weather", "traffic", "rider_rating", "active_orders", "delivery_min",
]


def load_tables() -> None:
    raw = settings.data_dir / "raw"
    clean = settings.data_dir / "clean"
    run_sql_file("schema.sql")
    zones = pd.read_csv(raw / "zones.csv")
    restaurants = pd.read_csv(raw / "restaurants.csv")
    riders = pd.read_csv(raw / "riders.csv")
    orders = pd.read_csv(clean / "orders.csv")
    orders["prep_time_min"] = orders["prep_time_min"].astype("Int64")
    with connect() as conn:
        copy_frame(conn, "zones", zones)
        copy_frame(conn, "restaurants", restaurants)
        copy_frame(conn, "riders", riders)
        copy_frame(conn, "orders", orders[ORDER_COLUMNS])
        conn.commit()


def build_indexes() -> None:
    run_sql_file("indexes.sql")


def build_features() -> None:
    run_sql_file("features.sql")


def main() -> None:
    load_tables()
    build_indexes()
    build_features()


if __name__ == "__main__":
    main()
