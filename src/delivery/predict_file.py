"""Predict an unlabelled test file (the organiser's 17:00 release) and write the predictions
file in the template format given by the dataset config.

    DATASET=datasets/<name>.json python -m delivery.cli predict-file data/raw/test.csv

How it works:
  1. map the file to canonical columns and validate it (dataset.py, clean.py)
  2. append its valid rows to `orders` with delivery_min NULL, as orders "in flight", so
     the SAME SQL window features are computed for them from earlier history
     (orders already in the table are not inserted twice)
  3. rows that cannot go into the database (impossible distance, missing time or zone) still
     get a prediction, from order-time features only, and are counted in the log
  4. every input row gets exactly one prediction, in the input order
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from delivery.clean import clean_orders
from delivery.config import FEATURES, settings
from delivery.dataset import load_config, standardise
from delivery.db import connect, read_frame
from delivery.evaluate import load_model, predict_frame
from delivery.features import order_time_features
from delivery.load import build_features, insert_orders
from delivery.logs import get_logger

log = get_logger(__name__)


def existing_ids(ids: list[int]) -> set[int]:
    df = read_frame("SELECT order_id FROM orders WHERE order_id = ANY(%(ids)s)", {"ids": ids})
    return set(df["order_id"].tolist())


def predict_file(path: Path) -> pd.DataFrame:
    cfg = load_config()
    booster, meta = load_model()
    raw = pd.read_csv(path, low_memory=False)
    canonical = standardise(raw, cfg)
    canonical["delivery_min"] = np.nan  # never use a label, even if the file has one
    source_ids = canonical["source_id"]
    clean, rejected = clean_orders(canonical.drop(columns="source_id"), cfg["allowed"], require_target=False)
    log.info("%s: %d rows, %d valid, %d predicted without history", path.name, len(raw), len(clean), len(rejected))

    new = clean[~clean["order_id"].isin(existing_ids(clean["order_id"].tolist()))]
    if len(new):
        with connect() as conn:
            insert_orders(conn, new)
            conn.commit()
        log.info("appended %d new orders (delivery unknown) and rebuilt features", len(new))
        build_features()

    features = read_frame(
        f"SELECT order_id, order_ts, {', '.join(FEATURES)} FROM order_features WHERE order_id = ANY(%(ids)s)",
        {"ids": clean["order_id"].tolist()},
    )
    db_part = predict_frame(features, booster, meta)

    rows = canonical.drop(columns="source_id")
    fallback_ids = set(rows["order_id"]) - set(db_part["order_id"])
    fallback_rows = rows[rows["order_id"].isin(fallback_ids)].drop_duplicates("order_id")
    parts = [db_part]
    if len(fallback_rows):
        parts.append(predict_frame(order_time_features(fallback_rows), booster, meta))
    preds = pd.concat(parts).drop_duplicates("order_id").set_index("order_id")

    out_cfg = cfg["predictions"]
    value = rows["order_id"].map(preds["predicted_delivery_min"])
    if value.isna().any():
        log.warning("%d rows had no prediction; using the training median", int(value.isna().sum()))
        value = value.fillna(round(meta["naive_median_min"], 2))
    out = pd.DataFrame({out_cfg["id_column"]: source_ids.to_numpy(), out_cfg["value_column"]: value.to_numpy()})
    if len(out) != len(raw):
        raise AssertionError("predictions must have exactly one row per input row")

    settings.predictions_dir.mkdir(parents=True, exist_ok=True)
    target = settings.predictions_dir / out_cfg["file"]
    out.to_csv(target, index=False)
    log.info("wrote %s: %d rows, columns %s", target, len(out), list(out.columns))
    return out


def main(paths: list[str] | None = None) -> None:
    paths = paths or sys.argv[1:]
    if len(paths) != 1:
        raise SystemExit("usage: python -m delivery.cli predict-file <unlabelled_test.csv>")
    predict_file(Path(paths[0]))


if __name__ == "__main__":
    main()
