"""Database helpers. All queries that take values use parameters, never string formatting."""

from __future__ import annotations

import io
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import psycopg

from delivery.config import ROOT, settings
from delivery.logs import get_logger

log = get_logger(__name__)

SQL_DIR = ROOT / "db"


@contextmanager
def connect(autocommit: bool = False, timeout: int = 10) -> Iterator[psycopg.Connection]:
    conn = psycopg.connect(settings.database_url, autocommit=autocommit, connect_timeout=timeout)
    try:
        yield conn
    finally:
        conn.close()


def run_sql_file(name: str) -> None:
    path: Path = SQL_DIR / name
    log.info("running %s", path.name)
    with connect(autocommit=True) as conn:
        conn.execute(path.read_text())


def copy_frame(conn: psycopg.Connection, table: str, frame: pd.DataFrame) -> None:
    """Bulk-load a DataFrame with COPY. Table and column names come from our own code."""
    buf = io.StringIO()
    frame.to_csv(buf, index=False, header=False)
    buf.seek(0)
    cols = ", ".join(frame.columns)
    with conn.cursor() as cur:
        with cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv)") as copy:
            while chunk := buf.read(1 << 20):
                copy.write(chunk)
    log.info("loaded %d rows into %s", len(frame), table)


def read_frame(query: str, params: dict | None = None) -> pd.DataFrame:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(query, params or {})
        cols = [d.name for d in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=cols)
