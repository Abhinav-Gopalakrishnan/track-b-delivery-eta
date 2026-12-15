"""Read one or more source CSVs, map them to canonical columns and clean them.

    make data                       -> synthetic: generate.py writes data/raw/orders.csv first
    python -m delivery.cli ingest history.csv dev.csv
                                    -> organiser files, described by $DATASET

Output: data/clean/orders.csv (+ rejected_orders.csv with a reason per row).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from delivery.clean import clean_orders
from delivery.config import settings
from delivery.dataset import load_config, standardise
from delivery.logs import get_logger

log = get_logger(__name__)


def read_files(paths: list[Path], cfg: dict) -> pd.DataFrame:
    frames = []
    for path in paths:
        raw = pd.read_csv(path, low_memory=False)
        log.info("read %s: %d rows, %d columns", path, len(raw), raw.shape[1])
        frames.append(standardise(raw, cfg))
    return pd.concat(frames, ignore_index=True)


def prepare(paths: list[Path]) -> pd.DataFrame:
    cfg = load_config()
    canonical = read_files(paths, cfg)
    clean, rejected = clean_orders(canonical.drop(columns="source_id"), cfg["allowed"])
    out = settings.data_dir / "clean"
    out.mkdir(parents=True, exist_ok=True)
    clean.to_csv(out / "orders.csv", index=False)
    rejected.to_csv(out / "rejected_orders.csv", index=False)
    log.info("wrote %d clean rows and %d rejected rows", len(clean), len(rejected))
    return clean


def main(paths: list[str] | None = None) -> None:
    prepare([Path(p) for p in paths] if paths else [settings.data_dir / "raw" / "orders.csv"])


if __name__ == "__main__":
    main()
