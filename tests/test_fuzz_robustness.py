"""Regression & deterministic fuzz robustness tests for .ics parser and Vietnamese NLP."""

from __future__ import annotations

import unicodedata

from benchmarks.run_fuzz_audit import run_fuzz_audit

from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, ProposalOutcome
from slotmend.detection.pipeline import analyze_chat_against_calendar


def test_full_fuzz_audit_32_of_32_and_zero_crashes() -> None:
    report = run_fuzz_audit()
    assert report["passed"] == 32, f"Fuzz audit failures: {report['failures']}"
    assert report["failed"] == 0
    assert float(report["max_latency_ms"]) < 250.0  # type: ignore[arg-type]


def test_nfd_and_zero_width_vietnamese_extract_identically_to_nfc() -> None:
    events = [
        CalendarEvent(
            id="evt-1",
            uid="dinner@slotmend.local",
            summary="Ăn tối nhóm bạn",
            start_at="2026-04-03T19:00:00+07:00",
            end_at="2026-04-03T21:00:00+07:00",
            timezone="Asia/Ho_Chi_Minh",
            location="Quán Cũ",
            has_explicit_timezone=True,
        )
    ]
    clean_chat = "Chốt dời ăn tối nhóm bạn sang 20h00, đổi sang Quán Mới nha."
    nfd_chat = unicodedata.normalize("NFD", clean_chat)
    dirty_chat = "Chốt\u200b dời ăn tối\ufeff nhóm bạn sang \u202e２０：００\u202c, đổi sang Quán Mới nha."

    p_clean = analyze_chat_against_calendar(
        AnalyzeChatRequest(chat_text=clean_chat, reference_date="2026-04-01", timezone="Asia/Ho_Chi_Minh"),
        events,
    )
    p_nfd = analyze_chat_against_calendar(
        AnalyzeChatRequest(chat_text=nfd_chat, reference_date="2026-04-01", timezone="Asia/Ho_Chi_Minh"),
        events,
    )
    p_dirty = analyze_chat_against_calendar(
        AnalyzeChatRequest(chat_text=dirty_chat, reference_date="2026-04-01", timezone="Asia/Ho_Chi_Minh"),
        events,
    )

    assert p_clean.outcome == ProposalOutcome.PROPOSE_UPDATE
    assert p_nfd.outcome == ProposalOutcome.PROPOSE_UPDATE
    assert p_dirty.outcome == ProposalOutcome.PROPOSE_UPDATE
    assert p_nfd.proposal_fingerprint == p_clean.proposal_fingerprint
    assert p_dirty.proposal_fingerprint == p_clean.proposal_fingerprint


def test_malformed_valarm_preserves_parent_vevent_with_explicit_issue() -> None:
    raw = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//SlotMend//Fuzz//VN\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:valarm-resilient-1\r\n"
        "SUMMARY:Họp Bảo Toàn\r\n"
        "DTSTART;TZID=SE Asia Standard Time:20260410T090000\r\n"
        "DTEND;TZID=SE Asia Standard Time:20260410T100000\r\n"
        "BEGIN:VALARM\r\n"
        "ACTION:DISPLAY\r\n"
        "TRIGGER:BAD_TRIGGER_VALUE\r\n"
        "END:VALARM\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode()
    events, issues = parse_ics_bytes(raw)
    assert len(events) == 1
    assert events[0].summary == "Họp Bảo Toàn"
    assert events[0].timezone == "Asia/Ho_Chi_Minh"
    assert events[0].has_explicit_timezone is True
    assert any(i.code == "MALFORMED_VALARM_SKIPPED" for i in issues)
