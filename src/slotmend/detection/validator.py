"""Step 3: Pre-apply resolver, absolute-date formatter, overlap checker, and Proposal builder."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, date, datetime, timedelta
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


def build_validated_proposal(
    extraction: ChatExtraction,
    match: MatchDecision,
    all_events: list[CalendarEvent],
    reference_date_str: str | None,
    timezone_str: str | None,
    engine_mode: EngineMode = EngineMode.RULES,
    detach_recurring_occurrence: bool = False,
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
