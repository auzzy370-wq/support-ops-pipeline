"""Command-line interface: support-pipeline run | summary | quarantine | report"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .pipeline import query, run_pipeline


def cmd_run(args: argparse.Namespace) -> int:
    result = run_pipeline(Path(args.input), Path(args.db))
    print(
        f"Run {result.run_id}: extracted={result.rows_extracted} "
        f"loaded={result.rows_loaded} quarantined={result.rows_quarantined}"
    )
    for s in result.sources:
        print(
            f"  {s.source:<10} extracted={s.rows_extracted:<5} loaded={s.rows_loaded:<5} quarantined={s.rows_quarantined}"
        )
    print(f"Warehouse: {args.db}")
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    df = query(
        Path(args.db),
        """
        SELECT COUNT(*) AS tickets,
               COUNT(*) FILTER (WHERE status IN ('open', 'pending')) AS backlog,
               ROUND(MEDIAN(first_response_minutes), 1) AS median_first_response_min,
               ROUND(MEDIAN(resolution_minutes), 1) AS median_resolution_min,
               ROUND(AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END) * 100, 1)
                   AS resolution_sla_pct,
               ROUND(AVG(csat), 2) AS avg_csat
        FROM fact_tickets
        """,
    )
    print(df.T.to_string(header=False))
    return 0


def cmd_quarantine(args: argparse.Namespace) -> int:
    print(query(Path(args.db), "SELECT * FROM dq_quarantine_summary").to_string(index=False))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from .report import build_report

    out = build_report(Path(args.db), Path(args.out))
    print(f"Report written to {out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true")
    parser = argparse.ArgumentParser(prog="support-pipeline", description=__doc__, parents=[common])
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Extract, transform and load exports into the warehouse", parents=[common])
    p_run.add_argument("--input", default="data/sample", help="Directory containing export files")
    p_run.add_argument("--db", default="warehouse/support.duckdb", help="DuckDB database file")
    p_run.set_defaults(func=cmd_run)

    for name, func, help_ in [
        ("summary", cmd_summary, "Print headline KPIs"),
        ("quarantine", cmd_quarantine, "Show rejected rows by source and reason"),
    ]:
        p = sub.add_parser(name, help=help_, parents=[common])
        p.add_argument("--db", default="warehouse/support.duckdb")
        p.set_defaults(func=func)

    p_report = sub.add_parser("report", help="Build a static HTML analytics report", parents=[common])
    p_report.add_argument("--db", default="warehouse/support.duckdb")
    p_report.add_argument("--out", default="docs/index.html")
    p_report.set_defaults(func=cmd_report)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
