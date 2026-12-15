"""Generator, cleaning and split logic."""

from __future__ import annotations

import pandas as pd
import pytest

from delivery.clean import clean_orders, normalise_category
from delivery.config import WEATHER, settings
from delivery.generate import generate
from delivery.split import assign_split, hash_test_ids


@pytest.fixture(scope="module")
def frames():
    return generate(n_orders=5000, seed=7)


def test_generator_is_deterministic():
    a = generate(n_orders=500, seed=3)["orders"]
    b = generate(n_orders=500, seed=3)["orders"]
    pd.testing.assert_frame_equal(a, b)


def test_generator_relationships_are_realistic(frames):
    clean, _ = clean_orders(frames["orders"])
    by_traffic = clean.groupby("traffic")["delivery_min"].mean()
    assert by_traffic["low"] < by_traffic["medium"] < by_traffic["high"] < by_traffic["jam"]
    far = clean["distance_km"] > 7
    assert clean.loc[far, "delivery_min"].mean() > clean.loc[~far, "delivery_min"].mean()


@pytest.mark.parametrize(
    "raw,expected", [(" RAINY ", "rainy"), ("Sunny", "sunny"), ("hail", None), (None, None), (float("nan"), None)]
)
def test_normalise_category(raw, expected):
    assert normalise_category(raw, WEATHER) == expected


def test_cleaning_rejects_bad_rows_and_keeps_missing_values():
    raw = pd.DataFrame(
        {
            "order_id": [1, 1, 2, 3, 4],
            "order_ts": ["2025-01-01 10:00:00"] * 5,
            "restaurant_id": [1] * 5,
            "rider_id": [1] * 5,
            "zone": ["central", "central", "central", "central", "Central "],
            "distance_km": [2.0, 2.0, -1.0, 3.0, 4.0],
            "prep_time_min": [10, 10, 10, 10, None],
            "weather": ["sunny", "sunny", "sunny", "sunny", None],
            "traffic": ["low"] * 5,
            "rider_rating": [4.5, 4.5, 4.5, 4.5, None],
            "active_orders": [0] * 5,
            "vehicle_type": ["scooter"] * 5,
            "delivery_min": [30.0, 30.0, 30.0, 999.0, 41.0],
        }
    )
    clean, rejected = clean_orders(raw)
    assert clean["order_id"].tolist() == [1, 4]
    assert set(rejected["reject_reason"]) == {"duplicate_order_id", "bad_distance", "impossible_delivery_time"}
    row4 = clean.set_index("order_id").loc[4]
    assert row4["zone"] == "central"
    assert pd.isna(row4["weather"]) and pd.isna(row4["rider_rating"]) and pd.isna(row4["prep_time_min"])


def test_split_is_strictly_time_ordered():
    ts = pd.Series(pd.to_datetime([
        "2025-08-31 23:59:59", f"{settings.valid_start} 00:00:00", "2025-10-31 23:59:59",
        f"{settings.test_start} 00:00:00", "2025-12-31 00:00:00",
    ]))
    assert assign_split(ts, settings.valid_start, settings.test_start).tolist() == [
        "train", "valid", "valid", "test", "test"]


def test_hash_of_test_ids_is_order_independent():
    assert hash_test_ids(pd.Series([3, 1, 2])) == hash_test_ids(pd.Series([1, 2, 3]))
