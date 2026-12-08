"""Transform stage: map each source's columns and vocabularies to the canonical schema.

Invalid rows are not silently dropped: they are returned in a separate
"rejected" frame with a reason, which is loaded into a quarantine table.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from .schema import CANONICAL_COLUMNS

# Freshdesk exports local US Eastern timestamps with no offset. We assume
# standard time (UTC-5); see README "Assumptions".
FRESHDESK_UTC_OFFSET_HOURS = 5


@dataclass
class TransformResult:
    clean: pd.DataFrame
    rejected: pd.DataFrame  # original columns + "reject_reason"


def _blank_to_none(s: pd.Series) -> pd.Series:
    return s.replace({"": None, "nan": None})


def _to_number(s: pd.Series) -> pd.Series:
    return pd.to_numeric(_blank_to_none(s), errors="coerce")


def transform_zendesk(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["source"] = "zendesk"
    out["source_ticket_id"] = _blank_to_none(df["Ticket ID"].astype(str).str.strip())
    out["subject"] = df["Subject"]
    out["status"] = (
        df["Ticket status"]
        .str.strip()
        .str.lower()
        .map({"open": "open", "pending": "pending", "solved": "resolved", "closed": "closed"})
    )
    out["priority"] = (
        df["Priority"]
        .str.strip()
        .str.lower()
        .map({"urgent": "urgent", "high": "high", "normal": "medium", "low": "low"})
    )
    out["category"] = df["Ticket type"]
    out["channel"] = (
        df["Via"].str.strip().str.lower().map({"email": "email", "web form": "web", "chat": "chat", "phone": "phone"})
    )
    out["agent"] = df["Assignee name"]
    out["team"] = df["Group"]
    out["created_at"] = pd.to_datetime(df["Created at"].str.replace(" UTC", "", regex=False), errors="coerce", utc=True)
    out["first_response_minutes"] = _to_number(df["First reply time (min)"])
    out["resolution_minutes"] = _to_number(df["Full resolution time (min)"])
    out["csat"] = _blank_to_none(df["Satisfaction"]).map({"Good": 5, "Bad": 1})
    return out


def transform_freshdesk(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["source"] = "freshdesk"
    out["source_ticket_id"] = _blank_to_none(df["ticket_id"].astype(str).str.strip())
    out["subject"] = df["subject"]
    out["status"] = (
        df["status"]
        .str.strip()
        .str.lower()
        .map(
            {
                "open": "open",
                "pending": "pending",
                "waiting on customer": "pending",
                "resolved": "resolved",
                "closed": "closed",
            }
        )
    )
    out["priority"] = (
        df["priority"].astype(str).str.strip().map({"4": "urgent", "3": "high", "2": "medium", "1": "low"})
    )
    out["category"] = df["type"]
    out["channel"] = (
        df["source"].str.strip().str.lower().map({"email": "email", "portal": "web", "phone": "phone", "chat": "chat"})
    )
    out["agent"] = df["agent"]
    out["team"] = df["group"]
    local = pd.to_datetime(df["created_time"], format="%m/%d/%Y %I:%M %p", errors="coerce")
    out["created_at"] = (local + pd.Timedelta(hours=FRESHDESK_UTC_OFFSET_HOURS)).dt.tz_localize("UTC")
    out["first_response_minutes"] = _to_number(df["first_response_mins"])
    out["resolution_minutes"] = _to_number(df["resolution_mins"])
    out["csat"] = _to_number(df["csat_score"])
    return out


def transform_intercom(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    get = lambda col: df[col] if col in df.columns else pd.Series([None] * len(df), index=df.index)  # noqa: E731
    out["source"] = "intercom"
    out["source_ticket_id"] = _blank_to_none(get("conversation_id").astype(str).str.strip())
    out["subject"] = get("title")
    out["status"] = (
        get("state").astype(str).str.strip().str.lower().map({"open": "open", "snoozed": "pending", "closed": "closed"})
    )
    out["priority"] = (
        get("priority")
        .astype(str)
        .str.strip()
        .str.upper()
        .map({"P1": "urgent", "P2": "high", "P3": "medium", "P4": "low"})
    )
    out["category"] = get("topic")
    out["channel"] = get("channel").astype(str).str.strip().str.lower().map({"messenger": "chat", "email": "email"})
    out["agent"] = get("teammate")
    out["team"] = get("team")
    created = pd.to_datetime(_to_number(get("created_at")), unit="s", errors="coerce", utc=True)
    reply = pd.to_datetime(_to_number(get("first_admin_reply_at")), unit="s", errors="coerce", utc=True)
    closed = pd.to_datetime(_to_number(get("closed_at")), unit="s", errors="coerce", utc=True)
    out["created_at"] = created
    out["first_response_minutes"] = (reply - created).dt.total_seconds() / 60
    out["resolution_minutes"] = (closed - created).dt.total_seconds() / 60
    out["csat"] = _to_number(get("rating"))
    return out


TRANSFORMS: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {
    "zendesk": transform_zendesk,
    "freshdesk": transform_freshdesk,
    "intercom": transform_intercom,
}


def validate(canonical: pd.DataFrame) -> pd.Series:
    """Return a reject reason per row (None if the row is valid)."""
    reasons = pd.Series([None] * len(canonical), index=canonical.index, dtype=object)

    def flag(mask: pd.Series, reason: str) -> None:
        reasons[mask & reasons.isna()] = reason

    flag(canonical["source_ticket_id"].isna(), "missing_ticket_id")
    flag(canonical["created_at"].isna(), "invalid_created_at")
    flag(canonical["status"].isna(), "unknown_status")
    flag(canonical["priority"].isna(), "unknown_priority")
    flag(canonical["first_response_minutes"] < 0, "negative_first_response")
    flag(canonical["resolution_minutes"] < 0, "negative_resolution")
    flag(
        canonical["resolution_minutes"].notna()
        & canonical["first_response_minutes"].notna()
        & (canonical["resolution_minutes"] < canonical["first_response_minutes"]),
        "resolved_before_first_response",
    )
    flag(canonical["csat"].notna() & ~canonical["csat"].between(1, 5), "csat_out_of_range")
    # Duplicates: keep the first occurrence of each source ticket id.
    dup = canonical["source_ticket_id"].notna() & canonical.duplicated(
        subset=["source", "source_ticket_id"], keep="first"
    )
    flag(dup, "duplicate_ticket")
    return reasons


def transform_batch(source: str, raw: pd.DataFrame) -> TransformResult:
    canonical = TRANSFORMS[source](raw)
    canonical["ticket_uid"] = canonical["source"] + ":" + canonical["source_ticket_id"].astype(str)
    canonical = canonical[CANONICAL_COLUMNS]
    reasons = validate(canonical)
    rejected_mask = reasons.notna()

    rejected = raw[rejected_mask].copy()
    rejected.insert(0, "export_source", source)
    rejected["reject_reason"] = reasons[rejected_mask]
    return TransformResult(clean=canonical[~rejected_mask].reset_index(drop=True), rejected=rejected)
