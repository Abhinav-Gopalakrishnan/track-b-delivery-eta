# Runbook

## Set up (once)

Needs Python 3.11+ (3.12 recommended), Git, and Docker **or** a local PostgreSQL 16.

```bash
git clone <repo> && cd <repo>
cp .env.example .env              # change the password
python -m venv .venv && source .venv/bin/activate
make setup                        # pinned dependencies + this package
```

## Run on the synthetic data

**Option A: everything in Docker (one command)**

```bash
make up            # = docker compose up --build
```

Starts PostgreSQL, runs the full pipeline once (about 6-7 minutes), then serves the API on
http://localhost:8000. If `models/model.txt` already exists, the pipeline step is skipped;
delete `models/` to rebuild.

**Option B: Python on your laptop, PostgreSQL in Docker or local**

```bash
make db-up                        # or use your own PostgreSQL and set DATABASE_URL
export $(grep -v '^#' .env | xargs)
make all                          # data -> db -> train -> evaluate -> migrate -> explain -> ablation -> plans
make serve                        # API on :8000
```

Individual steps: `make data`, `make db`, `make train`, `make evaluate`, `make migrate`,
`make explain`, `make ablation`, `make plans`. Each step reads the previous step's output,
so run them in that order.

**Faster run for a quick check:** `N_ORDERS=30000 N_TRIALS=2 make all` (about a minute).
Do not commit results from a reduced run.

## Run on the organiser's data (hackathon day)

The pipeline reads any CSV layout through a dataset config (see `datasets/README.md`).

```bash
cp datasets/example_kaggle_style.json datasets/organiser.json   # then edit column names
export DATASET=datasets/organiser.json SPLIT_MODE=auto

make check  FILES=data/raw/dev.csv          # dry run: mapped columns, missing values, rejects
make ingest FILES="data/raw/history.csv data/raw/dev.csv"   # map, clean, split, seal holdout
make db train evaluate                      # load, SQL features, models, holdout score
# 17:00, unlabelled test file released:
make predict-file FILE=data/raw/test.csv    # -> predictions/test_predictions.csv (template columns)
```

`predict-file` appends the test orders to the history with an unknown delivery time, so the
same SQL window features are computed for them, and writes exactly one prediction per input
row, in input order, with the id column copied exactly as written. Rows that cannot be
stored (for example an impossible distance) still get a prediction from order-time features.
On 98,000 rows it takes under a minute.

**Rehearse the whole day:** `make rehearsal` builds a new synthetic year in a different file
layout, runs the commands above with `datasets/example_kaggle_style.json`, and scores the
predictions once. It uses its own folders (`WORK=/tmp/rehearsal`) and does not touch the
main run; set `DATABASE_URL` to a separate empty database first.

## Test

```bash
make test          # 55 tests: data, mapping, cleaning, split, SQL leakage, train/serve parity, migration, API
make lint
```

The SQL tests create and drop temporary schemas (`fx_test`, `mig_test`); they are skipped if
PostgreSQL is not reachable. API tests train a tiny model in a temp folder and never touch `models/`.

## Score predictions

```bash
make score                                         # holdout: predictions/holdout_predictions.csv
make score-file PRED=predictions/test_predictions.csv LABELS=<labels.csv>   # any file, like a judge
```

`make score` needs `data/sealed/test_labels.csv`, which `make data` recreates from the seed.

## Deploy (free tier)

1. Create a free PostgreSQL (for example Render or Neon) and set `DATABASE_URL`.
2. Run `make data db train` against it once, or copy `models/` into the image.
3. Deploy the Dockerfile on Render, Railway or Fly.io, with build arg `GIT_SHA=$(git rev-parse HEAD)`.
4. Check `GET /version` shows the last commit, then put the URL at the top of the README.

Without a database the API still runs: `/health` says `degraded` and predictions use
fallback history values.

## Troubleshoot

| Symptom | Cause | Fix |
|---|---|---|
| `connection refused` on port 5432 | PostgreSQL not running | `make db-up`, wait for healthy |
| `password authentication failed` | `DATABASE_URL` and `.env` disagree | use the same user/password in both |
| `missing input file: .../clean/orders.csv` | steps run out of order | run `make data` or `make ingest` first |
| `columns named in the dataset config are not in the file: [...]` | config and CSV header differ | fix the names in `datasets/<name>.json`; `make check` shows the result |
| log says `weather: N values not in the allowed list were set to NULL` | new spellings in the data | add them to `value_map` or `allowed` in the config |
| `holdout share ... below 15%` | fixed split dates do not fit the data | use `SPLIT_MODE=auto` |
| `/health` says `degraded` | API cannot reach the database | check `DATABASE_URL`; predictions still work with fallback history |
| `/predict` returns 503 | no `models/model.txt` | run `make train` |
| `/predict` returns 422 for a zone or weather value | value not seen in training | `GET /model` lists allowed values |
| `/version` shows `commit_sha: unknown` | no git and no `GIT_SHA` in the container | build with `make up` (passes `GIT_SHA`) |
| LightGBM import error in Docker | missing OpenMP | the Dockerfile installs `libgomp1`; rebuild |
