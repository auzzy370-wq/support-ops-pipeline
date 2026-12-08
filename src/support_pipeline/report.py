"""Build a static HTML analytics report (no JavaScript, no external assets) for GitHub Pages."""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from pathlib import Path

import duckdb
import pandas as pd

CSS = """
body{margin:0;font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;background:#f8fafc;color:#0f172a}
.wrap{max-width:1120px;margin:0 auto;padding:28px 20px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:15px;margin:0 0 12px;color:#334155}
.sub{color:#64748b;font-size:14px;margin:0 0 20px}
.stats{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin-bottom:16px}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:16px;box-shadow:0 1px 2px rgba(0,0,0,.04)}
.k{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#64748b}
.v{font-size:24px;font-weight:600;margin-top:6px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px}
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;font-size:11px;text-transform:uppercase;color:#64748b;padding:6px 8px;background:#f8fafc}
td{padding:6px 8px;border-top:1px solid #f1f5f9}
.legend{font-size:12px;color:#475569;text-align:center}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 4px 0 12px}
footer{color:#64748b;font-size:12px;margin-top:24px}
@media(max-width:800px){.stats{grid-template-columns:repeat(2,1fr)}.grid2{grid-template-columns:1fr}}
"""


def _line_chart(df: pd.DataFrame, x: str, series: list[tuple[str, str]]) -> str:
    W, H, pl, pr, pt, pb = 520, 240, 36, 10, 10, 34
    n = len(df)
    top = max(1, max(df[s].max() for s, _ in series))
    top = int(-(-top // 4) * 4)

    def px(i: int) -> float:
        return pl + (i * (W - pl - pr) / max(1, n - 1))

    def py(v: float) -> float:
        return pt + (1 - v / top) * (H - pt - pb)

    parts = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img">']
    for i in range(5):
        v = top * i / 4
        parts.append(
            f'<line x1="{pl}" x2="{W - pr}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke="#e2e8f0" stroke-dasharray="3 3"/>'
        )
        parts.append(
            f'<text x="{pl - 6}" y="{py(v) + 4:.1f}" font-size="11" text-anchor="end" fill="#64748b">{v:.0f}</text>'
        )
    step = max(1, n // 8)
    for i, label in enumerate(df[x]):
        if i % step == 0:
            parts.append(
                f'<text x="{px(i):.1f}" y="{H - 14}" font-size="10" text-anchor="middle" fill="#64748b">{escape(str(label)[5:])}</text>'
            )
    for s, color in series:
        pts = " ".join(f"{'M' if i == 0 else 'L'}{px(i):.1f},{py(v):.1f}" for i, v in enumerate(df[s]))
        parts.append(f'<path d="{pts}" fill="none" stroke="{color}" stroke-width="2"/>')
    parts.append("</svg>")
    legend = "".join(f'<i style="background:{c}"></i>{escape(s.replace("_", " "))}' for s, c in series)
    return "".join(parts) + f'<div class="legend">{legend}</div>'


def _bar_chart(df: pd.DataFrame, label: str, value: str, color: str = "#4f46e5", pct: bool = False) -> str:
    W, H, pl, pr, pt, pb = 520, 240, 36, 10, 10, 40
    n = len(df)
    top = max(1e-9, float(df[value].max()))
    top = 1.0 if pct else float(int(-(-top // 4) * 4))
    bw = (W - pl - pr) / max(1, n)
    parts = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img">']
    for i in range(5):
        v = top * i / 4
        y = pt + (1 - v / top) * (H - pt - pb)
        parts.append(
            f'<line x1="{pl}" x2="{W - pr}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e2e8f0" stroke-dasharray="3 3"/>'
        )
        txt = f"{v * 100:.0f}%" if pct else f"{v:.0f}"
        parts.append(f'<text x="{pl - 6}" y="{y + 4:.1f}" font-size="11" text-anchor="end" fill="#64748b">{txt}</text>')
    for i, row in enumerate(df.itertuples()):
        v = float(getattr(row, value) or 0)
        y = pt + (1 - v / top) * (H - pt - pb)
        x = pl + i * bw + bw * 0.18
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw * 0.64:.1f}" height="{pt + (H - pt - pb) - y:.1f}" rx="4" fill="{color}"/>'
        )
        parts.append(
            f'<text x="{x + bw * 0.32:.1f}" y="{H - 18}" font-size="11" text-anchor="middle" fill="#64748b">{escape(str(getattr(row, label)))}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _table(df: pd.DataFrame) -> str:
    head = "".join(f"<th>{escape(str(c).replace('_', ' '))}</th>" for c in df.columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape('' if pd.isna(v) else str(v))}</td>" for v in row) + "</tr>"
        for row in df.itertuples(index=False)
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _pct(v) -> str:
    return "—" if v is None or pd.isna(v) else f"{v * 100:.1f}%"


def build_report(db_path: Path, out_path: Path) -> Path:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        k = (
            con.execute(
                """
            SELECT COUNT(*) tickets,
                   COUNT(*) FILTER (WHERE status IN ('open','pending')) backlog,
                   MEDIAN(first_response_minutes) mfr,
                   MEDIAN(resolution_minutes)/60 mres,
                   AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END) rsla,
                   AVG(csat) csat
            FROM fact_tickets"""
            )
            .df()
            .iloc[0]
        )
        daily = con.execute(
            """SELECT CAST(day AS VARCHAR) AS day, SUM(tickets_created) AS created, SUM(tickets_resolved) AS resolved
               FROM agg_daily GROUP BY day ORDER BY day"""
        ).df()
        by_priority = con.execute(
            """SELECT priority, COUNT(*) tickets,
                      AVG(CASE WHEN first_response_sla_met THEN 1.0 WHEN first_response_sla_met IS NULL THEN NULL ELSE 0.0 END) fr_sla,
                      AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END) res_sla
               FROM fact_tickets GROUP BY 1
               ORDER BY CASE priority WHEN 'urgent' THEN 1 WHEN 'high' THEN 2 WHEN 'medium' THEN 3 ELSE 4 END"""
        ).df()
        agents = con.execute(
            """SELECT agent, SUM(tickets) tickets, SUM(resolved) resolved,
                      ROUND(MEDIAN(median_first_response_minutes),0) median_first_response_min,
                      ROUND(SUM(resolution_sla_rate*tickets)/SUM(tickets)*100,1) AS resolution_sla_pct,
                      ROUND(SUM(avg_csat*csat_responses)/NULLIF(SUM(csat_responses),0),2) avg_csat
               FROM agg_agent_performance GROUP BY agent ORDER BY tickets DESC"""
        ).df()
        by_source = con.execute(
            """SELECT source, COUNT(*) tickets,
                      ROUND(AVG(CASE WHEN resolution_sla_met THEN 1.0 WHEN resolution_sla_met IS NULL THEN NULL ELSE 0.0 END)*100,1) resolution_sla_pct
               FROM fact_tickets GROUP BY 1 ORDER BY tickets DESC"""
        ).df()
        dq = con.execute("SELECT * FROM dq_quarantine_summary").df()
        runs = con.execute(
            "SELECT run_id, strftime(started_at AT TIME ZONE 'UTC', '%Y-%m-%d %H:%M') AS started_utc, rows_extracted, rows_loaded, rows_quarantined, status FROM pipeline_runs ORDER BY started_at DESC LIMIT 5"
        ).df()
    finally:
        con.close()

    stats = [
        ("Tickets", f"{int(k.tickets):,}"),
        ("Backlog", f"{int(k.backlog):,}"),
        ("Median first response", f"{k.mfr:.0f} min"),
        ("Median resolution", f"{k.mres:.1f} h"),
        ("Resolution SLA met", _pct(k.rsla)),
        ("Avg CSAT", f"{k.csat:.2f} / 5"),
    ]
    stat_html = "".join(
        f'<div class="card"><div class="k">{escape(a)}</div><div class="v">{escape(b)}</div></div>' for a, b in stats
    )

    pr = by_priority.copy()
    pr["first_response_sla"] = pr["fr_sla"].map(_pct)
    pr["resolution_sla"] = pr["res_sla"].map(_pct)
    pr_chart = pr[["priority", "res_sla"]]

    for df in (agents, by_source, dq, runs):
        for col in (
            "tickets",
            "resolved",
            "rows",
            "median_first_response_min",
            "rows_extracted",
            "rows_loaded",
            "rows_quarantined",
        ):
            if col in df.columns:
                df[col] = df[col].astype("Int64")

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Support Ops Analytics</title><style>{CSS}</style></head>
<body><div class="wrap">
<h1>Support Ops Analytics</h1>
<p class="sub">Unified view of ticket exports from three support tools (Zendesk, Freshdesk, Intercom) · synthetic sample data ·
<a href="https://github.com/auzzy370-wq/support-ops-pipeline">source on GitHub</a></p>
<div class="stats">{stat_html}</div>
<div class="grid2">
  <div class="card"><h2>Tickets created vs resolved per day</h2>{_line_chart(daily, "day", [("created", "#4f46e5"), ("resolved", "#10b981")])}</div>
  <div class="card"><h2>Resolution SLA met by priority</h2>{_bar_chart(pr_chart, "priority", "res_sla", "#0ea5e9", pct=True)}</div>
</div>
<div class="grid2">
  <div class="card"><h2>SLA by priority</h2>{_table(pr[["priority", "tickets", "first_response_sla", "resolution_sla"]])}</div>
  <div class="card"><h2>Volume by source system</h2>{_table(by_source)}</div>
</div>
<div class="card" style="margin-bottom:16px"><h2>Agent performance</h2>{_table(agents)}</div>
<div class="grid2">
  <div class="card"><h2>Data quality: quarantined rows (latest run)</h2>{_table(dq)}</div>
  <div class="card"><h2>Recent pipeline runs</h2>{_table(runs)}</div>
</div>
<footer>Generated {datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")} by support-pipeline.</footer>
</div></body></html>"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html)
    return out_path
