"""Canonical schema shared by every pipeline stage."""

from __future__ import annotations

CANONICAL_COLUMNS = [
    "ticket_uid",  # "<source>:<source ticket id>" — unique across sources
    "source",
    "source_ticket_id",
    "subject",
    "status",  # open | pending | resolved | closed
    "priority",  # urgent | high | medium | low
    "category",
    "channel",  # email | chat | phone | web
    "agent",
    "team",
    "created_at",  # UTC
    "first_response_minutes",
    "resolution_minutes",
    "csat",  # 1..5 or null
]

STATUSES = ["open", "pending", "resolved", "closed"]
PRIORITIES = ["urgent", "high", "medium", "low"]

# SLA targets (minutes) by canonical priority: (first response, resolution)
SLA_TARGETS = {
    "urgent": (15, 4 * 60),
    "high": (60, 8 * 60),
    "medium": (4 * 60, 24 * 60),
    "low": (8 * 60, 72 * 60),
}
