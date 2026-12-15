"""Contract verification tests for M0 locked v1.0 schemas."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from slotmend.api.app import create_app
from slotmend.contracts import (
    AnalyzeChatRequest,
    ApplyStatus,
    CalendarEvent,
    ChatEvidence,
    EventStatus,
    FieldChange,
    FieldKind,
    Proposal,
    ProposalOutcome,
)


def test_calendar_event_mutable_snapshot() -> None:
    ev = CalendarEvent(
        id="evt-1",
        uid="uid-dinner-01@slotmend.local",
        summary="Ăn tối nhóm thiết kế",
        start_at="2026-12-18T19:00:00+07:00",
        end_at="2026-12-18T21:00:00+07:00",
        timezone="Asia/Ho_Chi_Minh",
        location="Quán Phố Cổ",
        notes="Bàn góc cửa sổ",
    )
    snap = ev.mutable_snapshot()
    assert snap == {
        "summary": "Ăn tối nhóm thiết kế",
        "start_at": "2026-12-18T19:00:00+07:00",
        "end_at": "2026-12-18T21:00:00+07:00",
        "location": "Quán Phố Cổ",
        "notes": "Bàn góc cửa sổ",
        "status": EventStatus.CONFIRMED.value,
        "relative_reminder_minutes": None,
    }


def test_contracts_forbid_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        AnalyzeChatRequest.model_validate({"chat_text": "dời qua 20h", "unexpected_field": True})


def test_proposal_contract_roundtrip() -> None:
    proposal = Proposal(
        proposal_id="prop-1",
        proposal_fingerprint="fp-abc",
        outcome=ProposalOutcome.PROPOSE_UPDATE,
        target_event_id="evt-1",
        target_event_uid="uid-1@slotmend.local",
        target_summary="Ăn tối nhóm thiết kế",
        base_version=1,
        field_changes=[
            FieldChange(
                field="location",
                kind=FieldKind.CHANGE,
                before="Quán Phố Cổ",
                after="Quán Bếp Xanh",
                evidence=[ChatEvidence(turn_index=0, speaker="Lan", quote="Đổi sang Quán Bếp Xanh nhé")],
                reason="Location changed in confirmed turn",
            )
        ],
    )
    restored = Proposal.model_validate_json(proposal.model_dump_json())
    assert restored.outcome == ProposalOutcome.PROPOSE_UPDATE
    assert restored.field_changes[0].kind == FieldKind.CHANGE
    assert ApplyStatus.ALREADY_APPLIED.value == "ALREADY_APPLIED"


def test_health_endpoint() -> None:
    client = TestClient(create_app())
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["local_only"] is True
