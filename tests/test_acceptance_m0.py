"""M0 failing-first acceptance test:
import calendar -> understand chat -> approve -> update exactly one event -> paste again -> still one event.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from slotmend.api.app import create_app

SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//SlotMend Test//EN
BEGIN:VEVENT
UID:m0-dinner-001@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000
DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000
SUMMARY:Ăn tối nhóm sản phẩm
LOCATION:Quán Phố Nhỏ
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
END:VCALENDAR
"""


@pytest.mark.xfail(strict=True, reason="M0 failing-first acceptance test; implemented in M1")
def test_m0_core_acceptance_flow_idempotent_update(tmp_path: Path) -> None:
    """Import -> Analyze -> Approve -> Verify single updated event -> Re-paste same chat -> Still single event."""
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))

    # 1. Import calendar
    imp = client.post(
        "/api/calendar/import",
        files={"file": ("sample.ics", SAMPLE_ICS.encode("utf-8"), "text/calendar")},
    )
    assert imp.status_code == 200
    assert imp.json()["imported_count"] == 1

    # 2. Analyze chat changing location while keeping time
    chat = "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm giữ 19h nhưng đổi sang Quán Bếp Xanh nhé."
    prop_resp = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    )
    assert prop_resp.status_code == 200
    proposal = prop_resp.json()
    assert proposal["outcome"] == "PROPOSE_UPDATE"
    assert proposal["target_event_uid"] == "m0-dinner-001@slotmend.local"

    # 3. Approve proposal
    apply_resp = client.post(
        "/api/proposals/apply",
        json={"proposal_id": proposal["proposal_id"]},
    )
    assert apply_resp.status_code == 200
    assert apply_resp.json()["status"] == "APPLIED"

    # 4. Verify exactly one event exists with updated location and unchanged start time
    events = client.get("/api/events").json()
    assert len(events) == 1
    assert events[0]["uid"] == "m0-dinner-001@slotmend.local"
    assert events[0]["location"] == "Quán Bếp Xanh"
    assert events[0]["start_at"].startswith("2026-12-18T19:00:00")

    # 5. Re-paste same chat -> NO_CHANGE or idempotent, still exactly one event
    prop_again = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    )
    assert prop_again.status_code == 200
    assert prop_again.json()["outcome"] == "NO_CHANGE"

    events_after = client.get("/api/events").json()
    assert len(events_after) == 1
    assert events_after[0]["location"] == "Quán Bếp Xanh"
