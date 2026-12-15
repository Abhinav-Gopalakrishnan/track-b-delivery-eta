"""Predict the sealed test window, score it, and break the errors down.

Steps:
  predict  -> predictions/test_predictions.csv (order_id, predicted_delivery_min)
  score    -> MAE against data/sealed/test_labels.csv, next to the naive baseline
  slices   -> MAE by festival/normal, traffic, weather, distance, hour, zone, history, missing data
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

log = get_logger(__name__)

PRED_FILE = "test_predictions.csv"


def load_model() -> tuple[lgb.Booster, dict]:
    booster = lgb.Booster(model_file=str(settings.model_dir / "model.txt"))
    meta = json.loads((settings.model_dir / "metadata.json").read_text())
    return booster, meta


def predict_test() -> pd.DataFrame:
    """Uses only feature columns of the test window. Labels are not read here."""
    booster, meta = load_model()
    cols = ", ".join(FEATURES)
    df = read_frame(
        f"SELECT order_id, order_ts, {cols} FROM order_features "
        "WHERE order_ts >= %(start)s ORDER BY order_id",
        {"start": settings.test_start},
    )
    pred = booster.predict(to_model_frame(df))
    out = pd.DataFrame({"order_id": df["order_id"], "predicted_delivery_min": np.round(pred, 2)})
    settings.predictions_dir.mkdir(parents=True, exist_ok=True)
    out.to_csv(settings.predictions_dir / PRED_FILE, index=False)
    log.info("wrote %d predictions with model %s", len(out), meta["model_version"])
    return df.assign(predicted=pred)


def score(predictions: pd.DataFrame, labels: pd.DataFrame, naive_value: float) -> dict:
    merged = labels.merge(predictions, on="order_id", how="left", validate="one_to_one")
    if merged["predicted_delivery_min"].isna().any():
        raise ValueError(f"{merged['predicted_delivery_min'].isna().sum()} test orders have no prediction")
    err = (merged["predicted_delivery_min"] - merged[TARGET]).abs()
    return {
        "n": int(len(merged)),
        "mae": round(float(err.mean()), 3),
        "naive_baseline_mae": round(float((merged[TARGET] - naive_value).abs().mean()), 3),
        "median_abs_error": round(float(err.median()), 3),
        "p90_abs_error": round(float(err.quantile(0.9)), 3),
        "share_within_5_min": round(float((err <= 5).mean()), 4),
        "share_late_by_10_plus": round(float((merged[TARGET] - merged["predicted_delivery_min"] >= 10).mean()), 4),
        "mean_error_signed": round(float((merged["predicted_delivery_min"] - merged[TARGET]).mean()), 3),
    }


def slice_table(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["abs_err"] = (df["predicted"] - df[TARGET]).abs()
    df["signed_err"] = df["predicted"] - df[TARGET]
    df["period"] = np.where(
        is_festival(df["order_ts"], settings.festival_start, settings.festival_end), "festival", "normal"
    )
    df["hour_band"] = pd.cut(df["hour"], [-1, 5, 10, 14, 17, 22, 23],
                             labels=["00-05", "06-10", "11-14", "15-17", "18-22", "23"])
    df["rider_history"] = pd.cut(df["rider_orders_prev"], [-1, 4, 50, 10**9],
                                 labels=["<5 orders", "5-50", ">50"])
    df["missing_inputs"] = np.where(
        df[["weather", "traffic", "rider_rating", "prep_time_min"]].isna().any(axis=1), "some missing", "complete"
    )
    df["weather"] = df["weather"].fillna("(missing)")
    df["traffic"] = df["traffic"].fillna("(missing)")
    rows = []
    for col in ["period", "traffic", "weather", "distance_band", "hour_band", "zone",
                "vehicle_type", "active_orders", "rider_history", "missing_inputs"]:
        g = df.groupby(col, observed=True).agg(
            n=("abs_err", "size"), mae=("abs_err", "mean"), bias=("signed_err", "mean")
        )
        for level, r in g.iterrows():
            rows.append({"slice": col, "level": str(level), "n": int(r["n"]),
                         "mae": round(r["mae"], 3), "bias": round(r["bias"], 3)})
    return pd.DataFrame(rows)


def main() -> dict:
    df = predict_test()
    _, meta = load_model()
    labels = pd.read_csv(settings.data_dir / "sealed" / "test_labels.csv")
    preds = pd.read_csv(settings.predictions_dir / PRED_FILE)
    result = score(preds, labels, meta["naive_median_min"])
    df = df.merge(labels, on="order_id")
    slices = slice_table(df)

    worst = df.assign(abs_err=(df["predicted"] - df[TARGET]).abs()).nlargest(200, "abs_err")
    result["worst_200_mean_under_prediction_min"] = round(float((worst[TARGET] - worst["predicted"]).mean()), 2)
    result["worst_200_share_under_predicted"] = round(float((worst[TARGET] > worst["predicted"]).mean()), 3)
    result["model_version"] = meta["model_version"]

    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    (settings.reports_dir / "test_metrics.json").write_text(json.dumps(result, indent=2))
    slices.to_csv(settings.reports_dir / "error_slices.csv", index=False)
    log.info("sealed test MAE %.3f min (naive %.3f)", result["mae"], result["naive_baseline_mae"])
    return result


if __name__ == "__main__":
    main()
