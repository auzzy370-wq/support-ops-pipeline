"""Load stage: write clean tickets, quarantined rows and run metadata into DuckDB,
then build analytics tables with SQL."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

from .schema import SLA_TARGETS

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fact_tickets (
    ticket_uid VARCHAR PRIMARY KEY,
    source VARCHAR NOT NULL,
    source_ticket_id VARCHAR NOT NULL,
    subject VARCHAR,
    status VARCHAR NOT NULL,
    priority VARCHAR NOT NULL,
    category VARCHAR,
    channel VARCHAR,
    agent VARCHAR,
    team VARCHAR,
    created_at TIMESTAMPTZ NOT NULL,
    first_response_minutes DOUBLE,
    resolution_minutes DOUBLE,
    csat DOUBLE,
    first_response_target_minutes INTEGER,
    resolution_target_minutes INTEGER,
    first_response_sla_met BOOLEAN,
    resolution_sla_met BOOLEAN
);

CREATE TABLE IF NOT EXISTS quarantine_rows (
    run_id VARCHAR,
    export_source VARCHAR,
    reject_reason VARCHAR,
    raw_record JSON
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id VARCHAR PRIMARY KEY,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    input_dir VARCHAR,
    rows_extracted INTEGER,
    rows_loaded INTEGER,
    rows_quarantined INTEGER,
    status VARCHAR
);

CREATE TABLE IF NOT EXISTS pipeline_run_sources (
    run_id VARCHAR,
    source VARCHAR,
    rows_extracted INTEGER,
    rows_loaded INTEGER,
    rows_quarantined INTEGER
);
"""

ANALYTICS_SQL = """
CREATE OR REPLACE TABLE agg_daily AS
SELECT
    CAST(created_at AT TIME ZONE 'UTC' AS DATE) AS day,
    source,
    COUNT(*) AS tickets_created,
    COUNT(*) FILTER (WHERE status IN ('resolved', 'closed')) AS tickets_resolved,
    MEDIAN(first_response_minutes) AS median_first_response_minutes,
    MEDIAN(resolution_minutes) AS median_resolution_minutes,
    AVG(CASE WHEN first_response_sla_met THEN 1.0 WHEN first_response_sla_met IS NULL THEN NULL ELSE 0.0 END)
        AS first_response_sla_rate,
    AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END)
        AS resolution_sla_rate
FROM fact_tickets
GROUP BY 1, 2
ORDER BY 1, 2;

CREATE OR REPLACE TABLE agg_agent_performance AS
SELECT
    agent,
    team,
    COUNT(*) AS tickets,
    COUNT(*) FILTER (WHERE status IN ('resolved', 'closed')) AS resolved,
    MEDIAN(first_response_minutes) AS median_first_response_minutes,
    MEDIAN(resolution_minutes) AS median_resolution_minutes,
    AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END)
        AS resolution_sla_rate,
    AVG(csat) AS avg_csat,
    COUNT(csat) AS csat_responses
FROM fact_tickets
WHERE agent IS NOT NULL AND agent <> ''
GROUP BY 1, 2
ORDER BY tickets DESC;

CREATE OR REPLACE TABLE agg_category_priority AS
SELECT
    category,
    priority,
    COUNT(*) AS tickets,
    MEDIAN(resolution_minutes) AS median_resolution_minutes,
    AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END)
        AS resolution_sla_rate
FROM fact_tickets
GROUP BY 1, 2
ORDER BY tickets DESC;

CREATE OR REPLACE VIEW dq_quarantine_summary AS
SELECT export_source AS source, reject_reason, COUNT(*) AS rows
FROM quarantine_rows
WHERE run_id = (SELECT run_id FROM pipeline_runs WHERE status = 'success' ORDER BY started_at DESC LIMIT 1)
GROUP BY 1, 2
ORDER BY 1, 3 DESC;
"""


def connect(db_path: Path | str) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(db_path))
    con.execute(SCHEMA_SQL)
    return con


def add_sla_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["first_response_target_minutes"] = df["priority"].map(lambda p: SLA_TARGETS[p][0])
    df["resolution_target_minutes"] = df["priority"].map(lambda p: SLA_TARGETS[p][1])
    fr = df["first_response_minutes"]
    res = df["resolution_minutes"]
    df["first_response_sla_met"] = (fr <= df["first_response_target_minutes"]).astype("boolean").where(fr.notna())
    df["resolution_sla_met"] = (res <= df["resolution_target_minutes"]).astype("boolean").where(res.notna())
    return df


def load_tickets(con: duckdb.DuckDBPyConnection, clean: pd.DataFrame) -> int:
    """Upsert clean tickets: re-running the pipeline with the same exports is idempotent."""
    enriched = add_sla_columns(clean)
    con.register("incoming", enriched)
    con.execute(
        """
        INSERT INTO fact_tickets BY NAME
        SELECT * FROM incoming
        ON CONFLICT (ticket_uid) DO UPDATE SET
            status = EXCLUDED.status,
            priority = EXCLUDED.priority,
            category = EXCLUDED.category,
            channel = EXCLUDED.channel,
            agent = EXCLUDED.agent,
            team = EXCLUDED.team,
            first_response_minutes = EXCLUDED.first_response_minutes,
            resolution_minutes = EXCLUDED.resolution_minutes,
            csat = EXCLUDED.csat,
            first_response_target_minutes = EXCLUDED.first_response_target_minutes,
            resolution_target_minutes = EXCLUDED.resolution_target_minutes,
            first_response_sla_met = EXCLUDED.first_response_sla_met,
            resolution_sla_met = EXCLUDED.resolution_sla_met
        """
    )
    con.unregister("incoming")
    return len(enriched)


def load_quarantine(con: duckdb.DuckDBPyConnection, run_id: str, rejected: pd.DataFrame) -> int:
    if rejected.empty:
        return 0
    records = rejected.drop(columns=["export_source", "reject_reason"]).astype(str)
    rows = pd.DataFrame(
        {
            "run_id": run_id,
            "export_source": rejected["export_source"].values,
            "reject_reason": rejected["reject_reason"].values,
            "raw_record": records.apply(lambda r: r.to_json(), axis=1).values,
        }
    )
    con.register("q", rows)
    con.execute("INSERT INTO quarantine_rows SELECT * FROM q")
    con.unregister("q")
    return len(rows)


def build_analytics(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(ANALYTICS_SQL)


def record_run(con: duckdb.DuckDBPyConnection, run: dict, sources: list[dict]) -> None:
    con.execute(
        """INSERT OR REPLACE INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            run["run_id"],
            run["started_at"],
            run.get("finished_at", datetime.now(UTC)),
            run["input_dir"],
            run["rows_extracted"],
            run["rows_loaded"],
            run["rows_quarantined"],
            run["status"],
        ],
    )
    for s in sources:
        con.execute(
            "INSERT INTO pipeline_run_sources VALUES (?, ?, ?, ?, ?)",
            [run["run_id"], s["source"], s["rows_extracted"], s["rows_loaded"], s["rows_quarantined"]],
        )
