"""Predict the sealed holdout window, score it once, and break the errors down.

Steps:
  predict  -> predictions/holdout_predictions.csv (order_id, predicted_delivery_min, p10, p90)
  score    -> MAE against data/sealed/test_labels.csv, next to the naive baseline
  slices   -> MAE by festival/normal, traffic, weather, distance, hour, zone, history, missing data
  extras   -> p10-p90 range coverage, and a simulated cold start (rider/restaurant history hidden)

The organiser's unlabelled test file is handled by predict_file.py, not here.
"""

from __future__ import annotations

import json

import lightgbm as lgb
import numpy as np
import pandas as pd

from delivery.config import FEATURES, TARGET, settings
from delivery.db import read_frame
from delivery.features import is_festival, to_model_frame
from delivery.logs import get_logger
from delivery.split import load_manifest

log = get_logger(__name__)

PRED_FILE = "holdout_predictions.csv"
COLD_START = ["rider_avg_delivery_prev20", "rider_orders_prev", "restaurant_avg_delivery_prev50"]


def load_model() -> tuple[lgb.Booster, dict]:
    booster = lgb.Booster(model_file=str(settings.model_dir / "model.txt"))
    meta = json.loads((settings.model_dir / "metadata.json").read_text())
    return booster, meta


def load_quantiles() -> dict[str, lgb.Booster]:
    out = {}
    for name in ["p10", "p90"]:
        path = settings.model_dir / f"model_{name}.txt"
        if path.exists():
            out[name] = lgb.Booster(model_file=str(path))
    return out


def predict_frame(df: pd.DataFrame, booster: lgb.Booster, meta: dict) -> pd.DataFrame:
    """Point estimate plus p10/p90 range, clipped to the range the database allows."""
    x = to_model_frame(df, meta["categories"])
    out = pd.DataFrame({"order_id": df["order_id"].to_numpy()}, index=df.index)
    out["predicted_delivery_min"] = np.clip(booster.predict(x), 5, 240).round(2)
    for name, q in load_quantiles().items():
        out[name] = np.clip(q.predict(x), 5, 240).round(1)
    if {"p10", "p90"} <= set(out):
        point = out["predicted_delivery_min"]
        out["p10"] = np.minimum(out["p10"], point)  # keep the range around the estimate
        out["p90"] = np.maximum(out["p90"], point)
    return out


def predict_holdout() -> pd.DataFrame:
    """Reads the holdout ids (not their labels) and the holdout rows' features."""
    booster, meta = load_model()
    ids = pd.read_csv(settings.data_dir / "sealed" / "test_labels.csv", usecols=["order_id"])["order_id"]
    df = read_frame(
        f"SELECT order_id, order_ts, {', '.join(FEATURES)} FROM order_features "
        "WHERE order_ts >= %(start)s AND order_id = ANY(%(ids)s) ORDER BY order_id",
        {"start": load_manifest()["test_start"], "ids": ids.tolist()},
    )
    preds = predict_frame(df, booster, meta)
    settings.predictions_dir.mkdir(parents=True, exist_ok=True)
    preds.to_csv(settings.predictions_dir / PRED_FILE, index=False)
    log.info("wrote %d holdout predictions with model %s", len(preds), meta["model_version"])
    return df.assign(predicted=preds["predicted_delivery_min"].to_numpy())


def score(predictions: pd.DataFrame, labels: pd.DataFrame, naive_value: float) -> dict:
    merged = labels.merge(predictions, on="order_id", how="left", validate="one_to_one")
    if merged["predicted_delivery_min"].isna().any():
        raise ValueError(f"{merged['predicted_delivery_min'].isna().sum()} test orders have no prediction")
    err = (merged["predicted_delivery_min"] - merged[TARGET]).abs()
    result = {
        "n": int(len(merged)),
        "mae": round(float(err.mean()), 3),
        "naive_baseline_mae": round(float((merged[TARGET] - naive_value).abs().mean()), 3),
        "median_abs_error": round(float(err.median()), 3),
        "p90_abs_error": round(float(err.quantile(0.9)), 3),
        "share_within_5_min": round(float((err <= 5).mean()), 4),
        "share_within_10_min": round(float((err <= 10).mean()), 4),
        "share_late_by_10_plus": round(float((merged[TARGET] - merged["predicted_delivery_min"] >= 10).mean()), 4),
        "mean_error_signed": round(float((merged["predicted_delivery_min"] - merged[TARGET]).mean()), 3),
    }
    if {"p10", "p90"} <= set(merged):
        inside = (merged[TARGET] >= merged["p10"]) & (merged[TARGET] <= merged["p90"])
        result["range_p10_p90_coverage"] = round(float(inside.mean()), 4)
        result["range_mean_width_min"] = round(float((merged["p90"] - merged["p10"]).mean()), 2)
    return result


def festival_label(df: pd.DataFrame) -> np.ndarray:
    """Use the data's festival flag when it has one, otherwise the configured calendar."""
    if "is_festival" in df and df["is_festival"].notna().any():
        return np.where(df["is_festival"] == 1, "festival", "normal")
    return np.where(is_festival(df["order_ts"], settings.festival_start, settings.festival_end), "festival", "normal")


def slice_table(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["abs_err"] = (df["predicted"] - df[TARGET]).abs()
    df["signed_err"] = df["predicted"] - df[TARGET]
    df["period"] = festival_label(df)
    df["week"] = pd.to_datetime(df["order_ts"]).dt.to_period("W").dt.start_time.dt.strftime("%Y-%m-%d")
    df["hour_band"] = pd.cut(df["hour"], [-1, 5, 10, 14, 17, 22, 23],
                             labels=["00-05", "06-10", "11-14", "15-17", "18-22", "23"])
    df["rider_history"] = pd.cut(df["rider_orders_prev"], [-1, 4, 50, 10**9],
                                 labels=["<5 orders", "5-50", ">50"])
    df["missing_inputs"] = np.where(
        df[["weather", "traffic", "rider_rating", "prep_time_min"]].isna().any(axis=1), "some missing", "complete"
    )
    for col in ["weather", "traffic", "vehicle_type"]:
        df[col] = df[col].fillna("(missing)")
    rows = []
    for col in ["period", "week", "traffic", "weather", "distance_band", "hour_band", "zone",
                "vehicle_type", "active_orders", "rider_history", "missing_inputs"]:
        g = df.groupby(col, observed=True).agg(
            n=("abs_err", "size"), mae=("abs_err", "mean"), bias=("signed_err", "mean")
        )
        for level, r in g.iterrows():
            rows.append({"slice": col, "level": str(level), "n": int(r["n"]),
                         "mae": round(r["mae"], 3), "bias": round(r["bias"], 3)})
    return pd.DataFrame(rows)


def cold_start_mae(df: pd.DataFrame, booster: lgb.Booster, meta: dict) -> float | None:
    """MAE if every holdout order came from a rider and restaurant with no history."""
    if df[COLD_START].isna().all().all():
        return None
    masked = df.copy()
    masked[COLD_START] = np.nan
    masked.loc[:, "rider_orders_prev"] = 0.0
    pred = booster.predict(to_model_frame(masked, meta["categories"]))
    return round(float(np.abs(pred - df[TARGET]).mean()), 3)


def main() -> dict:
    df = predict_holdout()
    booster, meta = load_model()
    labels = pd.read_csv(settings.data_dir / "sealed" / "test_labels.csv")
    preds = pd.read_csv(settings.predictions_dir / PRED_FILE)
    result = score(preds, labels, meta["naive_median_min"])
    df = df.merge(labels, on="order_id")
    slices = slice_table(df)

    worst = df.assign(abs_err=(df["predicted"] - df[TARGET]).abs()).nlargest(200, "abs_err")
    result["worst_200_mean_under_prediction_min"] = round(float((worst[TARGET] - worst["predicted"]).mean()), 2)
    result["worst_200_share_under_predicted"] = round(float((worst[TARGET] > worst["predicted"]).mean()), 3)
    result["share_off_by_15_plus"] = round(float((df["predicted"] - df[TARGET]).abs().gt(15).mean()), 4)
    result["cold_start_mae"] = cold_start_mae(df, booster, meta)
    result["model_version"] = meta["model_version"]

    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    (settings.reports_dir / "test_metrics.json").write_text(json.dumps(result, indent=2))
    slices.to_csv(settings.reports_dir / "error_slices.csv", index=False)
    log.info("holdout MAE %.3f min (naive %.3f), range coverage %s, cold-start MAE %s",
             result["mae"], result["naive_baseline_mae"], result.get("range_p10_p90_coverage"),
             result["cold_start_mae"])
    return result


if __name__ == "__main__":
    main()
