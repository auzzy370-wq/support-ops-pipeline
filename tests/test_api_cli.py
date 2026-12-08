from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from support_pipeline.cli import main
from support_pipeline.pipeline import run_pipeline


@pytest.fixture
def client(sample_dir, tmp_path, monkeypatch):
    db = tmp_path / "wh.duckdb"
    run_pipeline(sample_dir, db)
    monkeypatch.setenv("WAREHOUSE_DB", str(db))
    from support_pipeline.api import app

    return TestClient(app), db


def test_kpis_endpoint(client):
    c, _ = client
    r = c.get("/kpis")
    assert r.status_code == 200
    body = r.json()
    assert body["tickets"] == 2000
    assert 0 <= body["resolution_sla_rate"] <= 1


def test_filters_and_validation(client):
    c, _ = client
    all_ = c.get("/kpis").json()["tickets"]
    zd = c.get("/kpis", params={"source": "zendesk"}).json()["tickets"]
    assert 0 < zd < all_
    assert c.get("/kpis", params={"source": "salesforce"}).status_code == 422
    assert c.get("/breakdown", params={"by": "agent; DROP TABLE"}).status_code == 422


def test_daily_agents_quality(client):
    c, _ = client
    assert len(c.get("/daily").json()) > 30
    assert len(c.get("/agents").json()) == 5
    dq = c.get("/data-quality").json()
    assert sum(r["rows"] for r in dq["quarantined_latest_run"]) == 6


def test_cli_run_and_report(sample_dir, tmp_path, capsys):
    db = tmp_path / "wh.duckdb"
    assert main(["run", "--input", str(sample_dir), "--db", str(db)]) == 0
    out = tmp_path / "report" / "index.html"
    assert main(["report", "--db", str(db), "--out", str(out)]) == 0
    html = Path(out).read_text()
    assert "Support Ops Analytics" in html and "<svg" in html
    assert "loaded=2000" in capsys.readouterr().out
