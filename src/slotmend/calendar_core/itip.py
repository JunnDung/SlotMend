"""RFC 5546 iTIP (iCalendar Transport-Independent Interoperability Protocol) update/cancel builder.

Generates standards-compliant single-event iTIP messages (`METHOD:REQUEST`, `METHOD:CANCEL`,
`METHOD:PUBLISH`) with matching `UID`, UTC `DTSTAMP`, monotonic `SEQUENCE`, optional
`RECURRENCE-ID` for detached single-occurrence overrides, and CRLF-injection-safe
`ORGANIZER`/`ATTENDEE` properties.

Privacy & safety invariants:
- Never sends email or connects externally; generates a local `.ics` file for user review.
- Refuses to mutate a recurring master `RRULE` series (detached `RECURRENCE-ID` exceptions only).
- Validates email addresses strictly against RFC header/CRLF injection.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from icalendar import Alarm, Calendar, Event, vCalAddress, vDDDTypes

from slotmend.calendar_core.free_slots import find_alternative_free_slots
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.contracts import (
    CalendarEvent,
    ChatEvidence,
    EngineMode,
    EventStatus,
    FieldChange,
    FieldKind,
    ItipExportResult,
    Proposal,
    ProposalOutcome,
    SnapshotValue,
)
from slotmend.detection.validator import _compute_fingerprint, _find_schedule_conflicts

_SAFE_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9_\-]+")


def _validate_email(addr: str) -> str:
    cleaned = addr.strip()
    if any(ch in cleaned for ch in ("\r", "\n", ";", ",")) or not _SAFE_EMAIL_RE.fullmatch(cleaned):
        raise ValueError("Địa chỉ email không hợp lệ cho trường ORGANIZER/ATTENDEE (RFC 5546).")
    return cleaned


def _slug_uid(uid: str) -> str:
    base = _SAFE_FILENAME_RE.sub("-", uid.split("@")[0]).strip("-")
    return (base or "event")[:40]


def build_itip_message(
    event: CalendarEvent,
    *,
    method: Literal["AUTO", "REQUEST", "CANCEL", "PUBLISH"] = "AUTO",
    organizer_email: str | None = None,
    attendee_emails: list[str] | None = None,
    comment: str | None = None,
) -> ItipExportResult:
    """Build an RFC 5546 iTIP `.ics` delta message for an approved update or cancellation."""
    if event.is_recurring and not event.recurrence_id:
        raise ValueError(
            "Không xuất cập nhật iTIP trên toàn bộ chuỗi lặp RRULE. "
            "Hãy tách ngoại lệ 1 buổi (RECURRENCE-ID) trước khi xuất."
        )

    resolved_method: Literal["REQUEST", "CANCEL", "PUBLISH"]
    if method == "AUTO":
        resolved_method = "CANCEL" if event.status == EventStatus.CANCELLED else "REQUEST"
    else:
        resolved_method = method

    if resolved_method == "CANCEL" and event.status != EventStatus.CANCELLED:
        # Honor explicit CANCEL request by marking STATUS:CANCELLED in the iTIP payload
        effective_status = "CANCELLED"
    elif resolved_method == "CANCEL":
        effective_status = "CANCELLED"
    else:
        effective_status = "CONFIRMED" if event.status != EventStatus.CANCELLED else "CANCELLED"

    # RFC 5546: REQUEST/CANCEL updates must have SEQUENCE >= 1 when modifying an existing event
    seq = max(1, int(event.sequence)) if resolved_method in ("REQUEST", "CANCEL") else int(event.sequence)

    cal = Calendar()
    cal.add("prodid", "-//SlotMend//RFC5546 iTIP Export 1.1//VN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", resolved_method)

    vevent = Event()
    ical_uid = event.parent_uid if (event.parent_uid and event.recurrence_id) else event.uid
    is_detached = bool(event.parent_uid and event.recurrence_id)

    vevent.add("uid", ical_uid)
    vevent.add("dtstamp", datetime.now(UTC))
    vevent.add("sequence", seq)
    vevent.add("summary", event.summary)
    vevent.add("dtstart", datetime.fromisoformat(event.start_at))
    vevent.add("dtend", datetime.fromisoformat(event.end_at))
    vevent.add("status", effective_status)

    if is_detached and event.recurrence_id:
        vevent.add("recurrence-id", datetime.fromisoformat(event.recurrence_id))
    if event.location:
        vevent.add("location", event.location)
    if event.notes:
        vevent.add("description", event.notes)
    if comment and comment.strip():
        clean_comment = comment.replace("\r", " ").replace("\n", " ").strip()
        vevent.add("comment", clean_comment)

    if organizer_email and organizer_email.strip():
        org_addr = _validate_email(organizer_email)
        org = vCalAddress(f"mailto:{org_addr}")
        vevent.add("organizer", org)

    if attendee_emails:
        seen: set[str] = set()
        for raw_att in attendee_emails:
            if not raw_att or not raw_att.strip():
                continue
            att_addr = _validate_email(raw_att)
            low = att_addr.lower()
            if low in seen:
                continue
            seen.add(low)
            att = vCalAddress(f"mailto:{att_addr}")
            att.params["PARTSTAT"] = "NEEDS-ACTION"
            att.params["RSVP"] = "TRUE"
            vevent.add("attendee", att)

    # Preserve alarms on active REQUEST/PUBLISH messages (omit on CANCEL per RFC 5546)
    if resolved_method != "CANCEL":
        for fr in event.fixed_reminders:
            alarm = Alarm()
            alarm.add("action", fr.action or "DISPLAY")
            alarm.add("description", fr.description or "Reminder")
            try:
                alarm.add("trigger", vDDDTypes.from_ical(fr.trigger))
            except Exception:
                alarm.add("trigger", fr.trigger, encode=False)
            vevent.add_component(alarm)
        if event.relative_reminder_minutes is not None:
            rel_alarm = Alarm()
            rel_alarm.add("action", "DISPLAY")
            rel_alarm.add("description", "Nhắc rời nhà (SlotMend)")
            rel_alarm.add("trigger", timedelta(minutes=-event.relative_reminder_minutes))
            vevent.add_component(rel_alarm)

    cal.add_component(vevent)
    ics_text = cal.to_ical().decode("utf-8")
    method_tag = resolved_method.lower()
    filename = f"slotmend-itip-{method_tag}-{_slug_uid(ical_uid)}.ics"

    warning = (
        f"Bản cập nhật chuẩn RFC 5546 iTIP (METHOD:{resolved_method}, UID giữ nguyên, SEQUENCE={seq}). "
        "Khi mở trong Apple Calendar, Outlook hoặc Thunderbird, ứng dụng sẽ cập nhật đúng cuộc hẹn "
        "theo UID thay vì tạo bản sao mới (tùy ứng dụng lịch hỗ trợ iTIP)."
    )
    return ItipExportResult(
        filename=filename,
        method=resolved_method,
        uid=ical_uid,
        sequence=seq,
        is_detached_exception=is_detached,
        ics_content=ics_text,
        warning=warning,
    )


def _same_instant(a: str | None, b: str | None) -> bool:
    if a == b:
        return True
    if not a or not b:
        return False
    try:
        da = datetime.fromisoformat(a)
        db = datetime.fromisoformat(b)
        if da.tzinfo is not None and db.tzinfo is not None:
            return da.astimezone(UTC) == db.astimezone(UTC)
        return da == db
    except ValueError:
        return a == b


def _snapshot_for_event(ev: CalendarEvent) -> dict[str, SnapshotValue]:
    return {
        "summary": ev.summary,
        "start_at": ev.start_at,
        "end_at": ev.end_at,
        "location": ev.location,
        "notes": ev.notes,
        "status": ev.status.value,
        "relative_reminder_minutes": ev.relative_reminder_minutes,
    }


def _match_itip_target(
    incoming: CalendarEvent, all_events: list[CalendarEvent]
) -> CalendarEvent | None:
    if incoming.parent_uid and incoming.recurrence_id:
        for ev in all_events:
            if ev.uid == incoming.uid:
                return ev
            if (
                ev.parent_uid == incoming.parent_uid
                and ev.recurrence_id
                and _same_instant(ev.recurrence_id, incoming.recurrence_id)
            ):
                return ev
        return None
    for ev in all_events:
        if ev.uid == incoming.uid and not ev.recurrence_id:
            return ev
    for ev in all_events:
        if ev.uid == incoming.uid:
            return ev
    return None


def inspect_itip_to_proposal(
    ics_bytes: bytes,
    all_events: list[CalendarEvent],
    *,
    default_timezone: str = "Asia/Ho_Chi_Minh",
) -> Proposal:
    """Parse an inbound RFC 5546 iTIP message into a reviewable Proposal (never mutates directly)."""
    proposal_id = str(uuid.uuid4())
    ics_bytes = ics_bytes.replace(b"\r\r\n", b"\r\n")

    try:
        cal = Calendar.from_ical(ics_bytes)
    except Exception:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-bad-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=EngineMode.ITIP,
            clarification_question="Tệp iTIP .ics không hợp lệ hoặc bị hỏng cấu trúc.",
            clarification_reasons=["ITIP_MALFORMED"],
        )

    raw_method = str(cal.get("METHOD", "PUBLISH")).strip().upper()
    if raw_method not in {"REQUEST", "CANCEL", "COUNTER", "PUBLISH"}:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-method-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=EngineMode.ITIP,
            clarification_question=(
                f"Phương thức iTIP METHOD:{raw_method} chưa được hỗ trợ. "
                "SlotMend hỗ trợ METHOD:REQUEST, METHOD:CANCEL, METHOD:COUNTER và METHOD:PUBLISH."
            ),
            clarification_reasons=["ITIP_UNSUPPORTED_METHOD"],
        )

    comment_text = ""
    for comp in cal.walk():
        if comp.name == "VEVENT":
            c_raw = comp.get("COMMENT")
            if c_raw is not None:
                comment_text = str(c_raw).replace("\r", " ").replace("\n", " ").strip()
            break

    parsed_events, issues = parse_ics_bytes(ics_bytes, default_timezone=default_timezone)
    if not parsed_events:
        issue_note = issues[0].message if issues else "Không có mục VEVENT nào trong gói iTIP."
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-empty-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=EngineMode.ITIP,
            clarification_question=f"Không thể đọc sự kiện từ gói iTIP: {issue_note}",
            clarification_reasons=["ITIP_MALFORMED"],
        )

    if len(parsed_events) > 1:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-multi-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=EngineMode.ITIP,
            clarification_question=(
                f"Gói iTIP chứa {len(parsed_events)} sự kiện. "
                "Vui lòng gửi tệp iTIP đơn sự kiện (1 VEVENT) để duyệt thay đổi an toàn."
            ),
            clarification_reasons=["ITIP_MULTIPLE_EVENTS"],
        )

    incoming = parsed_events[0]
    target = _match_itip_target(incoming, all_events)
    if target is None:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-unknown-{proposal_id[:8]}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=EngineMode.ITIP,
            clarification_question=(
                "Không tìm thấy cuộc hẹn khớp UID trong bản lịch làm việc cục bộ. "
                "SlotMend không tự tạo cuộc hẹn mới từ gói iTIP."
            ),
            clarification_reasons=["ITIP_UNKNOWN_UID"],
        )

    base_snap = _snapshot_for_event(target)

    if target.is_recurring and not target.recurrence_id and not incoming.recurrence_id:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-recur-{target.uid}",
            outcome=ProposalOutcome.NEEDS_CLARIFICATION,
            engine_mode=EngineMode.ITIP,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            clarification_question=(
                f"Cuộc hẹn '{target.summary}' là lịch lặp RRULE. "
                "SlotMend không chỉnh cả chuỗi lặp từ gói iTIP khi thiếu RECURRENCE-ID."
            ),
            clarification_reasons=["UNSUPPORTED_RECURRING"],
        )

    quote = f"RFC 5546 iTIP METHOD:{raw_method} (SEQUENCE={incoming.sequence})"
    if comment_text:
        quote = f"{quote} — Ghi chú: {comment_text}"
    ev_ref = ChatEvidence(turn_index=0, speaker="iTIP", quote=quote)

    # RFC 5546 §2.1.4: ignore stale/out-of-order SEQUENCE for REQUEST/CANCEL/PUBLISH
    if raw_method in {"REQUEST", "CANCEL", "PUBLISH"} and incoming.sequence < target.sequence:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-stale-{target.uid}-{incoming.sequence}",
            outcome=ProposalOutcome.NO_CHANGE,
            engine_mode=EngineMode.ITIP,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            warnings=[
                f"Gói iTIP cũ hơn bản hiện tại (SEQUENCE={incoming.sequence} < {target.sequence}); "
                "giữ nguyên lịch hiện có theo RFC 5546 §2.1.4 (STALE_ITIP_SEQUENCE)."
            ],
        )

    warnings: list[str] = []
    if raw_method == "COUNTER":
        warnings.append(
            "Đây là đề xuất giờ thay thế (RFC 5546 METHOD:COUNTER) từ người tham dự — "
            "cần bạn xem và duyệt trước khi cập nhật lịch."
        )

    if raw_method == "CANCEL" or incoming.status == EventStatus.CANCELLED:
        if target.status == EventStatus.CANCELLED:
            return Proposal(
                proposal_id=proposal_id,
                proposal_fingerprint=f"itip-already-cancel-{target.uid}",
                outcome=ProposalOutcome.NO_CHANGE,
                engine_mode=EngineMode.ITIP,
                target_event_id=target.id,
                target_event_uid=target.uid,
                target_summary=target.summary,
                base_version=target.version,
                base_snapshot=base_snap,
                warnings=["Cuộc hẹn đã ở trạng thái CANCELLED trước đó."],
            )
        cancel_changes = [
            FieldChange(
                field="status",
                kind=FieldKind.CHANGE,
                before=target.status.value,
                after=EventStatus.CANCELLED.value,
                reason=f"Gói iTIP METHOD:{raw_method} đề xuất hủy cuộc hẹn (cần bạn duyệt).",
                evidence=[ev_ref],
            ),
            FieldChange(
                field="start_at",
                kind=FieldKind.KEEP,
                before=target.start_at,
                after=target.start_at,
                reason="Giữ nguyên mốc giờ gốc để đối chiếu và hoàn tác.",
                evidence=[],
            ),
            FieldChange(
                field="location",
                kind=FieldKind.KEEP,
                before=target.location,
                after=target.location,
                reason="Giữ nguyên địa điểm gốc.",
                evidence=[],
            ),
        ]
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=_compute_fingerprint(target.uid, cancel_changes),
            outcome=ProposalOutcome.PROPOSE_CANCEL,
            engine_mode=EngineMode.ITIP,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            field_changes=cancel_changes,
            warnings=warnings,
        )

    # Compare tracked fields for REQUEST / COUNTER / PUBLISH
    field_changes: list[FieldChange] = []
    changed_count = 0

    def _add_field(
        field_name: str,
        before_val: SnapshotValue,
        after_val: SnapshotValue,
        is_same: bool,
        change_reason: str,
        keep_reason: str,
    ) -> None:
        nonlocal changed_count
        if is_same:
            field_changes.append(
                FieldChange(
                    field=field_name,
                    kind=FieldKind.KEEP,
                    before=before_val,
                    after=before_val,
                    reason=keep_reason,
                    evidence=[],
                )
            )
        else:
            changed_count += 1
            field_changes.append(
                FieldChange(
                    field=field_name,
                    kind=FieldKind.CHANGE,
                    before=before_val,
                    after=after_val,
                    reason=change_reason,
                    evidence=[ev_ref],
                )
            )

    same_start = _same_instant(target.start_at, incoming.start_at)
    same_end = _same_instant(target.end_at, incoming.end_at)
    _add_field(
        "start_at",
        target.start_at,
        incoming.start_at,
        same_start,
        f"Cập nhật giờ bắt đầu theo gói iTIP METHOD:{raw_method}.",
        "Giữ nguyên giờ bắt đầu.",
    )
    _add_field(
        "end_at",
        target.end_at,
        incoming.end_at,
        same_end,
        f"Cập nhật giờ kết thúc theo gói iTIP METHOD:{raw_method}.",
        "Giữ nguyên giờ kết thúc.",
    )
    _add_field(
        "location",
        target.location,
        incoming.location,
        target.location.strip() == incoming.location.strip(),
        f"Cập nhật địa điểm theo gói iTIP METHOD:{raw_method}.",
        "Giữ nguyên địa điểm.",
    )
    if target.summary.strip() != incoming.summary.strip():
        _add_field(
            "summary",
            target.summary,
            incoming.summary,
            False,
            f"Cập nhật tiêu đề theo gói iTIP METHOD:{raw_method}.",
            "Giữ nguyên tiêu đề.",
        )
    if target.notes.strip() != incoming.notes.strip():
        _add_field(
            "notes",
            target.notes,
            incoming.notes,
            False,
            f"Cập nhật ghi chú theo gói iTIP METHOD:{raw_method}.",
            "Giữ nguyên ghi chú.",
        )

    if changed_count == 0:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"itip-noop-{target.uid}-{incoming.sequence}",
            outcome=ProposalOutcome.NO_CHANGE,
            engine_mode=EngineMode.ITIP,
            target_event_id=target.id,
            target_event_uid=target.uid,
            target_summary=target.summary,
            base_version=target.version,
            base_snapshot=base_snap,
            field_changes=field_changes,
            warnings=warnings or ["Gói iTIP không có thay đổi nào so với bản lịch hiện tại."],
        )

    proposed_start = incoming.start_at if not same_start else target.start_at
    proposed_end = incoming.end_at if not same_end else target.end_at
    conflicts = (
        _find_schedule_conflicts(target, proposed_start, proposed_end, all_events)
        if (not same_start or not same_end)
        else []
    )
    alt_slots = []
    suggested_reply_vi = None
    if conflicts:
        try:
            ps = datetime.fromisoformat(proposed_start)
            pe = datetime.fromisoformat(proposed_end)
            dur_mins = max(15, int((pe - ps).total_seconds() // 60))
            fs_res = find_alternative_free_slots(
                all_events,
                proposed_start,
                dur_mins,
                timezone_name=target.timezone or default_timezone,
                exclude_event_id=target.id,
                max_suggestions=3,
                conflicts=conflicts,
            )
            alt_slots = fs_res.suggestions
            suggested_reply_vi = fs_res.reply_draft_vi or None
        except Exception:
            alt_slots = []

    return Proposal(
        proposal_id=proposal_id,
        proposal_fingerprint=_compute_fingerprint(target.uid, field_changes),
        outcome=ProposalOutcome.PROPOSE_UPDATE,
        engine_mode=EngineMode.ITIP,
        target_event_id=target.id,
        target_event_uid=target.uid,
        target_summary=target.summary,
        base_version=target.version,
        base_snapshot=base_snap,
        field_changes=field_changes,
        conflicts=conflicts,
        alternative_slots=alt_slots,
        suggested_reply_vi=suggested_reply_vi,
        warnings=warnings,
    )
