"""API smoke tests, run against a tiny model trained in conftest."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from delivery import api

ORDER = {
    "order_ts": "2025-12-20T20:15:00",
    "distance_km": 4.2,
    "prep_time_min": 18,
    "weather": "Rainy",
    "traffic": "high",
    "rider_rating": 4.3,
    "active_orders": 1,
    "vehicle_type": "scooter",
    "zone": "central",
    "rider_id": 42,
    "restaurant_id": 7,
}


@pytest.fixture()
def client(tiny_model, monkeypatch):
    def no_db(*args, **kwargs):
        raise ConnectionError("database down (test)")

    monkeypatch.setattr(api, "fetch_history", no_db)
    with TestClient(api.app) as c:
        yield c


def test_health_reports_model_and_database(client):
    body = client.get("/health").json()
    assert body["model_loaded"] is True
    assert body["status"] in {"ok", "degraded"}


def test_version_has_commit_and_model(client):
    body = client.get("/version").json()
    assert body["model_version"] == "test-tiny"
    assert body["commit_sha"]


def test_predict_returns_plausible_minutes_and_uses_fallback_when_db_down(client):
    resp = client.post("/predict", json=ORDER)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert 5 <= body["predicted_minutes"] <= 240
    assert body["history_source"] == "fallback"


def test_predict_returns_a_range_around_the_estimate(client):
    body = client.post("/predict", json=ORDER).json()
    low, high = body["likely_range_minutes"]
    assert low <= body["predicted_minutes"] <= high


def test_model_endpoint_lists_allowed_values(client):
    body = client.get("/model").json()
    assert "central" in body["categories"]["zone"] and body["model_version"] == "test-tiny"


def test_zone_spelling_is_normalised(client):
    assert client.post("/predict", json={**ORDER, "zone": " Old Town "}).status_code == 200


def test_predict_accepts_missing_optional_fields(client):
    minimal = {"distance_km": 2.5, "vehicle_type": "bicycle", "zone": "north"}
    assert client.post("/predict", json=minimal).status_code == 200


@pytest.mark.parametrize(
    "patch",
    [{"distance_km": -1}, {"distance_km": 80}, {"zone": "mars"}, {"traffic": "gridlock"},
     {"rider_rating": 7}, {"active_orders": -2}],
)
def test_predict_rejects_invalid_input_with_422(client, patch):
    assert client.post("/predict", json={**ORDER, **patch}).status_code == 422


def test_predict_returns_503_without_model(client, monkeypatch):
    monkeypatch.setitem(api.STATE, "booster", None)
    assert client.post("/predict", json=ORDER).status_code == 503


def test_openapi_lists_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/health", "/version", "/predict"} <= set(paths)
