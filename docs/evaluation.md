# Evaluation and error analysis

All numbers come from the committed reports (`reports/*.json`, `reports/error_slices.csv`,
`reports/rehearsal/`), produced by `make all` (`SEED=42`, `N_ORDERS=500000`, `N_TRIALS=10`)
and `make rehearsal` on a fresh clone.

## Validation setup

- **Split by time, never at random.** Train Jan-Aug 2025, validation Sep-Oct 2025, sealed
  holdout Nov-Dec 2025 (19.7% of rows). The holdout was split off and hashed before any
  model was trained (`split_manifest.json`).
- **Model choice and tuning use the validation window only.** `train.py` refuses to read the
  holdout window, and a test checks that.
- **No leakage in features.** Rider and restaurant row windows end at `1 PRECEDING`; the
  rider's seven-day `RANGE` window excludes the current timestamp group; zone and city
  windows also exclude same-second peers. Zone load uses the *quoted* prep time, and the
  recent-delay feature only averages orders placed 2-4 hours earlier.
  `tests/test_features.py` checks leakage and API/training parity.
- **Final model** is refit on train + validation with the tuned settings and 15% more
  boosting rounds.
- **An untouched check on unseen data.** We looked at the holdout when scoring the first
  version (v1) and changed the features because of what we saw there (see "What changed
  after v1"). To keep one number that no decision depended on, `make rehearsal` runs the
  whole pipeline on a second synthetic year (seed 7) in a different file layout, predicts an
  unlabelled test file, and scores it once.

## Model comparison (validation window, Sep-Oct 2025)

| Model | Validation MAE (min) |
|---|---|
| Naive: median of the training period | 12.593 |
| Ridge regression, one-hot categories, median imputation | 4.761 |
| LightGBM, default settings, 500 rounds | 4.217 |
| **LightGBM, tuned (10-trial random search, early stopping)** | **4.117** |
| LightGBM, tuned, without the SQL history features | 4.165 |

- LightGBM beats Ridge by 0.64 minutes because delivery time is not additive: distance
  matters much more for bicycles, and rain hurts more in a jam. Trees capture these
  interactions; a linear model cannot.
- Tuning adds 0.10 minutes over the defaults. The data is the limit, not the settings.
- The L1 objective (which targets the median) was **worse** than plain L2 (best L1 trial
  4.25 vs 4.12; see `reports/model_comparison.json`). Our reading: the random incidents make
  the target right-skewed, and L1 trees learn more slowly on it within early-stopping limits.

## Feature ablation (validation window only, `reports/feature_ablation.json`)

Same tuned settings, one feature group added at a time. Festival rows are 15-31 Oct
(36,975 orders).

| Features | All | Festival days | Normal days |
|---|---|---|---|
| Order only (13 features) | 4.165 | 4.842 | 3.743 |
| + rider/restaurant/zone history (including 7-day rider average) | 4.115 | 4.710 | 3.744 |
| + festival flag | 4.115 | 4.710 | 3.744 |
| + recent conditions (city load, zone delay 2-4 h ago) | 4.117 | 4.708 | 3.748 |
| All features except 7-day rider average (21 features) | 4.126 | 4.721 | 3.755 |
| All features (22 features) | 4.117 | 4.708 | 3.748 |

- **History features help mostly on festival days** (4.842 → 4.710): a busy zone or a slow
  restaurant is visible in recent orders before it shows in the order itself.
- **The 7-day rider average helps modestly.** With all other features held fixed, adding it
  changes validation MAE from 4.126 to 4.117 overall, 4.721 to 4.708 on festival days, and
  3.755 to 3.748 on normal days. This is a small but consistent improvement, so we kept it.
- **Recent conditions** change festival MAE from 4.710 to 4.708 and normal-day MAE from
  3.744 to 3.748.
- **The festival flag shows no effect here, and cannot:** the training window (Jan-Aug) has
  no festival day, so the model cannot learn the flag in this comparison. It is learned in
  the final refit, which includes 15-31 Oct. Its effect is measured on the holdout and the
  rehearsal below.

## Sealed holdout result (Nov-Dec 2025, 98,062 orders)

| Metric | v1 (first scored) | Final |
|---|---|---|
| **MAE** | 3.99 min | **3.897 min** |
| Naive baseline MAE (training median) | 12.08 min | 12.081 min |
| Median absolute error | 3.08 | 2.99 |
| 90th percentile absolute error | 7.94 | 7.77 |
| Orders within ±5 / ±10 minutes | 71.9% / 95.2% | 73.23% / 95.4% |
| Orders 10+ minutes later than predicted | 2.9% | 3.04% |
| Mean signed error (prediction − actual) | +0.43 | +0.096 |
| p10-p90 range covers the real time | (no range) | 79.25% (target 80%), mean width 11.58 min |

## Rehearsal on unseen data (`reports/rehearsal/`)

A different synthetic year (seed 7), in a different file layout, run through exactly the
commands for hackathon day (`check`, `ingest`, `db`, `train`, `evaluate`, `predict-file`,
`score-file`) with `SPLIT_MODE=auto` and `datasets/example_kaggle_style.json`. No decision
was made after seeing these numbers.

| Metric | Value |
|---|---|
| Unlabelled test file (Nov-Dec, includes festival days): MAE | **3.99 min** (98,495 label rows; 95 impossible labels skipped) |
| Test rows with a prediction | 98,378 of 98,378 (106 predicted without history) |
| Test orders within ±5 minutes | 72.5% |
| Its own holdout (auto split, mid-Sep to Oct): MAE | 4.24 min (naive 14.08) |
| p10-p90 range coverage on that holdout | 74.5% (target 80%) |
| Time for the 17:00 step (`predict-file`, 98,000 rows) | under 1 minute |

The test-file score is a fair "first look" number for hackathon day. It is slightly harder
than our holdout setting: test outcomes are unknown, so history features of test orders
only see orders delivered before the test period.

## What changed after v1, and why

v1 over-predicted by **1.3 minutes in the week after the festival**, fading to 0.4 by
December. SHAP showed why: a rider's last 20 orders and a restaurant's last 50 still held slow
festival deliveries, so history features added about +1.0 minute that week. Fixes:

1. a **festival flag** (`is_festival`, from the organiser's column if the data has one, else
   from a calendar), so the model can separate "everyone was slow last week" from "this rider
   is slow";
2. **recent conditions**: city-wide orders in the last hour and the zone's average delivery
   time 2-4 hours ago, which follow a shift up and back down within hours.

After the change, bias in the post-festival week fell from +1.33 to **+0.35** minutes, and
holdout MAE from 3.99 to 3.91. Because this change was prompted by the holdout, we treat the
rehearsal above as the clean confirmation.

| Week starting | MAE | Bias (min) |
|---|---|---|
| 3 Nov (festival) | 4.19 | +0.22 |
| 10 Nov (festival) | 4.20 | +0.22 |
| 17 Nov (first week after) | 3.79 | +0.35 (v1: +1.33) |
| 24 Nov | 3.73 | +0.20 |
| 1 Dec | 3.73 | +0.12 |
| 15 Dec | 3.71 | 0.00 |

## Error analysis (final model, holdout)

### Festival season (the kickoff "shifted" slice)

| Period | Orders | MAE | Bias |
|---|---|---|---|
| Festival (1-15 Nov) | 33,596 | 4.21 | +0.19 |
| Normal (16 Nov - 31 Dec) | 64,466 | 3.75 | +0.09 |

Festival days stay 12% harder: more jams, and kitchens run behind their quoted prep times in
a way no input fully shows.

### Where errors are largest

| Slice | MAE | vs overall 3.91 |
|---|---|---|
| Traffic missing in the input | 5.40 | +38%: traffic is the third most important feature |
| Rider carrying 4 orders | 4.91 | stacking time varies a lot per stop |
| Rider carrying 3 orders | 4.61 | |
| Some input missing (weather/traffic/rating/prep) | 4.35 | |
| Distance 7 km+ | 4.32 | more road = more variance |
| Traffic jam | 4.26 | |
| Dinner hours 18-22 | 4.04 | |
| Low traffic | 3.62 | easiest |
| Fog (night orders) | 3.47 | night roads are empty |

### The worst errors are unpredictable incidents

1.5% of holdout orders are off by more than 15 minutes, and **all 200 worst errors are
late deliveries**, by 55 minutes on average. They match the random incidents built into the
data (3% of orders: a flat tyre or a wrong address). Nothing known at order time predicts
them, so the product answer is the likely range, not a better point estimate.

### Cold start

The holdout has no new riders (all had 50+ earlier orders), so we simulated one: rider and
restaurant history hidden for every holdout order. MAE is 3.898 against 3.897 with history:
rider skill is mostly visible through `rider_rating` in this data. Real new riders may
differ; the API answers for them either way (`history_source: partial`).

### What we did not see (honest gaps)

- **Weather:** no storms fall in Nov-Dec, so storm performance is only checked in validation.
- **Synthetic data:** the model is recovering relationships we designed. Real data would
  have messier labels and errors in the traffic and weather inputs.

## How to reproduce

```bash
make all          # data -> db -> train -> evaluate -> migrate -> explain -> ablation -> plans
make score        # re-score the committed holdout predictions
make rehearsal    # the unseen-data dry run (set DATABASE_URL to an empty database first)
```
