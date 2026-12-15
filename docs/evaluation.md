# Evaluation and error analysis

All numbers come from the committed reports (`reports/*.json`, `reports/error_slices.csv`),
produced by `make all` with `SEED=42`, `N_ORDERS=500000`, `N_TRIALS=10`.

## Validation setup

- **Split by time, never at random.** Train Jan-Aug 2025, validation Sep-Oct 2025, sealed
  test Nov-Dec 2025 (19.7% of rows). The test window was split off and hashed before any
  model was trained (`split_manifest.json`).
- **Model choice and tuning use the validation window only.** The test set is scored once,
  by `make evaluate`, after the model is final.
- **No leakage in features.** Every history feature looks only at earlier orders: rider and
  restaurant windows end at `1 PRECEDING`, zone windows exclude the current order and its
  same-second peers. Zone features use the *quoted* prep time, never the delivery time of
  orders that may still be on the road. `tests/test_features.py` checks that changing an
  order's outcome never changes its own or any earlier order's features, and that the API's
  live lookups give exactly the same values as the training table.
- **Final model** is refit on train + validation with the tuned settings and 15% more
  boosting rounds (more data supports a few more rounds).

## Model comparison (validation window, Sep-Oct 2025)

| Model | Validation MAE (min) |
|---|---|
| Naive: median of the training period (39.5 min) | 12.59 |
| Ridge regression, one-hot categories, median imputation | 4.76 |
| LightGBM, default settings, 500 rounds | 4.18 |
| **LightGBM, tuned (10-trial random search, early stopping)** | **4.12** |
| LightGBM, tuned, without the 5 SQL history features | 4.18 |

- LightGBM beats Ridge by 0.64 minutes because delivery time is not additive: distance
  matters much more for bicycles, and rain hurts more in a jam. Trees capture these
  interactions; a linear model cannot.
- Tuning adds little over the defaults (4.18 → 4.12). The data is the limit, not the settings.
- Surprisingly, the L1 objective (which targets the median, and MAE is a median-type metric)
  was **worse** than plain L2 (best L1 trial 4.23 vs best L2 trial 4.12; see
  `reports/model_comparison.json`). Our reading: the 3% random incidents make the target
  right-skewed, and L1 trees learn more slowly on it within early-stopping limits.
- **The SQL history features help only a little (0.05 min).** Most of what they encode is
  already in the order itself (quoted prep time, traffic). The rider history mostly
  recovers hidden rider skill, which `rider_rating` already partly reveals.

## Sealed test result (Nov-Dec 2025, 98,062 orders, scored once)

| Metric | Value |
|---|---|
| **MAE** | **3.99 min** |
| Naive baseline MAE (training median) | 12.08 min (**67% lower** with the model) |
| Median absolute error | 3.08 min |
| 90th percentile absolute error | 7.94 min |
| Orders within ±5 minutes | 71.9% |
| Orders 10+ minutes later than predicted | 2.9% |
| Mean signed error (prediction − actual) | +0.43 min (slight over-prediction) |

Test MAE (3.99) is slightly better than validation MAE (4.12). That is expected rather than
suspicious: the final model saw two more months of data, and Nov-Dec has no monsoon storms,
which are the hardest weather to predict.

## Error analysis

### 1. Festival season (the kickoff "shifted" slice)

| Period in the test window | Orders | MAE | Bias |
|---|---|---|---|
| Festival (1-15 Nov) | 33,596 | 4.22 | −0.06 |
| Normal (16 Nov - 31 Dec) | 64,466 | 3.87 | +0.68 |

The festival is 9% harder (more traffic, longer real prep times than quoted). The model has
**no festival flag**; it only sees the festival through its side effects (busier zones,
longer quoted prep times, more jams). It learned those from 17 festival days in October.

### 2. The post-festival hangover (a real failure we found)

Bias by week shows that the model **over-predicts by 1.3 minutes in the week right after the
festival**, fading to ~0.4 by December:

| Week | Bias (min) | Contribution of the 5 history features (min) |
|---|---|---|
| 17-23 Nov | +1.33 | +1.01 |
| 24-30 Nov | +0.83 | +0.42 |
| 1-7 Dec | +0.64 | +0.22 |
| 8-14 Dec | +0.37 | +0.12 |

The SHAP contributions explain it: a rider's "last 20 orders" and a restaurant's "last 50
orders" still contain slow festival deliveries for a week or two after the festival ends,
so they push predictions up. **History windows carry the past forward; when conditions
change suddenly, they lag.** Fixes we would try next: a time-bounded window (last 7 days
instead of last N orders), or a festival/holiday calendar feature so the model can separate
"this rider is slow" from "everyone was slow last week".

### 3. Where errors are largest

| Slice | MAE | vs overall 3.99 |
|---|---|---|
| Traffic missing in the input | 5.60 | +40%: traffic is the third most important feature |
| Rider carrying 4 orders | 4.95 | stacking time varies a lot per stop |
| Rider carrying 3 orders | 4.68 | |
| Some input missing (weather/traffic/rating/prep) | 4.45 | |
| Distance 7 km+ | 4.38 | more road = more variance |
| Traffic jam | 4.32 | |
| Dinner hours 18-22 | 4.12 | |
| Low traffic | 3.69 | easiest |
| Fog (night orders) | 3.46 | night roads are empty |

### 4. The worst errors are unpredictable incidents

1.5% of test orders are off by more than 15 minutes, and 92% of those are **under**-predictions
(the order arrived much later than predicted). All 200 worst errors are under-predictions,
by 55 minutes on average. These match the random incidents built into the data (3% of
orders, a flat tyre or wrong address). Nothing known at order time can predict them, so no
model will. The right product response is not a better point estimate but a *range*
(see `ops_recommendations.md`).

### 5. What we did not see (honest gaps)

- **Cold start:** every rider in the test window had 50+ earlier orders, so we have no
  evidence on new riders. The API returns a prediction for them (missing history is
  handled), but we have not measured its quality.
- **Weather:** no storms fall in Nov-Dec, so storm performance is only checked in
  validation.
- **Synthetic data:** the model is recovering relationships we designed. Real data would
  have messier labels (riders marking orders delivered late or early) and errors in the
  traffic and weather inputs.

## How to reproduce

```bash
make data && make db && make train && make evaluate   # or: make all
make score                                           # re-score the committed predictions
```
