"""Step 3: Pre-apply resolver, absolute-date formatter, overlap checker, and Proposal builder."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from slotmend.calendar_core.free_slots import find_alternative_free_slots
from slotmend.calendar_core.recurrence import expand_event_occurrences
from slotmend.contracts import (
    CalendarEvent,
    ChatEvidence,
    EngineMode,
    EventStatus,
    FieldChange,
    FieldKind,
    Proposal,
    ProposalOutcome,
    ScheduleConflict,
)
from slotmend.detection.matcher import MatchDecision
from slotmend.detection.models import ChatExtraction, ExtractedDate

VN_WEEKDAYS = {
    0: "Thứ Hai",
    1: "Thứ Ba",
    2: "Thứ Tư",
    3: "Thứ Năm",
    4: "Thứ Sáu",
    5: "Thứ Bảy",
    6: "Chủ Nhật",
}


def format_vn_datetime(iso_str: str) -> str:
    dt = datetime.fromisoformat(iso_str)
    wd = VN_WEEKDAYS[dt.weekday()]
    return f"{wd}, {dt.strftime('%d/%m/%Y %H:%M')}"


def format_vn_date(d: date) -> str:
    return f"{VN_WEEKDAYS[d.weekday()]}, {d.strftime('%d/%m/%Y')}"


class _InvalidCalendarDateError(ValueError):
    """Raised when chat mentions a non-existent calendar date such as 29/02/2025 or 31/04."""


def _check_dst_wall_time(dt_local: datetime, zone: ZoneInfo) -> tuple[bool, bool]:
    """Return (is_nonexistent_gap, is_ambiguous_fold) for a local wall-clock time in zone."""
    f0 = dt_local.replace(tzinfo=zone, fold=0)
    f1 = dt_local.replace(tzinfo=zone, fold=1)
    rt = f0.astimezone(UTC).astimezone(zone)
    is_nonexistent = (
        rt.year != dt_local.year
        or rt.month != dt_local.month
        or rt.day != dt_local.day
        or rt.hour != dt_local.hour
        or rt.minute != dt_local.minute
    )
    is_ambiguous = (not is_nonexistent) and (f0.utcoffset() != f1.utcoffset())
    return is_nonexistent, is_ambiguous


def _resolve_date(
    extracted: ExtractedDate,
    ref_date: date,
    current_event_date: date,
) -> date:
    if extracted.kind == "explicit" and extracted.day is not None and extracted.month is not None:
        year = extracted.year or ref_date.year
        try:
            candidate = date(year, extracted.month, extracted.day)
        except ValueError as exc:
            raise _InvalidCalendarDateError(extracted.raw_phrase) from exc
        # If no year specified and date is far in the past (> 60 days before ref_date), assume next year
        if extracted.year is None and (ref_date - candidate).days > 60:
            try:
                candidate = date(year + 1, extracted.month, extracted.day)
            except ValueError as exc:
                raise _InvalidCalendarDateError(f"{extracted.day:02d}/{extracted.month:02d}/{year + 1}") from exc
        return candidate

    if extracted.kind == "event_offset_days" and extracted.offset_days is not None:
        return current_event_date + timedelta(days=extracted.offset_days)

    if extracted.kind == "relative_month_day" and extracted.day is not None and extracted.month_offset is not None:
        total_month = (ref_date.month - 1) + extracted.month_offset
        target_year = ref_date.year + (total_month // 12)
        target_month = (total_month % 12) + 1
        try:
            return date(target_year, target_month, extracted.day)
        except ValueError as exc:
            raise _InvalidCalendarDateError(extracted.raw_phrase) from exc

    if extracted.kind == "relative_days" and extracted.offset_days is not None:
        if extracted.offset_days == 7 and "tuần sau" in extracted.raw_phrase.lower():
            return current_event_date + timedelta(days=7)
        return ref_date + timedelta(days=extracted.offset_days)

    if extracted.kind == "weekday" and extracted.weekday is not None:
        days_ahead = (extracted.weekday - ref_date.weekday()) % 7
        eff_weeks = max(extracted.weeks_ahead, 1 if extracted.next_week else 0)
        if eff_weeks >= 1:
            # Start of next ISO week (next Monday) + additional weeks + target weekday
            days_to_next_monday = 7 - ref_date.weekday()
            return ref_date + timedelta(days=days_to_next_monday + 7 * (eff_weeks - 1) + extracted.weekday)
        if days_ahead == 0:
            return ref_date
        return ref_date + timedelta(days=days_ahead)

    return current_event_date


def _compute_fingerprint(target_uid: str, field_changes: list[FieldChange]) -> str:
    canonical = [
        {"field": fc.field, "after": fc.after}
        for fc in sorted(field_changes, key=lambda x: x.field)
        if fc.kind == FieldKind.CHANGE
    ]
    payload = json.dumps({"uid": target_uid, "changes": canonical}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _find_schedule_conflicts(
    target_event: CalendarEvent,
    new_start_iso: str,
    new_end_iso: str,
    all_events: list[CalendarEvent],
) -> list[ScheduleConflict]:
    new_start = datetime.fromisoformat(new_start_iso)
    new_end = datetime.fromisoformat(new_end_iso)

    # Map parent master UID -> overridden RECURRENCE-ID datetimes (including CANCELLED overrides)
    overrides_by_parent: dict[str, set[datetime]] = {}
    for ev in all_events:
        if ev.parent_uid and ev.recurrence_id:
            try:
                rec_dt = datetime.fromisoformat(ev.recurrence_id)
                overrides_by_parent.setdefault(ev.parent_uid, set()).add(rec_dt)
            except ValueError:
                continue

    conflicts: list[ScheduleConflict] = []
    for other in all_events:
        if other.id == target_event.id or other.status == EventStatus.CANCELLED:
            continue
        occurrences = expand_event_occurrences(
            other,
            window_start=new_start,
            window_end=new_end,
            overridden_recurrence_ids=overrides_by_parent.get(other.uid),
        )
        for occ_start, occ_end in occurrences:
            occ_start_iso = occ_start.isoformat()
            occ_end_iso = occ_end.isoformat()
            recur_tag = " [lịch lặp]" if other.is_recurring else ""
            conflicts.append(
                ScheduleConflict(
                    conflicting_event_id=other.id,
                    conflicting_event_uid=other.uid,
                    conflicting_summary=other.summary,
                    conflicting_start_at=occ_start_iso,
                    conflicting_end_at=occ_end_iso,
                    message=(
                        f"Trùng giờ với '{other.summary}'{recur_tag} "
                        f"({format_vn_datetime(occ_start_iso)} – {occ_end.strftime('%H:%M')}). "
                        "SlotMend không tự dời cuộc hẹn khác."
                    ),
                )
            )
    return conflicts


_CREATE_SUMMARY_STRIP_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Reminder clauses
    re.compile(
        r"(?:,?\s*(?:và|va|nhớ|nho)?\s*(?:nhắc|nhac|báo|bao)\s*(?:trước|truoc|sớm|som|lại|lai)?\s*"
        r"(?:[^\n,;!?]{1,42}?(?:phút|phut|tiếng|tieng|giờ|gio|ngày|ngay|p\b|h\b)))",
        re.IGNORECASE,
    ),
    # Explicit online/venue location clauses at end
    re.compile(
        r"\b(?:ở|o|tại|tai|trên|tren|qua|sang|về|ve)\s+"
        r"(?:quán|quan|phòng|phong|nhà\s*hàng|nha\s*hang|tiệm|tiem|cà\s*phê|ca\s*phe|cafe|"
        r"tòa|toa|sảnh|sanh|cơ\s*sở|co\s*so|hẻm|hem|ngõ|ngo|sân|san|trung\s*tâm|trung\s*tam|"
        r"bệnh\s*viện|benh\s*vien|phòng\s*khám|phong\s*kham|google\s*meet|microsoft\s*teams|ms\s*teams|zoom|teams)\b"
        r"[^.!?\n]*",
        re.IGNORECASE,
    ),
    # Time ranges & explicit times
    re.compile(
        r"\b(?:từ|tu|from)\s+\d{1,2}\s*(?:giờ|gio|:|h|g)\s*(?:kém\s*\d{1,2}|rưỡi|ruoi|\d{1,2})?"
        r"(?:\s*(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|am|pm))?\s*"
        r"(?:[-–—~]|đến|den|tới|toi|to)\s*\d{1,2}\s*(?:giờ|gio|:|h|g)\s*(?:kém\s*\d{1,2}|rưỡi|ruoi|\d{1,2})?"
        r"(?:\s*(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|am|pm))?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:lúc|luc|vào|vao|tầm|tam|khoảng|khoang)?\s*\d{1,2}\s*(?:giờ|gio|:|h|g)\s*"
        r"(?:kém\s*\d{1,2}|rưỡi|ruoi|\d{1,2})?"
        r"(?:\s*(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|am|pm))?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:đúng\s*|dung\s*)?(?:nửa\s*đêm|nua\s*dem|giữa\s*trưa|giua\s*trua|đúng\s*trưa)\b", re.IGNORECASE),
    # Duration clauses
    re.compile(
        r"\b(?:trong|khoảng|kéo\s*dài|keo\s*dai)\s*\d{1,2}\s*(?:tiếng|tieng|giờ|gio|phút|phut)(?:\s*rưỡi|\s*\d{1,2}\s*(?:phút|phut))?\b",
        re.IGNORECASE,
    ),
    # Dates & weekdays
    re.compile(
        r"\b(?:vào|vao|sang|qua|ngày|ngay)?\s*(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi)?\s*"
        r"(?:thứ\s*(?:hai|ba|tư|tu|năm|nam|sáu|sau|bảy|bay|[2-7])|thu\s*(?:hai|ba|tu|nam|sau|bay|[2-7])|t[2-7]|chủ\s*nhật|chu\s*nhat|cn)"
        r"(?:\s*(?:tuần\s*(?:này|nay|sau\s*nữa|sau\s*nua|sau|tới|toi)|này|nay|tới|toi|sau))?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:ngày|ngay|mùng|mung|mồng|mong)?\s*\d{1,2}\s*/\s*\d{1,2}(?:\s*/\s*\d{2,4})?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:mùng|mung|mồng|mong|ngày|ngay)\s*\d{1,2}\s*(?:tháng\s*(?:sau|tới|này|\d{1,2}))?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi)?\s*(?:hôm\s*nay|hom\s*nay|ngày\s*mai|ngay\s*mai|ngày\s*kia|ngay\s*kia|ngày\s*mốt|ngay\s*mot|bữa\s*mốt|mai|mốt|mot|hôm\s*sau|hom\s*sau)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:giờ\s*(?:nhật|hàn|singapore|vn|việt\s*nam|anh|pháp|đức|sydney)|jst|kst|sgt|utc|gmt)\b", re.IGNORECASE),
)

_CREATE_LEADIN_RE = re.compile(
    r"^(?:(?:ok(?:e|ay)?|uhm?|ừ|ờ|rồi|vậy|thế|nha|nhé|mọi\s*người\s*ơi|cả\s*nhà\s*ơi|anh\s*em\s*ơi|bạn\s*ơi|"
    r"chốt(?:\s*nha|\s*nhé|\s*luôn|\s*lịch)?|lên\s*lịch|đặt\s*lịch|tạo\s*lịch|thêm\s*lịch|note\s*lịch|"
    r"nhớ|nho|mình|tôi|chúng\s*ta|bọn\s*mình|nhóm\s*mình|tui|em|anh|chị)\b[\s,:-]*)+",
    re.IGNORECASE,
)

_CREATE_TRAIL_RE = re.compile(
    r"[\s,.:;!?-]*(?:\b(?:nhé|nhe|nha|nhaa|nhỉ|nhi|ạ|a|đi|di|luôn|luon|ha|hen|nhé\s*mọi\s*người|nha\s*mọi\s*người|mọi\s*người|cả\s*nhà|các\s*bạn|với|voi|nào|nao|cho\s*kịp|cho\s*tiện|được\s*không|ok\s*không|nhé\s*bạn)\b[\s,.:;!?-]*)+$",
    re.IGNORECASE,
)


def _extract_new_event_summary(extraction: ChatExtraction, location: str) -> str:
    """Derive a clean, human-readable Vietnamese title for a newly created event from confirmed chat turns."""
    # Prefer the most informative non-acknowledgement turn (often the first substantive turn or latest with words)
    candidates: list[str] = []
    for turn in extraction.turns:
        txt = turn.text.strip()
        if not txt:
            continue
        cleaned = txt
        for pat in _CREATE_SUMMARY_STRIP_PATTERNS:
            cleaned = pat.sub(" ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:!?-\"'()[]")
        # Iteratively strip leading filler and trailing particles
        for _ in range(3):
            prev = cleaned
            cleaned = _CREATE_LEADIN_RE.sub("", cleaned).strip(" ,.;:!?-\"'()[]")
            cleaned = _CREATE_TRAIL_RE.sub("", cleaned).strip(" ,.;:!?-\"'()[]")
            if cleaned == prev:
                break
        cleaned = re.sub(
            r"^(?:có|co|sẽ|se|để|de|vào|vao|tại|tai|ở|o|lúc|luc|sang|qua|dời|doi|đổi|chuyển|chuyen|lùi|lui)\s+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip(" ,.;:!?-")
        cleaned = re.sub(
            r"\s+(?:ở|o|tại|tai|trên|tren|vào|vao|lúc|luc|sang|qua|từ|tu|đến|den|tới|toi|và|va|dời|doi|đổi|chuyển|chuyen)$",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip(" ,.;:!?-")
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if len(cleaned) >= 4 and not re.fullmatch(
            r"(?:dời|doi|đổi|chuyển|chuyen|sang|qua|lùi|lui|sớm|som|muộn|muon|trễ|tre|lại|lai|thành|thanh|lên|len|xuống|xuong|\s)+",
            cleaned,
            re.IGNORECASE,
        ):
            candidates.append(cleaned)

    if candidates:
        # Pick longest clear summary candidate (capped at 72 chars cleanly)
        best = max(candidates, key=lambda s: (len(s.split()), len(s)))
        if len(best) > 72:
            best = best[:72].rsplit(" ", 1)[0].strip(" ,.;:-")
        return best[0].upper() + best[1:] if best else ""

    if location:
        return f"Hẹn tại {location}"
    return ""


_CREATE_VENUE_RE = re.compile(
    r"\b(?:ở|o|tại|tai|trên|tren|qua)\s+"
    r"((?:quán|quan|phòng\s*khám|phong\s*kham|phòng|phong|nhà\s*hàng|nha\s*hang|tiệm|tiem|"
    r"cà\s*phê|ca\s*phe|cafe|tòa|toa|sảnh|sanh|cơ\s*sở|co\s*so|hẻm|hem|ngõ|ngo|sân|san|"
    r"trung\s*tâm|trung\s*tam|bệnh\s*viện|benh\s*vien|google\s*meet|microsoft\s*teams|ms\s*teams|zoom|teams)"
    r"[^,.;!?\n]{0,55}?)"
    r"(?=\s+(?:và|va|nhớ|nho|nhắc|nhac|báo|bao|nhé|nhe|nha|nhaa|ạ|nhỉ|lúc|luc|vào|vao|từ|tu|cho)\b|[.,;!?]|$)",
    re.IGNORECASE,
)


def _enrich_extraction_for_create(extraction: ChatExtraction) -> tuple[
    ExtractedDate | None,
    Any,
    Any,
    Any,
    str,
]:
    """Extract natural scheduling date/time/end_time/duration/location from turns when creating a brand-new event."""
    from slotmend.detection.extractor import (
        TIME_RANGE_RE,
        _detect_source_timezone,
        _extract_duration,
        _extract_location_from_turn,
        _has_confirm_signal,
        _is_tentative,
        _parse_date_in_segment,
        _parse_times_in_text,
    )
    from slotmend.detection.models import ExtractedTime

    date_intent = extraction.date_intent
    time_intent = extraction.time_intent
    end_time_intent = extraction.end_time_intent
    duration_intent = extraction.duration_intent
    location = extraction.location_intent.value.strip() if extraction.location_intent else ""

    for turn in extraction.turns:
        txt = turn.text.strip()
        if not txt or (_is_tentative(txt) and not _has_confirm_signal(txt)):
            continue
        ev = ChatEvidence(turn_index=turn.turn_index, speaker=turn.speaker, quote=turn.raw_line)
        source_tz, _ = _detect_source_timezone(txt)

        if date_intent is None:
            d_found = _parse_date_in_segment(txt)
            if d_found is not None:
                d_found.confirmed = True
                d_found.evidence = ev
                date_intent = d_found

        if time_intent is None:
            m_rng = TIME_RANGE_RE.search(txt)
            if m_rng:
                rtimes = _parse_times_in_text(m_rng.group(0))
                if len(rtimes) >= 2:
                    sh, sm, samb, sraw, _ = rtimes[0]
                    eh, em, eamb, eraw, _ = rtimes[1]
                    if not samb and eamb:
                        if sh >= 12 and 1 <= eh <= 11 and (eh + 12, em) > (sh, sm):
                            eh += 12
                            eamb = False
                        elif sh < 12 and (eh, em) > (sh, sm):
                            eamb = False
                    elif samb and not eamb:
                        if eh >= 12 and 1 <= sh <= 11 and (sh + 12, sm) < (eh, em):
                            sh += 12
                            samb = False
                        elif eh < 12 and (sh, sm) < (eh, em):
                            samb = False
                    time_intent = ExtractedTime(
                        hour=sh,
                        minute=sm,
                        ambiguous_12h=samb,
                        raw_phrase=sraw,
                        confirmed=True,
                        source_timezone=source_tz,
                        evidence=ev,
                    )
                    end_time_intent = ExtractedTime(
                        hour=eh,
                        minute=em,
                        ambiguous_12h=eamb,
                        raw_phrase=eraw,
                        confirmed=True,
                        source_timezone=source_tz,
                        evidence=ev,
                    )
            if time_intent is None:
                times = _parse_times_in_text(txt)
                if times:
                    th, tm, tamb, traw, _ = times[-1]
                    time_intent = ExtractedTime(
                        hour=th,
                        minute=tm,
                        ambiguous_12h=tamb,
                        raw_phrase=traw,
                        confirmed=True,
                        source_timezone=source_tz,
                        evidence=ev,
                    )

        if duration_intent is None:
            dur = _extract_duration(txt, ev, confirmed=True)
            if dur is not None and not dur.is_delta and dur.minutes > 0:
                duration_intent = dur

        if not location:
            loc_found = _extract_location_from_turn(txt)
            if loc_found:
                location = loc_found.strip()
            else:
                m_v = _CREATE_VENUE_RE.search(txt)
                if m_v:
                    cand = m_v.group(1).strip(" ,.;:!?-")
                    low = cand.lower()
                    if "google" in low and "meet" in low:
                        location = "Google Meet"
                    elif "teams" in low:
                        location = "Microsoft Teams"
                    elif low == "zoom":
                        location = "Zoom"
                    else:
                        location = cand

    return date_intent, time_intent, end_time_intent, duration_intent, location


def _build_create_proposal(
    *,
    proposal_id: str,
    extraction: ChatExtraction,
    all_events: list[CalendarEvent],
    ref_date: date | None,
    effective_tz: str | None,
    engine_mode: EngineMode,
    warnings: list[str],
) -> Proposal:
    """Build a PROPOSE_CREATE Proposal when allow_create_new=True and chat clearly schedules a new event."""
    # Never create an event from a cancel-only message
    if extraction.cancel_intent is not None and extraction.cancel_intent.cancelled:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-cancel-not-found-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question="Tin nhắn yêu cầu hủy lịch nhưng không tìm thấy cuộc hẹn nào khớp trong bản lịch làm việc.",
            clarification_reasons=["EVENT_NOT_FOUND"],
            warnings=warnings,
        )

    # Guardrails: invalid range / ambiguous timezone / conflicting unconfirmed / ambiguous time / tentative only
    if extraction.invalid_time_range_reason:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-range-create-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question=extraction.invalid_time_range_reason,
            clarification_reasons=["INVALID_TIME_RANGE"],
            warnings=warnings,
        )
    if extraction.ambiguous_timezone_phrase:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-tz-create-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question=(
                f"Tin nhắn nhắc '{extraction.ambiguous_timezone_phrase}' nhưng chưa rõ múi giờ cụ thể. "
                "Bạn muốn lên lịch theo múi giờ nào?"
            ),
            clarification_reasons=["AMBIGUOUS_TIMEZONE"],
            warnings=warnings,
        )
    date_intent, time_intent, end_time_intent, duration_intent, location = _enrich_extraction_for_create(extraction)

    vague_phrase_only = bool(
        extraction.conflict_question
        and "chưa xác định rõ ngày hoặc giờ cụ thể" in extraction.conflict_question
        and date_intent is not None
        and time_intent is not None
    )
    if extraction.conflict_question and not vague_phrase_only:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-conflict-create-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question=extraction.conflict_question,
            clarification_reasons=["CONFLICTING_UNCONFIRMED"],
            warnings=warnings,
        )
    if extraction.ambiguous_time_phrase:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-ambig-time-create-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question=(
                f"Tin nhắn ghi '{extraction.ambiguous_time_phrase}' chưa phải mốc giờ cụ thể. "
                "Bạn muốn lên lịch vào mấy giờ chính xác?"
            ),
            clarification_reasons=["AMBIGUOUS_TIME_PHRASE"],
            warnings=warnings,
        )
    if extraction.tentative_only:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-tentative-create-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question=(
                "Tin nhắn mới đang hỏi/đề xuất thăm dò, chưa chốt lịch mới. Bạn muốn lên lịch chính thức không?"
            ),
            clarification_reasons=["TENTATIVE_ONLY"],
            warnings=warnings,
        )

    # Require a concrete clock time to create a brand-new calendar event
    if time_intent is None:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-create-time-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question="Chưa tìm thấy cuộc hẹn có sẵn nào khớp và tin nhắn chưa nêu rõ giờ để tạo lịch mới. Bạn muốn tạo lịch vào mấy giờ?",
            clarification_reasons=["EVENT_NOT_FOUND", "MISSING_TIME_FOR_CREATE"],
            warnings=warnings,
        )

    if time_intent.ambiguous_12h:
        h12 = time_intent.hour
        m12 = time_intent.minute
        am_s = f"{h12:02d}:{m12:02d}"
        pm_s = f"{(h12 + 12) % 24:02d}:{m12:02d}"
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-12h-create-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question=(
                f"Tin nhắn ghi '{time_intent.raw_phrase}' nhưng chưa rõ buổi sáng hay tối. "
                f"Bạn muốn tạo lịch lúc {am_s} hay {pm_s}?"
            ),
            clarification_reasons=["AMBIGUOUS_12H_TIME"],
            warnings=warnings,
        )

    # Resolve target timezone (default Asia/Ho_Chi_Minh for new local events if unspecified)
    tz_name = effective_tz or "Asia/Ho_Chi_Minh"
    zone = ZoneInfo(tz_name)

    # Resolve date for the new event
    if date_intent is not None:
        if date_intent.kind != "explicit" and ref_date is None:
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-refdate-create-{proposal_id[:8]}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                clarification_question=(
                    f"Tin nhắn nhắc ngày tương đối ('{date_intent.raw_phrase}') nhưng chưa có ngày gửi tin làm mốc. "
                    "Vui lòng chọn ngày gửi tin để tính chính xác ngày tạo lịch."
                ),
                clarification_reasons=["MISSING_ANCHOR_DATE"],
                warnings=warnings,
            )
        anchor = ref_date or date.today()
        try:
            new_date = _resolve_date(date_intent, anchor, anchor)
        except _InvalidCalendarDateError as exc:
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-invalid-date-create-{proposal_id[:8]}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                clarification_question=str(exc),
                clarification_reasons=["INVALID_CALENDAR_DATE"],
                warnings=warnings,
            )
        # Weekday-date mismatch guard
        if date_intent.stated_weekday is not None and new_date.weekday() != date_intent.stated_weekday:
            actual_wd = VN_WEEKDAYS[new_date.weekday()]
            stated_wd = VN_WEEKDAYS[date_intent.stated_weekday]
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-wd-mismatch-create-{proposal_id[:8]}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                clarification_question=(
                    f"Ngày {new_date.strftime('%d/%m/%Y')} thực tế là {actual_wd}, không phải {stated_wd}. "
                    "Vui lòng xác nhận lại ngày đúng trước khi tạo lịch."
                ),
                clarification_reasons=["DATE_WEEKDAY_MISMATCH"],
                warnings=warnings,
            )
    elif ref_date is not None:
        new_date = ref_date
        warnings.append(
            f"Tin nhắn không nêu ngày cụ thể; tạm dùng ngày mốc {format_vn_date(ref_date)} để đề xuất lịch mới."
        )
    else:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-date-create-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question="Tin nhắn chưa nêu rõ ngày diễn ra cuộc hẹn mới. Bạn muốn lên lịch vào ngày nào?",
            clarification_reasons=["MISSING_DATE_FOR_CREATE"],
            warnings=warnings,
        )

    # Compute start_dt (converting source_timezone if specified, e.g. JST -> Asia/Ho_Chi_Minh)
    ti = time_intent
    src_zone = ZoneInfo(ti.source_timezone) if ti.source_timezone else zone
    start_dt = datetime(new_date.year, new_date.month, new_date.day, ti.hour, ti.minute, tzinfo=src_zone).astimezone(zone)

    # Compute end_dt from explicit end_time_intent, duration_intent, or default 60 minutes
    if end_time_intent is not None and not end_time_intent.ambiguous_12h:
        ei = end_time_intent
        end_src_zone = ZoneInfo(ei.source_timezone) if ei.source_timezone else src_zone
        end_dt = datetime(new_date.year, new_date.month, new_date.day, ei.hour, ei.minute, tzinfo=end_src_zone).astimezone(zone)
        if end_dt <= start_dt:
            end_dt = start_dt + timedelta(hours=1)
    elif duration_intent is not None and duration_intent.minutes > 0:
        end_dt = start_dt + timedelta(minutes=duration_intent.minutes)
    else:
        end_dt = start_dt + timedelta(hours=1)

    start_iso = start_dt.isoformat()
    end_iso = end_dt.isoformat()
    summary = _extract_new_event_summary(extraction, location)
    if not summary:
        # Message only says e.g. "Chốt đổi sang 16h30 nhé" without a new event topic or venue -> ask which event!
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-create-topic-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            clarification_question=(
                "Tin nhắn chỉ nêu thay đổi giờ mà không có tên cuộc hẹn hoặc nội dung lịch mới. "
                "Vui lòng chọn cuộc hẹn cần cập nhật hoặc ghi rõ tên cuộc hẹn muốn tạo."
            ),
            clarification_reasons=["EVENT_NOT_FOUND", "MISSING_TOPIC_FOR_CREATE"],
            warnings=warnings,
        )

    # Reminders
    rem_primary: int | None = None
    rem_extras: list[int] = []
    if extraction.reminder_intent is not None and extraction.reminder_intent.minutes_before is not None:
        all_r = sorted({x for x in [extraction.reminder_intent.minutes_before, *extraction.reminder_intent.extra_minutes_before] if x > 0})
        if all_r:
            rem_primary = all_r[0]
            rem_extras = sorted(all_r[1:], reverse=True)
    extra_csv = ",".join(str(m) for m in rem_extras)

    # Gather primary evidence
    primary_ev: list[ChatEvidence] = []
    if ti.evidence is not None:
        primary_ev.append(ti.evidence)
    elif extraction.turns:
        t0 = extraction.turns[0]
        primary_ev.append(ChatEvidence(turn_index=t0.turn_index, speaker=t0.speaker, quote=t0.raw_line))
    date_ev = [date_intent.evidence] if (date_intent and date_intent.evidence) else primary_ev
    loc_ev = [extraction.location_intent.evidence] if (extraction.location_intent and extraction.location_intent.evidence) else primary_ev

    field_changes: list[FieldChange] = [
        FieldChange(
            field="summary",
            kind=FieldKind.CHANGE,
            before=None,
            after=summary,
            display_before="(Lịch mới)",
            display_after=summary,
            evidence=primary_ev,
            reason="Tạo cuộc hẹn mới từ nội dung hội thoại (chưa có trong bản lịch làm việc).",
        ),
        FieldChange(
            field="start_at",
            kind=FieldKind.CHANGE,
            before=None,
            after=start_iso,
            display_before="(Chưa có)",
            display_after=format_vn_datetime(start_iso),
            evidence=date_ev,
            reason=f"Đặt thời gian bắt đầu: {format_vn_datetime(start_iso)}.",
        ),
        FieldChange(
            field="end_at",
            kind=FieldKind.CHANGE,
            before=None,
            after=end_iso,
            display_before="(Chưa có)",
            display_after=format_vn_datetime(end_iso),
            evidence=primary_ev,
            reason=f"Đặt thời gian kết thúc: {format_vn_datetime(end_iso)}.",
        ),
    ]
    if location:
        field_changes.append(
            FieldChange(
                field="location",
                kind=FieldKind.CHANGE,
                before=None,
                after=location,
                display_before="(Chưa có)",
                display_after=location,
                evidence=loc_ev,
                reason=f"Đặt địa điểm: {location}.",
            )
        )
    if rem_primary is not None:
        rem_ev = [extraction.reminder_intent.evidence] if (extraction.reminder_intent and extraction.reminder_intent.evidence) else primary_ev
        field_changes.append(
            FieldChange(
                field="relative_reminder_minutes",
                kind=FieldKind.CHANGE,
                before=None,
                after=rem_primary,
                display_before="(Chưa có)",
                display_after=f"Trước {rem_primary} phút",
                evidence=rem_ev,
                reason=f"Thêm nhắc việc trước {rem_primary} phút.",
            )
        )
    if extra_csv:
        rem_ev = [extraction.reminder_intent.evidence] if (extraction.reminder_intent and extraction.reminder_intent.evidence) else primary_ev
        field_changes.append(
            FieldChange(
                field="extra_relative_reminders_csv",
                kind=FieldKind.CHANGE,
                before=None,
                after=extra_csv,
                display_before="(Chưa có)",
                display_after=f"Nhắc phụ trước {', '.join(str(m) + ' phút' for m in rem_extras)}",
                evidence=rem_ev,
                reason="Thêm tầng nhắc việc phụ theo hội thoại.",
            )
        )

    # Check conflicts against all existing events using a synthetic placeholder event
    synthetic_target = CalendarEvent(
        id=f"new-{proposal_id[:8]}",
        uid=f"new-{proposal_id[:8]}@slotmend.local",
        summary=summary,
        start_at=start_iso,
        end_at=end_iso,
        timezone=tz_name,
        location=location,
    )
    conflicts = _find_schedule_conflicts(synthetic_target, start_iso, end_iso, all_events)
    alt_slots = []
    if conflicts:
        dur_mins = max(15, int((end_dt - start_dt).total_seconds() // 60))
        fs_res = find_alternative_free_slots(
            all_events,
            start_iso,
            dur_mins,
            timezone_name=tz_name,
            exclude_event_id=None,
            max_suggestions=3,
        )
        alt_slots = fs_res.suggestions
    if conflicts:
        warnings.append(
            f"Lịch mới bị trùng giờ với {len(conflicts)} cuộc hẹn hiện có. "
            "Vui lòng xem cảnh báo xung đột hoặc chọn khung giờ trống gợi ý."
        )

    loc_part = f" tại {location}" if location else ""
    suggested_reply_vi = f"Đã lên lịch '{summary}' vào {format_vn_datetime(start_iso)}{loc_part}."

    fp_raw = json.dumps(
        {
            "op": "CREATE",
            "summary": summary.lower(),
            "start_at": start_iso,
            "end_at": end_iso,
            "location": location.lower(),
            "rem": rem_primary,
            "extra": extra_csv,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    fingerprint = "create-" + hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:24]

    return Proposal(
        proposal_id=proposal_id,
        proposal_fingerprint=fingerprint,
        outcome=ProposalOutcome.PROPOSE_CREATE,
        engine_mode=engine_mode,
        target_event_id=None,
        target_event_uid=None,
        target_summary=summary,
        base_version=0,
        base_snapshot={"timezone": tz_name},
        field_changes=field_changes,
        conflicts=conflicts,
        alternative_slots=alt_slots,
        suggested_reply_vi=suggested_reply_vi,
        warnings=warnings,
    )


def build_validated_proposal(
    extraction: ChatExtraction,
    match: MatchDecision,
    all_events: list[CalendarEvent],
    reference_date_str: str | None,
    timezone_str: str | None,
    engine_mode: EngineMode = EngineMode.RULES,
    detach_recurring_occurrence: bool = False,
    allow_create_new: bool = False,
) -> Proposal:
    """Step 3: Validate anchor date, timezone, ambiguity, conflicts, and produce a Proposal."""
    proposal_id = str(uuid.uuid4())
    warnings = list(extraction.warnings)

    # 1. Validate timezone format if provided
    effective_tz: str | None = timezone_str.strip() if timezone_str and timezone_str.strip() else None
    if effective_tz is not None:
        try:
            ZoneInfo(effective_tz)
        except ZoneInfoNotFoundError:
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-tz-{proposal_id[:8]}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                candidates=match.candidates,
                clarification_question=f"Múi giờ '{effective_tz}' không hợp lệ. Vui lòng nhập múi giờ IANA hợp lệ (ví dụ: Asia/Ho_Chi_Minh).",
                clarification_reasons=["INVALID_TIMEZONE"],
                warnings=warnings,
            )

    # 2. Parse explicit reference_date if provided
    ref_date: date | None = None
    if reference_date_str and reference_date_str.strip():
        try:
            ref_date = date.fromisoformat(reference_date_str.strip())
        except ValueError:
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-date-{proposal_id[:8]}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                candidates=match.candidates,
                clarification_question="Ngày gửi tin làm mốc không đúng định dạng YYYY-MM-DD.",
                clarification_reasons=["INVALID_REFERENCE_DATE"],
                warnings=warnings,
            )

    # 3. Check match guards (recurring / ambiguous / no match)
    if match.recurring_blocked and match.selected_event is not None and not detach_recurring_occurrence:
        ev = match.selected_event
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"recurring-{ev.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=ev.id,
            target_event_uid=ev.uid,
            target_summary=ev.summary,
            base_version=ev.version,
            base_snapshot=ev.mutable_snapshot(),
            candidates=match.candidates,
            clarification_question=match.reason,
            clarification_reasons=["RECURRING_UNSUPPORTED"],
            warnings=warnings,
        )

    if match.recurring_blocked and detach_recurring_occurrence:
        warnings.append(
            "Đang tách ngoại lệ đơn lẻ (RECURRENCE-ID) cho 1 buổi; chuỗi sự kiện lặp gốc (RRULE) sẽ được giữ nguyên hoàn toàn."
        )

    if match.ambiguous or match.no_match or match.selected_event is None:
        if allow_create_new and not match.ambiguous:
            return _build_create_proposal(
                proposal_id=proposal_id,
                extraction=extraction,
                all_events=all_events,
                ref_date=ref_date,
                effective_tz=effective_tz,
                engine_mode=engine_mode,
                warnings=warnings,
            )
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-match-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            candidates=match.candidates,
            clarification_question=match.reason,
            clarification_reasons=["AMBIGUOUS_EVENT" if match.ambiguous else "EVENT_NOT_FOUND"],
            warnings=warnings,
        )

    target = match.selected_event
    base_snap = target.mutable_snapshot()

    # 4. Missing timezone guard (when event had floating/no timezone AND user didn't supply timezone)
    if not target.has_explicit_timezone and effective_tz is None:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-missing-tz-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            field_changes=[
                FieldChange(
                    field="timezone",
                    kind=FieldKind.ASK,
                    before=None,
                    after=None,
                    display_before="Thiếu múi giờ trong tệp .ics",
                    display_after="Cần chọn múi giờ (ví dụ: Asia/Ho_Chi_Minh)",
                    reason="Sự kiện nhập vào không có múi giờ rõ ràng; SlotMend không tự đoán ngầm.",
                )
            ],
            clarification_question="Sự kiện này thiếu múi giờ trong tệp .ics. Bạn muốn áp dụng múi giờ nào (ví dụ: Asia/Ho_Chi_Minh)?",
            clarification_reasons=["MISSING_TIMEZONE"],
            warnings=warnings,
        )

    # 5. Unresolved conflict between turns
    if extraction.conflict_question:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-conflict-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            field_changes=[
                FieldChange(
                    field="conflict",
                    kind=FieldKind.ASK,
                    evidence=extraction.conflict_evidence,
                    reason=extraction.conflict_question,
                )
            ],
            clarification_question=extraction.conflict_question,
            clarification_reasons=["UNRESOLVED_CHAT_CONFLICT"],
            warnings=warnings,
        )

    # 5b. Invalid inverted time range guard (e.g. "20:00–18:00")
    if extraction.invalid_time_range_reason:
        ev_list = (
            [extraction.invalid_time_range_evidence]
            if extraction.invalid_time_range_evidence is not None
            else []
        )
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-range-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            field_changes=[
                FieldChange(
                    field="start_at",
                    kind=FieldKind.ASK,
                    before=target.start_at,
                    display_before=format_vn_datetime(target.start_at),
                    display_after="Khoảng giờ không hợp lệ",
                    evidence=ev_list,
                    reason=extraction.invalid_time_range_reason,
                )
            ],
            clarification_question=extraction.invalid_time_range_reason,
            clarification_reasons=["INVALID_TIME_RANGE"],
            warnings=warnings,
        )

    # 5c. Ambiguous multi-zone region mention (e.g. "giờ Mỹ" without ET/CT/PT)
    if extraction.ambiguous_timezone_phrase:
        ev_list = (
            [extraction.ambiguous_timezone_evidence]
            if extraction.ambiguous_timezone_evidence is not None
            else []
        )
        q = (
            f"Tin nhắn ghi '{extraction.ambiguous_timezone_phrase}' nhưng khu vực này có nhiều múi giờ. "
            "Bạn muốn dùng múi giờ cụ thể nào (ví dụ: America/New_York hay America/Los_Angeles)?"
        )
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-ambtz-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            field_changes=[
                FieldChange(
                    field="timezone",
                    kind=FieldKind.ASK,
                    display_before=target.timezone,
                    display_after="Cần chọn múi giờ cụ thể",
                    evidence=ev_list,
                    reason=q,
                )
            ],
            clarification_question=q,
            clarification_reasons=["AMBIGUOUS_TIMEZONE"],
            warnings=warnings,
        )

    # 6. Ambiguous 12-hour time ("7 giờ" without AM/PM evidence)
    if extraction.ambiguous_time_phrase:
        ev_list = (
            [extraction.ambiguous_time_evidence]
            if extraction.ambiguous_time_evidence is not None
            else []
        )
        t_int = extraction.time_intent
        h_num = t_int.hour if t_int else 7
        m_num = t_int.minute if t_int else 0
        opt_am = f"{h_num:02d}:{m_num:02d}"
        opt_pm = f"{h_num + 12:02d}:{m_num:02d}"
        q = (
            f"Tin nhắn ghi '{extraction.ambiguous_time_phrase}' nhưng chưa rõ buổi sáng hay tối. "
            f"Bạn muốn đổi thành {opt_am} hay {opt_pm}?"
        )
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-ampm-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            field_changes=[
                FieldChange(
                    field="start_at",
                    kind=FieldKind.ASK,
                    before=target.start_at,
                    display_before=format_vn_datetime(target.start_at),
                    display_after=f"{opt_am} hay {opt_pm}?",
                    evidence=ev_list,
                    reason="Thiếu ngữ cảnh sáng/chiều/tối; không tự suy diễn.",
                )
            ],
            clarification_question=q,
            clarification_reasons=["AMBIGUOUS_TIME_AMPM"],
            warnings=warnings,
        )

    # 7. Tentative / poll only without confirmation
    if extraction.tentative_only:
        ev_list = (
            [extraction.tentative_evidence]
            if extraction.tentative_evidence is not None
            else []
        )
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-tentative-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            field_changes=[
                FieldChange(
                    field="confirmation",
                    kind=FieldKind.ASK,
                    evidence=ev_list,
                    reason="Tin nhắn chỉ đang hỏi hoặc thăm dò, chưa có xác nhận chốt.",
                )
            ],
            clarification_question="Đoạn chat mới chỉ là đề xuất/thăm dò và chưa chốt. Bạn có chắc muốn cập nhật lịch chưa?",
            clarification_reasons=["TENTATIVE_UNCONFIRMED"],
            warnings=warnings,
        )

    # 8. Relative date requires explicit reference_date (never silently guess today for old chats!)
    if (
        extraction.date_intent is not None
        and not extraction.date_intent.is_keep
        and extraction.date_intent.kind in ("relative_days", "weekday")
        and ref_date is None
    ):
        ev_list = (
            [extraction.date_intent.evidence]
            if extraction.date_intent.evidence is not None
            else []
        )
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-refdate-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            field_changes=[
                FieldChange(
                    field="start_at",
                    kind=FieldKind.ASK,
                    before=target.start_at,
                    display_before=format_vn_datetime(target.start_at),
                    display_after=f"Cần ngày gửi tin để tính '{extraction.date_intent.raw_phrase}'",
                    evidence=ev_list,
                    reason="Không tự gán ngày hôm nay cho mốc ngày tương đối khi thiếu ngày gửi tin.",
                )
            ],
            clarification_question=(
                f"Đoạn chat nhắc ngày tương đối ('{extraction.date_intent.raw_phrase}') "
                "nhưng chưa có ngày gửi tin làm mốc. Vui lòng nhập ngày gửi tin."
            ),
            clarification_reasons=["MISSING_REFERENCE_DATE"],
            warnings=warnings,
        )

    # 9. Build concrete field changes (CHANGE vs KEEP)
    field_changes: list[FieldChange] = []
    tz_for_calc = effective_tz or target.timezone
    zone = ZoneInfo(tz_for_calc)

    cur_start = datetime.fromisoformat(target.start_at).astimezone(zone)
    cur_end = datetime.fromisoformat(target.end_at).astimezone(zone)
    duration = cur_end - cur_start

    # Cancellation
    if extraction.cancel_intent is not None and extraction.cancel_intent.cancelled:
        ev_list = [extraction.cancel_intent.evidence] if extraction.cancel_intent.evidence else []
        if target.status == EventStatus.CANCELLED:
            field_changes.append(
                FieldChange(
                    field="status",
                    kind=FieldKind.KEEP,
                    before=target.status.value,
                    after=target.status.value,
                    display_before="Đã hủy",
                    display_after="Đã hủy",
                    evidence=ev_list,
                    reason="Cuộc hẹn đã ở trạng thái hủy trước đó.",
                )
            )
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=_compute_fingerprint(target.uid, field_changes),
                outcome=ProposalOutcome.NO_CHANGE,
                engine_mode=engine_mode,
                target_event_id=target.id,
                target_event_uid=target.uid,
                target_summary=target.summary,
                base_version=target.version,
                base_snapshot=base_snap,
                field_changes=field_changes,
                candidates=match.candidates,
                warnings=warnings,
            )

        field_changes.append(
            FieldChange(
                field="status",
                kind=FieldKind.CHANGE,
                before=target.status.value,
                after=EventStatus.CANCELLED.value,
                display_before="Đang diễn ra (CONFIRMED)",
                display_after="Hủy cuộc hẹn (CANCELLED)",
                evidence=ev_list,
                reason="Hội thoại xác nhận hủy cuộc hẹn.",
            )
        )
        field_changes.append(
            FieldChange(
                field="start_at",
                kind=FieldKind.KEEP,
                before=target.start_at,
                after=target.start_at,
                display_before=format_vn_datetime(target.start_at),
                display_after=format_vn_datetime(target.start_at),
                reason="Giữ nguyên thông tin giờ gốc để lưu vết hủy.",
            )
        )
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=_compute_fingerprint(target.uid, field_changes),
            outcome=ProposalOutcome.PROPOSE_CANCEL,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            detach_recurring_occurrence=bool(target.is_recurring and detach_recurring_occurrence),
            base_version=target.version,
            base_snapshot=base_snap,
            field_changes=field_changes,
            candidates=match.candidates,
            warnings=warnings,
        )

    # Compute new date & time
    new_date = cur_start.date()
    date_evidence: list[ChatEvidence] = []
    if extraction.date_intent is not None and not extraction.date_intent.is_keep:
        anchor = ref_date or cur_start.date()
        try:
            new_date = _resolve_date(extraction.date_intent, anchor, cur_start.date())
        except _InvalidCalendarDateError as bad_date:
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-invalid-date-{target.uid}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                target_event_id=target.id,
                target_event_uid=target.uid,
                target_summary=target.summary,
                base_version=target.version,
                base_snapshot=base_snap,
                candidates=match.candidates,
                clarification_question=(
                    f"Ngày '{bad_date}' không tồn tại trên lịch. "
                    "Bạn xác nhận lại ngày chính xác muốn đổi nhé?"
                ),
                clarification_reasons=["INVALID_CALENDAR_DATE"],
                warnings=warnings,
            )
        if extraction.date_intent.evidence:
            date_evidence.append(extraction.date_intent.evidence)
        if (
            extraction.date_intent.kind == "explicit"
            and extraction.date_intent.stated_weekday is not None
            and new_date.weekday() != extraction.date_intent.stated_weekday
        ):
            vn_wd = [
                "Thứ Hai",
                "Thứ Ba",
                "Thứ Tư",
                "Thứ Năm",
                "Thứ Sáu",
                "Thứ Bảy",
                "Chủ Nhật",
            ]
            actual_wd_name = vn_wd[new_date.weekday()]
            stated_wd_name = vn_wd[extraction.date_intent.stated_weekday]
            date_str = f"{new_date.day:02d}/{new_date.month:02d}/{new_date.year}"
            q = (
                f"Ngày {date_str} thực tế là {actual_wd_name}, không phải {stated_wd_name} "
                f"như trong tin nhắn ('{extraction.date_intent.stated_weekday_phrase} {extraction.date_intent.raw_phrase}'). "
                f"Bạn muốn dời sang {stated_wd_name} hay {actual_wd_name} {date_str}?"
            )
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-wd-mismatch-{target.uid}-{date_str}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                target_event_id=target.id,
                target_event_uid=target.uid,
                target_summary=target.summary,
                base_version=target.version,
                base_snapshot=base_snap,
                candidates=match.candidates,
                field_changes=[
                    FieldChange(
                        field="start_at",
                        kind=FieldKind.ASK,
                        before=target.start_at,
                        display_before=format_vn_datetime(target.start_at),
                        display_after=f"Mâu thuẫn thứ ({stated_wd_name}) & ngày ({date_str} là {actual_wd_name})",
                        evidence=date_evidence,
                        reason=q,
                    )
                ],
                clarification_question=q,
                clarification_reasons=["WEEKDAY_DATE_MISMATCH"],
                warnings=warnings,
            )
    elif (
        extraction.date_intent is not None
        and extraction.date_intent.is_keep
        and extraction.date_intent.evidence
    ):
        date_evidence.append(extraction.date_intent.evidence)

    new_hour = cur_start.hour
    new_minute = cur_start.minute
    time_evidence: list[ChatEvidence] = []
    delta_applied = False
    tz_conversion_note: str | None = None
    src_tz_zone: ZoneInfo | None = None

    if extraction.time_intent is not None:
        if extraction.time_intent.evidence:
            time_evidence.append(extraction.time_intent.evidence)
        if not extraction.time_intent.is_keep:
            new_hour = extraction.time_intent.hour
            new_minute = extraction.time_intent.minute
            if extraction.time_intent.source_timezone:
                src_tz_name = extraction.time_intent.source_timezone
                src_tz_zone = ZoneInfo(src_tz_name)
                if src_tz_name != tz_for_calc:
                    src_dt = datetime(
                        new_date.year, new_date.month, new_date.day, new_hour, new_minute, tzinfo=src_tz_zone
                    )
                    converted = src_dt.astimezone(zone)
                    new_date = converted.date()
                    new_hour = converted.hour
                    new_minute = converted.minute
                    tz_conversion_note = (
                        f"Quy đổi từ {src_dt.strftime('%H:%M')} {src_tz_name} "
                        f"sang {converted.strftime('%H:%M')} {tz_for_calc}"
                    )
    if extraction.time_delta_intent is not None:
        if extraction.time_delta_intent.evidence:
            time_evidence.append(extraction.time_delta_intent.evidence)
        shifted_dt = datetime(
            new_date.year, new_date.month, new_date.day, new_hour, new_minute, tzinfo=zone
        ) + timedelta(minutes=extraction.time_delta_intent.delta_minutes)
        new_date = shifted_dt.date()
        new_hour = shifted_dt.hour
        new_minute = shifted_dt.minute
        delta_applied = True

    new_start_naive = datetime(
        new_date.year,
        new_date.month,
        new_date.day,
        new_hour,
        new_minute,
    )
    dst_gap, dst_fold = _check_dst_wall_time(new_start_naive, zone)
    if dst_gap:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"ask-dst-gap-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=engine_mode,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            candidates=match.candidates,
            clarification_question=(
                f"Khung giờ {new_start_naive.strftime('%d/%m/%Y %H:%M')} không tồn tại "
                f"tại múi giờ {tz_for_calc} do chuyển giờ mùa hè (DST). "
                "Bạn muốn chọn giờ nào sau khi chuyển giờ?"
            ),
            clarification_reasons=["DST_NONEXISTENT_TIME"],
            warnings=warnings,
        )
    if dst_fold:
        warnings.append(
            f"Lưu ý DST: mốc {new_start_naive.strftime('%d/%m/%Y %H:%M')} tại {tz_for_calc} "
            "xuất hiện 2 lần do lùi giờ mùa đông; SlotMend tạm chọn lần xuất hiện đầu tiên."
        )
    new_start = new_start_naive.replace(tzinfo=zone, fold=0)

    # Compute end time: explicit end_time_intent > duration_intent > preserve original duration
    end_evidence: list[ChatEvidence] = []
    explicit_end_reason: str | None = None
    if extraction.end_time_intent is not None:
        if extraction.end_time_intent.evidence:
            end_evidence.append(extraction.end_time_intent.evidence)
        end_zone = ZoneInfo(extraction.end_time_intent.source_timezone) if extraction.end_time_intent.source_timezone else zone
        raw_end_dt = datetime(
            new_start.year,
            new_start.month,
            new_start.day,
            extraction.end_time_intent.hour,
            extraction.end_time_intent.minute,
            tzinfo=end_zone,
        ).astimezone(zone)
        if raw_end_dt <= new_start:
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"ask-end-{target.uid}",
                outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                engine_mode=engine_mode,
                target_event_id=target.id,
                target_event_uid=target.uid,
                target_summary=target.summary,
                base_version=target.version,
                base_snapshot=base_snap,
                candidates=match.candidates,
                clarification_question="Giờ kết thúc đề xuất không muộn hơn giờ bắt đầu. Vui lòng kiểm tra lại.",
                clarification_reasons=["INVALID_TIME_RANGE"],
                warnings=warnings,
            )
        new_end = raw_end_dt
        explicit_end_reason = f"Cập nhật giờ kết thúc theo hội thoại ({new_end.strftime('%H:%M')})."
    elif extraction.duration_intent is not None:
        if extraction.duration_intent.evidence:
            end_evidence.append(extraction.duration_intent.evidence)
        if extraction.duration_intent.is_delta:
            delta_m = extraction.duration_intent.minutes
            new_end = new_start + duration + timedelta(minutes=delta_m)
            if new_end <= new_start:
                return Proposal(
                    proposal_id=proposal_id,
                    proposal_fingerprint=f"ask-dur-delta-{target.uid}",
                    outcome=ProposalOutcome.NEEDS_CLARIFICATION,
                    engine_mode=engine_mode,
                    target_event_id=target.id,
                    target_event_uid=target.uid,
                    target_summary=target.summary,
                    base_version=target.version,
                    base_snapshot=base_snap,
                    clarification_question=(
                        f"Rút ngắn {abs(delta_m)} phút sẽ làm giờ kết thúc không muộn hơn giờ bắt đầu. "
                        "Bạn muốn thời lượng mới là bao nhiêu phút?"
                    ),
                    clarification_reasons=["INVALID_DURATION_DELTA"],
                    candidates=match.candidates,
                )
            explicit_end_reason = (
                f"Kéo dài thời lượng thêm {delta_m} phút."
                if delta_m > 0
                else f"Rút ngắn thời lượng bớt {abs(delta_m)} phút."
            )
        else:
            new_end = new_start + timedelta(minutes=extraction.duration_intent.minutes)
            explicit_end_reason = f"Cập nhật thời lượng thành {extraction.duration_intent.minutes} phút."
    else:
        new_end = new_start + duration

    new_start_iso = new_start.isoformat()
    new_end_iso = new_end.isoformat()

    dt_evidence = date_evidence + [e for e in time_evidence if e not in date_evidence]
    all_end_evidence = end_evidence or dt_evidence

    if new_start != cur_start:
        reason_parts: list[str] = []
        if new_date != cur_start.date():
            reason_parts.append(f"Đổi ngày sang {format_vn_date(new_date)}")
        if tz_conversion_note:
            reason_parts.append(tz_conversion_note)
        elif delta_applied and extraction.time_delta_intent is not None:
            mins = extraction.time_delta_intent.delta_minutes
            direction = "lùi" if mins > 0 else "đẩy sớm"
            reason_parts.append(f"Dịch giờ {direction} {abs(mins)} phút sang {new_hour:02d}:{new_minute:02d}")
        elif (new_hour, new_minute) != (cur_start.hour, cur_start.minute):
            reason_parts.append(f"Đổi giờ sang {new_hour:02d}:{new_minute:02d}")
        else:
            reason_parts.append(f"Giữ nguyên giờ {cur_start.strftime('%H:%M')}")

        field_changes.append(
            FieldChange(
                field="start_at",
                kind=FieldKind.CHANGE,
                before=target.start_at,
                after=new_start_iso,
                display_before=format_vn_datetime(target.start_at),
                display_after=format_vn_datetime(new_start_iso),
                evidence=dt_evidence,
                reason="; ".join(reason_parts) + ".",
            )
        )
        field_changes.append(
            FieldChange(
                field="end_at",
                kind=FieldKind.CHANGE,
                before=target.end_at,
                after=new_end_iso,
                display_before=format_vn_datetime(target.end_at),
                display_after=format_vn_datetime(new_end_iso),
                evidence=all_end_evidence,
                reason=explicit_end_reason
                or f"Tự động giữ nguyên thời lượng ({int(duration.total_seconds() // 60)} phút).",
            )
        )
    else:
        keep_reason = (
            "Hội thoại xác nhận giữ nguyên giờ/ngày hiện tại."
            if dt_evidence or extraction.explicit_no_change
            else "Giữ nguyên ngày và giờ hiện tại."
        )
        field_changes.append(
            FieldChange(
                field="start_at",
                kind=FieldKind.KEEP,
                before=target.start_at,
                after=target.start_at,
                display_before=format_vn_datetime(target.start_at),
                display_after=format_vn_datetime(target.start_at),
                evidence=dt_evidence or ([extraction.no_change_evidence] if extraction.no_change_evidence else []),
                reason=keep_reason,
            )
        )
        if new_end != cur_end:
            field_changes.append(
                FieldChange(
                    field="end_at",
                    kind=FieldKind.CHANGE,
                    before=target.end_at,
                    after=new_end_iso,
                    display_before=format_vn_datetime(target.end_at),
                    display_after=format_vn_datetime(new_end_iso),
                    evidence=all_end_evidence,
                    reason=explicit_end_reason or "Cập nhật giờ kết thúc.",
                )
            )

    # Location
    if extraction.location_intent is not None:
        loc_ev = [extraction.location_intent.evidence] if extraction.location_intent.evidence else []
        if extraction.location_intent.is_keep or extraction.location_intent.value.lower() == target.location.lower():
            field_changes.append(
                FieldChange(
                    field="location",
                    kind=FieldKind.KEEP,
                    before=target.location,
                    after=target.location,
                    display_before=target.location or "(Chưa có)",
                    display_after=target.location or "(Chưa có)",
                    evidence=loc_ev,
                    reason="Giữ nguyên địa điểm hiện tại.",
                )
            )
        else:
            field_changes.append(
                FieldChange(
                    field="location",
                    kind=FieldKind.CHANGE,
                    before=target.location,
                    after=extraction.location_intent.value,
                    display_before=target.location or "(Chưa có)",
                    display_after=extraction.location_intent.value,
                    evidence=loc_ev,
                    reason="Đổi địa điểm theo tin đã chốt.",
                )
            )
    else:
        field_changes.append(
            FieldChange(
                field="location",
                kind=FieldKind.KEEP,
                before=target.location,
                after=target.location,
                display_before=target.location or "(Chưa có)",
                display_after=target.location or "(Chưa có)",
                reason="Không có yêu cầu đổi địa điểm.",
            )
        )

    # Relative reminder tiers (kept strictly separate from fixed_reminders)
    if extraction.reminder_intent is not None:
        rem_ev = [extraction.reminder_intent.evidence] if extraction.reminder_intent.evidence else []
        ri = extraction.reminder_intent
        if ri.minutes_before is None:
            new_rem: int | None = None
            new_extras: list[int] = []
        else:
            all_new: set[int] = {ri.minutes_before, *ri.extra_minutes_before}
            if ri.is_additive:
                all_new.update(target.all_relative_reminders())
            ordered = sorted(x for x in all_new if x > 0)
            new_rem = ordered[0] if ordered else None
            new_extras = sorted([x for x in ordered if x != new_rem], reverse=True)

        old_extra_csv = ",".join(
            str(m) for m in sorted({int(x) for x in target.extra_relative_reminders if int(x) > 0}, reverse=True)
        )
        new_extra_csv = ",".join(str(m) for m in new_extras)

        if new_rem != target.relative_reminder_minutes:
            display_after = (
                f"Trước {new_rem} phút (không sửa nhắc cố định)"
                if new_rem is not None
                else "(Tắt nhắc tương đối · giữ nguyên nhắc cố định)"
            )
            reason = (
                "Cập nhật nhắc việc tương đối riêng biệt; các nhắc cố định được giữ nguyên."
                if new_rem is not None
                else "Tắt nhắc việc tương đối theo tin đã chốt; các nhắc cố định được giữ nguyên."
            )
            field_changes.append(
                FieldChange(
                    field="relative_reminder_minutes",
                    kind=FieldKind.CHANGE,
                    before=target.relative_reminder_minutes,
                    after=new_rem,
                    display_before=(
                        f"Trước {target.relative_reminder_minutes} phút"
                        if target.relative_reminder_minutes is not None
                        else "(Chưa có nhắc tương đối)"
                    ),
                    display_after=display_after,
                    evidence=rem_ev,
                    reason=reason,
                )
            )
        else:
            field_changes.append(
                FieldChange(
                    field="relative_reminder_minutes",
                    kind=FieldKind.KEEP,
                    before=target.relative_reminder_minutes,
                    after=target.relative_reminder_minutes,
                    display_before=f"Trước {target.relative_reminder_minutes} phút",
                    display_after=f"Trước {target.relative_reminder_minutes} phút",
                    evidence=rem_ev,
                    reason="Nhắc việc tương đối đã giống như đề xuất.",
                )
            )

        if new_extra_csv != old_extra_csv:
            field_changes.append(
                FieldChange(
                    field="extra_relative_reminders_csv",
                    kind=FieldKind.CHANGE,
                    before=old_extra_csv,
                    after=new_extra_csv,
                    display_before=(
                        ", ".join(f"Trước {x} phút" for x in old_extra_csv.split(",") if x)
                        if old_extra_csv
                        else "(Chưa có tầng nhắc bổ sung)"
                    ),
                    display_after=(
                        ", ".join(f"Trước {x} phút" for x in new_extra_csv.split(",") if x)
                        if new_extra_csv
                        else "(Đã tắt các tầng nhắc bổ sung)"
                    ),
                    evidence=rem_ev,
                    reason="Cập nhật các tầng nhắc tương đối bổ sung (không sửa nhắc cố định).",
                )
            )

    has_changes = any(fc.kind == FieldKind.CHANGE for fc in field_changes)
    outcome = ProposalOutcome.PROPOSE_UPDATE if has_changes else ProposalOutcome.NO_CHANGE

    conflicts = (
        _find_schedule_conflicts(target, new_start_iso, new_end_iso, all_events)
        if new_start != cur_start
        else []
    )
    alternative_slots = []
    suggested_reply_vi: str | None = None
    if conflicts:
        dur_mins = max(15, int((new_end - new_start).total_seconds() // 60))
        fs_res = find_alternative_free_slots(
            all_events,
            new_start_iso,
            dur_mins,
            timezone_name=tz_for_calc,
            exclude_event_id=target.id,
            max_suggestions=3,
            conflicts=conflicts,
        )
        alternative_slots = fs_res.suggestions
        suggested_reply_vi = fs_res.reply_draft_vi or None

    return Proposal(
        proposal_id=proposal_id,
        proposal_fingerprint=_compute_fingerprint(target.uid, field_changes),
        outcome=outcome,
        engine_mode=engine_mode,
        target_event_id=target.id,
        target_event_uid=target.uid,
        target_summary=target.summary,
        detach_recurring_occurrence=bool(target.is_recurring and detach_recurring_occurrence),
        base_version=target.version,
        base_snapshot=base_snap,
        field_changes=field_changes,
        conflicts=conflicts,
        alternative_slots=alternative_slots,
        suggested_reply_vi=suggested_reply_vi,
        candidates=match.candidates,
        warnings=warnings,
    )
