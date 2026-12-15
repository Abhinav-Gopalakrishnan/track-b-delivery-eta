"""Cleaning rules for raw order exports.

Rows are never silently dropped: every rejected row is written to
data/clean/rejected_orders.csv with the reason, and counts are logged.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from delivery.config import TRAFFIC, VEHICLES, WEATHER, ZONES, settings
from delivery.logs import get_logger

log = get_logger(__name__)

MIN_DELIVERY, MAX_DELIVERY = 5.0, 240.0
MAX_DISTANCE = 50.0


def normalise_category(value: object, allowed: list[str]) -> object:
    """Lower-case and strip a category; anything outside `allowed` becomes missing."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    text = str(value).strip().lower()
    return text if text in allowed else None


def clean_orders(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = raw.copy()
    reasons = pd.Series("", index=df.index)

    dup = df.duplicated(subset=["order_id"], keep="first")
    reasons[dup] = "duplicate_order_id"

    df["order_ts"] = pd.to_datetime(df["order_ts"], errors="coerce")
    reasons[(reasons == "") & df["order_ts"].isna()] = "bad_order_ts"

    for col, allowed in [
        ("weather", WEATHER),
        ("traffic", TRAFFIC),
        ("vehicle_type", VEHICLES),
        ("zone", ZONES),
    ]:
        df[col] = df[col].map(lambda v, a=allowed: normalise_category(v, a))
    reasons[(reasons == "") & df["zone"].isna()] = "unknown_zone"

    dist = pd.to_numeric(df["distance_km"], errors="coerce")
    reasons[(reasons == "") & ~dist.between(0.0, MAX_DISTANCE, inclusive="right")] = "bad_distance"
    df["distance_km"] = dist

    target = pd.to_numeric(df["delivery_min"], errors="coerce")
    reasons[(reasons == "") & ~target.between(MIN_DELIVERY, MAX_DELIVERY)] = "impossible_delivery_time"
    df["delivery_min"] = target

    df["prep_time_min"] = pd.to_numeric(df["prep_time_min"], errors="coerce")
    df.loc[~df["prep_time_min"].between(1, 120), "prep_time_min"] = np.nan
    df["rider_rating"] = pd.to_numeric(df["rider_rating"], errors="coerce")
    df.loc[~df["rider_rating"].between(1, 5), "rider_rating"] = np.nan
    df["active_orders"] = pd.to_numeric(df["active_orders"], errors="coerce").clip(0, 10)

    rejected = raw.loc[reasons != ""].assign(reject_reason=reasons[reasons != ""])
    clean = df.loc[reasons == ""].reset_index(drop=True)
    for reason, count in rejected["reject_reason"].value_counts().items():
        log.info("rejected %d rows: %s", count, reason)
    log.info(
        "clean rows=%d; missing kept as NULL: weather=%d traffic=%d rating=%d prep=%d",
        len(clean),
        clean["weather"].isna().sum(),
        clean["traffic"].isna().sum(),
        clean["rider_rating"].isna().sum(),
        clean["prep_time_min"].isna().sum(),
    )
    return clean, rejected


def main() -> None:
    raw = pd.read_csv(settings.data_dir / "raw" / "orders.csv")
    clean, rejected = clean_orders(raw)
    out = settings.data_dir / "clean"
    out.mkdir(parents=True, exist_ok=True)
    clean.to_csv(out / "orders.csv", index=False)
    rejected.to_csv(out / "rejected_orders.csv", index=False)


if __name__ == "__main__":
    main()
