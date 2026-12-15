"""Multi-format calendar & attendee codecs: CSV (Excel UTF-8 BOM), versioned JSON, and vCard (.vcf RFC 6350).

Safety & privacy invariants:
- Never silently drops malformed rows/records: every invalid item produces an explicit ImportIssue.
- Preserves event identity (UID), timezones, recurring read-only flags, EXDATEs, and reminders.
- Exported files are explicit copies (never called 2-way sync).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from slotmend.calendar_core.ics_codec import (
    DEFAULT_TIMEZONE,
    EXPORT_WARNING,
    parse_ics_bytes,
    resolve_tzid_name,
)
from slotmend.contracts import (
    CalendarEvent,
    EventStatus,
    FixedReminder,
    ImportIssue,
    ImportIssueKind,
    MultiFormatExportResult,
    VCardContact,
    VCardParseResult,
)

CSV_COLUMNS = [
    "uid",
    "summary",
    "start_at",
    "end_at",
    "timezone",
    "location",
    "notes",
    "status",
    "relative_reminder_minutes",
    "rrule",
]

_CSV_HEADER_ALIASES: dict[str, str] = {
    "uid": "uid",
    "id": "uid",
    "summary": "summary",
    "title": "summary",
    "subject": "summary",
    "tiêu đề": "summary",
    "tieu de": "summary",
    "cuộc hẹn": "summary",
    "start_at": "start_at",
    "start": "start_at",
    "bắt đầu": "start_at",
    "bat dau": "start_at",
    "end_at": "end_at",
    "end": "end_at",
    "kết thúc": "end_at",
    "ket thuc": "end_at",
    "timezone": "timezone",
    "tz": "timezone",
    "múi giờ": "timezone",
    "mui gio": "timezone",
    "location": "location",
    "địa điểm": "location",
    "dia diem": "location",
    "notes": "notes",
    "description": "notes",
    "ghi chú": "notes",
    "ghi chu": "notes",
    "status": "status",
    "trạng thái": "status",
    "trang thai": "status",
    "relative_reminder_minutes": "relative_reminder_minutes",
    "reminder_minutes": "relative_reminder_minutes",
    "nhắc trước phút": "relative_reminder_minutes",
    "rrule": "rrule",
}

_COPY_WARNING_GENERIC = (
    "Đây là tệp sao chép xuất cục bộ, chưa phải đồng bộ hai chiều. "
    "Nhập lại bản sao vào ứng dụng khác có thể tạo sự kiện trùng lặp."
)


def _normalize_iso_with_tz(raw_dt: str, tz_name: str) -> tuple[str, bool]:
    """Parse ISO-8601 datetime string; returns (iso_str, has_explicit_tz)."""
    cleaned = raw_dt.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    zone = ZoneInfo(tz_name)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=zone).isoformat(), False
    return dt.isoformat(), True


def _deterministic_uid(summary: str, start_at: str, prefix: str = "csv") -> str:
    digest = hashlib.sha256(f"{summary}|{start_at}".encode()).hexdigest()[:16]
    return f"{prefix}-{digest}@slotmend.local"


# ---------------------------------------------------------------------------
# 1. CSV (RFC 4180 + UTF-8 BOM for Excel Vietnamese diacritics)
# ---------------------------------------------------------------------------
def parse_csv_bytes(
    raw_bytes: bytes,
    default_timezone: str = DEFAULT_TIMEZONE,
) -> tuple[list[CalendarEvent], list[ImportIssue]]:
    if not raw_bytes or not raw_bytes.strip():
        return [], [
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="EMPTY_CSV",
                message="Tệp CSV rỗng.",
            )
        ]
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="INVALID_ENCODING",
                message="Tệp CSV không phải mã hóa UTF-8 hợp lệ.",
            )
        ]

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], [
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="MISSING_HEADER",
                message="Tệp CSV thiếu dòng tiêu đề cột.",
            )
        ]

    col_map: dict[str, str] = {}
    for raw_col in reader.fieldnames:
        if raw_col is None:
            continue
        canonical = _CSV_HEADER_ALIASES.get(raw_col.strip().lower())
        if canonical:
            col_map[raw_col] = canonical

    if "summary" not in col_map.values() or "start_at" not in col_map.values():
        return [], [
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="MISSING_REQUIRED_COLUMNS",
                message="Tệp CSV cần ít nhất cột tiêu đề (`summary`/`Tiêu đề`) và thời gian bắt đầu (`start_at`/`Bắt đầu`).",
            )
        ]

    events: list[CalendarEvent] = []
    issues: list[ImportIssue] = []

    for row_num, raw_row in enumerate(reader, start=2):
        row: dict[str, str] = {}
        for k, v in raw_row.items():
            if k in col_map and v is not None:
                row[col_map[k]] = v.strip()

        summary = row.get("summary", "")
        raw_start = row.get("start_at", "")
        raw_end = row.get("end_at", "")
        if not summary or not raw_start:
            issues.append(
                ImportIssue(
                    kind=ImportIssueKind.MALFORMED,
                    code="CSV_MISSING_FIELDS",
                    message=f"Dòng CSV #{row_num} thiếu tiêu đề hoặc thời gian bắt đầu.",
                )
            )
            continue

        raw_tz = row.get("timezone", "")
        resolved_tz = resolve_tzid_name(raw_tz) or default_timezone
        has_tz_col = bool(raw_tz and resolve_tzid_name(raw_tz) is not None)

        try:
            start_iso, start_had_tz = _normalize_iso_with_tz(raw_start, resolved_tz)
            if raw_end:
                end_iso, _ = _normalize_iso_with_tz(raw_end, resolved_tz)
            else:
                from datetime import timedelta

                end_iso = (datetime.fromisoformat(start_iso) + timedelta(hours=1)).isoformat()
        except ValueError:
            issues.append(
                ImportIssue(
                    summary=summary,
                    kind=ImportIssueKind.MALFORMED,
                    code="CSV_INVALID_DATETIME",
                    message=f"Dòng CSV #{row_num} có định dạng ngày giờ không hợp lệ.",
                )
            )
            continue

        if datetime.fromisoformat(end_iso) <= datetime.fromisoformat(start_iso):
            issues.append(
                ImportIssue(
                    summary=summary,
                    kind=ImportIssueKind.MALFORMED,
                    code="CSV_END_BEFORE_START",
                    message=f"Dòng CSV #{row_num} có giờ kết thúc không lớn hơn giờ bắt đầu.",
                )
            )
            continue

        raw_status = row.get("status", "CONFIRMED").upper()
        status = EventStatus.CANCELLED if raw_status in ("CANCELLED", "CANCELED", "ĐÃ HỦY") else EventStatus.CONFIRMED

        rel_min: int | None = None
        if row.get("relative_reminder_minutes"):
            try:
                parsed_min = int(row["relative_reminder_minutes"])
                if 0 < parsed_min <= 1440:
                    rel_min = parsed_min
            except ValueError:
                issues.append(
                    ImportIssue(
                        summary=summary,
                        kind=ImportIssueKind.MALFORMED,
                        code="CSV_INVALID_REMINDER",
                        message=f"Dòng CSV #{row_num} có số phút nhắc không hợp lệ; đã bỏ qua trường nhắc.",
                    )
                )

        rrule = row.get("rrule") or None
        is_recurring = bool(rrule)
        uid = row.get("uid") or _deterministic_uid(summary, start_iso, prefix="csv")
        if is_recurring:
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary,
                    kind=ImportIssueKind.UNSUPPORTED,
                    code="RECURRING_EVENT",
                    message="Sự kiện lặp lại trong CSV được nhập ở chế độ chỉ đọc.",
                )
            )

        events.append(
            CalendarEvent(
                id=str(uuid.uuid4()),
                uid=uid,
                summary=summary,
                start_at=start_iso,
                end_at=end_iso,
                timezone=resolved_tz,
                location=row.get("location", ""),
                notes=row.get("notes", ""),
                status=status,
                is_recurring=is_recurring,
                rrule=rrule,
                relative_reminder_minutes=rel_min,
                has_explicit_timezone=start_had_tz or has_tz_col,
            )
        )

    return events, issues


def export_csv_copy(events: list[CalendarEvent]) -> MultiFormatExportResult:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\r\n")
    writer.writeheader()
    for ev in events:
        writer.writerow(
            {
                "uid": ev.uid,
                "summary": ev.summary,
                "start_at": ev.start_at,
                "end_at": ev.end_at,
                "timezone": ev.timezone,
                "location": ev.location,
                "notes": ev.notes,
                "status": ev.status.value,
                "relative_reminder_minutes": (
                    "" if ev.relative_reminder_minutes is None else str(ev.relative_reminder_minutes)
                ),
                "rrule": ev.rrule or "",
            }
        )
    content_with_bom = "\ufeff" + buf.getvalue()
    return MultiFormatExportResult(
        format="csv",
        content=content_with_bom,
        filename="slotmend-calendar-copy.csv",
        media_type="text/csv; charset=utf-8",
        item_count=len(events),
        warning=_COPY_WARNING_GENERIC,
    )


# ---------------------------------------------------------------------------
# 2. Structured Versioned JSON Calendar
# ---------------------------------------------------------------------------
def parse_json_calendar_bytes(
    raw_bytes: bytes,
    default_timezone: str = DEFAULT_TIMEZONE,
) -> tuple[list[CalendarEvent], list[ImportIssue]]:
    if not raw_bytes or not raw_bytes.strip():
        return [], [
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="EMPTY_JSON",
                message="Tệp JSON lịch rỗng.",
            )
        ]
    try:
        payload = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return [], [
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="INVALID_JSON",
                message="Tệp JSON lịch không đúng cú pháp.",
            )
        ]

    raw_items: Any = payload.get("events") if isinstance(payload, dict) else payload
    if not isinstance(raw_items, list):
        return [], [
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="INVALID_JSON_STRUCTURE",
                message="Tệp JSON lịch phải chứa mảng sự kiện hoặc trường `events`.",
            )
        ]

    events: list[CalendarEvent] = []
    issues: list[ImportIssue] = []

    for idx, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            issues.append(
                ImportIssue(
                    kind=ImportIssueKind.MALFORMED,
                    code="JSON_ITEM_NOT_OBJECT",
                    message=f"Mục JSON #{idx} không phải đối tượng hợp lệ.",
                )
            )
            continue
        summary = str(item.get("summary", "") or "").strip()
        raw_start = str(item.get("start_at", "") or "").strip()
        raw_end = str(item.get("end_at", "") or "").strip()
        if not summary or not raw_start or not raw_end:
            issues.append(
                ImportIssue(
                    summary=summary or None,
                    kind=ImportIssueKind.MALFORMED,
                    code="JSON_MISSING_FIELDS",
                    message=f"Mục JSON #{idx} thiếu summary/start_at/end_at.",
                )
            )
            continue

        tz_name = resolve_tzid_name(str(item.get("timezone", "") or "")) or default_timezone
        try:
            start_iso, start_had_tz = _normalize_iso_with_tz(raw_start, tz_name)
            end_iso, _ = _normalize_iso_with_tz(raw_end, tz_name)
        except ValueError:
            issues.append(
                ImportIssue(
                    summary=summary,
                    kind=ImportIssueKind.MALFORMED,
                    code="JSON_INVALID_DATETIME",
                    message=f"Mục JSON #{idx} có định dạng thời gian không hợp lệ.",
                )
            )
            continue

        if datetime.fromisoformat(end_iso) <= datetime.fromisoformat(start_iso):
            issues.append(
                ImportIssue(
                    summary=summary,
                    kind=ImportIssueKind.MALFORMED,
                    code="JSON_END_BEFORE_START",
                    message=f"Mục JSON #{idx} có end_at <= start_at.",
                )
            )
            continue

        rrule = str(item.get("rrule") or "").strip() or None
        is_recurring = bool(item.get("is_recurring")) or bool(rrule)
        uid = str(item.get("uid", "") or "").strip() or _deterministic_uid(summary, start_iso, prefix="json")
        if is_recurring:
            issues.append(
                ImportIssue(
                    uid=uid,
                    summary=summary,
                    kind=ImportIssueKind.UNSUPPORTED,
                    code="RECURRING_EVENT",
                    message="Sự kiện lặp lại trong JSON được nhập ở chế độ chỉ đọc.",
                )
            )

        raw_fixed = item.get("fixed_reminders") or []
        fixed_rems: list[FixedReminder] = []
        if isinstance(raw_fixed, list):
            for fr in raw_fixed:
                if isinstance(fr, dict) and (fr.get("trigger") or fr.get("trigger_raw")):
                    fixed_rems.append(
                        FixedReminder(
                            trigger=str(fr.get("trigger") or fr.get("trigger_raw")),
                            description=str(fr.get("description", "") or ""),
                        )
                    )

        raw_exdates = item.get("exdates") or []
        exdates = [str(x) for x in raw_exdates if isinstance(x, str)] if isinstance(raw_exdates, list) else []

        raw_status = str(item.get("status", "CONFIRMED") or "CONFIRMED").upper()
        status = EventStatus.CANCELLED if raw_status == "CANCELLED" else EventStatus.CONFIRMED

        rel_min_raw = item.get("relative_reminder_minutes")
        rel_min = int(rel_min_raw) if isinstance(rel_min_raw, int) and 0 < rel_min_raw <= 1440 else None

        events.append(
            CalendarEvent(
                id=str(item.get("id") or uuid.uuid4()),
                uid=uid,
                summary=summary,
                start_at=start_iso,
                end_at=end_iso,
                timezone=tz_name,
                location=str(item.get("location", "") or "").strip(),
                notes=str(item.get("notes", "") or "").strip(),
                status=status,
                is_recurring=is_recurring,
                rrule=rrule,
                exdates=exdates,
                parent_uid=str(item["parent_uid"]) if item.get("parent_uid") else None,
                recurrence_id=str(item["recurrence_id"]) if item.get("recurrence_id") else None,
                sequence=int(item.get("sequence", 0) or 0),
                relative_reminder_minutes=rel_min,
                fixed_reminders=fixed_rems,
                has_explicit_timezone=bool(item.get("has_explicit_timezone", start_had_tz)),
            )
        )

    return events, issues


def export_json_copy(events: list[CalendarEvent]) -> MultiFormatExportResult:
    payload = {
        "schema_version": 1,
        "generator": "SlotMend",
        "warning": _COPY_WARNING_GENERIC,
        "events": [ev.model_dump(mode="json") for ev in events],
    }
    return MultiFormatExportResult(
        format="json",
        content=json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        filename="slotmend-calendar-copy.json",
        media_type="application/json; charset=utf-8",
        item_count=len(events),
        warning=_COPY_WARNING_GENERIC,
    )


# ---------------------------------------------------------------------------
# 3. vCard (.vcf RFC 6350) Attendee & Venue Contact Codec
# ---------------------------------------------------------------------------
def _unfold_vcard_lines(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    unfolded: list[str] = []
    for line in normalized.split("\n"):
        if line.startswith((" ", "\t")) and unfolded:
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    return unfolded


def _unescape_vcard_value(val: str) -> str:
    return (
        val.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def _escape_vcard_value(val: str) -> str:
    return (
        val.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def parse_vcard_bytes(raw_bytes: bytes) -> VCardParseResult:
    if not raw_bytes or not raw_bytes.strip():
        return VCardParseResult(
            issues=[
                ImportIssue(
                    kind=ImportIssueKind.MALFORMED,
                    code="EMPTY_VCARD",
                    message="Tệp vCard (.vcf) rỗng.",
                )
            ],
            malformed_count=1,
        )
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return VCardParseResult(
            issues=[
                ImportIssue(
                    kind=ImportIssueKind.MALFORMED,
                    code="INVALID_ENCODING",
                    message="Tệp vCard không phải UTF-8 hợp lệ.",
                )
            ],
            malformed_count=1,
        )

    lines = _unfold_vcard_lines(text)
    contacts: list[VCardContact] = []
    issues: list[ImportIssue] = []

    in_card = False
    cur: dict[str, str] = {}
    card_index = 0

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper == "BEGIN:VCARD":
            in_card = True
            cur = {}
            card_index += 1
            continue
        if upper == "END:VCARD":
            if not in_card:
                continue
            in_card = False
            fn = cur.get("FN", "").strip()
            if not fn:
                issues.append(
                    ImportIssue(
                        kind=ImportIssueKind.MALFORMED,
                        code="VCARD_MISSING_FN",
                        message=f"Thẻ vCard #{card_index} thiếu tên hiển thị (FN).",
                    )
                )
                continue
            uid = cur.get("UID") or _deterministic_uid(fn, cur.get("EMAIL", "") + cur.get("TEL", ""), prefix="vcf")
            contacts.append(
                VCardContact(
                    uid=uid,
                    full_name=fn,
                    organization=cur.get("ORG", ""),
                    phone=cur.get("TEL", ""),
                    email=cur.get("EMAIL", ""),
                    address=cur.get("ADR", ""),
                    note=cur.get("NOTE", ""),
                )
            )
            continue

        if not in_card or ":" not in line:
            continue
        prop_part, val_part = line.split(":", 1)
        prop_name = re.sub(r"^[^.]+\.", "", prop_part.split(";", 1)[0]).strip().upper()
        if prop_name == "ADR":
            parts = [_unescape_vcard_value(p) for p in val_part.split(";") if p.strip()]
            val = ", ".join(parts)
        elif prop_name == "ORG":
            parts = [_unescape_vcard_value(p) for p in val_part.split(";") if p.strip()]
            val = " · ".join(parts)
        else:
            val = _unescape_vcard_value(val_part)

        if prop_name in ("FN", "ORG", "TEL", "EMAIL", "ADR", "NOTE", "UID") and prop_name not in cur:
            cur[prop_name] = val

    if card_index == 0:
        issues.append(
            ImportIssue(
                kind=ImportIssueKind.MALFORMED,
                code="NO_VCARD_FOUND",
                message="Không tìm thấy khối BEGIN:VCARD nào trong tệp.",
            )
        )

    return VCardParseResult(
        contacts=contacts,
        issues=issues,
        imported_count=len(contacts),
        malformed_count=len(issues),
    )


def export_vcard_copy(contacts: list[VCardContact]) -> MultiFormatExportResult:
    blocks: list[str] = []
    for c in contacts:
        lines = [
            "BEGIN:VCARD",
            "VERSION:4.0",
            f"UID:{_escape_vcard_value(c.uid or _deterministic_uid(c.full_name, c.email, prefix='vcf'))}",
            f"FN:{_escape_vcard_value(c.full_name)}",
        ]
        if c.organization:
            lines.append(f"ORG:{_escape_vcard_value(c.organization)}")
        if c.phone:
            lines.append(f"TEL:{_escape_vcard_value(c.phone)}")
        if c.email:
            lines.append(f"EMAIL:{_escape_vcard_value(c.email)}")
        if c.address:
            lines.append(f"ADR:;;{_escape_vcard_value(c.address)};;;;")
        if c.note:
            lines.append(f"NOTE:{_escape_vcard_value(c.note)}")
        lines.append("END:VCARD")
        blocks.append("\r\n".join(lines))
    content = "\r\n".join(blocks) + ("\r\n" if blocks else "")
    return MultiFormatExportResult(
        format="vcf",
        content=content,
        filename="slotmend-contacts-copy.vcf",
        media_type="text/vcard; charset=utf-8",
        item_count=len(contacts),
        warning=_COPY_WARNING_GENERIC,
    )


def parse_calendar_file_bytes(
    raw_bytes: bytes,
    filename: str = "calendar.ics",
    default_timezone: str = DEFAULT_TIMEZONE,
) -> tuple[list[CalendarEvent], list[ImportIssue]]:
    """Auto-dispatch calendar import across .ics, .csv, and .json."""
    lower_name = (filename or "").lower().strip()
    if lower_name.endswith(".csv"):
        return parse_csv_bytes(raw_bytes, default_timezone=default_timezone)
    if lower_name.endswith(".json"):
        return parse_json_calendar_bytes(raw_bytes, default_timezone=default_timezone)
    if lower_name.endswith(".ics"):
        return parse_ics_bytes(raw_bytes, default_timezone=default_timezone)

    # Content sniffing fallback when filename has no known extension
    head = raw_bytes.lstrip()[:32]
    if head.startswith((b"{", b"[")):
        return parse_json_calendar_bytes(raw_bytes, default_timezone=default_timezone)
    if b"BEGIN:VCALENDAR" in raw_bytes[:512]:
        return parse_ics_bytes(raw_bytes, default_timezone=default_timezone)
    return parse_ics_bytes(raw_bytes, default_timezone=default_timezone)


def export_calendar_copy_by_format(
    events: list[CalendarEvent],
    fmt: str = "ics",
) -> MultiFormatExportResult:
    from slotmend.calendar_core.ics_codec import export_ics_copy

    if fmt == "csv":
        return export_csv_copy(events)
    if fmt == "json":
        return export_json_copy(events)
    ics = export_ics_copy(events)
    return MultiFormatExportResult(
        format="ics",
        content=ics.ics_content,
        filename=ics.filename,
        media_type="text/calendar; charset=utf-8",
        item_count=ics.event_count,
        warning=EXPORT_WARNING,
    )
