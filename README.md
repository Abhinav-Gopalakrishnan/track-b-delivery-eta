# Team25_DeliveryETA_Predictor

**Team 25 · Track B: Food Delivery Time Prediction · DeliveryETA Predictor**

**Deployed URL:** _not deployed yet (add the link here if you deploy; see docs/runbook.md)_

Predicts how many minutes a food order will take to reach the customer and explains what
makes deliveries late. Classical ML (LightGBM) on 500,000 synthetic orders, with the
features computed in PostgreSQL using leakage-safe window functions, served by a FastAPI
service.

**Result on the sealed test window (Nov-Dec 2025, 98,062 orders): MAE 3.99 minutes**,
against 12.08 minutes for the naive baseline (67% lower).

## Quick start

```bash
cp .env.example .env            # set a password
make up                         # Docker: PostgreSQL + full pipeline + API on :8000
```

Without Docker for the app (Python 3.11+, PostgreSQL running, `DATABASE_URL` set):

```bash
make setup && make all && make serve
make test                       # 40 tests
```

Then open http://localhost:8000/docs. Details and troubleshooting: [docs/runbook.md](docs/runbook.md).

## Approach

1. **Data** ([DATA.md](DATA.md)). A seeded generator builds orders with realistic relationships
   (distance, quoted prep time, traffic, weather, vehicle, stacked orders, zones, festival
   season) plus messy rows: missing values, spelling variants, duplicates and impossible
   values. Cleaning rejects only impossible rows, each with a logged reason (1,807 of
   500,500), and keeps missing values as NULL.
2. **Split before modelling.** By time: train Jan-Aug, validation Sep-Oct, **sealed test
   Nov-Dec** (19.7%). `split_manifest.json` stores a hash of the test ids. The training code
   refuses to read the test window.
3. **Features in SQL** ([db/features.sql](db/features.sql)). Window functions over earlier
   orders only: rider's average over the previous 20 orders, restaurant's over the previous
   50, zone order count and average quoted prep time over the last hour, plus time and
   distance bands. Tests prove no feature sees its own or a later outcome.
4. **Models.** Naive median → Ridge → LightGBM (defaults) → LightGBM tuned by a 10-trial
   random search with early stopping on the validation window. The winner is refit on
   train + validation.
5. **Explain.** SHAP values give the drivers of delay in minutes, turned into a one-page
   note for operations ([docs/ops_recommendations.md](docs/ops_recommendations.md)).
6. **Serve.** `POST /predict` looks up live history features with the same SQL definitions
   (index-only scans, ~0.03 ms), with a fallback if the database is down.

## Results

Validation window (Sep-Oct 2025), used for model choice:

| Model | MAE (min) |
|---|---|
| Naive (training median) | 12.59 |
| Ridge, one-hot | 4.76 |
| LightGBM, defaults | 4.18 |
| **LightGBM, tuned** | **4.12** |
| LightGBM, tuned, without SQL history features | 4.18 |

Sealed test window (scored once): **MAE 3.99**, median error 3.08, 72% within ±5 minutes,
2.9% arrive 10+ minutes later than predicted.

Main findings ([docs/evaluation.md](docs/evaluation.md)):
- Festival days are 9% harder (MAE 4.22 vs 3.87).
- **Post-festival lag:** for a week after the festival, history features still hold slow
  festival deliveries, so the model over-predicts by 1.3 minutes. SHAP confirms the history
  features add +1.0 minutes that week.
- The largest errors (1.5% of orders off by 15+ minutes) are 92% *late* deliveries from
  random incidents, which nothing known at order time can predict.
- Drivers of delay: distance, quoted prep time, traffic (a jam adds 9 minutes), stacked
  orders (3-4 orders add 8.5 minutes) and bicycles (+9 minutes).

## Data layer: schema and index rationale

PostgreSQL, because the work is window functions plus indexed point lookups, with foreign
keys and CHECK constraints guarding quality. Full rationale: [docs/data_model.md](docs/data_model.md).

- **Schema:** `zones`, `restaurants`, `riders` dimensions and an `orders` fact table
  (vehicle stored once per rider; conditions stored per order), plus the derived
  `order_features` table that the models read.
- **Indexes, each backing a query** (evidence in [docs/query_plans.md](docs/query_plans.md)):

| Index | Query | Before → after |
|---|---|---|
| `(rider_id, order_ts DESC) INCLUDE (delivery_min)` | API: rider's last 20 orders | Seq Scan 7,510 pages, 24 ms → Index Only Scan 5 pages, 0.03 ms |
| `(restaurant_id, order_ts DESC) INCLUDE (delivery_min)` | API: restaurant's last 50 | Seq Scan → Index Only Scan, 4 pages |
| `(zone, order_ts) INCLUDE (prep_time_min)` | API: zone load in the last hour | Seq Scan → Index Only Scan, 5 pages |
| BRIN `(order_ts)` | date-range extracts | 7,452 → 1,422 pages; 24 kB index |
| Partial `(zone, order_ts) WHERE delivery_min > promised_min + 10` | late orders by zone (kickoff change) | Seq Scan 29 ms → Bitmap Index Scan 0.33 ms; 136 kB index |

- **Partitioning (stretch):** monthly range partitions in [db/partitioning.sql](db/partitioning.sql);
  the festival query scans **2 of 13** partitions. Old months are archived with `DETACH PARTITION`.
- **Kickoff data-layer change:** a new `promised_min` field and a new "late orders by zone"
  query, added by one migration ([db/migrations/001_promised_eta.sql](db/migrations/001_promised_eta.sql))
  with one partial index. No table rewrite, and no change to the schema file, features, model
  or API. Details in [docs/data_model.md](docs/data_model.md#data-layer-change-at-kickoff-implemented).
- **Live features:** served by the indexed queries above; materialized view and Redis
  trade-offs in [docs/architecture.md](docs/architecture.md).

## Repository map

| Path | What |
|---|---|
| `src/delivery/` | pipeline code and API ([architecture](docs/architecture.md)) |
| `db/` | schema, indexes, feature SQL, partitioning, migrations |
| `tests/` | data, split, SQL leakage, train/serve parity, migration and API tests |
| `predictions/test_predictions.csv` | sealed test predictions: `order_id, predicted_delivery_min` |
| `reports/` | metrics, model comparison, error slices, drivers, query plans (generated) |
| `docs/` | architecture, data model, API, evaluation, runbook, limitations, query plans, ops note |
| `DATA.md`, `AI_USAGE.md`, `split_manifest.json` | data card, AI usage, split evidence |

## Known limitations

Synthetic data from one city and one year; no festival flag (post-festival lag); no
cold-start riders in the test set; point estimate only (no range); no API auth. Full list:
[docs/limitations.md](docs/limitations.md).

## Who built what

Team 25. The whole solution was built by Abhinav G.

| Member | GitHub | Parts |
|---|---|---|
| Abhinav G | [@Abhinav-Gopalakrishnan](https://github.com/Abhinav-Gopalakrishnan) | Everything: data generation and cleaning, sealed split, PostgreSQL schema, SQL features, indexes, partitioning, migration, models and evaluation, API, tests, Docker, CI, docs |
