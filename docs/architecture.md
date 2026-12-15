# Architecture

```
generate.py ──► data/raw/*.csv ──► clean.py ──► data/clean/orders.csv ──► split.py
 (seeded)                          (reject + log)                        (seal test window,
                                                                          write manifest)
                                         │
                                         ▼
                      load.py: schema.sql ─► COPY ─► indexes.sql ─► features.sql
                                   PostgreSQL: zones, restaurants, riders, orders,
                                               order_features (window features)
                                         │
              ┌──────────────────────────┼──────────────────────────┐
              ▼                          ▼                          ▼
      train.py (train+valid)     evaluate.py (sealed test)   query_plans.py
      naive / Ridge / LightGBM   predictions/*.csv           EXPLAIN ANALYZE before/after
      models/model.txt + meta    reports/test_metrics.json   docs/query_plans.md
              │                  reports/error_slices.csv    partitioning.sql (stretch)
              ▼
      explain.py ─► reports/drivers.json (SHAP: what drives delays)

      api.py (FastAPI) ── loads models/ ── live history features from `orders` via indexes
```

## Components

| Module | Job |
|---|---|
| `config.py` | all settings, read from environment variables; split dates; feature list |
| `generate.py` | seeded synthetic data with realistic relationships and injected mess |
| `clean.py` | normalises categories, rejects impossible rows with a reason, keeps NULLs |
| `split.py` | time-based split, seals the test window, writes `split_manifest.json` |
| `db.py` | connections, `COPY` loader, parameterised reads |
| `load.py` | builds the schema, loads data, builds indexes and the feature table |
| `features.py` | Python versions of the order-time features (used by the API) |
| `train.py` | compares models on the validation window, tunes LightGBM, saves the final model |
| `evaluate.py` | predicts the sealed test window, scores it, breaks errors down by slice |
| `migrate.py` | applies `db/migrations/*.sql` (kickoff data-layer change) and backfills it |
| `explain.py` | SHAP-based drivers of delivery time |
| `query_plans.py` | evidence for every index and for partition pruning |
| `api.py` | HTTP API with `/health`, `/version`, `/predict`, `/docs` |
| `cli.py` | one entry point for every step |

## Key decisions

1. **Features computed in SQL, once.** The history features (a rider's last 20 orders, a
   zone's last hour) are window functions in `db/features.sql`. Training reads the finished
   table. The API runs the same definitions as single-row indexed lookups, and a test checks
   that both give identical numbers.
2. **Time-based split, test sealed first.** See DATA.md.
3. **LightGBM** for the final model: it handles missing values and categories natively,
   captures interactions (bicycles in the rain, jams in old town) and trains in seconds.
   Ridge is kept as the simple comparison.
4. **The API degrades instead of failing.** If PostgreSQL is down, history features fall
   back to training medians, the response says `history_source: "fallback"`, and `/health`
   reports `degraded`.

## Live features: how they are served and the trade-off

The API runs three indexed queries per request (rider, restaurant, zone). Each is an
*Index Only Scan* reading about 5 pages (~0.03 ms, see `query_plans.md`), so the database is
the single source of truth and the features are always current.

Alternatives we considered:

| Option | Freshness | Cost | When to switch |
|---|---|---|---|
| Direct indexed query (chosen) | exact, as of the last committed order | 3 small queries per request | fine up to thousands of requests/second on one Postgres |
| Materialized view refreshed every N minutes | stale by up to N minutes | one refresh job; reads become key lookups | if the orders table grows so big that queries slow down |
| Redis key per rider/zone with a TTL, updated on each delivery | near real time, but can drift if an update is lost | extra service and write path | at very high request rates or across regions |

At this size, the direct query is fast enough and avoids a second copy of the data that
could disagree with the first.
