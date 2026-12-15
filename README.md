# Team25_DeliveryETA_Predictor

**Team 25 · Track B: Food Delivery Time Prediction · DeliveryETA Predictor**

[![ci](https://github.com/Abhinav-Gopalakrishnan/track-b-delivery-eta/actions/workflows/ci.yml/badge.svg)](https://github.com/Abhinav-Gopalakrishnan/track-b-delivery-eta/actions/workflows/ci.yml)

| Team 25 | Members |
|---|---|
| Team size | 3 |
| Names | Aakash Raj V, Pullela Surarchitha, Abhinav G |

**Deployed URL:** _not deployed yet (add the link here if you deploy; see docs/runbook.md)_

Predicts how many minutes a food order will take to reach the customer, gives a likely
range, and explains what makes deliveries late. Classical ML (LightGBM) on 500,000 synthetic
orders, with features computed in PostgreSQL using leakage-safe window functions, served by
a FastAPI service. Any organiser file layout is read through a small JSON config, and the
whole hackathon day has been rehearsed on unseen data.

| Result | MAE (minutes) |
|---|---|
| Sealed holdout (Nov-Dec 2025, 98,062 orders) | **3.91** (naive baseline 12.08, 68% lower) |
| Validation window (Sep-Oct 2025), used for model choice | 4.12 |
| Rehearsal: unseen year, other file layout, unlabelled test file scored once | **3.99** |

## Quick start

```bash
cp .env.example .env            # set a password
make up                         # Docker: PostgreSQL + full pipeline + API on :8000
```

Without Docker for the app (Python 3.11+, PostgreSQL running, `DATABASE_URL` set):

```bash
make setup && make all && make serve
make test                       # 55 tests
```

Then open http://localhost:8000/docs. On the organiser's data (hackathon day):

```bash
export DATASET=datasets/organiser.json SPLIT_MODE=auto     # column map, see datasets/README.md
make check FILES=dev.csv && make ingest FILES=dev.csv && make db train evaluate
make predict-file FILE=test.csv                            # 17:00 -> predictions/test_predictions.csv
```

Details and troubleshooting: [docs/runbook.md](docs/runbook.md).

## Approach

1. **Data** ([DATA.md](DATA.md)). A seeded generator builds orders with realistic relationships
   (distance, quoted prep time, traffic, weather, vehicle, stacked orders, zones, festival
   season) plus messy rows: missing values, spelling variants, duplicates and impossible
   values. Cleaning rejects only impossible rows, each with a logged reason (1,807 of
   500,500), and keeps missing values as NULL.
2. **Any file layout** ([datasets/README.md](datasets/README.md)). `dataset.py` maps source
   columns onto 14 canonical fields: separate date and time columns, distance from
   coordinates, prep time from two timestamps, text ids, `(min) 24` labels, category
   spellings. New data needs a new JSON file, not new code.
3. **Split before modelling.** By time: train Jan-Aug, validation Sep-Oct, **sealed holdout
   Nov-Dec** (19.7%). `split_manifest.json` stores the dates and a hash of the holdout ids;
   every later step reads the dates from it, and the training code refuses to read the
   holdout window.
4. **Features in SQL** ([db/features.sql](db/features.sql)). Window functions over earlier
   orders only: a rider's average over the previous 20 orders and previous 7 days, a
   restaurant's over the previous 50, zone order count and average quoted prep time over the
   last hour, city-wide orders in the last hour, the zone's average delivery 2-4 hours ago,
   plus a festival flag, time and distance bands. Tests prove no feature sees its own or a
   later outcome, and that the API's live lookups equal the training features.
5. **Models.** Naive median → Ridge → LightGBM (defaults) → LightGBM tuned by a 10-trial
   random search with early stopping on the validation window; refit on train + validation.
   Two quantile models give a 10th-90th percentile range.
6. **Explain.** SHAP values give the drivers of delay in minutes, turned into a one-page
   note for operations ([docs/ops_recommendations.md](docs/ops_recommendations.md)).
7. **Serve.** `POST /predict` returns an estimate and a likely range, using the same SQL
   definitions as single-row index-only lookups, with a fallback if the database is down.
8. **Predict the test release.** `predict-file` appends the unlabelled test orders as
   "in flight", computes the same SQL features, and writes one prediction per row in the
   template format, in under a minute.

## Results on the dev set

Validation window (Sep-Oct 2025), used for model choice:

| Model | MAE (min) |
|---|---|
| Naive (training median) | 12.59 |
| Ridge, one-hot | 4.76 |
| LightGBM, defaults | 4.22 |
| **LightGBM, tuned** | **4.12** |
| LightGBM, tuned, without SQL history features | 4.18 |

Feature ablation on the same window: the SQL history features help mostly on festival days
(festival MAE 4.87 → 4.72), and recent-conditions features help them a little more (4.70).

Sealed holdout (Nov-Dec 2025): **MAE 3.91**, median error 2.99, 73% within ±5 minutes,
95% within ±10, 3.1% arrive 10+ minutes later than predicted; the likely range contains the
real time for 79.6% of orders (target 80%).

Rehearsal of hackathon day on an unseen synthetic year written in a different file layout
(`make rehearsal`): unlabelled test file scored once at **MAE 3.99**, every one of 98,378
rows predicted, the 17:00 step taking under a minute.

Main findings ([docs/evaluation.md](docs/evaluation.md)):
- **Festival days are 12% harder** (MAE 4.21 vs 3.75).
- **Post-festival lag found and fixed.** v1 over-predicted by 1.3 minutes for a week after
  the festival, because history windows still held slow festival deliveries. A festival
  flag and recent-conditions features cut that to 0.35. Since the fix was prompted by the
  holdout, the rehearsal on unseen data is the clean confirmation.
- **The largest errors are unpredictable incidents:** all 200 worst errors are late
  deliveries (55 minutes late on average). The answer is the range, not a better estimate.
- **Drivers of delay:** quoted prep time, distance, traffic (a jam adds 9 minutes), stacked
  orders (3-4 add 8 minutes), bicycles (+9 minutes) and festival season (+2 minutes).

## Data layer: schema and index rationale

PostgreSQL, because the work is window functions plus indexed point lookups, with CHECK
constraints and a foreign key guarding quality. Full rationale: [docs/data_model.md](docs/data_model.md).

- **Schema: one wide `orders` table plus a `zones` lookup.** Every field the model uses is a
  fact about the order at the moment it was placed (traffic, weather, the rider's rating and
  vehicle then). The data has no rider or restaurant attributes, only ids, so separate tables
  would hold nothing but ids, and a foreign key to them would reject the first order of
  every new rider. Zones are a closed list, so a lookup table stops misspelt zones.
  Allowed weather, traffic and vehicle values come from the dataset config and are enforced
  as CHECK constraints. The models read the derived `order_features` table.
- **Indexes, each backing a query** (evidence in [docs/query_plans.md](docs/query_plans.md)):

| Index | Query | Before → after |
|---|---|---|
| `(rider_id, order_ts DESC) INCLUDE (delivery_min)` | API: rider's last 20 orders | Seq Scan 9,140 pages, 36 ms → Index Only Scan 4 pages, 0.04 ms |
| `(restaurant_id, order_ts DESC) INCLUDE (delivery_min)` | API: restaurant's last 50 | Seq Scan 33 ms → Index Only Scan 5 pages, 0.06 ms |
| `(zone, order_ts) INCLUDE (prep_time_min, delivery_min)` | API: zone load last hour, zone delay 2-4 h ago | Seq Scan 24 ms → Index Only Scan 5 pages, 0.03 ms |
| BRIN `(order_ts)` | date-range extracts, city load | 9,084 → 1,646 pages; 24 kB index |
| Partial `(zone, order_ts) WHERE delivery_min > promised_min + 10` | late orders by zone (kickoff change) | Seq Scan 50 ms → Bitmap Index Scan 0.46 ms; 144 kB index |

- **Partitioning (stretch):** monthly range partitions in [db/partitioning.sql](db/partitioning.sql),
  built from the months the data covers; the festival query scans **2 of 13** partitions. Old
  months are archived with `DETACH PARTITION`.
- **Kickoff data-layer change:** a new `promised_min` field and a new "late orders by zone"
  query, added by one migration ([db/migrations/001_promised_eta.sql](db/migrations/001_promised_eta.sql))
  with one partial index. No table rewrite, and no change to the schema file, features, model
  or API. Details in [docs/data_model.md](docs/data_model.md#data-layer-change-at-kickoff-implemented).
- **Live features:** served by the indexed queries above (about 28 ms per prediction);
  materialized view and Redis trade-offs in [docs/architecture.md](docs/architecture.md).

## Documentation

| Doc | What it covers |
|---|---|
| [docs/architecture.md](docs/architecture.md) | components, data flow, key decisions, how live features are served |
| [docs/data_model.md](docs/data_model.md) | store choice, schema, constraints, index and partition rationale, kickoff migration |
| [docs/api.md](docs/api.md) | API reference: `/health`, `/version`, `/model`, `/predict` |
| [docs/evaluation.md](docs/evaluation.md) | validation setup, model comparison, ablation, holdout, rehearsal, error analysis |
| [docs/runbook.md](docs/runbook.md) | set up, run, test, deploy, troubleshoot |
| [docs/limitations.md](docs/limitations.md) | known limitations |
| [docs/query_plans.md](docs/query_plans.md) | EXPLAIN ANALYZE before/after for every index and partition pruning |
| [docs/ops_recommendations.md](docs/ops_recommendations.md) | one page for the operations team |

## Repository map

| Path | What |
|---|---|
| `src/delivery/` | pipeline code and API ([architecture](docs/architecture.md)) |
| `datasets/` | dataset configs: synthetic data and an example organiser-style layout |
| `db/` | schema, indexes, feature SQL, partitioning, migrations |
| `tests/` | data, mapping, split, SQL leakage, train/serve parity, migration and API tests |
| `predictions/holdout_predictions.csv` | sealed holdout predictions: `order_id, predicted_delivery_min, p10, p90` |
| `predictions/test_predictions.csv` | one predicted delivery time per order for the sealed test set: `order_id, predicted_delivery_min` (on the day, `make predict-file` rewrites it for the organiser's test file in their template columns) |
| `reports/` | metrics, model comparison, ablation, error slices, drivers, query plans, rehearsal (generated) |
| `scripts/rehearsal.sh` | the whole hackathon day on unseen data |
| `docs/` | architecture, data model, API, evaluation, runbook, limitations, query plans, ops note |
| `DATA.md`, `AI_USAGE.md`, `split_manifest.json` | data card, AI usage, split evidence |

## Known limitations

Synthetic data from one city and one year; festival days still 12% harder; the range covers
less than 80% when conditions shift; no cold-start riders in the holdout (simulated instead);
no API auth; Docker path not run in the build environment. Full list:
[docs/limitations.md](docs/limitations.md).

## Who built what

Team 25: Aakash Raj V, Pullela Surarchitha, Abhinav G.

| Member | GitHub | Parts owned |
|---|---|---|
| Abhinav G | [@Abhinav-Gopalakrishnan](https://github.com/Abhinav-Gopalakrishnan) | Data generation and cleaning, dataset mapping, sealed split, PostgreSQL schema, models and evaluation, rehearsal, Docker, CI, docs |
| Aakash Raj V | [@Aakash-R1](https://github.com/Aakash-R1) | Data layer: SQL window features (including rider 7-day average), indexes and query plans, data model docs and validation ablation |
| Pullela Surarchitha | [@surarchithapullela](https://github.com/surarchithapullela) | API and tests: API behaviour tests, batch prediction endpoint, request ids in logs, API reference |

Each member commits from their own GitHub account; the commit history shows who built each change.
