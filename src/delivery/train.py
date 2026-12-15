"""Train and compare models on the dev period only (train + validation).

The split dates come from split_manifest.json (written by split.py before any modelling).
Models compared on the validation window, which is never seen in training:
  1. naive baseline: median delivery time of the training period
  2. Ridge regression with one-hot categories and median imputation
  3. LightGBM, tuned with a small random search and early stopping

The winner is refit on train + validation and saved to models/, together with two
quantile models (10th and 90th percentile) that give the API a likely range.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from delivery.config import CATEGORICAL, FEATURES, HISTORY_FEATURES, TARGET, settings
from delivery.db import read_frame
from delivery.features import learn_categories, to_model_frame
from delivery.logs import get_logger
from delivery.split import load_manifest

log = get_logger(__name__)

DEV_QUERY = f"""
    SELECT order_id, order_ts, {", ".join(FEATURES)}, {TARGET}
    FROM order_features
    WHERE order_ts >= %(start)s AND order_ts < %(end)s AND {TARGET} IS NOT NULL
    ORDER BY order_ts, order_id
"""


QUANTILES = {"p10": 0.1, "p90": 0.9}


def windows() -> tuple[str, str]:
    manifest = load_manifest()
    return manifest["valid_start"], manifest["test_start"]


def load_period(start: str | None, end: str) -> pd.DataFrame:
    if end > windows()[1]:
        raise ValueError("training code must never read the sealed test window")
    df = read_frame(DEV_QUERY, {"start": start or "1900-01-01", "end": end})
    df["order_ts"] = pd.to_datetime(df["order_ts"])
    return df


def ridge_model() -> object:
    numeric = [c for c in FEATURES if c not in CATEGORICAL]
    pre = ColumnTransformer(
        [
            ("num", make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler()), numeric),
            ("cat", make_pipeline(SimpleImputer(strategy="constant", fill_value="missing"),
                                  OneHotEncoder(handle_unknown="ignore")), CATEGORICAL),
        ]
    )
    return make_pipeline(pre, Ridge(alpha=1.0))


def _ridge_frame(x: pd.DataFrame) -> pd.DataFrame:
    out = x.copy()
    for col in CATEGORICAL:
        out[col] = out[col].astype(object).where(out[col].notna(), None)
    return out


def tune_lightgbm(x_tr, y_tr, x_va, y_va, n_trials: int, seed: int) -> tuple[dict, int, float, list]:
    rng = np.random.default_rng(seed)
    space = {
        "objective": ["regression_l1", "huber", "regression"],
        "num_leaves": [31, 63, 127, 255],
        "learning_rate": [0.03, 0.05, 0.08],
        "min_child_samples": [20, 50, 100, 200],
        "feature_fraction": [0.7, 0.85, 1.0],
        "lambda_l2": [0.0, 1.0, 5.0],
    }
    # feature_pre_filter=False lets min_child_samples change between trials on one Dataset.
    dtrain = lgb.Dataset(x_tr, y_tr, categorical_feature=CATEGORICAL, free_raw_data=False,
                         params={"feature_pre_filter": False})
    dvalid = lgb.Dataset(x_va, y_va, reference=dtrain)
    trials = []
    best = (None, 0, float("inf"))
    for i in range(n_trials):
        params = {k: v[rng.integers(len(v))] for k, v in space.items()}
        params.update({"metric": "l1", "verbose": -1, "seed": seed, "num_threads": 0,
                       "bagging_fraction": 0.8, "bagging_freq": 1})
        booster = lgb.train(
            params, dtrain, num_boost_round=3000, valid_sets=[dvalid],
            callbacks=[lgb.early_stopping(100, verbose=False)],
        )
        mae = mean_absolute_error(y_va, booster.predict(x_va, num_iteration=booster.best_iteration))
        trials.append({**{k: params[k] for k in space}, "best_iteration": booster.best_iteration,
                       "valid_mae": round(mae, 4)})
        log.info("trial %d/%d valid MAE %.3f %s", i + 1, n_trials, mae, trials[-1])
        if mae < best[2]:
            best = (params, booster.best_iteration, mae)
    return best[0], best[1], best[2], trials


def fit_quantiles(params: dict, rounds: int, x, y) -> dict[str, lgb.Booster]:
    out = {}
    for name, alpha in QUANTILES.items():
        q_params = {**params, "objective": "quantile", "alpha": alpha, "metric": "quantile"}
        out[name] = lgb.train(q_params, lgb.Dataset(x, y, categorical_feature=CATEGORICAL), num_boost_round=rounds)
    return out


def main(n_trials: int | None = None) -> dict:
    n_trials = n_trials or int(__import__("os").environ.get("N_TRIALS", "10"))
    valid_start, test_start = windows()
    train = load_period(None, valid_start)
    valid = load_period(valid_start, test_start)
    assert train["order_ts"].max() < pd.Timestamp(valid_start) <= valid["order_ts"].min()
    log.info("train rows=%d valid rows=%d (valid from %s)", len(train), len(valid), valid_start)

    categories = learn_categories(train)
    x_tr, y_tr = to_model_frame(train, categories), train[TARGET].to_numpy()
    x_va, y_va = to_model_frame(valid, categories), valid[TARGET].to_numpy()

    results = []
    naive = float(np.median(y_tr))
    results.append({"model": "naive median", "valid_mae": mean_absolute_error(y_va, np.full_like(y_va, naive))})

    ridge = ridge_model().fit(_ridge_frame(x_tr), y_tr)
    ridge_mae = mean_absolute_error(y_va, ridge.predict(_ridge_frame(x_va)))
    results.append({"model": "ridge (one-hot)", "valid_mae": ridge_mae})

    default = lgb.train(
        {"objective": "regression", "metric": "l1", "verbose": -1, "seed": settings.seed},
        lgb.Dataset(x_tr, y_tr, categorical_feature=CATEGORICAL), num_boost_round=500,
    )
    default_mae = mean_absolute_error(y_va, default.predict(x_va))
    results.append({"model": "lightgbm (defaults, 500 rounds)", "valid_mae": default_mae})

    params, best_iter, tuned_mae, trials = tune_lightgbm(x_tr, y_tr, x_va, y_va, n_trials, settings.seed)
    results.append({"model": f"lightgbm (tuned, {params['objective']})", "valid_mae": tuned_mae})

    # Ablation: how much do the SQL history features add?
    no_hist = [c for c in FEATURES if c not in HISTORY_FEATURES]
    ablation = lgb.train(
        params, lgb.Dataset(x_tr[no_hist], y_tr, categorical_feature=CATEGORICAL),
        num_boost_round=best_iter,
    )
    results.append({"model": "lightgbm (tuned, no SQL history features)",
                    "valid_mae": mean_absolute_error(y_va, ablation.predict(x_va[no_hist]))})
    for r in results:
        r["valid_mae"] = round(float(r["valid_mae"]), 3)
        log.info("%-45s valid MAE %.3f", r["model"], r["valid_mae"])

    # Range check on validation: quantile models fit on train only, judged on validation.
    q_valid = fit_quantiles(params, best_iter, x_tr, y_tr)
    lo, hi = q_valid["p10"].predict(x_va), q_valid["p90"].predict(x_va)
    interval = {
        "target_coverage": 0.8,
        "valid_coverage": round(float(((y_va >= lo) & (y_va <= hi)).mean()), 4),
        "valid_mean_width_min": round(float(np.mean(hi - lo)), 2),
    }
    log.info("p10-p90 range on validation: coverage %.1f%%, mean width %.1f min",
             interval["valid_coverage"] * 100, interval["valid_mean_width_min"])

    # Refit the winner on train + validation with a few more rounds for the extra data.
    full = pd.concat([x_tr, x_va])
    y_full = np.concatenate([y_tr, y_va])
    final_rounds = int(best_iter * 1.15)
    final = lgb.train(params, lgb.Dataset(full, y_full, categorical_feature=CATEGORICAL),
                      num_boost_round=final_rounds)
    q_final = fit_quantiles(params, final_rounds, full, y_full)

    settings.model_dir.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    fingerprint = (json.dumps({k: str(v) for k, v in params.items()}, sort_keys=True)
                   + ",".join(FEATURES) + manifest["test_ids_sha256"])
    version = "lgbm-" + hashlib.sha256(fingerprint.encode()).hexdigest()[:10]
    final.save_model(str(settings.model_dir / "model.txt"))
    for name, booster in q_final.items():
        booster.save_model(str(settings.model_dir / f"model_{name}.txt"))
    metadata = {
        "model_version": version,
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": manifest.get("dataset"),
        "features": FEATURES,
        "categorical": CATEGORICAL,
        "categories": categories,
        "params": {k: (v.item() if hasattr(v, "item") else v) for k, v in params.items()},
        "num_boost_round": final_rounds,
        "train_window": [str(train["order_ts"].min()), test_start],
        "valid_start": valid_start,
        "naive_median_min": naive,
        # Used by the API when a live feature cannot be fetched.
        "fallback_values": {
            c: (None if full[c].isna().all() else float(np.nanmedian(full[c]))) for c in HISTORY_FEATURES
        },
        "interval": interval,
        "comparison": results,
    }
    (settings.model_dir / "metadata.json").write_text(json.dumps(metadata, indent=2))
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    (settings.reports_dir / "model_comparison.json").write_text(
        json.dumps({"results": results, "interval": interval, "tuning_trials": trials}, indent=2, default=str)
    )
    log.info("saved model %s (%d rounds)", version, final_rounds)
    return metadata


if __name__ == "__main__":
    main()
