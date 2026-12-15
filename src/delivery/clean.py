"""Cleaning rules for canonical order rows (see dataset.py for the mapping step).

Rows are never silently dropped: every rejected row is written to
data/clean/rejected_orders.csv with the reason, and counts are logged.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from delivery.dataset import DEFAULT_ALLOWED, slug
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


def clean_orders(
    raw: pd.DataFrame, allowed: dict[str, list[str]] | None = None, require_target: bool = True
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Validate canonical rows.

    require_target=False is for the unlabelled test file: a missing delivery time is then
    expected, but a present one must still be possible.
    """
    allowed = allowed or DEFAULT_ALLOWED
    df = raw.copy()
    reasons = pd.Series("", index=df.index)

    dup = df.duplicated(subset=["order_id"], keep="first")
    reasons[dup] = "duplicate_order_id"

    df["order_ts"] = pd.to_datetime(df["order_ts"], errors="coerce")
    reasons[(reasons == "") & df["order_ts"].isna()] = "bad_order_ts"

    for col, values in allowed.items():
        before = df[col].notna()
        df[col] = df[col].map(lambda v, a=values: normalise_category(v, a))
        dropped = int((before & df[col].isna()).sum())
        if dropped:
            log.warning("%s: %d values not in the allowed list were set to NULL", col, dropped)
    df["zone"] = df["zone"].map(slug)
    reasons[(reasons == "") & df["zone"].isna()] = "missing_zone"

    dist = pd.to_numeric(df["distance_km"], errors="coerce")
    reasons[(reasons == "") & ~dist.between(0.0, MAX_DISTANCE, inclusive="right")] = "bad_distance"
    df["distance_km"] = dist

    target = pd.to_numeric(df["delivery_min"], errors="coerce")
    possible = target.between(MIN_DELIVERY, MAX_DELIVERY)
    bad_target = ~possible if require_target else (target.notna() & ~possible)
    reasons[(reasons == "") & bad_target] = "impossible_delivery_time"
    df["delivery_min"] = target

    df["prep_time_min"] = pd.to_numeric(df["prep_time_min"], errors="coerce")
    df.loc[~df["prep_time_min"].between(1, 120), "prep_time_min"] = np.nan
    df["rider_rating"] = pd.to_numeric(df["rider_rating"], errors="coerce")
    df.loc[~df["rider_rating"].between(1, 5), "rider_rating"] = np.nan
    df["active_orders"] = pd.to_numeric(df["active_orders"], errors="coerce").clip(0, 10)
    if "is_festival" not in df:
        df["is_festival"] = np.nan

    rejected = raw.loc[reasons != ""].assign(reject_reason=reasons[reasons != ""])
    clean = df.loc[reasons == ""].reset_index(drop=True)
    for reason, count in rejected["reject_reason"].value_counts().items():
        log.info("rejected %d rows: %s", count, reason)
    log.info(
        "clean rows=%d; missing kept as NULL: weather=%d traffic=%d rating=%d prep=%d active=%d",
        len(clean),
        clean["weather"].isna().sum(),
        clean["traffic"].isna().sum(),
        clean["rider_rating"].isna().sum(),
        clean["prep_time_min"].isna().sum(),
        clean["active_orders"].isna().sum(),
    )
    return clean, rejected
