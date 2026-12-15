# Known limitations

**Data**
- All data is synthetic (see DATA.md). Scores show how well the method recovers
  relationships we designed, not how it would do in a real city.
- One festival season per year. The festival flag is learned only in the final refit
  (the training window Jan-Aug has no festival), so it cannot be checked on the validation
  window; its effect is measured on the holdout and the rehearsal instead.
- No cold-start riders in the holdout. A simulated cold start (rider and restaurant history
  hidden for every holdout order) gives almost the same MAE, because rider skill is mostly
  visible through the rating; real new riders may behave differently.

**Model**
- Random incidents (about 1.5% of orders run 15+ minutes late) cannot be predicted from
  anything known at order time. They cause every one of the 200 worst errors.
- Festival days stay about 12% harder (MAE 4.2 vs 3.7).
- The range (10th-90th percentile) covers about 80% overall, but less on festival days and
  less on the rehearsal data (74.5% on its holdout), where conditions shifted.
- Traffic and weather are taken as given inputs. In production they come from outside APIs
  with their own errors and delays.

**Features and serving**
- Rider and restaurant history use previous orders by *placement* time. At serving time an
  earlier order may still be on the road (its `delivery_min` is NULL), so the live average
  ignores it, while in training it was known. The gap is small (in-flight orders are at most
  a few of the last 20), but it is a train/serve difference.
- `zone_avg_delivery_2_4h_ago` assumes orders placed 2+ hours ago have been delivered. A
  delivery longer than 2 hours (well under 1% of orders) would still be in flight.
- For the unlabelled test file, history features of test orders only see delivered orders
  from before the test period, because test outcomes are unknown. That is realistic for a
  batch release, but it makes the test-file score slightly worse than the holdout score.
- Appending test orders to `orders` changes the zone and city load counts of history orders
  placed in the same hours. In production every placed order counts, so this is the
  correct behaviour, but it means features are rebuilt after each test file.
- Each API request makes six small database queries (about 28 ms per prediction in total).
  See architecture.md for when to move to a materialized view or Redis.
- The API predicts one order per request; batch prediction goes through `predict-file`.

**Data layer**
- Partitioning is shown on a copy (`orders_by_month`), not used by the main pipeline.
- The covering B-tree indexes (~95 MB) are larger than the table (71 MB) and slow down
  inserts.
- The BRIN index cuts pages read by 5.5x for the festival-range query but not its time,
  because that query aggregates 14% of the table.
- The kickoff backfill was a one-time UPDATE of 98,000 rows; it grew the table and made the
  BRIN index less selective. In production `promised_min` is written at insert time instead.
- Query timings in `query_plans.md` come from one machine with a warm cache. The scan types
  and pages read are the reliable evidence, not the milliseconds.

**Engineering**
- No authentication or rate limiting on the API.
- `docker compose up` itself was not run in the preparation environment (no Docker daemon).
  The image's file layout was reproduced by hand (`/app`, `PYTHONPATH=/app/src`) and the full
  pipeline ran there; the Python path ran end to end on a fresh clone; CI runs the pipeline
  and the rehearsal against PostgreSQL. Run `make up` once on a laptop before relying on it.
