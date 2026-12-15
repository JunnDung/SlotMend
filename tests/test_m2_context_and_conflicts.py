"""M2 tests: multi-turn context priority, unresolved conflicts, ambiguous 12h time, 3-way merge, safe undo, and Ollama fallback."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.detection.extractor import parse_chat_turns
from slotmend.detection.llm_provider import _ground_quote, _parse_json_response


def _demo_client(tmp_path: Path) -> TestClient:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    res = client.post("/api/calendar/load-demo")
    assert res.status_code == 200
    assert res.json()["imported_count"] == 5
    return client


def test_confirmed_turn_overrides_tentative_proposal_and_keeps_19h(tmp_path: Path) -> None:
    client = _demo_client(tmp_path)
    chat = (
        "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm hay là dời sang 20:00 được không?\n"
        "Lan: 20h hơi muộn với mình, thôi giữ 19h đi nhưng đổi sang Quán Bếp Xanh nhé.\n"
        "Minh: Ok chốt giữ 19h, đổi sang Quán Bếp Xanh nha. Nhớ rời nhà trước 30 phút."
    )
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "PROPOSE_UPDATE"
    assert prop["target_event_uid"] == "demo-dinner-fri@slotmend.local"

    by_field = {fc["field"]: fc for fc in prop["field_changes"]}
    assert by_field["start_at"]["kind"] == "KEEP"
    assert by_field["location"]["kind"] == "CHANGE"
    assert by_field["location"]["after"] == "Quán Bếp Xanh"
    assert by_field["relative_reminder_minutes"]["kind"] == "CHANGE"
    assert by_field["relative_reminder_minutes"]["after"] == 30
    assert len(by_field["location"]["evidence"]) >= 1


def test_unresolved_conflicting_turns_ask_one_specific_question(tmp_path: Path) -> None:
    client = _demo_client(tmp_path)
    chat = (
        "Minh: Ăn tối nhóm sản phẩm hay là dời sang 20:00 được không?\n"
        "Lan: Hay là 18:30 cho sớm hơn nhỉ?"
    )
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "NEEDS_CLARIFICATION"
    assert "UNRESOLVED_CHAT_CONFLICT" in prop["clarification_reasons"]
    assert prop["clarification_question"] is not None
    assert "20:00" in prop["clarification_question"] or "18:30" in prop["clarification_question"]


def test_ambiguous_7h_never_guesses_am_or_pm(tmp_path: Path) -> None:
    client = _demo_client(tmp_path)
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Nam: Chốt dời Họp rà soát giao diện sang 7 giờ nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "NEEDS_CLARIFICATION"
    assert "AMBIGUOUS_TIME_AMPM" in prop["clarification_reasons"]
    assert "07:00" in prop["clarification_question"]
    assert "19:00" in prop["clarification_question"]


def test_schedule_conflict_warns_without_modifying_other_event(tmp_path: Path) -> None:
    client = _demo_client(tmp_path)
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Hà: Buổi ăn tối nhóm sản phẩm tối thứ Sáu chốt dời sang 20:30 nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "PROPOSE_UPDATE"
    assert len(prop["conflicts"]) == 1
    assert prop["conflicts"][0]["conflicting_event_uid"] == "demo-conflict-fri@slotmend.local"

    # Even if user approves, the OTHER event is NEVER auto-moved
    ap = client.post("/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}).json()
    assert ap["status"] == "APPLIED"
    events = client.get("/api/events").json()
    other = next(e for e in events if e["uid"] == "demo-conflict-fri@slotmend.local")
    assert other["start_at"].startswith("2026-12-18T20:30:00")
    assert other["version"] == 1


def test_three_way_merge_different_fields_succeeds_after_confirm_and_preserves_user_edit(
    tmp_path: Path,
) -> None:
    """Core M2/M3 safety test: user edits `notes` during review while proposal updates `location`."""
    client = _demo_client(tmp_path)
    chat = (
        "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm hay là dời sang 20:00 được không?\n"
        "Lan: Thôi giữ 19h đi nhưng đổi sang Quán Bếp Xanh nhé.\n"
        "Minh: Ok chốt giữ 19h, đổi sang Quán Bếp Xanh nha."
    )
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "PROPOSE_UPDATE"
    target_id = prop["target_event_id"]

    # While reviewing, user manually edits `notes` on the same event
    manual = client.patch(
        f"/api/events/{target_id}",
        json={"notes": "Nhớ mang theo bản in thực đơn", "expected_version": 1},
    )
    assert manual.status_code == 200
    assert manual.json()["version"] == 2

    # First apply attempt without confirm_merge -> MERGE_REQUIRED with full 3-way preview
    first_apply = client.post(
        "/api/proposals/apply",
        json={"proposal_id": prop["proposal_id"], "confirm_merge": False},
    ).json()
    assert first_apply["status"] == "MERGE_REQUIRED"
    mp = first_apply["merge_preview"]
    assert "notes" in mp["externally_modified_fields"]
    assert "location" in mp["proposed_fields"]
    assert mp["conflicting_fields"] == []
    assert mp["merged_snapshot"]["notes"] == "Nhớ mang theo bản in thực đơn"
    assert mp["merged_snapshot"]["location"] == "Quán Bếp Xanh"

    # Confirm merge -> APPLIED, keeping BOTH user's notes AND proposal's location
    merged = client.post(
        "/api/proposals/apply",
        json={"proposal_id": prop["proposal_id"], "confirm_merge": True},
    ).json()
    assert merged["status"] == "APPLIED"
    assert merged["event"]["location"] == "Quán Bếp Xanh"
    assert merged["event"]["notes"] == "Nhớ mang theo bản in thực đơn"
    assert merged["event"]["start_at"].startswith("2026-12-18T19:00:00")
    # Fixed reminder preserved untouched
    assert len(merged["event"]["fixed_reminders"]) == 1

    # Re-paste same chat -> NO_CHANGE, still 5 events total (1 dinner), user's notes intact
    recheck = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert recheck["outcome"] == "NO_CHANGE"
    events = client.get("/api/events").json()
    dinners = [e for e in events if e["uid"] == "demo-dinner-fri@slotmend.local"]
    assert len(dinners) == 1
    assert dinners[0]["notes"] == "Nhớ mang theo bản in thực đơn"


def test_three_way_same_field_conflict_stops_apply(tmp_path: Path) -> None:
    client = _demo_client(tmp_path)
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Tối thứ Sáu ăn tối nhóm sản phẩm chốt đổi sang Quán Bếp Xanh nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    target_id = prop["target_event_id"]

    # Concurrent edit on the EXACT SAME field (`location`)
    client.patch(f"/api/events/{target_id}", json={"location": "Quán Sân Vườn"})

    res = client.post(
        "/api/proposals/apply",
        json={"proposal_id": prop["proposal_id"], "confirm_merge": True},
    ).json()
    assert res["status"] == "CONFLICT_STOPPED"
    assert "location" in res["merge_preview"]["conflicting_fields"]

    # Verify user's newer edit was NOT overwritten
    events = client.get("/api/events").json()
    ev = next(e for e in events if e["id"] == target_id)
    assert ev["location"] == "Quán Sân Vườn"


def test_undo_stops_when_newer_edit_modified_same_field(tmp_path: Path) -> None:
    client = _demo_client(tmp_path)
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Tối thứ Sáu ăn tối nhóm sản phẩm chốt đổi sang Quán Bếp Xanh nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    ap = client.post("/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}).json()
    rev_id = ap["revision_id"]
    target_id = prop["target_event_id"]

    # User manually edits `location` again AFTER applying the proposal
    client.patch(f"/api/events/{target_id}", json={"location": "Quán Mới Nhất"})

    # Trying to undo the earlier proposal revision MUST stop instead of overwriting "Quán Mới Nhất"
    undo_res = client.post("/api/revisions/undo", json={"revision_id": rev_id}).json()
    assert undo_res["status"] == "CONFLICT_STOPPED"
    assert "location" in undo_res["conflicting_fields"]
    ev = next(e for e in client.get("/api/events").json() if e["id"] == target_id)
    assert ev["location"] == "Quán Mới Nhất"


def test_undo_succeeds_when_newer_edit_touched_different_field(tmp_path: Path) -> None:
    client = _demo_client(tmp_path)
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Tối thứ Sáu ăn tối nhóm sản phẩm chốt đổi sang Quán Bếp Xanh nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    ap = client.post("/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}).json()
    rev_id = ap["revision_id"]
    target_id = prop["target_event_id"]

    # Newer edit touches `notes` (not `location`)
    client.patch(f"/api/events/{target_id}", json={"notes": "Ghi chú giữ lại"})

    undo_res = client.post("/api/revisions/undo", json={"revision_id": rev_id}).json()
    assert undo_res["status"] == "UNDONE"
    assert undo_res["event"]["location"] == "Quán Phố Nhỏ"
    assert undo_res["event"]["notes"] == "Ghi chú giữ lại"


def test_ollama_fallback_when_unreachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SLOTMEND_OLLAMA_URL", "http://127.0.0.1:19999")
    client = _demo_client(tmp_path)
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Tối thứ Sáu ăn tối nhóm sản phẩm chốt đổi sang Quán Bếp Xanh nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
            "engine_mode": "ollama",
        },
    ).json()
    assert prop["engine_mode"] == "rules_fallback"
    assert prop["outcome"] == "PROPOSE_UPDATE"
    assert len(prop["warnings"]) >= 1


def test_llm_json_parsing_and_quote_grounding() -> None:
    raw = '<think>reasoning</think>{"tentative_only": false, "explicit_no_change": false}'
    parsed = _parse_json_response(raw)
    assert parsed["tentative_only"] is False

    turns = parse_chat_turns("An: Chốt đổi sang Quán Bếp Xanh nhé.")
    grounded = _ground_quote("đổi sang Quán Bếp Xanh", turns)
    assert grounded is not None
    assert grounded.speaker == "An"
    # Hallucinated quote not in chat must return None
    assert _ground_quote("địa điểm tự bịa không có trong chat", turns) is None
