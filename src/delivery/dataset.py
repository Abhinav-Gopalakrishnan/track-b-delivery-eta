"""Turn any orders CSV into the canonical columns the pipeline uses.

A dataset is described by a small JSON file in datasets/ (see datasets/README.md):
which source column holds each field, how to build fields that are not given directly
(order time from separate date and time columns, distance from coordinates, prep time
from two timestamps), how to translate category spellings, and the format of the
predictions file. On hackathon day only that JSON should need to change.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from delivery.config import TRAFFIC, VEHICLES, WEATHER, settings
from delivery.logs import get_logger

log = get_logger(__name__)

CANONICAL = [
    "order_id", "order_ts", "rider_id", "restaurant_id", "zone", "distance_km", "prep_time_min",
    "weather", "traffic", "rider_rating", "active_orders", "vehicle_type", "is_festival", "delivery_min",
]
NUMERIC = ["distance_km", "prep_time_min", "rider_rating", "active_orders", "delivery_min"]

DEFAULT_ALLOWED = {"weather": WEATHER, "traffic": TRAFFIC, "vehicle_type": VEHICLES}
DEFAULT_PREDICTIONS = {"id_column": "order_id", "value_column": "predicted_delivery_min",
                       "file": "test_predictions.csv"}


def load_config(path: Path | None = None) -> dict:
    path = Path(path or settings.dataset)
    cfg = json.loads(path.read_text())
    cfg.setdefault("columns", {})
    cfg.setdefault("value_map", {})
    cfg["allowed"] = {**DEFAULT_ALLOWED, **cfg.get("allowed", {})}
    cfg["predictions"] = {**DEFAULT_PREDICTIONS, **cfg.get("predictions", {})}
    return cfg


def _number(series: pd.Series) -> pd.Series:
    """Numbers that may arrive as text such as '(min) 24' or ' 4.5 '."""
    if series.dtype.kind in "if":
        return series.astype(float)
    text = series.astype(str).str.extract(r"(-?\d+(?:\.\d+)?)", expand=False)
    return pd.to_numeric(text, errors="coerce")


def _haversine_km(lat1, lon1, lat2, lon2) -> np.ndarray:
    lat1, lon1, lat2, lon2 = (np.radians(_number(x)) for x in (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def _timestamp(raw: pd.DataFrame, cfg: dict, date_key: str, time_key: str) -> pd.Series:
    cols = cfg["columns"]
    dayfirst = bool(cfg.get("dayfirst", False))
    if cols.get(date_key) and cols.get(time_key):
        text = raw[cols[date_key]].astype(str).str.strip() + " " + raw[cols[time_key]].astype(str).str.strip()
        return pd.to_datetime(text, errors="coerce", dayfirst=dayfirst, format="mixed")
    return pd.Series(pd.NaT, index=raw.index)


def standardise(raw: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Map a source frame to CANONICAL columns. Missing optional fields become NULL."""
    cols = dict(cfg["columns"])
    # The unlabelled test file has no target column; every other named column must exist.
    if cols.get("delivery_min") and cols["delivery_min"] not in raw.columns:
        cols["delivery_min"] = None
    missing = [src for src in cols.values() if src and src not in raw.columns]
    if missing:
        raise ValueError(f"columns named in the dataset config are not in the file: {missing}")
    cfg = {**cfg, "columns": cols}

    out = pd.DataFrame(index=raw.index)
    for name in CANONICAL:
        src = cols.get(name)
        out[name] = raw[src] if src else np.nan

    if not cols.get("order_ts"):
        out["order_ts"] = _timestamp(raw, cfg, "order_date", "order_time")
    else:
        out["order_ts"] = pd.to_datetime(raw[cols["order_ts"]], errors="coerce",
                                         dayfirst=bool(cfg.get("dayfirst", False)), format="mixed")

    coords = cfg.get("distance_from")
    if not cols.get("distance_km") and coords:
        out["distance_km"] = _haversine_km(*(raw[coords[k]] for k in ["lat1", "lon1", "lat2", "lon2"]))
        log.info("distance_km computed from coordinates %s", coords)

    prep = cfg.get("prep_from")
    if not cols.get("prep_time_min") and prep:
        start = _timestamp(raw, {**cfg, "columns": {"d": cols.get("order_date"), "t": prep["start_time"]}}, "d", "t")
        end = _timestamp(raw, {**cfg, "columns": {"d": cols.get("order_date"), "t": prep["ready_time"]}}, "d", "t")
        minutes = (end - start).dt.total_seconds() / 60
        out["prep_time_min"] = minutes.where(minutes >= 0, minutes + 24 * 60)  # ready after midnight
        log.info("prep_time_min computed from %s -> %s", prep["start_time"], prep["ready_time"])

    for name, sources in cfg.get("id_from", {}).items():
        if not cols.get(name):
            out[name] = raw[sources].astype(str).agg("|".join, axis=1)
            log.info("%s built from columns %s", name, sources)

    out["is_festival"] = _festival_flag(out, raw, cfg)

    for col in NUMERIC:
        out[col] = _number(out[col])
    for col in ["rider_id", "restaurant_id"]:
        out[col] = _id_codes(out[col]) if out[col].notna().any() else np.nan

    if out["order_id"].isna().all():
        out["order_id"] = np.arange(1, len(out) + 1)
        log.warning("no order_id column: using row numbers 1..%d", len(out))
    # Keep the id exactly as the source wrote it (spaces included): the predictions file
    # must match the organiser's ids character for character.
    source = raw[cols["order_id"]] if cols.get("order_id") else out["order_id"]
    out["source_id"] = source.astype(str)
    out["order_id"] = _id_codes(out["order_id"])

    for col, mapping in cfg["value_map"].items():
        lookup = {str(k).strip().lower(): v for k, v in mapping.items()}
        out[col] = out[col].map(lambda v, m=lookup: m.get(str(v).strip().lower(), v) if pd.notna(v) else v)

    if out["zone"].isna().all():
        out["zone"] = "all"
        log.warning("no zone column: every order goes into zone 'all'")
    return out[[*CANONICAL, "source_id"]]


YES = {"yes", "y", "true", "1", "festival"}
NO = {"no", "n", "false", "0", "normal", "none"}


def _festival_flag(out: pd.DataFrame, raw: pd.DataFrame, cfg: dict) -> pd.Series:
    """1/0 festival flag: from a source column if the dataset has one, otherwise from the
    festival calendar in settings when the config says the calendar applies, else NULL."""
    src = cfg["columns"].get("is_festival")
    if src:
        text = raw[src].astype(str).str.strip().str.lower()
        return text.map(lambda t: 1.0 if t in YES else 0.0 if t in NO else np.nan)
    if cfg.get("festival_from_calendar"):
        ts = out["order_ts"]
        return ((ts >= settings.festival_start) & (ts < settings.festival_end)).astype(float).where(ts.notna())
    return pd.Series(np.nan, index=out.index)


def _is_integer(series: pd.Series) -> bool:
    numeric = pd.to_numeric(series, errors="coerce")
    return bool(numeric.notna().all() and (numeric % 1 == 0).all())


def _id_codes(series: pd.Series) -> pd.Series:
    """Ids become positive integers. Text ids such as 'RIDER_0042' are hashed, so the same
    text gives the same number in every file (history, dev and test files agree)."""
    if _is_integer(series.dropna()) and series.notna().any():
        return pd.to_numeric(series).astype("Int64")

    def stable(value: object) -> object:
        if pd.isna(value):
            return pd.NA
        digest = hashlib.blake2b(str(value).strip().encode(), digest_size=8).digest()
        return int.from_bytes(digest, "big") >> 2  # fits in a signed BIGINT

    return series.map(stable).astype("Int64")


def slug(value: object) -> object:
    """'Old Town ' -> 'old_town'. Used for zones, which are free text."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    text = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")
    return text or None
