# LEARN — how the Support Ops Pipeline works, in plain English

## The one-sentence pitch
"It's a data pipeline that takes support ticket exports from three different
helpdesk tools, cleans them into one consistent format, checks for bad data,
stores them in an analytics database, and serves support KPIs through an API
and a report."

## The stages (ETL = Extract, Transform, Load)

1. **Extract** (`extract.py`): read each export file — two CSVs and one JSON
   Lines file — into a pandas DataFrame, keeping raw values as text so nothing
   is silently converted.
2. **Transform** (`transform.py`): each source has its own adapter that renames
   columns and translates vocabularies into one **canonical schema**.
   Examples: Zendesk "Solved" → `resolved`; Freshdesk priority `4` → `urgent`;
   Intercom "messenger" → `chat`. Dates are converted to UTC.
3. **Validate**: rules flag bad rows — missing ID, invalid date, negative
   response time, duplicates, etc. Bad rows go to a **quarantine** table with a
   reason, so someone can investigate instead of losing data.
4. **Load** (`load.py`): clean rows are **upserted** into `fact_tickets` in
   DuckDB. Upsert = insert new tickets, update existing ones. That's what makes
   re-running the pipeline safe.
5. **Analytics**: SQL builds summary tables — daily volume, agent performance,
   category/priority breakdowns.
6. **Serve**: a FastAPI API and a static HTML report read those tables.

## Ideas worth explaining

**Canonical schema.** One agreed set of columns and values that every source is
mapped into. Without it you can't compare Zendesk and Intercom numbers.

**Idempotency.** Running the pipeline twice gives the same ticket table. Each
ticket gets a unique `ticket_uid` like `zendesk:50003`, and the load uses
`INSERT ... ON CONFLICT DO UPDATE`.

**Data quality / quarantine.** Instead of deleting bad rows or letting them
pollute the metrics, they're stored with a `reject_reason`. The report shows
how many rows were rejected and why, per run.

**Run tracking.** `pipeline_runs` records each run: when, how many rows in,
loaded, quarantined, success/failure. Useful for monitoring scheduled jobs.

**Why DuckDB?** It's an analytical database that runs inside the Python process
— no server to install — and it's fast for aggregations. It supports SQL
features like `upsert` and window-style filters.

**SQL injection safety.** The `/breakdown?by=` endpoint only accepts a fixed
list of column names (validated by FastAPI), so user input can't become SQL.

## Likely interview questions

**How would you add a fourth source?**
Write one adapter function that maps its columns to the canonical schema, add it
to the `READERS`/`TRANSFORMS` dictionaries, and add tests for its mappings.

**What if a source changes its export format?**
Columns would fail to map, rows would be quarantined as `unknown_status` or
similar, and the run history would show a jump in quarantined rows.

**How would you schedule it?**
Cron, GitHub Actions schedule, or Airflow/Dagster for bigger setups. Each run is
already recorded.

**How is this different from OpsPilot?**
OpsPilot is an application people use day to day (tickets, replies, SLAs in real
time). This is a batch data pipeline that analyzes exports after the fact.

## Demo script (1 minute)
1. Run `support-pipeline run -v` and point at extracted/loaded/quarantined counts per source.
2. Run `support-pipeline quarantine` to show the data-quality reasons.
3. Open the static report: KPIs, daily chart, SLA by priority, agent table.
4. Open `/docs` for the API and call `/kpis?source=zendesk&days=14`.
