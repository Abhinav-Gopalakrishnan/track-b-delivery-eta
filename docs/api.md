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
{"commit_sha": "<40-character SHA of the running commit>", "app_version": "1.0.0", "model_version": "lgbm-c3a5cc250c"}
```

`commit_sha` comes from the `GIT_SHA` environment variable (set at Docker build time) or
from `git rev-parse HEAD`. `model_version` is a hash of the tuned parameters, the feature
list and the sealed holdout, so a retrain with different settings gets a new version.

## `GET /model`

The allowed category values the model was trained on (zones, weather, traffic, vehicles),
its feature list, the validation comparison table and the validation check of the range.
Use it to see what `/predict` accepts.

## `POST /predict`

Request (only `distance_km` and `zone` are required). The response below is real output of
the committed model for this request:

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
  "is_festival": false,
  "rider_id": 42,
  "restaurant_id": 7
}
```

| Field | Rules |
|---|---|
| `order_ts` | ISO time, local; defaults to now |
| `distance_km` | `> 0` and `<= 50` |
| `zone` | a zone from `GET /model`; spelling is normalised (`" Old Town "` → `old_town`) |
| `prep_time_min` | 1-120, optional |
| `weather`, `traffic`, `vehicle_type` | a value from `GET /model` (case and spaces ignored), optional |
| `rider_rating` | 1-5, optional |
| `active_orders` | 0-10, optional |
| `is_festival` | optional; when left out it comes from the festival calendar (`FESTIVAL_START`/`FESTIVAL_END`) |
| `rider_id`, `restaurant_id` | optional; used to look up recent orders |

Response:

```json
{
  "predicted_minutes": 46.3,
  "likely_range_minutes": [41.4, 50.8],
  "model_version": "lgbm-c3a5cc250c",
  "history_source": "database",
  "history_features": {
    "rider_avg_delivery_prev20": 39.355,
    "rider_orders_prev": 193.0,
    "restaurant_avg_delivery_prev50": 32.87,
    "zone_orders_last_hour": 43.0,
    "zone_avg_prep_last_hour": 21.86,
    "city_orders_last_hour": 159.0,
    "zone_avg_delivery_2_4h_ago": 35.903
  }
}
```

- `predicted_minutes`: the estimate, clipped to 5-240 minutes (the range the database accepts).
- `likely_range_minutes`: 10th to 90th percentile from two quantile models. On the holdout,
  the true time fell inside this range for about 80% of orders (see `docs/evaluation.md`).
- `history_source`:
  - `database`: all history features looked up live
  - `partial`: `rider_id` or `restaurant_id` not given, so those features are empty (the
    model handles missing values)
  - `fallback`: the database was unreachable; training medians were used

Errors:
- `422` invalid input, with one message per bad field, for example
  `{"loc": ["body", "zone"], "msg": "must be one of [...]", "input": "mars"}`
- `503` model not loaded

Every prediction is logged with its inputs, result, range, history source and model version.

## Example

```bash
curl -s -X POST localhost:8000/predict -H 'content-type: application/json' \
  -d '{"distance_km": 4.2, "traffic": "jam", "weather": "rainy", "vehicle_type": "scooter",
       "zone": "central", "rider_id": 42, "restaurant_id": 7, "order_ts": "2025-12-20T20:15:00"}'
```
