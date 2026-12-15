"""Tests for opt-in RFC 5545 RECURRENCE-ID single-occurrence detached exceptions."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_recurring_stays_blocked_by_default_and_supports_opt_in_detached_exception(
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    chat = "An: Điểm tin đầu ngày chốt dời sang 09:30 nha."

    # 1. Default behavior MUST remain blocked (v1.0 invariant!)
    blocked = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert blocked["outcome"] == "NEEDS_CLARIFICATION"
    assert "RECURRING_UNSUPPORTED" in blocked["clarification_reasons"]

    # 2. Explicit opt-in detach_recurring_occurrence=True produces PROPOSE_UPDATE
    detached_prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
            "target_event_id": blocked["target_event_id"],
            "detach_recurring_occurrence": True,
        },
    ).json()
    assert detached_prop["outcome"] == "PROPOSE_UPDATE"
    assert detached_prop["detach_recurring_occurrence"] is True

    # 3. Apply creates a detached exception while keeping master RRULE 100% untouched
    applied = client.post(
        "/api/proposals/apply", json={"proposal_id": detached_prop["proposal_id"]}
    ).json()
    assert applied["status"] == "APPLIED"
    exc_ev = applied["event"]
    assert exc_ev["is_recurring"] is False
    assert exc_ev["parent_uid"] == "demo-standup-weekly@slotmend.local"
    assert exc_ev["recurrence_id"].startswith("2026-12-16T09:00:00")
    assert exc_ev["start_at"].startswith("2026-12-16T09:30:00")

    events = client.get("/api/events").json()
    master = next(e for e in events if e["uid"] == "demo-standup-weekly@slotmend.local")
    assert master["is_recurring"] is True
    assert master["start_at"].startswith("2026-12-16T09:00:00")
    assert master["version"] == 1  # untouched!

    # 4. Re-applying exact same proposal is idempotent (no second exception created)
    reapplied = client.post(
        "/api/proposals/apply", json={"proposal_id": detached_prop["proposal_id"]}
    ).json()
    assert reapplied["status"] == "ALREADY_APPLIED"
    assert len(client.get("/api/events").json()) == 6

    # 5. Export .ics contains valid RFC 5545 RECURRENCE-ID sharing master UID
    exported = client.get("/api/calendar/export").json()
    assert "RECURRENCE-ID" in exported["ics_content"]
    assert exported["ics_content"].count("UID:demo-standup-weekly@slotmend.local") == 2
