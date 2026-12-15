# Dataset configs

The pipeline never reads source column names directly. A small JSON file maps the
organiser's files onto the 14 canonical fields, so new data needs a new JSON file, not
new code. Choose the file with `DATASET=datasets/<name>.json`.

| File | For |
|---|---|
| `synthetic.json` | our seeded synthetic data (`make data`) |
| `example_kaggle_style.json` | example for a common public layout; copy it for the real files |

## Keys

| Key | Meaning |
|---|---|
| `columns` | canonical field → source column. Leave a field out if the data does not have it; it becomes NULL. Fields: `order_id`, `order_ts` (or `order_date` + `order_time`), `rider_id`, `restaurant_id`, `zone`, `distance_km`, `prep_time_min`, `weather`, `traffic`, `rider_rating`, `active_orders`, `vehicle_type`, `is_festival`, `delivery_min` (missing in the unlabelled test file) |
| `dayfirst` | `true` if dates look like `19-03-2022` |
| `distance_from` | build `distance_km` from four coordinate columns (haversine) |
| `prep_from` | build `prep_time_min` as `ready_time − start_time` on the order date |
| `id_from` | build an id from other columns, e.g. a restaurant id from its coordinates |
| `festival_from_calendar` | set `is_festival` from `FESTIVAL_START`/`FESTIVAL_END` when the data has no flag |
| `value_map` | translate spellings, case-insensitive (`"conditions Fog": "fog"`) |
| `allowed` | allowed values of `weather`, `traffic`, `vehicle_type`; enforced by CHECK constraints. Anything else becomes NULL and is counted in the log |
| `predictions` | output file name and its id and value column names (match the organiser's template) |

Zones are free text: every distinct zone in the data becomes a row of the `zones` table.
Text ids such as `RIDER_0042` are hashed to the same integer in every file, so history,
dev and test files agree.

## Quick check of a new config

```bash
DATASET=datasets/<name>.json python -m delivery.cli check --file <their_dev.csv>
```

prints the mapped columns, missing-value counts and values that are not allowed, without
touching the database.
