"""Deterministic adversarial & fuzz robustness audit for SlotMend .ics parser and Vietnamese NLP."""

from __future__ import annotations

import json
import random
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, Proposal, ProposalOutcome
from slotmend.detection.pipeline import analyze_chat_against_calendar
from slotmend.detection.validator import _find_schedule_conflicts


def _analyze(
    chat_text: str,
    events: list[CalendarEvent],
    reference_date: str | None,
    timezone: str | None,
) -> Proposal:
    return analyze_chat_against_calendar(
        AnalyzeChatRequest(
            chat_text=chat_text,
            reference_date=reference_date,
            timezone=timezone,
        ),
        events,
    )


@dataclass
class AuditResult:
    case_id: str
    category: str
    passed: bool
    detail: str
    latency_ms: float


def _base_events() -> list[CalendarEvent]:
    return [
        CalendarEvent(
            id="evt-1",
            uid="dinner-01@slotmend.local",
            summary="Ăn tối nhóm bạn",
            start_at="2026-04-03T19:00:00+07:00",
            end_at="2026-04-03T21:00:00+07:00",
            timezone="Asia/Ho_Chi_Minh",
            location="Quán Cũ",
            has_explicit_timezone=True,
        ),
        CalendarEvent(
            id="evt-2",
            uid="meeting-02@slotmend.local",
            summary="Họp dự án Alpha",
            start_at="2026-04-04T10:00:00+07:00",
            end_at="2026-04-04T11:00:00+07:00",
            timezone="Asia/Ho_Chi_Minh",
            location="Phòng 2A",
            has_explicit_timezone=True,
        ),
    ]


def _ny_events() -> list[CalendarEvent]:
    return [
        CalendarEvent(
            id="evt-ny",
            uid="ny-sync@slotmend.local",
            summary="Họp đối tác NY",
            start_at="2026-03-07T10:00:00-05:00",
            end_at="2026-03-07T11:00:00-05:00",
            timezone="America/New_York",
            location="Zoom",
            has_explicit_timezone=True,
        ),
    ]


def _wrap_ics(body: str) -> bytes:
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Fuzz//VN\r\n"
        f"{body}"
        "END:VCALENDAR\r\n"
    ).encode()


def _run_ics_cases() -> list[AuditResult]:
    results: list[AuditResult] = []

    def check(case_id: str, fn: object) -> None:
        t0 = time.perf_counter()
        try:
            ok, msg = fn()  # type: ignore[operator]
        except Exception as exc:
            ok, msg = False, f"CRASH {type(exc).__name__}: {exc}"
        ms = round((time.perf_counter() - t0) * 1000.0, 3)
        results.append(AuditResult(case_id=case_id, category="ics", passed=ok, detail=msg, latency_ms=ms))

    # 1-4: Outlook Windows TZIDs
    for cid, win_tz, expected_iana in [
        ("ics_01_outlook_tz_vn", "SE Asia Standard Time", "Asia/Ho_Chi_Minh"),
        ("ics_02_outlook_tz_tokyo", "Tokyo Standard Time", "Asia/Tokyo"),
        ("ics_03_outlook_tz_pacific", "Pacific Standard Time", "America/Los_Angeles"),
        ("ics_04_outlook_tz_eastern", "Eastern Standard Time", "America/New_York"),
    ]:
        def _test_tz(wtz: str = win_tz, exp: str = expected_iana) -> tuple[bool, str]:
            raw = _wrap_ics(
                "BEGIN:VEVENT\r\nUID:win-tz-1\r\nSUMMARY:Outlook Meeting\r\n"
                f"DTSTART;TZID={wtz}:20260410T090000\r\n"
                f"DTEND;TZID={wtz}:20260410T100000\r\n"
                "END:VEVENT\r\n"
            )
            evs, _ = parse_ics_bytes(raw)
            if len(evs) != 1:
                return False, f"expected 1 event, got {len(evs)}"
            ok = evs[0].timezone == exp and evs[0].has_explicit_timezone
            return ok, f"tz={evs[0].timezone} explicit={evs[0].has_explicit_timezone} (want {exp}, True)"
        check(cid, _test_tz)

    # 5: UTF-8 BOM prefix
    def _bom() -> tuple[bool, str]:
        raw = b"\xef\xbb\xbf" + _wrap_ics(
            "BEGIN:VEVENT\r\nUID:bom-1\r\nSUMMARY:BOM Event\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260410T100000\r\nEND:VEVENT\r\n"
        )
        evs, issues = parse_ics_bytes(raw)
        return len(evs) == 1 and not issues, f"events={len(evs)} issues={[i.code for i in issues]}"
    check("ics_05_utf8_bom", _bom)

    # 6: NUL bytes in summary
    def _nul() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:nul-1\r\nSUMMARY:Họp\x00Nhóm\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260410T100000\r\nEND:VEVENT\r\n"
        )
        evs, _ = parse_ics_bytes(raw)
        ok = len(evs) == 1 and "\x00" not in evs[0].summary
        return ok, f"summary={evs[0].summary!r}" if evs else "no event"
    check("ics_06_nul_bytes_sanitized", _nul)

    # 7: Truncated VEVENT
    def _truncated() -> tuple[bool, str]:
        raw = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:trunc-1\r\nSUMMARY:Cut off"
        evs, issues = parse_ics_bytes(raw)
        return len(evs) == 0 and len(issues) >= 1, f"events={len(evs)} issues={[i.code for i in issues]}"
    check("ics_07_truncated_vevent", _truncated)

    # 8: Folded RFC 5545 lines
    def _folded() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:fold-1\r\n"
            "SUMMARY:Họp dự án \r\n rất dài \r\n\tnhiều dòng\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260410T100000\r\nEND:VEVENT\r\n"
        )
        evs, _ = parse_ics_bytes(raw)
        ok = len(evs) == 1 and "nhiều dòng" in evs[0].summary and "\r" not in evs[0].summary
        return ok, f"summary={evs[0].summary!r}" if evs else "no event"
    check("ics_08_folded_lines", _folded)

    # 9: DTEND < DTSTART
    def _end_before() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:rev-1\r\nSUMMARY:Bad Range\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T110000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260410T090000\r\nEND:VEVENT\r\n"
        )
        evs, issues = parse_ics_bytes(raw)
        ok = len(evs) == 0 and any(i.code == "END_BEFORE_START" for i in issues)
        return ok, f"events={len(evs)} issues={[i.code for i in issues]}"
    check("ics_09_dtend_before_dtstart", _end_before)

    # 10: Negative DURATION
    def _neg_dur() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:neg-1\r\nSUMMARY:Neg Dur\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T110000\r\n"
            "DURATION:-PT30M\r\nEND:VEVENT\r\n"
        )
        evs, issues = parse_ics_bytes(raw)
        ok = len(evs) == 0 and any(i.code == "END_BEFORE_START" for i in issues)
        return ok, f"events={len(evs)} issues={[i.code for i in issues]}"
    check("ics_10_negative_duration", _neg_dur)

    # 11: Unknown TZID must NOT claim has_explicit_timezone=True
    def _unknown_tz() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:mars-1\r\nSUMMARY:Mars Call\r\n"
            "DTSTART;TZID=Mars/Olympus_Mons:20260410T090000\r\n"
            "DTEND;TZID=Mars/Olympus_Mons:20260410T100000\r\nEND:VEVENT\r\n"
        )
        evs, _ = parse_ics_bytes(raw)
        ok = len(evs) == 1 and evs[0].has_explicit_timezone is False
        return ok, f"tz={evs[0].timezone} explicit={evs[0].has_explicit_timezone}" if evs else "no event"
    check("ics_11_unknown_tzid_not_explicit", _unknown_tz)

    # 12-13: Malformed RRULEs never crash conflict detection
    def _bad_rrule() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:t1\r\nSUMMARY:Target\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260410T100000\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:bad-rr-1\r\nSUMMARY:Bad RR1\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
            "RRULE:FREQ=WEEKLY;INTERVAL=0\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:bad-rr-2\r\nSUMMARY:Bad RR2\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
            "RRULE:FREQ=POTATO;COUNT=-3\r\nEND:VEVENT\r\n"
        )
        evs, _ = parse_ics_bytes(raw)
        t = next(e for e in evs if e.uid == "t1")
        _find_schedule_conflicts(t, "2026-04-15T09:00:00+07:00", "2026-04-15T10:00:00+07:00", evs)
        return len(evs) == 3, f"events={len(evs)}"
    check("ics_12_malformed_rrule_safe", _bad_rrule)

    # 14: Random binary garbage
    def _binary() -> tuple[bool, str]:
        evs, issues = parse_ics_bytes(b"\xff\xfe\x00\x89PNG\r\n\x1a\nnot_an_ics")
        return len(evs) == 0 and len(issues) >= 1, f"events={len(evs)} issues={[i.code for i in issues]}"
    check("ics_13_binary_garbage", _binary)

    # 15: Missing DTEND and DURATION -> default 1h
    def _missing_end() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:noend-1\r\nSUMMARY:No End\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T090000\r\nEND:VEVENT\r\n"
        )
        evs, _ = parse_ics_bytes(raw)
        ok = len(evs) == 1 and evs[0].end_at.endswith("10:00:00+07:00")
        return ok, f"end={evs[0].end_at}" if evs else "no event"
    check("ics_14_missing_dtend_default_1h", _missing_end)

    # 16: Weird VALARM trigger
    def _bad_valarm() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:al-1\r\nSUMMARY:Alarm Event\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20260410T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20260410T100000\r\n"
            "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:NOT_VALID\r\nEND:VALARM\r\n"
            "END:VEVENT\r\n"
        )
        evs, _ = parse_ics_bytes(raw)
        return len(evs) == 1, f"events={len(evs)}"
    check("ics_15_weird_valarm_safe", _bad_valarm)

    # 17: UTC+07:00 / GMT+09:00 TZID strings
    def _offset_tz() -> tuple[bool, str]:
        raw = _wrap_ics(
            "BEGIN:VEVENT\r\nUID:off-1\r\nSUMMARY:Offset Event\r\n"
            "DTSTART;TZID=UTC+07:00:20260410T090000\r\n"
            "DTEND;TZID=UTC+07:00:20260410T100000\r\nEND:VEVENT\r\n"
        )
        evs, _ = parse_ics_bytes(raw)
        ok = len(evs) == 1 and evs[0].timezone == "Asia/Ho_Chi_Minh" and evs[0].has_explicit_timezone
        return ok, f"tz={evs[0].timezone} explicit={evs[0].has_explicit_timezone}" if evs else "no event"
    check("ics_16_offset_tzid_utc_plus_7", _offset_tz)

    # 18: 500-event stress parse < 1000ms
    def _stress_500() -> tuple[bool, str]:
        chunks = [
            f"BEGIN:VEVENT\r\nUID:s-{i}\r\nSUMMARY:Sự kiện #{i}\r\n"
            f"DTSTART;TZID=Asia/Ho_Chi_Minh:202604{(i % 28) + 1:02d}T{(i % 12) + 8:02d}0000\r\n"
            f"DTEND;TZID=Asia/Ho_Chi_Minh:202604{(i % 28) + 1:02d}T{(i % 12) + 9:02d}0000\r\n"
            "END:VEVENT\r\n"
            for i in range(500)
        ]
        raw = _wrap_ics("".join(chunks))
        t0 = time.perf_counter()
        evs, issues = parse_ics_bytes(raw)
        ms = (time.perf_counter() - t0) * 1000.0
        return len(evs) == 500 and not issues and ms < 1000.0, f"events={len(evs)} ms={ms:.1f}"
    check("ics_17_stress_500_events", _stress_500)

    return results


def _run_nlp_cases() -> list[AuditResult]:
    results: list[AuditResult] = []
    events = _base_events()
    ny_events = _ny_events()

    def check(case_id: str, fn: object) -> None:
        t0 = time.perf_counter()
        try:
            ok, msg = fn()  # type: ignore[operator]
        except Exception as exc:
            ok, msg = False, f"CRASH {type(exc).__name__}: {exc}"
        ms = round((time.perf_counter() - t0) * 1000.0, 3)
        results.append(AuditResult(case_id=case_id, category="nlp", passed=ok, detail=msg, latency_ms=ms))

    # 1: Invalid leap day 29/02/2025
    def _leap_invalid() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời ăn tối nhóm bạn sang 29/02/2025 lúc 19h nhé.", events, "2026-04-01", "Asia/Ho_Chi_Minh"
        )
        ok = p.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        return ok, f"outcome={p.outcome.value} reasons={p.clarification_reasons}"
    check("nlp_01_invalid_leap_day_29_02_2025", _leap_invalid)

    # 2: Invalid April 31
    def _apr31() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời họp dự án Alpha sang 31/04/2026 lúc 10h nhé.", events, "2026-04-01", "Asia/Ho_Chi_Minh"
        )
        ok = p.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        return ok, f"outcome={p.outcome.value} reasons={p.clarification_reasons}"
    check("nlp_02_invalid_april_31", _apr31)

    # 3: Feb 29 rollover into non-leap next year (ref=2024-12-20, chat=29/02)
    def _feb29_rollover() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời ăn tối nhóm bạn sang 29/02 lúc 19h nhé.", events, "2024-12-20", "Asia/Ho_Chi_Minh"
        )
        ok = p.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        return ok, f"outcome={p.outcome.value} reasons={p.clarification_reasons}"
    check("nlp_03_feb29_nonleap_rollover", _feb29_rollover)

    # 4: Invalid hour 25h99
    def _bad_hour_25() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời ăn tối nhóm bạn sang 25h99 nhé.", events, "2026-04-01", "Asia/Ho_Chi_Minh"
        )
        ok = p.outcome in (ProposalOutcome.NEEDS_CLARIFICATION, ProposalOutcome.NO_CHANGE)
        return ok, f"outcome={p.outcome.value} changes={len(p.field_changes)}"
    check("nlp_04_invalid_hour_25h99", _bad_hour_25)

    # 5: Hour 24:00 (must not raise ValueError)
    def _hour_24() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời ăn tối nhóm bạn sang 24h00 nhé.", events, "2026-04-01", "Asia/Ho_Chi_Minh"
        )
        ok = p.outcome in (ProposalOutcome.NEEDS_CLARIFICATION, ProposalOutcome.NO_CHANGE, ProposalOutcome.PROPOSE_UPDATE)
        return ok, f"outcome={p.outcome.value}"
    check("nlp_05_hour_24_00_no_crash", _hour_24)

    # 6: Invalid minute 19h75
    def _bad_min() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời ăn tối nhóm bạn sang 19h75 nhé.", events, "2026-04-01", "Asia/Ho_Chi_Minh"
        )
        ok = p.outcome in (ProposalOutcome.NEEDS_CLARIFICATION, ProposalOutcome.NO_CHANGE)
        return ok, f"outcome={p.outcome.value}"
    check("nlp_06_invalid_minute_19h75", _bad_min)

    # 7: Zero-width invisible chars (\u200b, \ufeff)
    def _zwsp() -> tuple[bool, str]:
        p = _analyze(
            "Chốt\u200b dời ăn tối\ufeff nhóm bạn sang\u200c 20h00, đổi sang Quán Xanh nha.",
            events,
            "2026-04-01",
            "Asia/Ho_Chi_Minh",
        )
        changed = {fc.field: fc.after for fc in p.field_changes if fc.kind.value == "CHANGE"}
        ok = (
            p.outcome == ProposalOutcome.PROPOSE_UPDATE
            and str(changed.get("start_at", "")).find("20:00") != -1
            and changed.get("location") == "Quán Xanh"
        )
        return ok, f"outcome={p.outcome.value} changed={changed}"
    check("nlp_07_zero_width_chars", _zwsp)

    # 8: NFD decomposed Vietnamese (macOS/iOS copy-paste!)
    def _nfd() -> tuple[bool, str]:
        chat_nfd = unicodedata.normalize(
            "NFD", "Chốt dời ăn tối nhóm bạn sang 20h00, đổi sang Quán Mới nha."
        )
        p = _analyze(chat_nfd, events, "2026-04-01", "Asia/Ho_Chi_Minh")
        changed = {fc.field: fc.after for fc in p.field_changes if fc.kind.value == "CHANGE"}
        ok = (
            p.outcome == ProposalOutcome.PROPOSE_UPDATE
            and str(changed.get("start_at", "")).find("20:00") != -1
            and changed.get("location") == "Quán Mới"
        )
        return ok, f"outcome={p.outcome.value} changed={changed}"
    check("nlp_08_nfd_decomposed_vietnamese", _nfd)

    # 9: DST non-existent spring-forward wall time (2026-03-08 02:30 America/New_York)
    def _dst_gap() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời họp đối tác NY sang 08/03/2026 lúc 2h30 sáng nhé.",
            ny_events,
            "2026-03-06",
            "America/New_York",
        )
        ok = (
            p.outcome == ProposalOutcome.NEEDS_CLARIFICATION
            and "DST_NONEXISTENT_TIME" in p.clarification_reasons
        )
        return ok, f"outcome={p.outcome.value} reasons={p.clarification_reasons}"
    check("nlp_09_dst_nonexistent_wall_time", _dst_gap)

    # 10: DST ambiguous fall-back fold (2026-11-01 01:30 America/New_York) -> warns user!
    def _dst_fold() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời họp đối tác NY sang 01/11/2026 lúc 1h30 sáng nhé.",
            ny_events,
            "2026-10-28",
            "America/New_York",
        )
        ok = (
            p.outcome == ProposalOutcome.PROPOSE_UPDATE
            and any("DST" in w for w in p.warnings)
        )
        return ok, f"outcome={p.outcome.value} warnings={p.warnings}"
    check("nlp_10_dst_ambiguous_fold_warning", _dst_fold)

    # 11: Fullwidth digits/colons (copied from CJK/Zalo mobile IME)
    def _fullwidth() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời ăn tối nhóm bạn sang ２０：３０ nhé.", events, "2026-04-01", "Asia/Ho_Chi_Minh"
        )
        changed = {fc.field: fc.after for fc in p.field_changes if fc.kind.value == "CHANGE"}
        ok = p.outcome == ProposalOutcome.PROPOSE_UPDATE and "20:30" in str(changed.get("start_at", ""))
        return ok, f"outcome={p.outcome.value} changed={changed}"
    check("nlp_11_fullwidth_digits", _fullwidth)

    # 12: BiDi / RTL override chars stripped
    def _bidi() -> tuple[bool, str]:
        p = _analyze(
            "Chốt dời ăn tối nhóm bạn sang \u202e20h00\u202c nhé.", events, "2026-04-01", "Asia/Ho_Chi_Minh"
        )
        changed = {fc.field: fc.after for fc in p.field_changes if fc.kind.value == "CHANGE"}
        ok = p.outcome == ProposalOutcome.PROPOSE_UPDATE and "20:00" in str(changed.get("start_at", ""))
        return ok, f"outcome={p.outcome.value} changed={changed}"
    check("nlp_12_bidi_override_stripped", _bidi)

    # 13: ReDoS stress 10k chars < 100ms
    def _redos() -> tuple[bool, str]:
        huge = ("chuyển sang quán " * 300) + ("19h00 " * 300) + ("a" * 3000)
        t0 = time.perf_counter()
        p = _analyze(huge, events, "2026-04-01", "Asia/Ho_Chi_Minh")
        ms = (time.perf_counter() - t0) * 1000.0
        return ms < 100.0 and p.outcome is not None, f"ms={ms:.2f} outcome={p.outcome.value}"
    check("nlp_13_redos_10k_chars_under_100ms", _redos)

    # 14: Invalid timezone & invalid reference_date
    def _bad_params() -> tuple[bool, str]:
        p1 = _analyze("Chốt dời ăn tối sang 20h", events, "2026-04-01", "Invalid/Mars")
        p2 = _analyze("Chốt dời ăn tối sang 20h", events, "2026-02-30", "Asia/Ho_Chi_Minh")
        ok = (
            p1.outcome == ProposalOutcome.NEEDS_CLARIFICATION
            and p2.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        )
        return ok, f"p1={p1.outcome.value} p2={p2.outcome.value}"
    check("nlp_14_invalid_tz_and_ref_date", _bad_params)

    # 15: 100 deterministic seeded random fuzz inputs -> 0 crashes, max < 50ms
    def _random_fuzz_100() -> tuple[bool, str]:
        rng = random.Random(20261216)
        tokens = [
            "chốt", "dời", "hủy", "sang", "lúc", "tại", "quán", "nha", "nhé",
            "19h", "25h99", "24:00", "29/02", "31/04", "00/00", "thứ 8", "thứ Sáu",
            "mai", "tuần sau", "giờ Nhật", "giờ Mỹ", "khum", "okla", "?", "—",
            "\u200b", "\x00", "🎉", "<script>", "'; DROP TABLE events;--",
            "Ăn tối", "Họp dự án", "19h-20h30", "lùi 999 tiếng", "đẩy sớm 999 phút",
        ]
        max_ms = 0.0
        for _ in range(100):
            sample = " ".join(rng.choices(tokens, k=rng.randint(1, 25)))
            t0 = time.perf_counter()
            _analyze(sample, events, "2026-04-01", "Asia/Ho_Chi_Minh")
            max_ms = max(max_ms, (time.perf_counter() - t0) * 1000.0)
        return max_ms < 50.0, f"100/100 no-crash, max={max_ms:.2f}ms"
    check("nlp_15_seeded_fuzz_100_inputs", _random_fuzz_100)

    return results


def run_fuzz_audit() -> dict[str, object]:
    all_res = _run_ics_cases() + _run_nlp_cases()
    passed = sum(1 for r in all_res if r.passed)
    failures = [
        {"case_id": r.case_id, "category": r.category, "detail": r.detail, "latency_ms": r.latency_ms}
        for r in all_res
        if not r.passed
    ]
    return {
        "total": len(all_res),
        "passed": passed,
        "failed": len(failures),
        "max_latency_ms": round(max(r.latency_ms for r in all_res), 3),
        "failures": failures,
    }


if __name__ == "__main__":
    report = run_fuzz_audit()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    out_path = Path("D:/temp/fuzz_audit_last.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
