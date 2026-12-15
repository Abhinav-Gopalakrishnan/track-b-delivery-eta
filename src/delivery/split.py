"""Time-based split and test-set sealing.

Run this BEFORE any modelling. It writes:
  data/sealed/test_labels.csv   order_id + true delivery_min for the sealed test window
  split_manifest.json           cut-off dates, row counts and a hash of the test ids (committed)

The test window is the latest period, so the model is always judged on the future.
"""

from __future__ import annotations

import hashlib
import json

import pandas as pd

from delivery.config import ROOT, settings
from delivery.logs import get_logger

log = get_logger(__name__)

MANIFEST = ROOT / "split_manifest.json"


def assign_split(order_ts: pd.Series) -> pd.Series:
    ts = pd.to_datetime(order_ts)
    split = pd.Series("train", index=ts.index)
    split[ts >= settings.valid_start] = "valid"
    split[ts >= settings.test_start] = "test"
    return split


def hash_test_ids(ids: pd.Series) -> str:
    joined = ",".join(str(i) for i in sorted(ids.tolist()))
    return hashlib.sha256(joined.encode()).hexdigest()


def main() -> None:
    clean = pd.read_csv(settings.data_dir / "clean" / "orders.csv", parse_dates=["order_ts"])
    split = assign_split(clean["order_ts"])
    counts = split.value_counts().to_dict()
    test = clean.loc[split == "test", ["order_id", "delivery_min"]]
    share = len(test) / len(clean)
    if share < 0.15:
        raise ValueError(f"test share {share:.1%} is below the required 15%")

    sealed = settings.data_dir / "sealed"
    sealed.mkdir(parents=True, exist_ok=True)
    test.to_csv(sealed / "test_labels.csv", index=False)

    manifest = {
        "seed": settings.seed,
        "n_orders_requested": settings.n_orders,
        "rule": "time-based: train < valid_start <= valid < test_start <= test",
        "valid_start": settings.valid_start,
        "test_start": settings.test_start,
        "counts": {k: int(v) for k, v in counts.items()},
        "test_share": round(share, 4),
        "test_ids_sha256": hash_test_ids(test["order_id"]),
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    log.info("split counts %s, test share %.1f%%", counts, share * 100)


if __name__ == "__main__":
    main()
