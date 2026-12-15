"""The kickoff data-layer change applies on top of the existing schema without a rewrite."""

from __future__ import annotations

import psycopg
import pytest

from conftest import requires_db
from delivery.config import settings
from delivery.db import SQL_DIR

MIGRATION = SQL_DIR / "migrations" / "001_promised_eta.sql"


@pytest.fixture()
def mig_conn():
    conn = psycopg.connect(settings.database_url, autocommit=True)
    conn.execute("DROP SCHEMA IF EXISTS mig_test CASCADE; CREATE SCHEMA mig_test; SET search_path TO mig_test")
    conn.execute((SQL_DIR / "schema.sql").read_text())
    conn.execute("INSERT INTO zones VALUES ('central', 1.0)")
    conn.execute("INSERT INTO restaurants VALUES (1, 'central')")
    conn.execute("INSERT INTO riders VALUES (1, 'central', 'scooter')")
    conn.execute(
        "INSERT INTO orders VALUES (1, '2025-12-24 20:00', 1, 1, 'central', 3.0, 15, 'sunny', 'low', 4.5, 0, 55.0)"
    )
    yield conn
    conn.execute("DROP SCHEMA IF EXISTS mig_test CASCADE")
    conn.close()


@requires_db
def test_migration_is_safe_to_run_twice_and_keeps_existing_rows(mig_conn):
    mig_conn.execute(MIGRATION.read_text())
    mig_conn.execute(MIGRATION.read_text())
    row = mig_conn.execute("SELECT delivery_min, promised_min FROM orders WHERE order_id = 1").fetchone()
    assert float(row[0]) == 55.0 and row[1] is None  # old row untouched, new field empty


@requires_db
def test_new_column_is_constrained(mig_conn):
    mig_conn.execute(MIGRATION.read_text())
    mig_conn.execute("UPDATE orders SET promised_min = 40 WHERE order_id = 1")
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_conn.execute("UPDATE orders SET promised_min = 999 WHERE order_id = 1")


@requires_db
def test_partial_index_holds_only_late_orders(mig_conn):
    mig_conn.execute(MIGRATION.read_text())
    predicate = mig_conn.execute(
        """SELECT pg_get_expr(i.indpred, i.indrelid) FROM pg_index i
           JOIN pg_class c ON c.oid = i.indexrelid
           JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE c.relname = 'idx_orders_late_zone_ts' AND n.nspname = 'mig_test'"""
    ).fetchone()[0]
    assert "promised_min" in predicate and "10" in predicate
