"""Calendar Core unit & safety tests: ICS codec, identity, UNSUPPORTED vs MALFORMED, atomicity, export, wipe."""

from __future__ import annotations

from pathlib import Path

from slotmend.calendar_core.ics_codec import export_ics_copy, parse_ics_bytes
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import (
    ApplyStatus,
    EventManualUpdateRequest,
    EventStatus,
    ImportIssueKind,
)

MIXED_ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//SlotMend Test//EN
BEGIN:VEVENT
UID:valid-001@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000
DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000
SUMMARY:An toi nhom
LOCATION:Quan Cu
SEQUENCE:0
STATUS:CONFIRMED
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:Nhac co dinh
TRIGGER;VALUE=DATE-TIME:20261218T020000Z
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:recur-001@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261216T090000
DTEND;TZID=Asia/Ho_Chi_Minh:20261216T093000
SUMMARY:Hop lap hang tuan
RRULE:FREQ=WEEKLY;BYDAY=MO,WE
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:broken-missing-start@slotmend.local
SUMMARY:Su kien loi thieu DTSTART
END:VEVENT
END:VCALENDAR
"""


def test_parse_ics_separates_unsupported_and_malformed() -> None:
    events, issues = parse_ics_bytes(MIXED_ICS)
    assert len(events) == 2  # valid + recurring read-only
    valid_ev = next(e for e in events if e.uid == "valid-001@slotmend.local")
    recur_ev = next(e for e in events if e.uid == "recur-001@slotmend.local")

    assert not valid_ev.is_recurring
    assert len(valid_ev.fixed_reminders) == 1
    assert recur_ev.is_recurring
    assert recur_ev.rrule is not None

    unsupported = [i for i in issues if i.kind == ImportIssueKind.UNSUPPORTED]
    malformed = [i for i in issues if i.kind == ImportIssueKind.MALFORMED]
    assert len(unsupported) == 1
    assert unsupported[0].code == "RECURRING_EVENT"
    assert len(malformed) == 1
    assert malformed[0].code == "MISSING_DTSTART"


def test_parse_corrupt_ics_reports_malformed_not_crash() -> None:
    events, issues = parse_ics_bytes(b"NOT A VALID ICS FILE AT ALL")
    assert events == []
    assert len(issues) == 1
    assert issues[0].kind == ImportIssueKind.MALFORMED
    assert issues[0].code == "INVALID_ICS_SYNTAX"


def test_reimport_same_file_is_idempotent_and_preserves_local_edits(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "slotmend.db")
    events, issues = parse_ics_bytes(MIXED_ICS)

    first = store.import_events(events, issues)
    assert first.imported_count == 2
    assert first.unsupported_count == 1
    assert first.malformed_count == 1

    # User edits valid event locally
    target = next(e for e in first.events if e.uid == "valid-001@slotmend.local")
    status, edited, _ = store.manual_update_event(
        target.id,
        EventManualUpdateRequest(location="Quan Moi", relative_reminder_minutes=30),
    )
    assert status == ApplyStatus.APPLIED
    assert edited is not None
    assert edited.version == 2
    assert edited.location == "Quan Moi"

    # Re-importing the exact same .ics must NOT duplicate or overwrite local edits
    events2, issues2 = parse_ics_bytes(MIXED_ICS)
    second = store.import_events(events2, issues2)
    assert second.imported_count == 0
    assert second.unchanged_count == 2
    assert len(second.events) == 2
    kept = next(e for e in second.events if e.uid == "valid-001@slotmend.local")
    assert kept.location == "Quan Moi"
    assert kept.version == 2
    # Fixed reminder must remain untouched
    assert len(kept.fixed_reminders) == 1


def test_recurring_event_cannot_be_mutated(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "slotmend.db")
    events, issues = parse_ics_bytes(MIXED_ICS)
    res = store.import_events(events, issues)
    recur = next(e for e in res.events if e.is_recurring)

    status, _, msg = store.manual_update_event(
        recur.id, EventManualUpdateRequest(location="Phong Khac")
    )
    assert status == ApplyStatus.REJECTED
    assert "lặp" in msg.lower()


def test_invalid_write_does_not_corrupt_existing_event(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "slotmend.db")
    events, issues = parse_ics_bytes(MIXED_ICS)
    res = store.import_events(events, issues)
    target = next(e for e in res.events if not e.is_recurring)

    # Attempt invalid update where end_at < start_at
    status, _, _ = store.manual_update_event(
        target.id,
        EventManualUpdateRequest(
            start_at="2026-12-18T22:00:00+07:00",
            end_at="2026-12-18T18:00:00+07:00",
        ),
    )
    assert status == ApplyStatus.REJECTED

    reloaded = store.get_event(target.id)
    assert reloaded is not None
    assert reloaded.start_at == target.start_at
    assert reloaded.end_at == target.end_at
    assert reloaded.version == 1


def test_export_copy_preserves_uid_and_fixed_alarms_and_warns(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "slotmend.db")
    events, issues = parse_ics_bytes(MIXED_ICS)
    res = store.import_events(events, issues)
    target = next(e for e in res.events if not e.is_recurring)

    store.manual_update_event(
        target.id,
        EventManualUpdateRequest(status=EventStatus.CANCELLED, relative_reminder_minutes=20),
    )
    exported = export_ics_copy(store.list_events())
    assert exported.event_count == 2
    assert "trùng" in exported.warning.lower()
    assert "UID:valid-001@slotmend.local" in exported.ics_content
    assert "STATUS:CANCELLED" in exported.ics_content
    assert "SEQUENCE:1" in exported.ics_content
    assert "20261218T020000Z" in exported.ics_content  # fixed reminder untouched
    assert "-PT20M" in exported.ics_content


def test_wipe_clears_all_local_data(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "slotmend.db")
    events, issues = parse_ics_bytes(MIXED_ICS)
    store.import_events(events, issues)
    assert len(store.list_events()) == 2
    store.wipe_all()
    assert store.list_events() == []
    assert store.list_revisions() == []
