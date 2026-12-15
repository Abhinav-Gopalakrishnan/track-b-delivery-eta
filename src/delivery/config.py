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

    # Time-based split. Orders on/after TEST_START are the sealed test set.
    # Orders on/after VALID_START (and before TEST_START) are the validation set.
    data_start: str = "2025-01-01"
    data_end: str = "2026-01-01"  # exclusive
    valid_start: str = "2025-09-01"
    test_start: str = "2025-11-01"

    # Festival season used for the "shifted" slice (new kickoff requirement).
    festival_start: str = "2025-10-15"
    festival_end: str = "2025-11-16"  # exclusive


settings = Settings()

ZONES = ["central", "north", "south", "east", "west", "industrial", "suburb", "old_town"]
WEATHER = ["sunny", "cloudy", "rainy", "stormy", "foggy"]
TRAFFIC = ["low", "medium", "high", "jam"]
VEHICLES = ["bicycle", "scooter", "motorcycle", "ev_scooter"]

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
]
HISTORY_FEATURES = [
    "rider_avg_delivery_prev20",
    "rider_orders_prev",
    "restaurant_avg_delivery_prev50",
    "zone_orders_last_hour",
    "zone_avg_prep_last_hour",
]
FEATURES = RAW_FEATURES + HISTORY_FEATURES
CATEGORICAL = ["weather", "traffic", "vehicle_type", "zone", "distance_band"]
TARGET = "delivery_min"
