"""Python-side feature logic.

The batch features are computed in SQL (db/features.sql). The API receives single orders,
so the same order-time features are rebuilt here. tests/test_features.py checks that both
give identical values.

Category levels are learned from the training data (learn_categories) and stored in the
model metadata, so the API and batch prediction use exactly the levels the model saw.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from delivery.config import CATEGORICAL, FEATURES

DISTANCE_BANDS = ["0-2km", "2-4km", "4-7km", "7km+"]
PEAK_HOURS = (12, 13, 19, 20, 21)


def distance_band(km: float) -> str:
    if km < 2:
        return "0-2km"
    if km < 4:
        return "2-4km"
    if km < 7:
        return "4-7km"
    return "7km+"


def time_features(ts: pd.Timestamp) -> dict[str, int]:
    return {
        "hour": int(ts.hour),
        "dow": int(ts.dayofweek),
        "is_weekend": int(ts.dayofweek >= 5),
        "is_peak": int(ts.hour in PEAK_HOURS),
    }


def learn_categories(df: pd.DataFrame) -> dict[str, list[str]]:
    """Sorted distinct values seen in training, per categorical feature."""
    cats = {col: sorted(df[col].dropna().astype(str).unique().tolist()) for col in CATEGORICAL}
    cats["distance_band"] = DISTANCE_BANDS
    return cats


def to_model_frame(df: pd.DataFrame, categories: dict[str, list[str]]) -> pd.DataFrame:
    """Select model columns with fixed dtypes and fixed category levels.

    Fixed levels matter: LightGBM maps categories by position, so the API must use exactly
    the levels used in training. Values never seen in training become missing.
    """
    missing = [c for c in FEATURES if c not in df.columns]
    if missing:
        raise ValueError(f"missing feature columns: {missing}")
    out = pd.DataFrame(index=df.index)
    for col in FEATURES:
        if col in CATEGORICAL:
            known = df[col].where(df[col].isin(categories[col]))
            out[col] = pd.Categorical(known, categories=categories[col])
        else:
            out[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    return out


def is_festival(ts: pd.Series, start: str, end: str) -> np.ndarray:
    ts = pd.to_datetime(ts)
    return ((ts >= start) & (ts < end)).to_numpy()


def order_time_features(df: pd.DataFrame) -> pd.DataFrame:
    """Order-time features computed in Python for rows that never reach the database
    (for example a test row with an impossible distance). History features stay missing."""
    from delivery.config import HISTORY_FEATURES

    out = df.copy()
    ts = pd.to_datetime(out["order_ts"], errors="coerce")
    out["hour"] = ts.dt.hour
    out["dow"] = ts.dt.dayofweek
    out["is_weekend"] = (ts.dt.dayofweek >= 5).astype(float).where(ts.notna())
    out["is_peak"] = ts.dt.hour.isin(PEAK_HOURS).astype(float).where(ts.notna())
    dist = pd.to_numeric(out["distance_km"], errors="coerce")
    out["distance_band"] = dist.map(lambda km: distance_band(km) if pd.notna(km) and km > 0 else None)
    for col in HISTORY_FEATURES:
        out[col] = np.nan
    return out
