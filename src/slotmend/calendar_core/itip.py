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
from datetime import UTC, datetime, timedelta
from typing import Literal

from icalendar import Alarm, Calendar, Event, vCalAddress, vDDDTypes

from slotmend.contracts import CalendarEvent, EventStatus, ItipExportResult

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
