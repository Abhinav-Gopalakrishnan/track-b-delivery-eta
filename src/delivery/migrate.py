"""Apply the kickoff data-layer change and backfill it.

1. Runs db/migrations/*.sql in name order (each file is safe to run twice).
2. Backfills orders.promised_min with the model's sealed-test predictions, i.e. the ETA the
   app would have shown each customer in Nov-Dec 2025.

Nothing else changes: schema.sql, features.sql, the model and the API stay as they are.
"""

from __future__ import annotations

import pandas as pd

from delivery.config import ROOT, settings
from delivery.db import connect, copy_frame
from delivery.evaluate import PRED_FILE
from delivery.logs import get_logger

log = get_logger(__name__)

MIGRATIONS = ROOT / "db" / "migrations"


def apply_migrations() -> list[str]:
    applied = []
    with connect(autocommit=True) as conn:
        for path in sorted(MIGRATIONS.glob("*.sql")):
            log.info("applying %s", path.name)
            conn.execute(path.read_text())
            applied.append(path.name)
    return applied


def backfill_promised() -> int:
    preds = pd.read_csv(settings.predictions_dir / PRED_FILE)
    preds["promised_min"] = preds["predicted_delivery_min"].clip(5, 240).round(1)
    with connect() as conn:
        conn.execute("CREATE TEMP TABLE promised (order_id BIGINT PRIMARY KEY, promised_min NUMERIC(5, 1))")
        copy_frame(conn, "promised", preds[["order_id", "promised_min"]])
        cur = conn.execute(
            """UPDATE orders o SET promised_min = p.promised_min
               FROM promised p
               WHERE o.order_id = p.order_id
                 AND o.promised_min IS DISTINCT FROM p.promised_min"""
        )
        updated = cur.rowcount
        conn.commit()
    # An UPDATE leaves old row versions behind; VACUUM clears them and refreshes the
    # visibility map so index-only scans stay index-only.
    with connect(autocommit=True) as conn:
        conn.execute("VACUUM ANALYZE orders")
    log.info("backfilled promised_min on %d orders", updated)
    return updated


def main() -> None:
    apply_migrations()
    backfill_promised()


if __name__ == "__main__":
    main()
