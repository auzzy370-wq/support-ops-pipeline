"""Read-only analytics API over the DuckDB warehouse."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import duckdb
from fastapi import FastAPI, HTTPException, Query

DEFAULT_DB = "warehouse/support.duckdb"

app = FastAPI(
    title="Support Ops Analytics API",
    version="0.1.0",
    description="Read-only KPIs computed from unified support ticket exports.",
)


def db_path() -> Path:
    return Path(os.environ.get("WAREHOUSE_DB", DEFAULT_DB))


def fetch(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    path = db_path()
    if not path.exists():
        raise HTTPException(status_code=503, detail="Warehouse not built. Run `support-pipeline run` first.")
    con = duckdb.connect(str(path), read_only=True)
    try:
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    finally:
        con.close()
    return [_clean(r) for r in rows]


def _clean(row: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in row.items():
        if isinstance(v, float) and math.isnan(v):
            v = None
        elif hasattr(v, "isoformat"):
            v = v.isoformat()
        out[k] = v
    return out


def _filters(source: str | None, days: int | None) -> tuple[str, list[Any]]:
    clauses, params = [], []
    if source:
        clauses.append("source = ?")
        params.append(source)
    if days:
        clauses.append("created_at >= (SELECT MAX(created_at) FROM fact_tickets) - INTERVAL (?) DAY")
        params.append(days)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "warehouse": "present" if db_path().exists() else "missing"}


@app.get("/kpis")
def kpis(
    source: str | None = Query(None, pattern="^(zendesk|freshdesk|intercom)$"),
    days: int | None = Query(None, ge=1, le=365),
) -> dict[str, Any]:
    where, params = _filters(source, days)
    rows = fetch(
        f"""
        SELECT COUNT(*) AS tickets,
               COUNT(*) FILTER (WHERE status IN ('open', 'pending')) AS backlog,
               COUNT(*) FILTER (WHERE status IN ('resolved', 'closed')) AS resolved,
               ROUND(MEDIAN(first_response_minutes), 1) AS median_first_response_minutes,
               ROUND(MEDIAN(resolution_minutes) / 60, 2) AS median_resolution_hours,
               ROUND(AVG(CASE WHEN first_response_sla_met THEN 1.0 WHEN first_response_sla_met IS NULL THEN NULL ELSE 0.0 END), 4)
                   AS first_response_sla_rate,
               ROUND(AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END), 4)
                   AS resolution_sla_rate,
               ROUND(AVG(csat), 2) AS avg_csat,
               COUNT(csat) AS csat_responses
        FROM fact_tickets{where}
        """,
        params,
    )
    return rows[0]


@app.get("/daily")
def daily(source: str | None = Query(None, pattern="^(zendesk|freshdesk|intercom)$")) -> list[dict[str, Any]]:
    where = "WHERE source = ?" if source else ""
    return fetch(
        f"""
        SELECT day,
               SUM(tickets_created) AS tickets_created,
               SUM(tickets_resolved) AS tickets_resolved,
               ROUND(MEDIAN(median_first_response_minutes), 1) AS median_first_response_minutes
        FROM agg_daily {where}
        GROUP BY day ORDER BY day
        """,
        [source] if source else [],
    )


@app.get("/agents")
def agents() -> list[dict[str, Any]]:
    return fetch(
        """
        SELECT agent,
               SUM(tickets) AS tickets,
               SUM(resolved) AS resolved,
               ROUND(MEDIAN(median_resolution_minutes) / 60, 2) AS median_resolution_hours,
               ROUND(SUM(resolution_sla_rate * tickets) / SUM(tickets), 4) AS resolution_sla_rate,
               ROUND(SUM(avg_csat * csat_responses) / NULLIF(SUM(csat_responses), 0), 2) AS avg_csat
        FROM agg_agent_performance
        GROUP BY agent ORDER BY tickets DESC
        """
    )


@app.get("/breakdown")
def breakdown(by: str = Query("category", pattern="^(category|priority|channel|source|team)$")) -> list[dict[str, Any]]:
    return fetch(
        f"""
        SELECT {by} AS {by},
               COUNT(*) AS tickets,
               ROUND(AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END), 4)
                   AS resolution_sla_rate,
               ROUND(MEDIAN(resolution_minutes) / 60, 2) AS median_resolution_hours
        FROM fact_tickets
        GROUP BY 1 ORDER BY tickets DESC
        """
    )


@app.get("/data-quality")
def data_quality() -> dict[str, Any]:
    runs = fetch("SELECT * FROM pipeline_runs ORDER BY started_at DESC LIMIT 10")
    quarantine = fetch("SELECT * FROM dq_quarantine_summary")
    return {"recent_runs": runs, "quarantined_latest_run": quarantine}
