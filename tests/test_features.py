"""Feature logic: Python helpers, SQL window features (no leakage), and SQL/Python parity."""

from __future__ import annotations

import numpy as np
import pandas as pd
import psycopg
import pytest

from conftest import requires_db
from delivery.config import FEATURES, settings
from delivery.db import SQL_DIR
from delivery.features import distance_band, time_features, to_model_frame
from delivery.train import load_period


@pytest.mark.parametrize(
    "km,band", [(0.3, "0-2km"), (1.99, "0-2km"), (2.0, "2-4km"), (6.9, "4-7km"), (7.0, "7km+"), (19, "7km+")]
)
def test_distance_band_edges(km, band):
    assert distance_band(km) == band


def test_time_features_saturday_dinner():
    f = time_features(pd.Timestamp("2025-12-20 20:15"))  # a Saturday
    assert f == {"hour": 20, "dow": 5, "is_weekend": 1, "is_peak": 1}


def test_model_frame_uses_fixed_categories_and_maps_unknown_to_missing():
    row = {c: 1.0 for c in FEATURES}
    row.update(weather="hail", traffic="jam", vehicle_type="scooter", zone="central", distance_band="2-4km")
    frame = to_model_frame(pd.DataFrame([row]))
    assert list(frame["traffic"].cat.categories) == ["low", "medium", "high", "jam"]
    assert pd.isna(frame.loc[0, "weather"])


def test_model_frame_rejects_missing_columns():
    with pytest.raises(ValueError, match="missing feature columns"):
        to_model_frame(pd.DataFrame([{"distance_km": 1.0}]))


def test_training_loader_refuses_the_sealed_test_window():
    with pytest.raises(ValueError, match="sealed test window"):
        load_period(settings.valid_start, "2025-12-31")


# ---------------------------------------------------------------- SQL window features

ORDERS = [
    # order_id, ts, rider, zone, prep, delivery
    (1, "2025-03-01 12:00:00", 1, "central", 10, 30.0),
    (2, "2025-03-01 12:20:00", 1, "central", 20, 40.0),
    (3, "2025-03-01 12:50:00", 1, "central", 30, 50.0),
    (4, "2025-03-01 12:30:00", 2, "central", 12, 25.0),
    (5, "2025-03-01 14:00:00", 2, "central", 14, 33.0),
]


def _build(conn: psycopg.Connection, last_delivery: float) -> pd.DataFrame:
    conn.execute("DROP SCHEMA IF EXISTS fx_test CASCADE; CREATE SCHEMA fx_test; SET search_path TO fx_test")
    conn.execute((SQL_DIR / "schema.sql").read_text())
    conn.execute("INSERT INTO zones VALUES ('central', 1.0)")
    conn.execute("INSERT INTO restaurants VALUES (1, 'central')")
    conn.execute("INSERT INTO riders VALUES (1, 'central', 'scooter'), (2, 'central', 'bicycle')")
    for oid, ts, rider, zone, prep, delivery in ORDERS:
        if oid == 3:
            delivery = last_delivery
        conn.execute(
            "INSERT INTO orders VALUES (%s, %s, 1, %s, %s, 3.0, %s, 'sunny', 'low', 4.5, 0, %s)",
            (oid, ts, rider, zone, prep, delivery),
        )
    conn.execute((SQL_DIR / "features.sql").read_text())
    cur = conn.execute("SELECT * FROM order_features ORDER BY order_id")
    return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description]).set_index("order_id")


@pytest.fixture()
def fx_conn():
    conn = psycopg.connect(settings.database_url, autocommit=True)
    yield conn
    conn.execute("DROP SCHEMA IF EXISTS fx_test CASCADE")
    conn.close()


@requires_db
def test_rider_history_uses_only_earlier_orders(fx_conn):
    f = _build(fx_conn, last_delivery=50.0)
    assert pd.isna(f.loc[1, "rider_avg_delivery_prev20"])
    assert f.loc[1, "rider_orders_prev"] == 0
    assert f.loc[2, "rider_avg_delivery_prev20"] == pytest.approx(30.0)
    assert f.loc[3, "rider_avg_delivery_prev20"] == pytest.approx(35.0)
    assert f.loc[3, "rider_orders_prev"] == 2


@requires_db
def test_changing_an_outcome_never_changes_its_own_or_earlier_features(fx_conn):
    a = _build(fx_conn, last_delivery=50.0)
    b = _build(fx_conn, last_delivery=200.0)
    history_cols = ["rider_avg_delivery_prev20", "restaurant_avg_delivery_prev50"]
    # Order 3 is the last order of rider 1; order 5 (later, restaurant 1) may change.
    pd.testing.assert_frame_equal(a.loc[[1, 2, 3, 4], history_cols], b.loc[[1, 2, 3, 4], history_cols])
    assert a.loc[5, "restaurant_avg_delivery_prev50"] != b.loc[5, "restaurant_avg_delivery_prev50"]


@requires_db
def test_zone_window_counts_previous_hour_excluding_current(fx_conn):
    f = _build(fx_conn, last_delivery=50.0)
    assert f.loc[1, "zone_orders_last_hour"] == 0
    assert f.loc[3, "zone_orders_last_hour"] == 3  # orders 1, 2, 4 are within the hour before 12:50
    assert f.loc[3, "zone_avg_prep_last_hour"] == pytest.approx(np.mean([10, 20, 12]))
    assert f.loc[5, "zone_orders_last_hour"] == 0  # nothing between 13:00 and 14:00


@requires_db
def test_api_history_lookup_matches_sql_features(fx_conn, monkeypatch):
    """Train/serve parity: the API's live lookups must equal the batch window features."""
    from contextlib import contextmanager

    from delivery import api
    from delivery.config import HISTORY_FEATURES

    f = _build(fx_conn, last_delivery=50.0)

    @contextmanager
    def fx_connect(autocommit=False, timeout=10):
        conn = psycopg.connect(settings.database_url, options="-c search_path=fx_test")
        try:
            yield conn
        finally:
            conn.close()

    monkeypatch.setattr(api, "connect", fx_connect)
    for oid, row in f.iterrows():
        live = api.fetch_history(row["order_ts"], row["zone"], int(row["rider_id"]), int(row["restaurant_id"]))
        for col in HISTORY_FEATURES:
            if pd.isna(row[col]):
                assert live[col] is None, (oid, col)
            else:
                assert live[col] == pytest.approx(float(row[col])), (oid, col)


@requires_db
def test_sql_and_python_order_time_features_match(fx_conn):
    f = _build(fx_conn, last_delivery=50.0)
    for _, row in f.iterrows():
        expected = time_features(pd.Timestamp(row["order_ts"]))
        assert {k: int(row[k]) for k in expected} == expected
        assert row["distance_band"] == distance_band(float(row["distance_km"]))
