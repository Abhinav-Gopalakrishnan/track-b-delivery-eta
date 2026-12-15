"""Central configuration. Every value can be overridden with an environment variable."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: _env(
            "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/delivery"
        )
    )
    seed: int = field(default_factory=lambda: int(_env("SEED", "42")))
    n_orders: int = field(default_factory=lambda: int(_env("N_ORDERS", "500000")))
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", str(ROOT / "data"))))
    model_dir: Path = field(default_factory=lambda: Path(_env("MODEL_DIR", str(ROOT / "models"))))
    reports_dir: Path = field(
        default_factory=lambda: Path(_env("REPORTS_DIR", str(ROOT / "reports")))
    )
    predictions_dir: Path = field(
        default_factory=lambda: Path(_env("PREDICTIONS_DIR", str(ROOT / "predictions")))
    )
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
    # Which dataset description to use (column names, allowed values, output format).
    dataset: Path = field(
        default_factory=lambda: Path(_env("DATASET", str(ROOT / "datasets" / "synthetic.json")))
    )

    # Where split.py records the split (committed for the main run; rehearsals use a temp file).
    split_manifest: Path = field(
        default_factory=lambda: Path(_env("SPLIT_MANIFEST", str(ROOT / "split_manifest.json")))
    )

    # Time-based split. SPLIT_MODE=fixed uses the dates below; SPLIT_MODE=auto puts the
    # last 30% of orders (by time) into validation + holdout, 15% each. split.py writes the
    # dates it used to split_manifest.json, and every later step reads them from there.
    split_mode: str = field(default_factory=lambda: _env("SPLIT_MODE", "fixed"))
    valid_start: str = field(default_factory=lambda: _env("VALID_START", "2025-09-01"))
    test_start: str = field(default_factory=lambda: _env("TEST_START", "2025-11-01"))

    # Synthetic generator's date range.
    data_start: str = "2025-01-01"
    data_end: str = "2026-01-01"  # exclusive

    # Festival season used for the "shifted" slice (new kickoff requirement).
    festival_start: str = field(default_factory=lambda: _env("FESTIVAL_START", "2025-10-15"))
    festival_end: str = field(default_factory=lambda: _env("FESTIVAL_END", "2025-11-16"))  # exclusive


settings = Settings()

# Values used by the synthetic generator. Real datasets declare their own allowed values
# in datasets/*.json; zones are taken from the data itself.
ZONES = ["central", "north", "south", "east", "west", "industrial", "suburb", "old_town"]
WEATHER = ["sunny", "cloudy", "rainy", "stormy", "foggy"]
TRAFFIC = ["low", "medium", "high", "jam"]
VEHICLES = ["bicycle", "scooter", "motorcycle", "ev_scooter"]
CHECKED_CATEGORIES = ["weather", "traffic", "vehicle_type"]

# Columns the model receives. The first block is known when the order is placed;
# the second block is computed in SQL from earlier orders only.
RAW_FEATURES = [
    "distance_km",
    "prep_time_min",
    "rider_rating",
    "active_orders",
    "weather",
    "traffic",
    "vehicle_type",
    "zone",
    "hour",
    "dow",
    "is_weekend",
    "is_peak",
    "distance_band",
    "is_festival",
]
HISTORY_FEATURES = [
    "rider_avg_delivery_prev20",
    "rider_orders_prev",
    "rider_avg_delivery_7d",
    "restaurant_avg_delivery_prev50",
    "zone_orders_last_hour",
    "zone_avg_prep_last_hour",
    "city_orders_last_hour",
    "zone_avg_delivery_2_4h_ago",
]
FEATURES = RAW_FEATURES + HISTORY_FEATURES
CATEGORICAL = ["weather", "traffic", "vehicle_type", "zone", "distance_band"]
TARGET = "delivery_min"
