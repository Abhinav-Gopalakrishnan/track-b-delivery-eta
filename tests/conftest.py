"""Shared fixtures.

Tests never touch the real model or data folders: a tiny model is trained into a temp
folder so the API tests run anywhere (including CI) in a few seconds.
Database tests are skipped automatically when PostgreSQL is not reachable.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="delivery-tests-"))
os.environ["MODEL_DIR"] = str(_TMP / "models")
os.environ["DATA_DIR"] = str(_TMP / "data")
os.environ["REPORTS_DIR"] = str(_TMP / "reports")
os.environ["PREDICTIONS_DIR"] = str(_TMP / "predictions")

import lightgbm as lgb  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402

from delivery.clean import clean_orders  # noqa: E402
from delivery.config import CATEGORICAL, FEATURES, HISTORY_FEATURES, settings  # noqa: E402
from delivery.features import learn_categories, order_time_features, to_model_frame  # noqa: E402
from delivery.generate import generate  # noqa: E402


@pytest.fixture(scope="session")
def tiny_model() -> Path:
    frames = generate(n_orders=6000, seed=1)
    clean, _ = clean_orders(frames["orders"])
    df = order_time_features(clean)
    df["is_festival"] = 0.0
    categories = learn_categories(df)
    x = to_model_frame(df, categories)
    params = {"objective": "regression", "verbose": -1, "seed": 1}
    booster = lgb.train(params, lgb.Dataset(x, df["delivery_min"], categorical_feature=CATEGORICAL),
                        num_boost_round=60)
    settings.model_dir.mkdir(parents=True, exist_ok=True)
    booster.save_model(str(settings.model_dir / "model.txt"))
    for name, alpha in {"p10": 0.1, "p90": 0.9}.items():
        lgb.train({**params, "objective": "quantile", "alpha": alpha},
                  lgb.Dataset(x, df["delivery_min"], categorical_feature=CATEGORICAL),
                  num_boost_round=30).save_model(str(settings.model_dir / f"model_{name}.txt"))
    meta = {
        "model_version": "test-tiny",
        "features": FEATURES,
        "categories": categories,
        "naive_median_min": float(df["delivery_min"].median()),
        "fallback_values": {c: 1.0 for c in HISTORY_FEATURES},
    }
    (settings.model_dir / "metadata.json").write_text(json.dumps(meta))
    return settings.model_dir


def db_available() -> bool:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=2):
            return True
    except Exception:
        return False


requires_db = pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
