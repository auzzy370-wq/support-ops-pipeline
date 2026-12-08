"""Orchestrates extract -> transform -> load -> analytics and records each run."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from .extract import extract_all
from .load import build_analytics, connect, load_quarantine, load_tickets, record_run
from .transform import transform_batch

log = logging.getLogger("support_pipeline")


@dataclass
class SourceStats:
    source: str
    rows_extracted: int = 0
    rows_loaded: int = 0
    rows_quarantined: int = 0


@dataclass
class RunResult:
    run_id: str
    db_path: Path
    sources: list[SourceStats] = field(default_factory=list)

    @property
    def rows_extracted(self) -> int:
        return sum(s.rows_extracted for s in self.sources)

    @property
    def rows_loaded(self) -> int:
        return sum(s.rows_loaded for s in self.sources)

    @property
    def rows_quarantined(self) -> int:
        return sum(s.rows_quarantined for s in self.sources)


def run_pipeline(input_dir: Path, db_path: Path) -> RunResult:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    started = datetime.now(UTC)
    result = RunResult(run_id=run_id, db_path=db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = connect(db_path)
    status = "success"
    try:
        for batch in extract_all(input_dir):
            transformed = transform_batch(batch.source, batch.frame)
            loaded = load_tickets(con, transformed.clean)
            quarantined = load_quarantine(con, run_id, transformed.rejected)
            stats = SourceStats(batch.source, batch.row_count, loaded, quarantined)
            result.sources.append(stats)
            log.info(
                "%s: extracted=%d loaded=%d quarantined=%d",
                batch.source,
                stats.rows_extracted,
                stats.rows_loaded,
                stats.rows_quarantined,
            )
        build_analytics(con)
    except Exception:
        status = "failed"
        raise
    finally:
        record_run(
            con,
            {
                "run_id": run_id,
                "started_at": started,
                "input_dir": str(input_dir),
                "rows_extracted": result.rows_extracted,
                "rows_loaded": result.rows_loaded,
                "rows_quarantined": result.rows_quarantined,
                "status": status,
            },
            [s.__dict__ for s in result.sources],
        )
        con.close()
    return result


def query(db_path: Path, sql: str, params: list | None = None) -> pd.DataFrame:
    import duckdb

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(sql, params or []).df()
    finally:
        con.close()
