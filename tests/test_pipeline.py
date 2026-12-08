from pathlib import Path

import duckdb
import pytest

from support_pipeline.pipeline import run_pipeline


def counts(db: Path) -> dict:
    con = duckdb.connect(str(db), read_only=True)
    try:
        return {
            "tickets": con.execute("SELECT COUNT(*) FROM fact_tickets").fetchone()[0],
            "quarantine": con.execute("SELECT COUNT(*) FROM quarantine_rows").fetchone()[0],
            "runs": con.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0],
            "daily": con.execute("SELECT COUNT(*) FROM agg_daily").fetchone()[0],
        }
    finally:
        con.close()


def test_full_run_loads_clean_rows_and_quarantines_bad_ones(sample_dir, tmp_path):
    db = tmp_path / "wh.duckdb"
    result = run_pipeline(sample_dir, db)
    assert result.rows_extracted == 2006
    assert result.rows_loaded == 2000
    assert result.rows_quarantined == 6
    c = counts(db)
    assert c["tickets"] == 2000
    assert c["daily"] > 0


def test_reruns_are_idempotent_for_tickets(sample_dir, tmp_path):
    db = tmp_path / "wh.duckdb"
    run_pipeline(sample_dir, db)
    run_pipeline(sample_dir, db)
    c = counts(db)
    assert c["tickets"] == 2000  # upsert, no duplicates
    assert c["runs"] == 2  # but each run is recorded


def test_sla_flags_are_computed(sample_dir, tmp_path):
    db = tmp_path / "wh.duckdb"
    run_pipeline(sample_dir, db)
    con = duckdb.connect(str(db), read_only=True)
    row = con.execute(
        """SELECT COUNT(*) FROM fact_tickets
           WHERE first_response_minutes IS NOT NULL
             AND first_response_sla_met <> (first_response_minutes <= first_response_target_minutes)"""
    ).fetchone()
    con.close()
    assert row[0] == 0


def test_missing_input_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        run_pipeline(tmp_path / "nope", tmp_path / "wh.duckdb")
