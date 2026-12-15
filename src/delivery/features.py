"""Python-side feature logic.

The batch features are computed in SQL (db/features.sql). The API receives single orders,
so the same order-time features are rebuilt here. tests/test_features.py checks that both
give identical values.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from delivery.config import (
    CATEGORICAL,
    FEATURES,
    TRAFFIC,
    VEHICLES,
    WEATHER,
    ZONES,
)

DISTANCE_BANDS = ["0-2km", "2-4km", "4-7km", "7km+"]
PEAK_HOURS = (12, 13, 19, 20, 21)
CATEGORIES = {
    "weather": WEATHER,
    "traffic": TRAFFIC,
    "vehicle_type": VEHICLES,
    "zone": ZONES,
    "distance_band": DISTANCE_BANDS,
}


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


def to_model_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Select model columns with fixed dtypes and fixed category levels.

    Fixed levels matter: LightGBM maps categories by position, so the API must
    use exactly the levels used in training.
    """
    missing = [c for c in FEATURES if c not in df.columns]
    if missing:
        raise ValueError(f"missing feature columns: {missing}")
    out = pd.DataFrame(index=df.index)
    for col in FEATURES:
        if col in CATEGORICAL:
            known = df[col].where(df[col].isin(CATEGORIES[col]))
            out[col] = pd.Categorical(known, categories=CATEGORIES[col])
        else:
            out[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    return out


def is_festival(ts: pd.Series, start: str, end: str) -> np.ndarray:
    ts = pd.to_datetime(ts)
    return ((ts >= start) & (ts < end)).to_numpy()
