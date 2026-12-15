# Data model

## Store choice: PostgreSQL

The system's queries are relational and analytical:

- training reads a date range of orders and needs window functions per rider, restaurant
  and zone (`AVG ... OVER (PARTITION BY rider_id ORDER BY order_ts ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)`)
- the API reads "the latest N orders of one rider before time T", a classic composite-index lookup
- foreign keys and CHECK constraints protect data quality at load time

PostgreSQL does all three, including declarative partitioning and BRIN indexes. A document
store (MongoDB) would make the window features awkward, and nothing here is document-shaped.
A key-value store is only worth adding for live features at much higher traffic (see
`architecture.md`). DuckDB would be fast for the batch features but does not serve
concurrent API lookups as well.

## Tables

```
zones (zone PK, congestion_factor)
   ▲            ▲
restaurants (restaurant_id PK, zone FK)        riders (rider_id PK, home_zone FK, vehicle_type CHECK)
   ▲                                              ▲
orders (order_id PK, order_ts, restaurant_id FK, rider_id FK, zone FK, distance_km, prep_time_min,
        weather, traffic, rider_rating, active_orders, delivery_min)

order_features  (derived: one row per order, model inputs + target; rebuilt by features.sql)
```

**Split versus one wide table.** Vehicle type is a fact about the rider and zone is a fact
about the restaurant, so each is stored once and protected by a foreign key (an order
cannot reference a rider that does not exist). Per-order values that change over time stay
on the order: `rider_rating` is a snapshot at order time, `traffic` and `weather` are
conditions at order time. The ML code never joins by hand: it reads `order_features`,
which is wide.

## Constraints (all in `db/schema.sql`)

| Column | Constraint | Why |
|---|---|---|
| `distance_km` | NOT NULL, `> 0 AND <= 50` | negative and absurd distances were found in raw data |
| `delivery_min` | `BETWEEN 5 AND 240`, nullable | NULL = order still in flight; impossible values rejected |
| `prep_time_min` | `BETWEEN 1 AND 120`, nullable | quoted prep time; sometimes missing |
| `weather`, `traffic`, `vehicle_type` | CHECK against allowed values | catches spelling variants that slipped through cleaning |
| `rider_rating` | `BETWEEN 1 AND 5`, nullable | |
| `active_orders` | NOT NULL, `BETWEEN 0 AND 10` | |
| `rider_id`, `restaurant_id`, `zone` | foreign keys | no orphan orders |

We used CHECK on text columns rather than ENUM types: adding a new allowed value (for
example a new zone or vehicle) is then a single `ALTER TABLE ... DROP/ADD CONSTRAINT`, which
helps with the kickoff "data-layer change" requirement.

## Indexes: each one backs a query

Numbers are from the final pipeline run (after the kickoff migration below); see
[`query_plans.md`](query_plans.md).

| Index | Query it serves | Evidence |
|---|---|---|
| `idx_orders_rider_ts (rider_id, order_ts DESC) INCLUDE (delivery_min)` | API: rider's last 20 orders | Seq Scan, 7,510 pages, 24 ms → Index Only Scan, 5 pages, 0.03 ms |
| `idx_orders_restaurant_ts (restaurant_id, order_ts DESC) INCLUDE (delivery_min)` | API: restaurant's last 50 orders | Seq Scan, 21 ms → Index Only Scan, 4 pages, 0.04 ms |
| `idx_orders_zone_ts (zone, order_ts) INCLUDE (prep_time_min)` | API: zone load in the last hour | Seq Scan, 21 ms → Index Only Scan, 5 pages, 0.03 ms |
| `brin_orders_ts USING brin (order_ts)` | training extract / reports by date range | 7,452 → 1,422 pages for the festival range; index is 24 kB |
| `idx_orders_late_zone_ts (zone, order_ts) WHERE delivery_min > promised_min + 10` | ops: late orders by zone (kickoff change) | Seq Scan, 7,512 pages, 29 ms → Bitmap Index Scan, 130 pages, 0.33 ms; index is 136 kB |

`INCLUDE` makes the first three *covering*: the query is answered from the index alone
without visiting the table. `DESC` on `order_ts` matches `ORDER BY order_ts DESC LIMIT n`, so
Postgres reads the first n entries and stops.

**Honest note on BRIN.** For the festival query the time only drops from ~28 ms to ~21 ms
because the range is 14% of the table and the aggregation dominates. The real win is reading
5x fewer pages with an index of 24 kB (a B-tree on the same column is ~11 MB). BRIN works
because rows are inserted in time order. Before the kickoff backfill it skipped even more
(898 pages instead of 1,422): the UPDATE moved 98,000 rows to new places in the table, which
blurred the time order. In production `promised_min` is written when the order is inserted,
so this would not happen.

**Cost of indexes.** The three covering B-trees take ~88 MB next to a 58 MB table and slow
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
   only the 2.9% of promised orders that ran late (2,808 of 98,062), so it is 136 kB, against
   ~28 MB for a full index on the same columns.
3. Backfill: the sealed-test predictions become `promised_min` for Nov-Dec, the ETA the app
   would have shown. The backfill skips unchanged rows and vacuums afterwards, so running it
   twice changes nothing.

**What did not change:** `schema.sql`, `features.sql`, the model, the API and every existing
index. The new query went from a 29 ms sequential scan to 0.33 ms. Tests in
`tests/test_migrate.py` check the migration is safe to run twice, keeps old rows, enforces
the new CHECK and creates the partial index.

**The cost:** the one-time UPDATE grew the table and blurred BRIN's time order (see above).
That is a backfill cost, not a cost of the design.

Other changes follow the same pattern: a new category value means swapping one CHECK
constraint, and a new model feature means one column in `features.sql` and `config.FEATURES`.
