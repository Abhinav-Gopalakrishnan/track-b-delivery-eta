"""Feature ablation on the validation window only (the holdout is never read).

Answers: which feature groups earn their place, overall and on festival days?
Each set is trained on the training window with the tuned settings from models/metadata.json
and scored on the validation window. Output: reports/feature_ablation.json.
"""

from __future__ import annotations

import json

import lightgbm as lgb
import numpy as np
import pandas as pd

from delivery.config import CATEGORICAL, FEATURES, HISTORY_FEATURES, TARGET, settings
from delivery.evaluate import festival_label, load_model
from delivery.features import learn_categories, to_model_frame
from delivery.logs import get_logger
from delivery.train import load_period, windows

log = get_logger(__name__)

RECENT = ["city_orders_last_hour", "zone_avg_delivery_2_4h_ago"]
ORIGINAL_HISTORY = [f for f in HISTORY_FEATURES if f not in RECENT]
BASE = [f for f in FEATURES if f not in ORIGINAL_HISTORY + RECENT + ["is_festival"]]

SETS = {
    "order only (no SQL history, no festival flag)": BASE,
    "+ rider/restaurant/zone history (v1 model)": BASE + ORIGINAL_HISTORY,
    "+ festival flag": BASE + ORIGINAL_HISTORY + ["is_festival"],
    "+ recent conditions (city load, zone delay 2-4h ago)": BASE + ORIGINAL_HISTORY + RECENT,
    "all features except 7-day rider average": [
        feature for feature in FEATURES if feature != "rider_avg_delivery_7d"
    ],
    "all features": FEATURES,
}


def main() -> dict:
    _, meta = load_model()
    params = meta["params"]
    rounds = int(meta["num_boost_round"] / 1.15)  # rounds chosen on validation, before the refit bonus
    valid_start, test_start = windows()
    train = load_period(None, valid_start)
    valid = load_period(valid_start, test_start)
    cats = learn_categories(train)
    x_tr, x_va = to_model_frame(train, cats), to_model_frame(valid, cats)
    y_tr, y_va = train[TARGET].to_numpy(), valid[TARGET].to_numpy()
    period = festival_label(valid)

    rows = []
    for name, cols in SETS.items():
        cat = [c for c in CATEGORICAL if c in cols]
        booster = lgb.train(params, lgb.Dataset(x_tr[cols], y_tr, categorical_feature=cat), num_boost_round=rounds)
        err = np.abs(booster.predict(x_va[cols]) - y_va)
        row = {"features": name, "n_features": len(cols), "valid_mae": round(float(err.mean()), 3)}
        for label in ["festival", "normal"]:
            mask = period == label
            row[f"{label}_mae"] = round(float(err[mask].mean()), 3) if mask.any() else None
        rows.append(row)
        log.info("%-55s %s", name, row)

    out = {"params_from": meta["model_version"], "rounds": rounds,
           "festival_rows_in_validation": int((period == "festival").sum()), "results": rows}
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    (settings.reports_dir / "feature_ablation.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    main()
