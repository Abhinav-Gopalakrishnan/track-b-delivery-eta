# Architecture

```
 synthetic: generate.py ─► data/raw/orders.csv ─┐
 organiser: their CSV files ─────────────────────┤  described by datasets/<name>.json
                                                 ▼
          prepare.py = dataset.py (map columns, build fields, translate values)
                     + clean.py   (reject impossible rows with a reason, keep NULLs)
                                                 ▼
          data/clean/orders.csv ─► split.py (time split, seal holdout, split_manifest.json)
                                                 ▼
          load.py: schema.sql ─► CHECKs from config ─► COPY ─► indexes.sql ─► features.sql
                   PostgreSQL: zones, orders, order_features (window features)
                                                 │
       ┌───────────────────────┬─────────────────┼───────────────────┬─────────────────────┐
       ▼                       ▼                 ▼                   ▼                     ▼
  train.py                evaluate.py      predict_file.py      explain.py /         query_plans.py
  naive/Ridge/LightGBM    holdout score,   17:00 test file ─►   ablation.py          EXPLAIN ANALYZE,
  + p10/p90 models        slices, range,   predictions/         drivers (SHAP),      partitioning.sql,
  models/ + metadata      cold start       test_predictions.csv feature groups       docs/query_plans.md

  api.py (FastAPI) ── loads models/ ── live history features from `orders` via indexes
  migrate.py ── db/migrations/*.sql (kickoff data-layer change)
  rehearsal.py + scripts/rehearsal.sh ── the whole day on unseen data in another layout
```

## Components

| Module | Job |
|---|---|
| `config.py` | all settings, read from environment variables; feature list |
| `dataset.py` | maps any CSV layout onto 14 canonical fields using `datasets/<name>.json` |
| `generate.py` | seeded synthetic data with realistic relationships and injected mess |
| `clean.py` | normalises categories, rejects impossible rows with a reason, keeps NULLs |
| `prepare.py` | reads source files, maps and cleans them into `data/clean/orders.csv` |
| `split.py` | time-based split (fixed dates or automatic), seals the holdout, writes `split_manifest.json` |
| `db.py` | connections, `COPY` loader, parameterised reads |
| `load.py` | builds the schema and CHECK constraints, loads data, builds indexes and the feature table |
| `features.py` | Python versions of the order-time features; category levels learned from training |
| `train.py` | compares models on the validation window, tunes LightGBM, fits range models, saves |
| `evaluate.py` | predicts the sealed holdout, scores it, slices errors, range coverage, cold start |
| `predict_file.py` | predicts an unlabelled test file and writes it in the template format |
| `migrate.py` | applies `db/migrations/*.sql` (kickoff data-layer change) and backfills it |
| `explain.py` | SHAP-based drivers of delivery time |
| `ablation.py` | which feature groups help, overall and on festival days (validation only) |
| `query_plans.py` | evidence for every index and for partition pruning |
| `rehearsal.py` | builds an unseen dataset in another file layout for a full dry run |
| `api.py` | HTTP API with `/health`, `/version`, `/model`, `/predict`, `/docs` |
| `cli.py` | one entry point for every step |

## Key decisions

1. **Features computed in SQL, once.** The history features (a rider's last 20 orders, a
   zone's last hour) are window functions in `db/features.sql`. Training reads the finished
   table. The API runs the same definitions as single-row indexed lookups, and a test checks
   that both give identical numbers.
2. **Time-based split, holdout sealed first.** See DATA.md. The dates live in
   `split_manifest.json`; every later step reads them from there.
3. **New data means a new config, not new code.** Column names, date formats, category
   spellings and the predictions template are in `datasets/<name>.json`. Category levels
   are learned from the training data and stored with the model, so the API accepts exactly
   what the model has seen (`GET /model` lists them).
4. **LightGBM** for the final model: it handles missing values and categories natively,
   captures interactions (bicycles in the rain, jams in old town) and trains in seconds.
   Ridge is kept as the simple comparison.
5. **The API degrades instead of failing.** If PostgreSQL is down, history features fall
   back to training medians, the response says `history_source: "fallback"`, and `/health`
   reports `degraded`.

## Live features: how they are served and the trade-off

The API runs six small indexed queries per request (rider average and count, restaurant
average, zone load, city load, zone delay 2-4 hours ago). The rider, restaurant and zone
lookups are *Index Only Scans* reading about 5 pages (~0.05 ms each, see `query_plans.md`);
a whole prediction takes about 28 ms. The database is the single source of truth and the
features are always current.

Alternatives we considered:

| Option | Freshness | Cost | When to switch |
|---|---|---|---|
| Direct indexed query (chosen) | exact, as of the last committed order | 6 small queries per request | fine up to thousands of requests/second on one Postgres |
| Materialized view refreshed every N minutes | stale by up to N minutes | one refresh job; reads become key lookups | if the orders table grows so big that queries slow down |
| Redis key per rider/zone with a TTL, updated on each delivery | near real time, but can drift if an update is lost | extra service and write path | at very high request rates or across regions |

At this size, the direct query is fast enough and avoids a second copy of the data that
could disagree with the first.
