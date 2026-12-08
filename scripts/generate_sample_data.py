"""Generate synthetic but realistic ticket exports from three support tools.

Each source uses its own column names, date formats, status vocabulary and
priority scale, which is exactly the mess a real ETL pipeline has to clean up.
A few deliberately bad rows (duplicates, missing ids, invalid dates, negative
durations) are injected so the data-quality checks have something to catch.

Usage: python scripts/generate_sample_data.py [--out data/sample] [--seed 7]
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

AGENTS = ["Ava Agent", "Leo Agent", "Adam Admin", "Mia Support", "Noah Support"]
TEAMS = ["Tier 1", "Tier 2", "Billing"]
SUBJECTS = [
    ("Billing", "Charged twice for subscription"),
    ("Billing", "Invoice shows wrong company name"),
    ("Technical", "Dashboard loads slowly"),
    ("Technical", "Webhook deliveries failing"),
    ("Technical", "Production API returning 500 errors"),
    ("Account", "Can't log in after password reset"),
    ("Account", "Enable SSO for our team"),
    ("Feature request", "CSV export for weekly review"),
    ("Other", "Question about data retention"),
]
END = datetime(2026, 12, 7, 23, 0, tzinfo=UTC)
DAYS = 60


def rand_created(rng: random.Random) -> datetime:
    # Slight upward trend + weekday pattern.
    day = rng.choices(range(DAYS), weights=[1 + i / DAYS for i in range(DAYS)])[0]
    dt = END - timedelta(days=DAYS - 1 - day)
    if dt.weekday() >= 5 and rng.random() < 0.6:  # fewer weekend tickets
        dt -= timedelta(days=2)
    return dt.replace(hour=rng.randint(0, 23), minute=rng.randint(0, 59), second=rng.randint(0, 59))


def durations(rng: random.Random, priority_rank: int) -> tuple[int, int, bool]:
    """Return (first_response_minutes, resolution_minutes, resolved)."""
    # Tuned so roughly 75-85% of tickets meet their SLA target (see schema.SLA_TARGETS).
    base = {1: 8, 2: 35, 3: 120, 4: 240}[priority_rank]
    fr = max(1, int(rng.lognormvariate(0, 0.8) * base))
    res = fr + max(5, int(rng.lognormvariate(0, 0.9) * base * 5))
    resolved = rng.random() < 0.85
    return fr, res, resolved


def zendesk_rows(rng: random.Random, n: int) -> list[dict]:
    rows = []
    for i in range(n):
        created = rand_created(rng)
        category, subject = rng.choice(SUBJECTS)
        prio = rng.choices(["urgent", "high", "normal", "low"], weights=[1, 2, 5, 2])[0]
        rank = {"urgent": 1, "high": 2, "normal": 3, "low": 4}[prio]
        fr, res, resolved = durations(rng, rank)
        rows.append(
            {
                "Ticket ID": 50000 + i,
                "Subject": subject,
                "Ticket status": "Solved" if resolved else rng.choice(["Open", "Pending"]),
                "Priority": prio,
                "Ticket type": category,
                "Via": rng.choice(["Email", "Web form", "Chat"]),
                "Assignee name": rng.choice(AGENTS),
                "Group": rng.choice(TEAMS),
                "Created at": created.strftime("%Y-%m-%d %H:%M:%S UTC"),
                "First reply time (min)": fr,
                "Full resolution time (min)": res if resolved else "",
                "Satisfaction": rng.choices(["Good", "Bad", ""], weights=[6, 1, 3])[0],
            }
        )
    # Data problems: duplicate export rows, a missing id, an invalid date.
    rows.append(dict(rows[3]))
    rows.append(dict(rows[10]))
    bad = dict(rows[7], **{"Ticket ID": "", "Subject": "Missing id row"})
    rows.append(bad)
    bad2 = dict(rows[8], **{"Ticket ID": 59999, "Created at": "not a date"})
    rows.append(bad2)
    return rows


def freshdesk_rows(rng: random.Random, n: int) -> list[dict]:
    rows = []
    for i in range(n):
        created = rand_created(rng)
        category, subject = rng.choice(SUBJECTS)
        prio = rng.choices([1, 2, 3, 4], weights=[1, 2, 5, 2])[0]  # 1=Low .. 4=Urgent
        rank = 5 - prio
        fr, res, resolved = durations(rng, rank)
        created_local = created - timedelta(hours=5)  # exported in US Eastern (no DST handling)
        rows.append(
            {
                "ticket_id": f"FD-{70000 + i}",
                "subject": subject,
                "status": "Resolved" if resolved else rng.choice(["Open", "Pending", "Waiting on Customer"]),
                "priority": prio,
                "type": category,
                "source": rng.choice(["Email", "Portal", "Phone", "Chat"]),
                "agent": rng.choice(AGENTS),
                "group": rng.choice(TEAMS),
                "created_time": created_local.strftime("%m/%d/%Y %I:%M %p"),
                "first_response_mins": fr,
                "resolution_mins": res if resolved else "",
                "csat_score": rng.choices([5, 4, 3, 2, 1, ""], weights=[5, 4, 2, 1, 1, 5])[0],
            }
        )
    # Data problems: negative response time, duplicate id.
    rows.append(dict(rows[5], **{"ticket_id": "FD-79998", "first_response_mins": -12}))
    rows.append(dict(rows[6]))
    return rows


def intercom_rows(rng: random.Random, n: int) -> list[dict]:
    rows = []
    for i in range(n):
        created = rand_created(rng)
        category, subject = rng.choice(SUBJECTS)
        prio = rng.choices(["P1", "P2", "P3", "P4"], weights=[1, 2, 5, 2])[0]
        fr, res, resolved = durations(rng, int(prio[1]))
        rows.append(
            {
                "conversation_id": f"ic_{90000 + i}",
                "title": subject,
                "state": "closed" if resolved else "open",
                "priority": prio,
                "topic": category,
                "channel": rng.choice(["messenger", "email"]),
                "teammate": rng.choice(AGENTS),
                "team": rng.choice(TEAMS),
                "created_at": int(created.timestamp()),
                "first_admin_reply_at": int((created + timedelta(minutes=fr)).timestamp()),
                "closed_at": int((created + timedelta(minutes=res)).timestamp()) if resolved else None,
                "rating": rng.choices([5, 4, 3, 2, 1, None], weights=[5, 4, 2, 1, 1, 5])[0],
            }
        )
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/sample")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    write_csv(out / "zendesk_export.csv", zendesk_rows(rng, 900))
    write_csv(out / "freshdesk_export.csv", freshdesk_rows(rng, 600))
    with (out / "intercom_export.jsonl").open("w") as f:
        for row in intercom_rows(rng, 500):
            f.write(json.dumps(row) + "\n")
    print(f"Wrote sample exports to {out}")


if __name__ == "__main__":
    main()
