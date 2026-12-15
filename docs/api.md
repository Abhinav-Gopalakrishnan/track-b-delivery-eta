# API reference

Base URL: `http://localhost:8000` (start with `make serve` or `docker compose up`).
Interactive OpenAPI docs: `GET /docs`; the machine-readable spec is at `GET /openapi.json`.

## `GET /health`

```json
{"status": "ok", "model_loaded": true, "database": "ok"}
```

`status` is `ok` (model and database up), `degraded` (model up, database down: predictions
still work with fallback history features) or `down` (no model: `/predict` returns 503).

## `GET /version`

```json
{"commit_sha": "e2a2415e0e73...", "app_version": "1.0.0", "model_version": "lgbm-ae705db226"}
```

`commit_sha` comes from the `GIT_SHA` environment variable (set at Docker build time) or
from `git rev-parse HEAD`. `model_version` is a hash of the tuned parameters and the sealed
test set, so a retrain with different settings gets a new version.

## `POST /predict`

Request (only `distance_km`, `vehicle_type` and `zone` are required):

```json
{
  "order_ts": "2025-12-20T20:15:00",
  "distance_km": 4.2,
  "prep_time_min": 18,
  "weather": "rainy",
  "traffic": "high",
  "rider_rating": 4.3,
  "active_orders": 1,
  "vehicle_type": "scooter",
  "zone": "central",
  "rider_id": 42,
  "restaurant_id": 7
}
```

| Field | Rules |
|---|---|
| `order_ts` | ISO time, local; defaults to now |
| `distance_km` | `> 0` and `<= 50` |
| `prep_time_min` | 1-120, optional |
| `weather` | sunny, cloudy, rainy, stormy, foggy (case and spaces ignored), optional |
| `traffic` | low, medium, high, jam, optional |
| `rider_rating` | 1-5, optional |
| `active_orders` | 0-10, default 0 |
| `vehicle_type` | bicycle, scooter, motorcycle, ev_scooter |
| `zone` | central, north, south, east, west, industrial, suburb, old_town |
| `rider_id`, `restaurant_id` | optional; used to look up recent orders |

Response:

```json
{
  "predicted_minutes": 46.6,
  "model_version": "lgbm-ae705db226",
  "history_source": "database",
  "history_features": {
    "rider_avg_delivery_prev20": 39.355,
    "rider_orders_prev": 193.0,
    "restaurant_avg_delivery_prev50": 32.87,
    "zone_orders_last_hour": 43.0,
    "zone_avg_prep_last_hour": 21.86
  }
}
```

`history_source`:
- `database`: all history features looked up live
- `partial`: `rider_id` or `restaurant_id` not given, so those features are empty (the model
  handles missing values)
- `fallback`: the database was unreachable; training medians were used

The prediction is clipped to 5-240 minutes, the same range the database accepts.

Errors:
- `422` invalid input, with one message per bad field, for example
  `{"loc": ["body", "zone"], "msg": "Value error, must be one of [...]"}`
- `503` model not loaded

Every prediction is logged with its inputs, result, history source and model version.

## Example

```bash
curl -s -X POST localhost:8000/predict -H 'content-type: application/json' \
  -d '{"distance_km": 4.2, "traffic": "jam", "weather": "rainy", "vehicle_type": "scooter",
       "zone": "central", "rider_id": 42, "restaurant_id": 7, "order_ts": "2025-12-20T20:15:00"}'
```
