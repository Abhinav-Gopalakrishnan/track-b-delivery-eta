"""Explain what drives the predicted delivery time.

Uses LightGBM's built-in SHAP values (pred_contrib=True) on a sample of the validation
window. Output: reports/drivers.json with
  * global importance: mean |minutes| each feature adds or removes
  * effect by level: average minutes added for each category / bucket
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from delivery.config import CATEGORICAL, FEATURES, settings
from delivery.evaluate import load_model
from delivery.features import to_model_frame
from delivery.logs import get_logger
from delivery.train import load_period, windows

log = get_logger(__name__)

BUCKETS = {
    "distance_km": [0, 2, 4, 7, 10, 25],
    "prep_time_min": [0, 10, 15, 20, 30, 61],
    "active_orders": [-1, 0, 1, 2, 4],
    "rider_rating": [0, 3.8, 4.0, 4.2, 4.4, 5.01],
    "hour": [-1, 5, 10, 14, 17, 22, 23],
}


def main(sample: int = 20000) -> dict:
    booster, meta = load_model()
    valid = load_period(*windows())
    valid = valid.sample(min(sample, len(valid)), random_state=settings.seed)
    x = to_model_frame(valid, meta["categories"])
    contrib = booster.predict(x, pred_contrib=True)
    shap = pd.DataFrame(contrib[:, :-1], columns=FEATURES, index=x.index)
    base = float(contrib[0, -1])

    importance = shap.abs().mean().sort_values(ascending=False).round(3)
    effects: dict[str, dict[str, float]] = {}
    for col in ["traffic", "weather", "vehicle_type", "zone", "distance_km", "prep_time_min",
                "active_orders", "rider_rating", "hour", "is_peak", "is_festival"]:
        key = x[col].astype(object).fillna("(missing)") if col in CATEGORICAL else x[col]
        if col in BUCKETS:
            key = pd.cut(x[col], BUCKETS[col]).astype(str).replace("nan", "(missing)")
        effects[col] = shap[col].groupby(key, observed=True).mean().round(2).to_dict()
        effects[col] = {str(k): float(v) for k, v in effects[col].items() if pd.notna(v)}

    out = {
        "model_version": meta["model_version"],
        "base_minutes": round(base, 2),
        "sample_size": int(len(x)),
        "importance_mean_abs_minutes": importance.to_dict(),
        "effect_minutes_by_level": effects,
    }
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    (settings.reports_dir / "drivers.json").write_text(json.dumps(out, indent=2))
    log.info("top drivers: %s", list(importance.index[:6]))
    return out


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
