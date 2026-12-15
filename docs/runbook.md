# Runbook

## Set up (once)

Needs Python 3.11+ (3.12 recommended), Git, and Docker **or** a local PostgreSQL 16.

```bash
git clone <repo> && cd <repo>
cp .env.example .env              # change the password
python -m venv .venv && source .venv/bin/activate
make setup                        # pinned dependencies + this package
```

## Run

**Option A: everything in Docker (one command)**

```bash
make up            # = docker compose up --build
```

Starts PostgreSQL, runs the full pipeline once (about 5-6 minutes: data, load, train,
evaluate, explain, query plans), then serves the API on http://localhost:8000. If
`models/model.txt` already exists, the pipeline step is skipped; delete `models/` to rebuild.

**Option B: Python on your laptop, PostgreSQL in Docker or local**

```bash
make db-up                        # or use your own PostgreSQL and set DATABASE_URL
export $(grep -v '^#' .env | xargs)
make all                          # data -> db -> train -> evaluate -> migrate -> explain -> plans
make serve                        # API on :8000
```

Individual steps: `make data`, `make db`, `make train`, `make evaluate`, `make migrate`,
`make explain`, `make plans`. Each step reads the previous step's output, so run them in that order.

**Faster run for a quick check:** `N_ORDERS=30000 N_TRIALS=2 make all` (under a minute).
Do not commit results from a reduced run.

## Test

```bash
make test          # 40 tests: data, cleaning, split, SQL leakage, train/serve parity, migration, API
make lint
```

The SQL tests create and drop temporary schemas (`fx_test`, `mig_test`); they are skipped if PostgreSQL is
not reachable. API tests train a tiny model in a temp folder and never touch `models/`.

## Score the committed predictions (what judges run)

```bash
make data          # recreates data/sealed/test_labels.csv from the seed
make score         # MAE of predictions/test_predictions.csv against the sealed labels
```

## Deploy (free tier)

1. Create a free PostgreSQL (for example Render or Neon) and set `DATABASE_URL`.
2. Run `make data db train` against it once, or copy `models/` into the image.
3. Deploy the Dockerfile on Render, Railway or Fly.io, with build arg `GIT_SHA=$(git rev-parse HEAD)`.
4. Check `GET /version` shows the last commit, then put the URL at the top of the README.

## Troubleshoot

| Symptom | Cause | Fix |
|---|---|---|
| `connection refused` on port 5432 | PostgreSQL not running | `make db-up`, wait for healthy |
| `password authentication failed` | `DATABASE_URL` and `.env` disagree | use the same user/password in both |
| `missing input file: .../clean/orders.csv` | steps run out of order | run `make data` first |
| `/health` says `degraded` | API cannot reach the database | check `DATABASE_URL`; predictions still work with fallback history |
| `/predict` returns 503 | no `models/model.txt` | run `make train` |
| `/version` shows `commit_sha: unknown` | no git and no `GIT_SHA` in the container | build with `make up` (passes `GIT_SHA`) |
| `test share ... below the required 15%` | split dates changed in `config.py` | keep `test_start` such that ≥15% of rows fall after it |
| LightGBM import error in Docker | missing OpenMP | the Dockerfile installs `libgomp1`; rebuild |
