"""Time-based split and holdout sealing.

Run this BEFORE any modelling. It writes:
  data/sealed/test_labels.csv   order_id + true delivery_min for the holdout window
  split_manifest.json           cut-off dates, row counts and a hash of the holdout ids (committed)

Every later step reads the cut-off dates from split_manifest.json, so the split is decided
once, here. SPLIT_MODE=fixed uses VALID_START/TEST_START; SPLIT_MODE=auto puts the latest
15% of orders into the holdout and the 15% before that into validation (used for
organiser data, whose dates we do not know in advance).
"""

from __future__ import annotations

import hashlib
import json

import pandas as pd

from delivery.config import settings
from delivery.logs import get_logger

log = get_logger(__name__)

MIN_TEST_SHARE = 0.15


def cutoffs(order_ts: pd.Series) -> tuple[str, str]:
    if settings.split_mode == "auto":
        ts = pd.to_datetime(order_ts).sort_values()
        valid = ts.quantile(0.70).floor("D")
        test = ts.quantile(0.85).floor("D")
        return valid.strftime("%Y-%m-%d"), test.strftime("%Y-%m-%d")
    return settings.valid_start, settings.test_start


def assign_split(order_ts: pd.Series, valid_start: str, test_start: str) -> pd.Series:
    ts = pd.to_datetime(order_ts)
    split = pd.Series("train", index=ts.index)
    split[ts >= valid_start] = "valid"
    split[ts >= test_start] = "test"
    return split


def hash_test_ids(ids: pd.Series) -> str:
    joined = ",".join(str(i) for i in sorted(ids.tolist()))
    return hashlib.sha256(joined.encode()).hexdigest()


def load_manifest() -> dict:
    if not settings.split_manifest.exists():
        raise FileNotFoundError(settings.split_manifest)
    return json.loads(settings.split_manifest.read_text())


def main() -> None:
    clean = pd.read_csv(settings.data_dir / "clean" / "orders.csv", parse_dates=["order_ts"])
    clean = clean[clean["delivery_min"].notna()]
    valid_start, test_start = cutoffs(clean["order_ts"])
    split = assign_split(clean["order_ts"], valid_start, test_start)
    counts = split.value_counts().to_dict()
    test = clean.loc[split == "test", ["order_id", "delivery_min"]]
    share = len(test) / len(clean)
    if share < MIN_TEST_SHARE:
        raise ValueError(f"holdout share {share:.1%} is below {MIN_TEST_SHARE:.0%}; move TEST_START earlier")

    sealed = settings.data_dir / "sealed"
    sealed.mkdir(parents=True, exist_ok=True)
    test.to_csv(sealed / "test_labels.csv", index=False)

    manifest = {
        "dataset": settings.dataset.name,
        "seed": settings.seed,
        "split_mode": settings.split_mode,
        "rule": "time-based: train < valid_start <= valid < test_start <= holdout",
        "valid_start": valid_start,
        "test_start": test_start,
        "counts": {k: int(v) for k, v in counts.items()},
        "test_share": round(share, 4),
        "test_ids_sha256": hash_test_ids(test["order_id"]),
    }
    settings.split_manifest.write_text(json.dumps(manifest, indent=2) + "\n")
    log.info("split %s at %s / %s: %s, holdout share %.1f%%", settings.split_mode, valid_start,
             test_start, counts, share * 100)


if __name__ == "__main__":
    main()
