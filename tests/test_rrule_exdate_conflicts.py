"""Tests for RRULE/EXDATE/RECURRENCE-ID parsing, round-trip persistence, and occurrence conflicts."""

from __future__ import annotations

from pathlib import Path

from benchmarks.run_rrule_benchmark import run_benchmark
from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.calendar_core.ics_codec import export_ics_copy, parse_ics_bytes
from slotmend.calendar_core.store import CalendarStore


def test_rrule_exdate_benchmark_16_of_16() -> None:
    report = run_benchmark()
    assert report["passed"] == 16, f"RRULE benchmark failures: {report['failures']}"
    assert report["failed"] == 0
    assert report["exdate_roundtrip_preserved"] is True


def test_ics_store_roundtrip_preserves_exdates_and_recurrence_id(tmp_path: Path) -> None:
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//SlotMend//Test//VN\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:team-sync-001\r\n"
        "SUMMARY:Họp Nhóm Tuần\r\n"
        "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
        "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
        "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
        "EXDATE;TZID=Asia/Ho_Chi_Minh:20260408T090000\r\n"
        "EXDATE;TZID=Asia/Ho_Chi_Minh:20260422T090000\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:team-sync-001\r\n"
        "RECURRENCE-ID;TZID=Asia/Ho_Chi_Minh:20260415T090000\r\n"
        "SUMMARY:Họp Nhóm Tuần (Dời 11h)\r\n"
        "DTSTART;TZID=Asia/Ho_Chi_Minh:20260415T110000\r\n"
        "DTEND;TZID=Asia/Ho_Chi_Minh:20260415T120000\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode()

    store = CalendarStore(tmp_path / "cal.db")
    try:
        parsed, _issues = parse_ics_bytes(ics)
        res = store.import_events(parsed, _issues)
        # Both master RRULE and detached RECURRENCE-ID must coexist (no UID overwrite!)
        assert res.imported_count == 2
        events = store.list_events()
        master = next(e for e in events if e.is_recurring)
        override = next(e for e in events if e.recurrence_id is not None)

        assert len(master.exdates) == 2
        assert "2026-04-08T09:00:00+07:00" in master.exdates
        assert "2026-04-22T09:00:00+07:00" in master.exdates
        assert override.parent_uid == "team-sync-001"
        assert override.is_recurring is False

        # Export copy and re-import into a fresh store — must round-trip cleanly
        exported = export_ics_copy(events)
        assert exported.ics_content.count("EXDATE") >= 2
        assert "RECURRENCE-ID" in exported.ics_content

        store2 = CalendarStore(tmp_path / "cal2.db")
        try:
            reparsed, issues2 = parse_ics_bytes(exported.ics_content.encode("utf-8"))
            res2 = store2.import_events(reparsed, issues2)
            assert res2.imported_count == 2
            master2 = next(e for e in store2.list_events() if e.is_recurring)
            assert master2.exdates == master.exdates
        finally:
            store2.close()
    finally:
        store.close()


def test_api_analyze_detects_future_rrule_conflict_and_respects_exdate(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "api.db")
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//SlotMend//Test//VN\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:client-call-1\r\n"
        "SUMMARY:Họp dự án Alpha\r\n"
        "DTSTART;TZID=Asia/Ho_Chi_Minh:20260402T140000\r\n"
        "DTEND;TZID=Asia/Ho_Chi_Minh:20260402T150000\r\n"
        "LOCATION:Phòng 2A\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:weekly-standup-9\r\n"
        "SUMMARY:Standup Thứ Tư\r\n"
        "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
        "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
        "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
        "EXDATE;TZID=Asia/Ho_Chi_Minh:20260422T090000\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode()

    with TestClient(app) as client:
        imp = client.post(
            "/api/calendar/import",
            files={"file": ("cal.ics", ics, "text/calendar")},
        )
        assert imp.status_code == 200
        assert imp.json()["imported_count"] == 2

        # Move Alpha meeting to Wed 15/04 09:00 -> MUST conflict with Standup Thứ Tư occurrence on 15/04!
        resp_hit = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Chốt dời họp dự án Alpha sang 15/04 lúc 9h sáng nhé.",
                "reference_date": "2026-04-02",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        )
        assert resp_hit.status_code == 200
        data_hit = resp_hit.json()
        assert data_hit["outcome"] == "PROPOSE_UPDATE"
        assert len(data_hit["conflicts"]) == 1
        assert data_hit["conflicts"][0]["conflicting_summary"] == "Standup Thứ Tư"
        assert data_hit["conflicts"][0]["conflicting_start_at"] == "2026-04-15T09:00:00+07:00"
        assert "[lịch lặp]" in data_hit["conflicts"][0]["message"]

        # Move Alpha meeting to Wed 22/04 09:00 (EXDATE excluded!) -> MUST have 0 conflicts!
        resp_clear = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Chốt dời họp dự án Alpha sang 22/04 lúc 9h sáng nhé.",
                "reference_date": "2026-04-02",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        )
        assert resp_clear.status_code == 200
        data_clear = resp_clear.json()
        assert data_clear["outcome"] == "PROPOSE_UPDATE"
        assert data_clear["conflicts"] == []
