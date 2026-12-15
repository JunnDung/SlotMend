"""M1 end-to-end tests covering rule-based detection, API flows, privacy logging, and edge cases."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from slotmend.api.app import create_app

CALENDAR_WITH_VARIETY = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//SlotMend Test//EN
BEGIN:VEVENT
UID:dinner-01@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000
DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000
SUMMARY:Ăn tối nhóm sản phẩm
LOCATION:Quán Phố Nhỏ
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:review-01@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261217T140000
DTEND;TZID=Asia/Ho_Chi_Minh:20261217T150000
SUMMARY:Họp rà soát giao diện
LOCATION:Phòng 3A
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:dup-01@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261219T090000
DTEND;TZID=Asia/Ho_Chi_Minh:20261219T100000
SUMMARY:Họp đồng bộ tuần
LOCATION:Phòng A
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:dup-02@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261220T150000
DTEND;TZID=Asia/Ho_Chi_Minh:20261220T160000
SUMMARY:Họp đồng bộ tuần
LOCATION:Phòng B
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:floating-01@slotmend.local
DTSTART:20261221T100000
DTEND:20261221T110000
SUMMARY:Khám nha khoa định kỳ
LOCATION:Phòng khám X
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:recur-01@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261216T090000
DTEND;TZID=Asia/Ho_Chi_Minh:20261216T093000
SUMMARY:Điểm tin đầu ngày
LOCATION:Sảnh tầng 2
RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
END:VCALENDAR
"""


def _client_with_calendar(tmp_path: Path) -> TestClient:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    r = client.post(
        "/api/calendar/import",
        files={"file": ("cal.ics", CALENDAR_WITH_VARIETY.encode("utf-8"), "text/calendar")},
    )
    assert r.status_code == 200
    assert r.json()["imported_count"] == 6
    return client


def test_reschedule_date_preserves_time_and_shows_absolute_date(tmp_path: Path) -> None:
    client = _client_with_calendar(tmp_path)
    p = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Buổi Họp rà soát giao diện chốt dời sang thứ Bảy nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p["outcome"] == "PROPOSE_UPDATE"
    assert p["target_event_uid"] == "review-01@slotmend.local"
    start_fc = next(fc for fc in p["field_changes"] if fc["field"] == "start_at")
    assert start_fc["kind"] == "CHANGE"
    assert start_fc["after"].startswith("2026-12-19T14:00:00")
    assert "19/12/2026" in start_fc["display_after"]
    assert "Thứ Bảy" in start_fc["display_after"]

    ap = client.post("/api/proposals/apply", json={"proposal_id": p["proposal_id"]}).json()
    assert ap["status"] == "APPLIED"
    assert ap["event"]["start_at"].startswith("2026-12-19T14:00:00")
    assert ap["event"]["end_at"].startswith("2026-12-19T15:00:00")


def test_cancel_with_approval_and_undo(tmp_path: Path) -> None:
    client = _client_with_calendar(tmp_path)
    p = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Minh: Họp rà soát giao diện tuần này chốt hủy nhé mọi người.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p["outcome"] == "PROPOSE_CANCEL"

    ap = client.post("/api/proposals/apply", json={"proposal_id": p["proposal_id"]}).json()
    assert ap["status"] == "APPLIED"
    assert ap["event"]["status"] == "CANCELLED"

    # Re-applying exact same proposal is idempotent
    ap2 = client.post("/api/proposals/apply", json={"proposal_id": p["proposal_id"]}).json()
    assert ap2["status"] == "ALREADY_APPLIED"

    # Undo restores CONFIRMED
    undone = client.post("/api/revisions/undo", json={}).json()
    assert undone["status"] == "UNDONE"
    assert undone["event"]["status"] == "CONFIRMED"


def test_tentative_poll_asks_clarification(tmp_path: Path) -> None:
    client = _client_with_calendar(tmp_path)
    p = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Hà: Ăn tối nhóm sản phẩm hay là dời sang 20:00 được không?",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p["outcome"] == "NEEDS_CLARIFICATION"
    assert "TENTATIVE_UNCONFIRMED" in p["clarification_reasons"]


def test_negation_returns_no_change(tmp_path: Path) -> None:
    client = _client_with_calendar(tmp_path)
    p = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Họp rà soát giao diện không hủy đâu, vẫn giữ nguyên lịch nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p["outcome"] == "NO_CHANGE"


def test_duplicate_event_names_require_user_pick(tmp_path: Path) -> None:
    client = _client_with_calendar(tmp_path)
    p = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Nam: Họp đồng bộ tuần chốt đổi sang Phòng C nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p["outcome"] == "NEEDS_CLARIFICATION"
    assert "AMBIGUOUS_EVENT" in p["clarification_reasons"]
    assert len(p["candidates"]) >= 2

    # Selecting specific candidate resolves to PROPOSE_UPDATE
    picked_id = p["candidates"][0]["event_id"]
    p2 = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Nam: Họp đồng bộ tuần chốt đổi sang Phòng C nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
            "target_event_id": picked_id,
        },
    ).json()
    assert p2["outcome"] == "PROPOSE_UPDATE"
    assert p2["target_event_id"] == picked_id


def test_missing_timezone_and_missing_reference_date_do_not_guess(tmp_path: Path) -> None:
    client = _client_with_calendar(tmp_path)

    # Floating event without timezone passed
    p_tz = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "An: Khám nha khoa định kỳ chốt đổi sang 11:00 nhé.",
            "reference_date": "2026-12-15",
            "timezone": None,
        },
    ).json()
    assert p_tz["outcome"] == "NEEDS_CLARIFICATION"
    assert "MISSING_TIMEZONE" in p_tz["clarification_reasons"]

    # Relative weekday without reference_date
    p_ref = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Họp rà soát giao diện chốt dời sang thứ Bảy nhé.",
            "reference_date": None,
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p_ref["outcome"] == "NEEDS_CLARIFICATION"
    assert "MISSING_REFERENCE_DATE" in p_ref["clarification_reasons"]


def test_recurring_event_blocked_from_editing(tmp_path: Path) -> None:
    client = _client_with_calendar(tmp_path)
    p = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "An: Điểm tin đầu ngày chốt dời sang 09:30 nha.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p["outcome"] == "NEEDS_CLARIFICATION"
    assert "RECURRING_UNSUPPORTED" in p["clarification_reasons"]


def test_privacy_logs_never_contain_sensitive_chat_or_locations(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client = _client_with_calendar(tmp_path)
    secret_chat = "BiMatNguoiDung: Ăn tối nhóm sản phẩm đổi sang DiaChiTuyetMat999 nhé."
    with caplog.at_level(logging.INFO, logger="slotmend.api"):
        resp = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": secret_chat,
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        )
        assert resp.status_code == 200

    joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "BiMatNguoiDung" not in joined_logs
    assert "DiaChiTuyetMat999" not in joined_logs
    assert "Ăn tối" not in joined_logs
    assert "proposal_analyzed" in joined_logs
