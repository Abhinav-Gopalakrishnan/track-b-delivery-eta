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

4. _(Optional)_ **Deprecation hidden behind a warning.** Unknown category values passed to
   `pd.Categorical` gave only a warning in pandas 3, but will be an error in a later version.
   Caught by reading the pytest warning summary; unknown values are now mapped to missing
   before building the categorical.
