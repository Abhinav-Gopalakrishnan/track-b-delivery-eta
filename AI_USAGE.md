# AI usage

> **Team: rewrite this file with your own experience on the day.** The judges ask which
> tools *your team* used and three places where *your* agent was wrong. The entries below
> are real mistakes from the preparation build of this repo, kept as examples of the level
> of detail to give.

## Tools used

| Member | Tools | Used for |
|---|---|---|
| _name_ | _e.g. Claude Code, Cursor, ChatGPT_ | _e.g. SQL features, API, tests_ |
| _name_ | | |
| _name_ | | |

## How we worked with the agent

- We wrote the plan (levels, split dates, feature list, schema) first and gave the agent one
  module at a time with the relevant rules (no leakage, parameterised queries).
- Every generated piece was run before committing: unit tests, the pipeline on a small
  dataset (`N_ORDERS=30000`), and a manual look at the numbers.
- We did not accept documentation until each claim was checked against the code or a
  generated report.

## Places where the agent was wrong and how we caught it

1. **Train/serve mismatch in the zone feature.** The SQL window used
   `EXCLUDE CURRENT ROW`, which still counts other orders placed in the same second, while
   the API's live lookup used `order_ts < now`. Both looked right on their own. We caught
   it with a parity check that compared the API lookup against the batch feature table for
   300 random orders: 2 of 300 disagreed. Fix: `EXCLUDE GROUP` in `db/features.sql`, plus
   `test_api_history_lookup_matches_sql_features` so it cannot come back.

2. **Tuning loop crashed on the third trial.** The agent reused one LightGBM `Dataset`
   across random-search trials with different `min_child_samples`. LightGBM pre-filters
   features using the first value, so it refused the later trials. Caught by the error; fixed
   by building the Dataset with `feature_pre_filter=False` (commented in `train.py`).

3. **A helper function was collected as a test.** The agent named a function
   `test_ids_hash` in `split.py`. When a test module imported it, pytest treated it as a test
   and failed with a fixture error. Caught by the test run; renamed to `hash_test_ids`.

4. **The test-file step failed in the rehearsal.** The agent wrote the column check so that
   every column named in the dataset config had to exist, including the label column. The
   unlabelled test file has no label column, so `predict-file` stopped with "columns named
   in the dataset config are not in the file: ['Time_taken(min)']". Unit tests passed,
   because they always used labelled files. We caught it only by rehearsing the whole day on
   new files (`make rehearsal`). Fix: the label column is optional in `standardise`, plus
   `test_test_file_without_the_label_column_is_accepted`, and the rehearsal now runs in CI.

5. **The Docker image could not have run the pipeline.** The agent's Dockerfile ran
   `pip install .`, which copies the code into site-packages. The code finds `db/` and
   `datasets/` relative to its own folder, so inside the container it would have looked in
   the wrong place. No Docker daemon was available to try it, so we caught it by reviewing the
   Dockerfile line by line against `config.ROOT`, then proved the fix by copying the repo into
   the same layout as the image (`/app` with `PYTHONPATH=/app/src`) and running the whole
   pipeline there. Fix: the image runs from `/app/src` and copies `datasets/` and `scripts/`.
