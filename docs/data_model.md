# Data model

## Store choice: PostgreSQL

The system's queries are relational and analytical:

- training reads a date range of orders and needs window functions per rider, restaurant
  and zone (`AVG ... OVER (PARTITION BY rider_id ORDER BY order_ts ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)`)
- the API reads recent rider history, including a seven-day average before time T, through a
  composite-index lookup
- CHECK constraints and a foreign key protect data quality at load time

PostgreSQL does all three, including declarative partitioning and BRIN indexes. A document
store (MongoDB) would make the window features awkward, and nothing here is document-shaped.
A key-value store is only worth adding for live features at much higher traffic (see
`architecture.md`). DuckDB would be fast for the batch features but does not serve
concurrent API lookups as well.

## Tables

```
zones (zone PK)                         lookup of valid zones, filled from the data
   ▲
orders (order_id PK, order_ts, rider_id, restaurant_id, zone FK, distance_km, prep_time_min,
        weather, traffic, rider_rating, active_orders, vehicle_type, is_festival, delivery_min,
        promised_min*)                  * added by the kickoff migration

order_features  (derived: one row per order, model inputs + target; rebuilt by features.sql)
```

**One wide orders table, not rider and restaurant tables.** The brief asks us to decide
this. Every field the model uses is a fact about the order at the moment it was placed:
traffic and weather then, the rider's rating then, the vehicle used for that trip. The data
has no attributes of riders or restaurants, only their ids. Tables that hold nothing but ids
would add joins and protect nothing, and a foreign key to them would reject the first order
of every new rider, so `rider_id` and `restaurant_id` are plain columns with indexes for the
queries that use them. If the data later brings rider attributes (age, home zone), a
`riders` table becomes worth adding.

**Zones are a lookup table** because a zone is a closed list that the API and reports group
by: the foreign key stops a misspelt zone (`Old town` vs `old_town`) from creating a new
group silently. The loader fills `zones` from the distinct zones in the data, after
normalising spelling (`Old Town ` → `old_town`), so it works for any city.

The ML code never joins by hand: it reads `order_features`, which is wide.

## Constraints (`db/schema.sql` and `load.py`)

| Column | Constraint | Why |
|---|---|---|
| `order_ts` | NOT NULL | every feature depends on time |
| `zone` | NOT NULL, FK to `zones`, `zones.zone` matches `^[a-z0-9_]+$` | no misspelt or empty zones |
| `distance_km` | NOT NULL, `> 0 AND <= 50` | negative and absurd distances were found in raw data |
| `delivery_min` | `BETWEEN 5 AND 240`, nullable | NULL = in flight or unlabelled test order; impossible values rejected |
| `prep_time_min` | `BETWEEN 1 AND 120`, nullable | quoted prep time; sometimes missing |
| `weather`, `traffic`, `vehicle_type` | `CHECK (col IN (...))`, nullable | allowed values come from the dataset config; `load.py` adds them as `chk_orders_<col>` with bound literals |
| `rider_rating` | `BETWEEN 1 AND 5`, nullable | |
| `active_orders` | `BETWEEN 0 AND 10`, nullable | |
| `is_festival` | `IN (0, 1)`, nullable | NULL when the data has no flag and no calendar applies |
| `rider_id`, `restaurant_id` | `> 0`, nullable | some datasets have no restaurant id |

We used CHECK on text columns rather than ENUM types: adding a new allowed value is then a
single `ALTER TABLE ... DROP/ADD CONSTRAINT`, and the allowed lists live in one place (the
dataset config) for cleaning, the database and the API.

## Indexes: each one backs a query

Numbers are from the final pipeline run on a fresh clone (after the kickoff migration
below); see [`query_plans.md`](query_plans.md).

| Index | Query it serves | Evidence |
|---|---|---|
| `idx_orders_rider_ts (rider_id, order_ts DESC) INCLUDE (delivery_min)` | API: rider's last 20 orders, count, and previous-7-day average | Last-20 lookup: Seq Scan, 9,140 buffers, 23.53 ms → Index Only Scan, 4 buffers, 0.14 ms. Seven-day lookup: Index Only Scan, 7 buffers, 0.23 ms |
| `idx_orders_restaurant_ts (restaurant_id, order_ts DESC) INCLUDE (delivery_min)` | API: restaurant's last 50 orders | Seq Scan, 9,140 buffers, 25.85 ms → Index Only Scan, 5 buffers, 0.13 ms |
| `idx_orders_zone_ts (zone, order_ts) INCLUDE (prep_time_min, delivery_min)` | API: zone load in the last hour, zone delay 2-4 hours ago | Seq Scan, 9,068 buffers, 21.29 ms → Index Only Scan, 5 buffers, 0.12 ms |
| `brin_orders_ts USING brin (order_ts)` | training extract, reports by date range, city load in the last hour | 9,084 → 1,646 buffers for the festival range; index is 24 kB; 31.99 → 31.90 ms |
| `idx_orders_late_zone_ts (zone, order_ts) WHERE delivery_min > promised_min + 10` | ops: late orders by zone (kickoff change) | Seq Scan, 9,142 buffers, 33.00 ms → Bitmap Index Scan, 147 buffers, 0.51 ms; index is 136 kB |

`INCLUDE` makes the first three *covering*: the query is answered from the index alone
without visiting the table. `DESC` on `order_ts` matches `ORDER BY order_ts DESC LIMIT n`, so
Postgres reads the first n entries and stops. The seven-day rider query also bounds
`order_ts` on the same composite index, so it needs no additional index.

The training feature is
`AVG(delivery_min) OVER (PARTITION BY rider_id ORDER BY order_ts RANGE BETWEEN INTERVAL '7 days' PRECEDING AND CURRENT ROW EXCLUDE GROUP)`.
`EXCLUDE GROUP` removes the current order and same-timestamp peers; the API uses the matching
bound range `order_ts >= T - 7 days AND order_ts < T`. In the plan run, that API query used
an `Index Only Scan` on `idx_orders_rider_ts` (rider 859, 17 matching rows, 7 buffers,
0.23 ms). No index change was needed.

**Honest note on BRIN.** For the festival query the time does not improve (about 38 ms
either way) because the range is 14% of the table and the aggregation dominates. The win is
reading 5.5x fewer pages with an index of 24 kB (a B-tree on the same column is ~11 MB), which
matters more when the table no longer fits in memory. BRIN works because rows are inserted in
time order; the kickoff backfill (an UPDATE of 98,000 rows, see below) moved rows and blurred
that order, which is why it reads 1,646 pages rather than ~900 before the backfill. In
production `promised_min` is written when the order is inserted, so this would not happen.

**Cost of indexes.** The three covering B-trees take ~94.5 MB next to a 70.8 MB table and slow
down inserts. That is acceptable because every one of them is on the API's request path.

Full plans: [`query_plans.md`](query_plans.md) (regenerate with `python -m delivery.cli plans`).

## Partitioning design (stretch, implemented in `db/partitioning.sql`)

`orders_by_month` is range-partitioned by `order_ts`, one partition per month plus a
default partition.

- **Speeds up:** anything filtered by date. The festival-season query scans **2 of 13**
  partitions (October and November); see `query_plans.md`. Time-based train/valid/test
  splits map onto whole partitions.
- **Archiving:** `ALTER TABLE orders_by_month DETACH PARTITION orders_by_month_2025_01` is
  instant, then the old month can be dumped to Parquet and dropped. No slow `DELETE`, no bloat.
- **Slows down:** lookups that do not filter on time (for example "all orders of rider 42
  ever") must check every partition's index. The primary key must include `order_ts`, so
  `order_id` alone is no longer guaranteed unique across partitions. That is why the API's
  rider lookup always includes a time bound.
- At 500,000 rows one table is still fine; partitioning starts to pay off once months hold
  millions of rows. We kept the main pipeline unpartitioned and show the design separately.

## Data-layer change at kickoff (implemented)

**The change:** store the ETA promised to the customer (`promised_min`) and support a new
query pattern, "orders that arrived 10+ minutes later than promised, by zone and time", for
an operations dashboard.

**How it was applied** (`db/migrations/001_promised_eta.sql`, run by `make migrate`):

1. `ALTER TABLE orders ADD COLUMN promised_min NUMERIC(5,1) CHECK (BETWEEN 5 AND 240)`.
   Adding a nullable column with no default only changes the catalog in PostgreSQL: no table
   rewrite and no long lock. Existing rows get NULL.
2. One **partial** index, `(zone, order_ts) WHERE delivery_min > promised_min + 10`. It holds
   only the 3.0% of promised orders that ran late (2,971 of 98,062), so it is 144 kB, against
   ~28 MB for a full index on the same columns.
3. Backfill: the holdout predictions (`predictions/holdout_predictions.csv`) become
   `promised_min` for Nov-Dec, the ETA the app would have shown. The backfill skips unchanged rows and vacuums afterwards, so running it
   twice changes nothing.

**What did not change:** `schema.sql`, `features.sql`, the model, the API and every existing
index. The new query went from a 50 ms sequential scan to 0.46 ms. Tests in
`tests/test_migrate.py` check the migration is safe to run twice, keeps old rows, enforces
the new CHECK and creates the partial index.

**The cost:** the one-time UPDATE grew the table and blurred BRIN's time order (see above).
That is a backfill cost, not a cost of the design.

Other changes follow the same pattern: a new category value is one line in the dataset
config (the CHECK constraint is rebuilt from it on load), a new source column is one line in
its `columns` map, and a new model feature is one window in `features.sql` plus its name in
`config.FEATURES` (and the same lookup in `api.py`; the parity test catches a mismatch).
