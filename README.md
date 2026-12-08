# Support Ops Pipeline — ETL + analytics for support ticket exports

[![CI](https://github.com/auzzy370-wq/support-ops-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/auzzy370-wq/support-ops-pipeline/actions/workflows/ci.yml)

A Python ETL pipeline that takes ticket exports from three different support
tools (**Zendesk**, **Freshdesk**, **Intercom** — simulated), cleans and
normalizes them into one canonical schema, loads them into a **DuckDB**
analytics warehouse, quarantines bad rows with a reason, and serves the
results through a read-only **FastAPI** analytics API and a static HTML report.

**Static report:** [`docs/index.html`](docs/index.html) in this repo (open it in a
browser). It is set up to publish to GitHub Pages at
https://auzzy370-wq.github.io/support-ops-pipeline/ once Pages is turned on for
the repo (Settings → Pages → Source: GitHub Actions).

## Why this project
Support and operations teams often work across several tools, each with its own
column names, status words, priority scales and date formats. This pipeline
shows the data-engineering side of that problem: mapping sources to one schema,
validating data quality, making loads idempotent, and turning the result into
KPIs like SLA compliance, backlog and CSAT.

## Pipeline

```mermaid
flowchart LR
  Z["zendesk_export.csv"] --> E[Extract]
  F["freshdesk_export.csv"] --> E
  I["intercom_export.jsonl"] --> E
  E --> T["Transform<br/>map columns + vocabularies<br/>normalize to UTC"]
  T --> V{"Validate"}
  V -- valid --> L["Load: upsert into<br/>fact_tickets (DuckDB)"]
  V -- invalid --> Q["quarantine_rows<br/>+ reject_reason"]
  L --> A["Analytics tables (SQL)<br/>agg_daily · agg_agent_performance<br/>agg_category_priority"]
  A --> API["FastAPI analytics API"]
  A --> R["Static HTML report<br/>(GitHub Pages)"]
```

## Features
- **Three source adapters**, each handling a different format:
  | | Zendesk | Freshdesk | Intercom |
  |---|---|---|---|
  | File | CSV, Title Case headers | CSV, snake_case headers | JSON Lines |
  | Dates | `2026-12-01 10:00:00 UTC` | `12/01/2026 07:00 AM` (Eastern) | Unix epoch seconds |
  | Priority | urgent/high/normal/low | 4/3/2/1 | P1–P4 |
  | Durations | minutes columns | minutes columns | computed from reply/close timestamps |
  | CSAT | Good/Bad | 1–5 | 1–5 |
- **Data-quality checks** that quarantine rows instead of dropping them silently: missing ticket id, invalid created date, unknown status/priority, negative durations, resolved before first response, CSAT out of range, duplicate ticket.
- **Idempotent loads**: re-running with the same exports upserts on `ticket_uid` (`<source>:<id>`), so tickets aren't duplicated.
- **Run history**: every run is recorded with rows extracted / loaded / quarantined per source.
- **SLA flags** per ticket against priority-based targets.
- **Analytics API** with filters by source and time window.
- **Static report** generated from the warehouse (inline SVG charts, no JavaScript).
- **CLI**: `support-pipeline run | summary | quarantine | report`.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# (optional) regenerate the synthetic sample exports
python scripts/generate_sample_data.py

support-pipeline run --input data/sample --db warehouse/support.duckdb -v
support-pipeline summary --db warehouse/support.duckdb
support-pipeline quarantine --db warehouse/support.duckdb
support-pipeline report --db warehouse/support.duckdb --out docs/index.html

# Analytics API
WAREHOUSE_DB=warehouse/support.duckdb uvicorn support_pipeline.api:app --reload
```

Example output:

```
INFO zendesk: extracted=904 loaded=900 quarantined=4
INFO freshdesk: extracted=602 loaded=600 quarantined=2
INFO intercom: extracted=500 loaded=500 quarantined=0
Run 20261208T224707Z-a0a580: extracted=2006 loaded=2000 quarantined=6
```

## API

| Endpoint | Description |
|---|---|
| `GET /health` | Service and warehouse status |
| `GET /kpis?source=&days=` | Tickets, backlog, resolved, median first response / resolution, SLA rates, CSAT |
| `GET /daily?source=` | Tickets created/resolved per day |
| `GET /agents` | Per-agent volume, resolution SLA rate, CSAT |
| `GET /breakdown?by=category\|priority\|channel\|source\|team` | Grouped ticket counts and SLA |
| `GET /data-quality` | Recent runs and quarantined rows by reason |

Interactive docs at `/docs` when the API is running.

## Docker

```bash
docker build -t support-ops-pipeline .
docker run -p 8000:8000 support-ops-pipeline
```

## Tests

```bash
pytest -q
ruff check .
```

12 tests cover source mappings, each validation rule, full pipeline runs,
idempotent re-runs, SLA flag correctness, API filters/validation, and the CLI.

## Assumptions
- Freshdesk exports local US Eastern timestamps without an offset; the pipeline assumes standard time (UTC−5). A production version would use the account's configured time zone and handle daylight saving.
- SLA targets are the same as in my OpsPilot project: urgent 15 min / 4 h, high 1 h / 8 h, medium 4 h / 24 h, low 8 h / 72 h (first response / resolution).
- All sample data is synthetic and generated by `scripts/generate_sample_data.py`.

## Documentation
- [LEARN.md](LEARN.md) — plain-English walkthrough for interviews.
