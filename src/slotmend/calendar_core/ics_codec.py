"""RFC 5545 .ics parser and copy exporter with identity & recurring-event safety."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from icalendar import Alarm, Calendar, Event, vDDDTypes  # type: ignore[import-untyped]

from slotmend.contracts import (
    CalendarEvent,
    EventStatus,
    ExportResult,
    FixedReminder,
    ImportIssue,
    ImportIssueKind,
)

DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"
_TZID_OFFSET_LINE_RE = re.compile(
    r"(;TZID=)((?:UTC|GMT)[+-]\d{2}:\d{2})(:)",
    re.IGNORECASE,
)
_TZID_ALIAS_MAP: dict[str, str] = {
    "se asia standard time": "Asia/Ho_Chi_Minh",
    "indochina time": "Asia/Ho_Chi_Minh",
    "ict": "Asia/Ho_Chi_Minh",
    "utc+07:00": "Asia/Ho_Chi_Minh",
    "gmt+07:00": "Asia/Ho_Chi_Minh",
    "tokyo standard time": "Asia/Tokyo",
    "utc+09:00": "Asia/Tokyo",
    "gmt+09:00": "Asia/Tokyo",
    "korea standard time": "Asia/Seoul",
    "singapore standard time": "Asia/Singapore",
    "china standard time": "Asia/Shanghai",
    "utc+08:00": "Asia/Singapore",
    "gmt+08:00": "Asia/Singapore",
    "pacific standard time": "America/Los_Angeles",
    "eastern standard time": "America/New_York",
    "central standard time": "America/Chicago",
    "mountain standard time": "America/Denver",
    "gmt standard time": "Europe/London",
    "utc": "UTC",
    "utc+00:00": "UTC",
    "gmt+00:00": "UTC",
    "gmt": "UTC",
}
_VALARM_BLOCK_RE = re.compile(
    rb"BEGIN:VALARM\r?\n.*?END:VALARM\r?\n?",
    re.IGNORECASE | re.DOTALL,
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_ics_text(raw: object) -> str:
    if raw is None:
        return ""
    return _CONTROL_CHARS_RE.sub("", str(raw)).strip()


def resolve_tzid_name(tzid: str) -> str | None:
    """Resolve an IANA name, UTC offset alias, or Windows/Outlook TZID to an IANA timezone."""
    cleaned = tzid.strip().strip('"').strip("'")
    if not cleaned:
        return None
    alias = _TZID_ALIAS_MAP.get(cleaned.lower())
    if alias:
        return alias
    try:
        ZoneInfo(cleaned)
        return cleaned
    except ZoneInfoNotFoundError:
        return None


def _resolve_tzid_name(tzid: str) -> str | None:
    return resolve_tzid_name(tzid)


def _preprocess_ics_bytes(raw_bytes: bytes) -> bytes:
    """Strip UTF-8 BOM/NUL bytes and quote unquoted UTC+HH:MM TZID parameters."""
    cleaned = raw_bytes
    if cleaned.startswith(b"\xef\xbb\xbf"):
        cleaned = cleaned[3:]
    cleaned = cleaned.replace(b"\x00", b"")
    try:
        text = cleaned.decode("utf-8")
    except UnicodeDecodeError:
        return cleaned
    text = _TZID_OFFSET_LINE_RE.sub(r'\1"\2"\3', text)
    return text.encode("utf-8")


EXPORT_WARNING = (
    "Đây là bản sao tệp lịch (.ics), chưa phải đồng bộ hai chiều. "
    "Nhập lại bản sao này vào ứng dụng lịch khác có thể tạo sự kiện trùng lặp."
)


def _get_zone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo(DEFAULT_TIMEZONE)


def _extract_tz_name(dt_val: datetime, raw_prop: object, fallback_tz: str) -> tuple[str, bool]:
    """Return (tz_name, has_explicit_timezone)."""
    params = getattr(raw_prop, "params", {}) if raw_prop is not None else {}
    tzid = params.get("TZID") if hasattr(params, "get") else None
    if isinstance(tzid, str) and tzid.strip():
        resolved = _resolve_tzid_name(tzid)
        if resolved is not None:
            return resolved, True
        # Explicit TZID was unrecognized — do NOT falsely claim explicit valid timezone
        return fallback_tz, False
    if dt_val.tzinfo is not None:
        key = getattr(dt_val.tzinfo, "key", None)
        if isinstance(key, str) and key:
            resolved_key = _resolve_tzid_name(key)
            if resolved_key is not None:
                return resolved_key, True
            return key, True
        offset = dt_val.utcoffset()
        if offset == timedelta(hours=7):
            return "Asia/Ho_Chi_Minh", True
        if offset == timedelta(0):
            return "UTC", True
        return str(dt_val.tzinfo), True
    return fallback_tz, False


def _to_aware_iso(dt_val: datetime, tz_name: str, has_explicit_tz: bool) -> str:
    zone = _get_zone(tz_name)
    if dt_val.tzinfo is None:
        aware = dt_val.replace(tzinfo=zone)
    else:
        aware = dt_val.astimezone(zone) if has_explicit_tz else dt_val.replace(tzinfo=zone)
    return aware.isoformat()


def _parse_exdates(component: object, default_tz: str) -> list[str]:
    """Extract all EXDATE timestamps (single or multiple lines) as sorted aware ISO strings."""
    raw = component.get("EXDATE")  # type: ignore[attr-defined]
    if raw is None:
        return []
    entries = raw if isinstance(raw, list) else [raw]
    result: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        dts = getattr(entry, "dts", None)
        if not dts:
            continue
        for item in dts:
            val = getattr(item, "dt", None)
            if isinstance(val, datetime):
                tz_name, has_tz = _extract_tz_name(val, entry, default_tz)
                iso = _to_aware_iso(val, tz_name, has_tz)
            elif isinstance(val, date):
                zone = _get_zone(default_tz)
                iso = datetime.combine(val, time(0, 0), tzinfo=zone).isoformat()
            else:
                continue
            if iso not in seen:
                seen.add(iso)
                result.append(iso)
    return sorted(result)


def _parse_valarms(component: object) -> tuple[int | None, list[int], list[FixedReminder]]:
    rel_candidates: list[int] = []
    fixed: list[FixedReminder] = []
    subcomponents = getattr(component, "subcomponents", [])
    for sub in subcomponents:
        if getattr(sub, "name", "") != "VALARM":
            continue
        trigger_prop = sub.get("TRIGGER")
        if trigger_prop is None:
            continue
        try:
            trigger_val = getattr(trigger_prop, "dt", None)
        except Exception:
            continue
        if trigger_val is None:
            continue
        desc = _clean_ics_text(sub.get("DESCRIPTION", ""))
        action = _clean_ics_text(sub.get("ACTION", "DISPLAY")) or "DISPLAY"
        if isinstance(trigger_val, timedelta):
            total_seconds = int(trigger_val.total_seconds())
            mins = abs(total_seconds) // 60
            if total_seconds <= 0 and 0 <= mins <= 10_080:
                rel_candidates.append(mins)
            else:
                fixed.append(
                    FixedReminder(
                        trigger=trigger_prop.to_ical().decode("utf-8", errors="replace"),
                        description=desc,
                        action=action,
                    )
                )
        else:
            fixed.append(
                FixedReminder(
                    trigger=trigger_prop.to_ical().decode("utf-8", errors="replace"),
                    description=desc,
                    action=action,
                )
            )
    if not rel_candidates:
        return None, [], fixed
    unique_asc = sorted(set(rel_candidates))
    primary = unique_asc[0]
    extras = sorted(unique_asc[1:], reverse=True)
    return primary, extras, fixed


def parse_ics_bytes(
    raw_bytes: bytes,
    default_timezone: str = DEFAULT_TIMEZONE,
) -> tuple[list[CalendarEvent], list[ImportIssue]]:
    """Parse an .ics payload into CalendarEvents + explicit UNSUPPORTED / MALFORMED issues."""
    issues: list[ImportIssue] = []
    events: list[CalendarEvent] = []

    if not raw_bytes or not raw_bytes.strip():
        issues.append(
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="EMPTY_FILE",
                message="Tệp .ics rỗng, không có dữ liệu sự kiện.",
            )
        )
        return events, issues

    cleaned_bytes = _preprocess_ics_bytes(raw_bytes)
    try:
        cal = Calendar.from_ical(cleaned_bytes)
    except Exception as exc:
        # Resilient fallback: if a malformed VALARM block caused parser failure, strip VALARM
        # blocks and retry so valid VEVENTs are not silently lost, recording an explicit issue.
        if _VALARM_BLOCK_RE.search(cleaned_bytes):
            stripped_valarms = _VALARM_BLOCK_RE.sub(b"", cleaned_bytes)
            try:
                cal = Calendar.from_ical(stripped_valarms)
                issues.append(
                    ImportIssue(
                        kind=ImportIssueKind.MALFORMED,
                        code="MALFORMED_VALARM_SKIPPED",
                        message="Một hoặc nhiều nhắc việc (VALARM) bị lỗi định dạng đã được bỏ qua để bảo toàn sự kiện.",
                    )
                )
            except Exception as exc2:
                issues.append(
                    ImportIssue(
                        kind=ImportIssueKind.MALFORMED,
                        code="INVALID_ICS_SYNTAX",
                        message=f"Tệp .ics không đúng định dạng iCalendar ({type(exc2).__name__}).",
                    )
                )
                return events, issues
        else:
            issues.append(
                ImportIssue(
                    kind=ImportIssueKind.MALFORMED,
                    code="INVALID_ICS_SYNTAX",
                    message=f"Tệp .ics không đúng định dạng iCalendar ({type(exc).__name__}).",
                )
            )
            return events, issues

    cal_tz = str(cal.get("X-WR-TIMEZONE", "") or "").strip()
    effective_default_tz = cal_tz if cal_tz else default_timezone
    try:
        ZoneInfo(effective_default_tz)
    except ZoneInfoNotFoundError:
        effective_default_tz = DEFAULT_TIMEZONE

    vevents = [comp for comp in cal.walk() if getattr(comp, "name", "") == "VEVENT"]
    if not vevents:
        issues.append(
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="NO_VEVENT",
                message="Không tìm thấy sự kiện VEVENT nào trong tệp .ics.",
            )
        )
        return events, issues

    for idx, comp in enumerate(vevents):
        raw_uid = comp.get("UID")
        uid = _clean_ics_text(raw_uid) if raw_uid is not None else ""
        summary = _clean_ics_text(comp.get("SUMMARY", ""))

        if not uid:
            issues.append(
                ImportIssue(
                    uid=None,
                    summary=summary or None,
                    kind=ImportIssueKind.MALFORMED,
                    code="MISSING_UID",
                    message=f"Sự kiện #{idx + 1} thiếu mã định danh UID và không được nhập tự động.",
                )
            )
            continue

        dtstart_prop = comp.get("DTSTART")
        if dtstart_prop is None:
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary or None,
                    kind=ImportIssueKind.MALFORMED,
                    code="MISSING_DTSTART",
                    message="Sự kiện thiếu thời gian bắt đầu (DTSTART).",
                )
            )
            continue

        try:
            dtstart_val = dtstart_prop.dt
        except Exception:
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary or None,
                    kind=ImportIssueKind.MALFORMED,
                    code="INVALID_DTSTART",
                    message="Thời gian bắt đầu (DTSTART) không hợp lệ.",
                )
            )
            continue

        if isinstance(dtstart_val, date) and not isinstance(dtstart_val, datetime):
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary or None,
                    kind=ImportIssueKind.UNSUPPORTED,
                    code="ALL_DAY_EVENT",
                    message="Sự kiện cả ngày (DATE) chưa được hỗ trợ chỉnh sửa tự động trong bản 1.0.",
                )
            )
            # Still normalize read-only with default midnight so user sees it?
            # Keep unsupported all-day as read-only recurring/locked or skip mutation.
            # For clarity, convert to midnight in default tz and mark as non-editable via issue.
            zone = _get_zone(effective_default_tz)
            start_dt = datetime.combine(dtstart_val, time(0, 0), tzinfo=zone)
            end_dt = start_dt + timedelta(hours=24)
            tz_name = effective_default_tz
            has_explicit_tz = False
            start_iso = start_dt.isoformat()
            end_iso = end_dt.isoformat()
        elif isinstance(dtstart_val, datetime):
            tz_name, has_explicit_tz = _extract_tz_name(
                dtstart_val, dtstart_prop, effective_default_tz
            )
            start_iso = _to_aware_iso(dtstart_val, tz_name, has_explicit_tz)

            dtend_prop = comp.get("DTEND")
            duration_prop = comp.get("DURATION")
            if dtend_prop is not None:
                try:
                    dtend_val = dtend_prop.dt
                    if isinstance(dtend_val, datetime):
                        end_iso = _to_aware_iso(dtend_val, tz_name, has_explicit_tz)
                    else:
                        end_iso = (
                            datetime.fromisoformat(start_iso) + timedelta(hours=1)
                        ).isoformat()
                except Exception:
                    issues.append(
                        ImportIssue(
                            uid=uid,
                            summary=summary or None,
                            kind=ImportIssueKind.MALFORMED,
                            code="INVALID_DTEND",
                            message="Thời gian kết thúc (DTEND) không hợp lệ.",
                        )
                    )
                    continue
            elif duration_prop is not None and isinstance(duration_prop.dt, timedelta):
                end_iso = (datetime.fromisoformat(start_iso) + duration_prop.dt).isoformat()
            else:
                end_iso = (datetime.fromisoformat(start_iso) + timedelta(hours=1)).isoformat()
        else:
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary or None,
                    kind=ImportIssueKind.MALFORMED,
                    code="INVALID_DTSTART",
                    message="Định dạng DTSTART không nhận diện được.",
                )
            )
            continue

        if datetime.fromisoformat(end_iso) < datetime.fromisoformat(start_iso):
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary or None,
                    kind=ImportIssueKind.MALFORMED,
                    code="END_BEFORE_START",
                    message="Thời gian kết thúc sớm hơn thời gian bắt đầu.",
                )
            )
            continue

        rrule_prop = comp.get("RRULE")
        rdate_prop = comp.get("RDATE")
        recurrence_id_prop = comp.get("RECURRENCE-ID")

        parent_uid: str | None = None
        recurrence_id_iso: str | None = None
        effective_uid = uid

        if recurrence_id_prop is not None and rrule_prop is None and rdate_prop is None:
            rec_val = getattr(recurrence_id_prop, "dt", None)
            if isinstance(rec_val, datetime):
                rec_tz, rec_has_tz = _extract_tz_name(rec_val, recurrence_id_prop, tz_name)
                recurrence_id_iso = _to_aware_iso(rec_val, rec_tz, rec_has_tz)
            elif isinstance(rec_val, date):
                zone = _get_zone(tz_name)
                recurrence_id_iso = datetime.combine(rec_val, time(0, 0), tzinfo=zone).isoformat()
            if recurrence_id_iso is not None:
                parent_uid = uid
                effective_uid = f"{uid}#rec={recurrence_id_iso}"

        is_recurring = any(p is not None for p in (rrule_prop, rdate_prop))
        rrule_str: str | None = None
        if rrule_prop is not None:
            rrule_str = rrule_prop.to_ical().decode("utf-8", errors="replace")
        elif rdate_prop is not None:
            rrule_str = "RDATE"

        exdates = _parse_exdates(comp, tz_name)

        if is_recurring:
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary or None,
                    kind=ImportIssueKind.UNSUPPORTED,
                    code="RECURRING_EVENT",
                    message="Sự kiện lặp lại được giữ nguyên ở chế độ chỉ đọc; bản 1.0 chưa hỗ trợ chỉnh chuỗi lặp.",
                )
            )

        raw_status = str(comp.get("STATUS", "CONFIRMED") or "CONFIRMED").upper()
        status = EventStatus.CANCELLED if raw_status == "CANCELLED" else EventStatus.CONFIRMED

        try:
            sequence = int(comp.get("SEQUENCE", 0) or 0)
        except (TypeError, ValueError):
            sequence = 0

        location = _clean_ics_text(comp.get("LOCATION", ""))
        notes = _clean_ics_text(comp.get("DESCRIPTION", ""))
        relative_minutes, extra_rel_minutes, fixed_reminders = _parse_valarms(comp)

        events.append(
            CalendarEvent(
                id=f"evt-{idx + 1}",
                uid=effective_uid,
                summary=summary or "(Không có tiêu đề)",
                start_at=start_iso,
                end_at=end_iso,
                timezone=tz_name,
                location=location,
                notes=notes,
                status=status,
                is_recurring=is_recurring,
                rrule=rrule_str,
                exdates=exdates,
                parent_uid=parent_uid,
                recurrence_id=recurrence_id_iso,
                sequence=sequence,
                version=1,
                relative_reminder_minutes=relative_minutes,
                extra_relative_reminders=extra_rel_minutes,
                fixed_reminders=fixed_reminders,
                has_explicit_timezone=has_explicit_tz,
            )
        )

    return events, issues


def export_ics_copy(events: list[CalendarEvent]) -> ExportResult:
    """Export working calendar events as a fresh .ics copy preserving UID & fixed alarms."""
    cal = Calendar()
    cal.add("prodid", "-//SlotMend//Local Calendar Copy 1.0//VN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")

    for ev in events:
        vevent = Event()
        vevent.add("uid", ev.parent_uid or ev.uid)
        if ev.recurrence_id:
            vevent.add("recurrence-id", datetime.fromisoformat(ev.recurrence_id))
        vevent.add("summary", ev.summary)
        vevent.add("dtstart", datetime.fromisoformat(ev.start_at))
        vevent.add("dtend", datetime.fromisoformat(ev.end_at))
        vevent.add("sequence", ev.sequence)
        vevent.add("status", ev.status.value)
        if ev.location:
            vevent.add("location", ev.location)
        if ev.notes:
            vevent.add("description", ev.notes)
        if ev.is_recurring and ev.rrule and ev.rrule not in ("RDATE", "RECURRENCE-ID"):
            # Preserve RRULE verbatim as dict parts when possible
            parts: dict[str, list[str] | str] = {}
            for chunk in ev.rrule.split(";"):
                if "=" in chunk:
                    k, v = chunk.split("=", 1)
                    parts[k.strip()] = v.strip().split(",") if "," in v else v.strip()
            if parts:
                vevent.add("rrule", parts)
        if ev.exdates:
            for ex_iso in ev.exdates:
                try:
                    vevent.add("exdate", datetime.fromisoformat(ex_iso))
                except ValueError:
                    continue

        for rel_mins in ev.all_relative_reminders():
            alarm = Alarm()
            alarm.add("action", "DISPLAY")
            alarm.add("description", f"Nhắc trước {rel_mins} phút")
            alarm.add("trigger", timedelta(minutes=-rel_mins))
            vevent.add_component(alarm)

        for fixed in ev.fixed_reminders:
            alarm = Alarm()
            alarm.add("action", fixed.action)
            if fixed.description:
                alarm.add("description", fixed.description)
            try:
                parsed_trigger = vDDDTypes.from_ical(fixed.trigger)
                alarm.add("trigger", parsed_trigger)
            except Exception:
                alarm.add("trigger", fixed.trigger, encode=False)
            vevent.add_component(alarm)

        cal.add_component(vevent)

    ics_text = cal.to_ical().decode("utf-8")
    return ExportResult(
        ics_content=ics_text,
        filename="slotmend-calendar-copy.ics",
        event_count=len(events),
        warning=EXPORT_WARNING,
    )


def patch_ics_vevent(
    raw_ics: bytes | str,
    event: CalendarEvent,
    approved_fields: list[str] | None = None,
) -> str:
    """Losslessly patch a single VEVENT inside an existing VCALENDAR payload.

    Preserves unknown/extra RFC 5545 properties (ORGANIZER, ATTENDEE, CATEGORIES, URL,
    X-* extensions, VTIMEZONE) and any fields NOT listed in `approved_fields`.
    Falls back cleanly to `export_ics_copy([event]).ics_content` if `raw_ics` cannot be parsed.
    """
    raw_bytes = raw_ics.encode("utf-8") if isinstance(raw_ics, str) else raw_ics
    if not raw_bytes or b"BEGIN:VEVENT" not in raw_bytes:
        return export_ics_copy([event]).ics_content

    try:
        cal = Calendar.from_ical(_preprocess_ics_bytes(raw_bytes))
    except Exception:
        return export_ics_copy([event]).ics_content

    target_uid = event.parent_uid or event.uid
    vevents = [c for c in cal.subcomponents if c.name == "VEVENT"]
    if not vevents:
        return export_ics_copy([event]).ics_content

    target = next((c for c in vevents if str(c.get("uid", "")).strip() == target_uid), None)
    if target is None:
        if len(vevents) == 1:
            target = vevents[0]
        else:
            return export_ics_copy([event]).ics_content

    allowed = set(approved_fields) if approved_fields is not None else None

    def _allow(field: str) -> bool:
        return allowed is None or field in allowed

    def _replace_prop(prop: str, value: object | None) -> None:
        if prop in target:
            target.pop(prop, None)
        if value is not None and value != "":
            target.add(prop, value)

    if _allow("summary"):
        _replace_prop("summary", event.summary)
    if _allow("start_at"):
        _replace_prop("dtstart", datetime.fromisoformat(event.start_at))
    if _allow("end_at"):
        _replace_prop("dtend", datetime.fromisoformat(event.end_at))
    if _allow("location"):
        _replace_prop("location", event.location or None)
    if _allow("notes"):
        _replace_prop("description", event.notes or None)
    if _allow("status"):
        _replace_prop("status", event.status.value)

    existing_seq = 0
    if "sequence" in target:
        try:
            existing_seq = int(target.get("sequence"))
        except (TypeError, ValueError):
            existing_seq = 0
    _replace_prop("sequence", max(existing_seq, event.sequence))

    if _allow("relative_reminder_minutes") or _allow("extra_relative_reminders_csv"):
        target.subcomponents = [c for c in target.subcomponents if c.name != "VALARM"]
        for rel_mins in event.all_relative_reminders():
            alarm = Alarm()
            alarm.add("action", "DISPLAY")
            alarm.add("description", f"Nhắc trước {rel_mins} phút")
            alarm.add("trigger", timedelta(minutes=-rel_mins))
            target.add_component(alarm)
        for fixed in event.fixed_reminders:
            alarm = Alarm()
            alarm.add("action", fixed.action)
            if fixed.description:
                alarm.add("description", fixed.description)
            try:
                parsed_trigger = vDDDTypes.from_ical(fixed.trigger)
                alarm.add("trigger", parsed_trigger)
            except Exception:
                alarm.add("trigger", fixed.trigger, encode=False)
            target.add_component(alarm)

    return str(cal.to_ical().decode("utf-8"))
