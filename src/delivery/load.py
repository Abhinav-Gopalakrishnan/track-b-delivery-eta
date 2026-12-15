"""Create the schema, load cleaned orders, then build indexes and features."""

from __future__ import annotations

import pandas as pd
from psycopg import sql

from delivery.config import CHECKED_CATEGORIES, settings
from delivery.dataset import load_config
from delivery.db import connect, copy_frame, run_sql_file
from delivery.logs import get_logger

log = get_logger(__name__)

ORDER_COLUMNS = [
    "order_id", "order_ts", "rider_id", "restaurant_id", "zone", "distance_km", "prep_time_min",
    "weather", "traffic", "rider_rating", "active_orders", "vehicle_type", "is_festival", "delivery_min",
]


def add_category_checks(conn, allowed: dict[str, list[str]]) -> None:
    """CHECK constraints built from the dataset config. Values are bound as SQL literals."""
    for col in CHECKED_CATEGORIES:
        values = sql.SQL(", ").join(sql.Literal(v) for v in allowed[col])
        conn.execute(
            sql.SQL("ALTER TABLE orders ADD CONSTRAINT {name} CHECK ({col} IN ({values}))").format(
                name=sql.Identifier(f"chk_orders_{col}"), col=sql.Identifier(col), values=values
            )
        )
    log.info("added CHECK constraints for %s", CHECKED_CATEGORIES)


def to_db_frame(orders: pd.DataFrame) -> pd.DataFrame:
    out = orders[ORDER_COLUMNS].copy()
    for col in ["rider_id", "restaurant_id", "active_orders", "is_festival"]:
        out[col] = pd.to_numeric(out[col], errors="coerce").round().astype("Int64")
    out["order_ts"] = pd.to_datetime(out["order_ts"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    return out


def insert_orders(conn, orders: pd.DataFrame) -> None:
    """Add any new zones, then COPY the orders. Used for history and for test files."""
    zones = sorted(set(orders["zone"].dropna()))
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO zones (zone) VALUES (%s) ON CONFLICT DO NOTHING", [(z,) for z in zones])
    copy_frame(conn, "orders", to_db_frame(orders))


def load_tables() -> None:
    cfg = load_config()
    orders = pd.read_csv(settings.data_dir / "clean" / "orders.csv")
    run_sql_file("schema.sql")
    with connect() as conn:
        add_category_checks(conn, cfg["allowed"])
        insert_orders(conn, orders)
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
