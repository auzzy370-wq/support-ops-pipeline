import pandas as pd

from support_pipeline.transform import (
    transform_freshdesk,
    transform_intercom,
    transform_zendesk,
    validate,
)


def test_zendesk_maps_vocab_and_csat():
    raw = pd.DataFrame(
        {
            "Ticket ID": ["1", "2"],
            "Subject": ["a", "b"],
            "Ticket status": ["Solved", "Pending"],
            "Priority": ["normal", "urgent"],
            "Ticket type": ["Billing", "Technical"],
            "Via": ["Web form", "Email"],
            "Assignee name": ["A", "B"],
            "Group": ["Tier 1", "Tier 2"],
            "Created at": ["2026-12-01 10:00:00 UTC", "2026-12-01 11:00:00 UTC"],
            "First reply time (min)": ["30", "5"],
            "Full resolution time (min)": ["120", ""],
            "Satisfaction": ["Good", ""],
        }
    )
    out = transform_zendesk(raw)
    assert list(out["status"]) == ["resolved", "pending"]
    assert list(out["priority"]) == ["medium", "urgent"]
    assert list(out["channel"]) == ["web", "email"]
    assert out["csat"].tolist()[0] == 5
    assert pd.isna(out["resolution_minutes"].tolist()[1])


def test_freshdesk_priority_scale_and_timezone():
    raw = pd.DataFrame(
        {
            "ticket_id": ["FD-1"],
            "subject": ["x"],
            "status": ["Waiting on Customer"],
            "priority": ["4"],
            "type": ["Account"],
            "source": ["Portal"],
            "agent": ["A"],
            "group": ["Tier 1"],
            "created_time": ["12/01/2026 07:00 AM"],  # Eastern -> 12:00 UTC
            "first_response_mins": ["10"],
            "resolution_mins": [""],
            "csat_score": ["4"],
        }
    )
    out = transform_freshdesk(raw)
    assert out["priority"].iloc[0] == "urgent"
    assert out["status"].iloc[0] == "pending"
    assert out["created_at"].iloc[0] == pd.Timestamp("2026-12-01 12:00", tz="UTC")


def test_intercom_computes_durations_from_timestamps():
    created = 1_780_000_000
    raw = pd.DataFrame(
        {
            "conversation_id": ["ic_1"],
            "title": ["t"],
            "state": ["closed"],
            "priority": ["P2"],
            "topic": ["Billing"],
            "channel": ["messenger"],
            "teammate": ["A"],
            "team": ["Tier 2"],
            "created_at": [created],
            "first_admin_reply_at": [created + 600],
            "closed_at": [created + 7200],
            "rating": [5],
        }
    )
    out = transform_intercom(raw)
    assert out["first_response_minutes"].iloc[0] == 10
    assert out["resolution_minutes"].iloc[0] == 120
    assert out["priority"].iloc[0] == "high"
    assert out["channel"].iloc[0] == "chat"


def _canonical(**overrides):
    base = {
        "source": "zendesk",
        "source_ticket_id": "1",
        "created_at": pd.Timestamp("2026-12-01", tz="UTC"),
        "status": "open",
        "priority": "low",
        "first_response_minutes": 10.0,
        "resolution_minutes": 60.0,
        "csat": 5.0,
    }
    base.update(overrides)
    return pd.DataFrame([base])


def test_validate_flags_each_problem():
    df = pd.concat(
        [
            _canonical(),
            _canonical(source_ticket_id=None),
            _canonical(source_ticket_id="2", created_at=pd.NaT),
            _canonical(source_ticket_id="3", first_response_minutes=-1.0),
            _canonical(source_ticket_id="4", first_response_minutes=90.0, resolution_minutes=30.0),
            _canonical(source_ticket_id="5", csat=9.0),
            _canonical(source_ticket_id="1"),  # duplicate of first
        ],
        ignore_index=True,
    )
    reasons = validate(df).tolist()
    assert reasons == [
        None,
        "missing_ticket_id",
        "invalid_created_at",
        "negative_first_response",
        "resolved_before_first_response",
        "csat_out_of_range",
        "duplicate_ticket",
    ]
