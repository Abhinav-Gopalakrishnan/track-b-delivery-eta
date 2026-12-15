# Known limitations

**Data**
- All data is synthetic (see DATA.md). Scores show how well the method recovers
  relationships we designed, not how it would do in a real city.
- One city and one year, so one festival season. The model has seen only 17 festival days
  before the test window.
- No cold-start riders in the test window, so new-rider accuracy is unmeasured.

**Model**
- **Post-festival lag:** history features (last 20/50 orders) carry festival delays forward,
  so predictions run ~1.3 minutes too long in the week after the festival (see evaluation.md).
- No festival or holiday flag. A calendar is known in advance and would be a fair feature;
  we left it out because it could not be validated without seeing the test window.
- It predicts a single number. Random incidents (3% of orders) cannot be predicted; a
  quantile model for a "35-45 min" range would serve customers better.
- Traffic and weather are taken as given inputs. In production they come from outside APIs
  with their own errors and delays.

**Features and serving**
- Rider history uses the rider's previous orders by *placement* time. At serving time an
  earlier order may still be on the road (its `delivery_min` is NULL), so the live average
  ignores it, while in training it was known. The gap is small (in-flight orders are at most
  a few of the last 20), but it is a train/serve difference.
- Each API request makes 3-4 small database queries. Fine for this scale; see
  architecture.md for when to move to a materialized view or Redis.
- The API predicts one order per request; there is no batch endpoint.

**Data layer**
- Partitioning is shown on a copy (`orders_by_month`), not used by the main pipeline.
- The covering B-tree indexes (~88 MB) are larger than the table (58 MB) and slow down inserts.
- The kickoff backfill was a one-time UPDATE of 98,000 rows; it grew the table and made the
  BRIN index less selective (898 → 1,422 pages for the festival query). A `VACUUM FULL` or a
  reload would undo that; in production the column is filled at insert time instead.
- Query timings in `query_plans.md` come from one laptop with a warm cache. The scan types
  and pages read are the reliable evidence, not the milliseconds.

**Engineering**
- No authentication or rate limiting on the API.
- The Docker setup was written for `docker compose up` but the Docker path was not run in
  the preparation environment (no Docker daemon); the Python path was run end to end on a
  fresh clone. Check `make up` once on a laptop before relying on it.
