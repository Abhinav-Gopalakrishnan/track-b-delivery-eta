"""Collect EXPLAIN ANALYZE evidence for every index and for the partitioning design.

"Before" plans run inside a transaction that drops the indexes and is then rolled back,
so the real indexes are never lost. Output: docs/query_plans.md and reports/query_plans.json.
"""

from __future__ import annotations

import json
import re

import pandas as pd
import psycopg

from delivery.config import ROOT, settings
from delivery.db import connect, run_sql_file
from delivery.logs import get_logger

log = get_logger(__name__)

ORDER_INDEXES = [
    "idx_orders_rider_ts",
    "idx_orders_restaurant_ts",
    "idx_orders_zone_ts",
    "brin_orders_ts",
    "idx_orders_late_zone_ts",
]

AT = "2025-12-20 20:00:00"
QUERIES = [
    {
        "id": "Q1",
        "name": "Rider's last 20 orders (API live feature)",
        "index": "idx_orders_rider_ts",
        "sql": """SELECT avg(delivery_min) FROM (
                    SELECT delivery_min FROM orders
                    WHERE rider_id = %(rider)s AND order_ts < %(at)s
                    ORDER BY order_ts DESC LIMIT 20) t""",
        "params": {"rider": 42, "at": AT},
    },
    {
        "id": "Q2",
        "name": "Restaurant's last 50 orders (API live feature)",
        "index": "idx_orders_restaurant_ts",
        "sql": """SELECT avg(delivery_min) FROM (
                    SELECT delivery_min FROM orders
                    WHERE restaurant_id = %(rest)s AND order_ts < %(at)s
                    ORDER BY order_ts DESC LIMIT 50) t""",
        "params": {"rest": 7, "at": AT},
    },
    {
        "id": "Q3",
        "name": "Zone load in the last hour (API live feature)",
        "index": "idx_orders_zone_ts",
        "sql": """SELECT count(*), avg(prep_time_min) FROM orders
                  WHERE zone = %(zone)s
                    AND order_ts >= %(at)s::timestamp - interval '1 hour'
                    AND order_ts < %(at)s""",
        "params": {"zone": "central", "at": AT},
    },
    {
        "id": "Q4",
        "name": "Festival-season date range (training extract / reports)",
        "index": "brin_orders_ts",
        "sql": """SELECT zone, count(*), avg(delivery_min) FROM orders
                  WHERE order_ts >= %(start)s AND order_ts < %(end)s
                  GROUP BY zone""",
        "params": {"start": settings.festival_start, "end": settings.festival_end},
    },
]

# Added by the kickoff data-layer change (db/migrations/001_promised_eta.sql).
MIGRATION_QUERY = {
    "id": "Q5",
    "name": "Late orders by zone, last week of December (new query pattern)",
    "index": "idx_orders_late_zone_ts",
    "sql": """SELECT zone, count(*), avg(delivery_min - promised_min) FROM orders
              WHERE delivery_min > promised_min + 10
                AND order_ts >= %(start)s AND order_ts < %(end)s
              GROUP BY zone""",
    "params": {"start": "2025-12-24", "end": "2025-12-31"},
}

PARTITION_QUERY = {
    "id": "P1",
    "name": "Festival-season query on the month-partitioned table",
    "sql": """SELECT zone, count(*), avg(delivery_min) FROM orders_by_month
              WHERE order_ts >= %(start)s AND order_ts < %(end)s
              GROUP BY zone""",
    "params": {"start": settings.festival_start, "end": settings.festival_end},
}


def _explain(cur, sql: str, params: dict) -> str:
    cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)  # warm-up run
    cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
    return "\n".join(row[0] for row in cur.fetchall())


def _exec_ms(plan: str) -> float:
    match = re.search(r"Execution Time: ([\d.]+) ms", plan)
    return float(match.group(1)) if match else float("nan")


def _buffers(plan: str) -> int:
    """Shared buffers touched by the whole query (first Buffers line = top plan node)."""
    match = re.search(r"Buffers: shared hit=(\d+)(?: read=(\d+))?", plan)
    return int(match.group(1)) + int(match.group(2) or 0) if match else -1


def _top_scan(plan: str) -> str:
    for kind in ["Index Only Scan", "Bitmap Index Scan", "Index Scan", "Seq Scan", "Parallel Seq Scan"]:
        if kind in plan:
            return kind
    return "other"


def _has_promised_column(conn) -> bool:
    cur = conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'orders' AND column_name = 'promised_min'"
    )
    return cur.fetchone() is not None


def set_runtime_params(conn) -> dict:
    """Pick realistic parameters from the loaded data, so the script works on any dataset:
    the busiest rider, restaurant and zone, a recent evening, the festival window if the
    data covers it (otherwise the last 30 days), and the last 7 days for late orders."""
    one = lambda q: conn.execute(q).fetchone()[0]  # noqa: E731
    last = one("SELECT max(order_ts) FROM orders WHERE delivery_min IS NOT NULL")
    at = (last - pd.Timedelta(days=1)).replace(hour=20, minute=0, second=0)
    rider = one("SELECT rider_id FROM orders WHERE rider_id IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    rest = one("SELECT restaurant_id FROM orders WHERE restaurant_id IS NOT NULL "
               "GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    zone = one("SELECT zone FROM orders GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
    n_fest = conn.execute("SELECT count(*) FROM orders WHERE order_ts >= %s AND order_ts < %s",
                          (settings.festival_start, settings.festival_end)).fetchone()[0]
    if n_fest:
        rng = {"start": settings.festival_start, "end": settings.festival_end}
    else:
        rng = {"start": str((last - pd.Timedelta(days=30)).date()), "end": str(last.date())}
    QUERIES[0]["params"] = {"rider": rider or 0, "at": at}
    QUERIES[1]["params"] = {"rest": rest or 0, "at": at}
    QUERIES[2]["params"] = {"zone": zone, "at": at}
    QUERIES[3]["params"] = rng
    PARTITION_QUERY["params"] = rng
    MIGRATION_QUERY["params"] = {"start": str((last - pd.Timedelta(days=7)).date()), "end": str(last.date())}
    return rng


def collect() -> dict:
    results = []
    with connect() as conn:
        date_range = set_runtime_params(conn)
        queries = QUERIES + ([MIGRATION_QUERY] if _has_promised_column(conn) else [])
        for q in queries:
            # ClientCursor: EXPLAIN cannot take server-side parameters; values are still
            # escaped by the driver, never pasted into the string by hand.
            with psycopg.ClientCursor(conn) as cur:
                cur.execute("BEGIN")
                for idx in ORDER_INDEXES:
                    cur.execute(f"DROP INDEX IF EXISTS {idx}")
                before = _explain(cur, q["sql"], q["params"])
                cur.execute("ROLLBACK")
                after = _explain(cur, q["sql"], q["params"])
            results.append(
                {
                    **{k: q[k] for k in ["id", "name", "index"]},
                    "before_ms": _exec_ms(before),
                    "after_ms": _exec_ms(after),
                    "before_buffers": _buffers(before),
                    "after_buffers": _buffers(after),
                    "before_scan": _top_scan(before),
                    "after_scan": _top_scan(after),
                    "before_plan": before,
                    "after_plan": after,
                }
            )
            last = results[-1]
            log.info("%s %s: %.2f ms -> %.2f ms", q["id"], q["index"], last["before_ms"], last["after_ms"])

    run_sql_file("partitioning.sql")
    with connect() as conn, psycopg.ClientCursor(conn) as cur:
        plan = _explain(cur, PARTITION_QUERY["sql"], PARTITION_QUERY["params"])
        scanned = sorted(set(re.findall(r"on (orders_by_month_\w+)", plan)))
        cur.execute("SELECT count(*) FROM pg_inherits WHERE inhparent = 'orders_by_month'::regclass")
        total = cur.fetchone()[0]
        cur.execute(
            "SELECT relname, pg_relation_size(oid) FROM pg_class WHERE relname = ANY(%(names)s)",
            {"names": ["orders", *ORDER_INDEXES]},
        )
        sizes = {name: int(size) for name, size in cur.fetchall()}
    partition = {**PARTITION_QUERY, "plan": plan, "scanned": scanned, "total_partitions": total,
                 "exec_ms": _exec_ms(plan)}
    log.info("partition pruning: scanned %s of %d partitions", scanned, total)
    return {"indexes": results, "partitioning": partition, "sizes_bytes": sizes, "date_range": date_range}


def write_report(data: dict) -> None:
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    (settings.reports_dir / "query_plans.json").write_text(json.dumps(data, indent=2, default=str))

    lines = [
        "# Query plans (generated)",
        "",
        "Generated by `python -m delivery.cli plans` on the ~500,000-row `orders` table.",
        "Each query ran twice and the second run is shown (warm cache). \"Before\" drops the",
        "indexes inside a transaction that is rolled back. Timings are from one laptop run",
        "and will differ on yours; the plan shape (scan type) is what matters.",
        "",
        "| Query | Index | Before: scan, time, pages read | After: scan, time, pages read |",
        "|---|---|---|---|",
    ]
    for r in data["indexes"]:
        lines.append(
            f"| {r['id']} {r['name']} | `{r['index']}` "
            f"| {r['before_scan']}, {r['before_ms']:.2f} ms, {r['before_buffers']:,} "
            f"| {r['after_scan']}, {r['after_ms']:.2f} ms, {r['after_buffers']:,} |"
        )
    sizes = data["sizes_bytes"]
    lines += ["", "Sizes: " + ", ".join(
        f"`{name}` {size / 1024 / 1024:.1f} MB" if size > 1024 * 1024 else f"`{name}` {size / 1024:.0f} kB"
        for name, size in sorted(sizes.items(), key=lambda kv: -kv[1])
    ) + "."]
    p = data["partitioning"]
    lines += [
        "",
        "## Partition pruning (stretch)",
        "",
        f"Date-range query ({data['date_range']['start']} to {data['date_range']['end']}) on `orders_by_month`:",
        f"scanned **{len(p['scanned'])} of {p['total_partitions']}** partitions "
        f"({', '.join(p['scanned'])}), {p['exec_ms']:.2f} ms.",
        "",
        "<details><summary>Plan</summary>",
        "",
        "```",
        p["plan"],
        "```",
        "</details>",
        "",
        "## Full plans",
    ]
    for r in data["indexes"]:
        lines += [
            "",
            f"### {r['id']} {r['name']}",
            "",
            "```sql",
            " ".join(ALL_QUERIES[r["id"]]["sql"].split()),
            "```",
            "",
            "<details><summary>Before</summary>",
            "",
            "```",
            r["before_plan"],
            "```",
            "</details>",
            "",
            "<details><summary>After</summary>",
            "",
            "```",
            r["after_plan"],
            "```",
            "</details>",
        ]
    (ROOT / "docs" / "query_plans.md").write_text("\n".join(lines) + "\n")


ALL_QUERIES = {q["id"]: q for q in [*QUERIES, MIGRATION_QUERY]}


def main() -> None:
    write_report(collect())


if __name__ == "__main__":
    main()
