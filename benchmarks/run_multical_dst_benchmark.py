"""Hard multi-calendar RRULE + multi-hemisphere DST + EXDATE + RECURRENCE-ID conflict benchmark (14 scenarios)."""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.calendar_core.analytics import (
    compute_calendar_stats,
    detect_calendar_conflicts,
    filter_events,
)
from slotmend.contracts import CalendarEvent, EventStatus


@dataclass
class MultiCalCheck:
    name: str
    passed: bool
    latency_ms: float
    detail: str


def _run(name: str, fn: Any) -> MultiCalCheck:
    t0 = time.perf_counter()
    try:
        detail = fn()
        return MultiCalCheck(name, True, round((time.perf_counter() - t0) * 1000, 2), str(detail))
    except Exception as exc:
        return MultiCalCheck(name, False, round((time.perf_counter() - t0) * 1000, 2), f"{type(exc).__name__}: {exc}")


def _ev(
    uid: str,
    summary: str,
    start: str,
    end: str,
    *,
    tz: str = "Asia/Ho_Chi_Minh",
    cal: str = "default",
    is_recurring: bool = False,
    rrule: str | None = None,
    exdates: list[str] | None = None,
    parent_uid: str | None = None,
    recurrence_id: str | None = None,
) -> CalendarEvent:
    return CalendarEvent(
        id=f"mc-{uid}",
        uid=uid,
        summary=summary,
        start_at=start,
        end_at=end,
        timezone=tz,
        source_calendar=cal,
        status=EventStatus.CONFIRMED,
        is_recurring=is_recurring,
        rrule=rrule,
        exdates=exdates or [],
        parent_uid=parent_uid,
        recurrence_id=recurrence_id,
    )


def run_multical_dst_benchmark() -> dict[str, Any]:
    checks: list[MultiCalCheck] = []

    def m01_cross_calendar_vs_same_calendar_flag() -> str:
        evs = [
            _ev("w1", "Work A", "2026-12-18T19:00:00+07:00", "2026-12-18T20:00:00+07:00", cal="work"),
            _ev("w2", "Work B", "2026-12-18T19:30:00+07:00", "2026-12-18T20:30:00+07:00", cal="work"),
            _ev("p1", "Personal Dinner", "2026-12-18T19:00:00+07:00", "2026-12-18T20:30:00+07:00", cal="personal"),
        ]
        all_c = detect_calendar_conflicts(evs)
        cross_only = detect_calendar_conflicts(evs, cross_calendar_only=True)
        assert len(all_c) == 3 and len(cross_only) == 2
        assert all(c.is_cross_calendar for c in cross_only)
        assert any("[work ↔ personal]" in c.message or "[personal ↔ work]" in c.message for c in cross_only)
        return f"total={len(all_c)}, cross_only={len(cross_only)}"

    def m02_last_friday_of_month_byday_neg1() -> str:
        # BYDAY=-1FR: Last Friday of Dec 2026 is 2026-12-25!
        evs = [
            _ev(
                "monthly-fr", "Tổng kết tháng", "2026-11-27T16:00:00+07:00", "2026-11-27T17:00:00+07:00",
                cal="work", is_recurring=True, rrule="FREQ=MONTHLY;BYDAY=-1FR;COUNT=3",
            ),
            _ev("xmas-fam", "Tiệc gia đình", "2026-12-25T16:30:00+07:00", "2026-12-25T18:00:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=45)
        assert len(c) == 1 and c[0].is_cross_calendar and c[0].overlap_minutes == 30
        return "BYDAY=-1FR_conflict=30m"

    def m03_second_tuesday_byday_2tu() -> str:
        # 2nd Tuesday of Jan 2027 is 2027-01-12
        evs = [
            _ev(
                "m-2tu", "Họp hội đồng", "2026-12-08T10:00:00+07:00", "2026-12-08T11:30:00+07:00",
                cal="work", is_recurring=True, rrule="FREQ=MONTHLY;BYDAY=2TU;COUNT=3",
            ),
            _ev("dentist", "Khám răng", "2027-01-12T10:30:00+07:00", "2027-01-12T11:00:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=50)
        assert len(c) == 1 and c[0].overlap_minutes == 30
        return "BYDAY=2TU_conflict=30m"

    def m04_bysetpos_last_weekday_of_month() -> str:
        # Last weekday (MO..FR) of Dec 2026 is Thu 2026-12-31
        evs = [
            _ev(
                "close-books", "Chốt sổ tháng", "2026-11-30T15:00:00+07:00", "2026-11-30T16:00:00+07:00",
                cal="finance", is_recurring=True, rrule="FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1;COUNT=2",
            ),
            _ev("nye-trip", "Ra sân bay", "2026-12-31T15:15:00+07:00", "2026-12-31T17:00:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=45)
        assert len(c) == 1 and c[0].overlap_minutes == 45
        return "BYSETPOS=-1_conflict=45m"

    def m05_biweekly_interval2_skips_off_week() -> str:
        evs = [
            _ev(
                "biw", "Sprint Demo", "2026-12-07T14:00:00+07:00", "2026-12-07T15:00:00+07:00",
                cal="work", is_recurring=True, rrule="FREQ=WEEKLY;INTERVAL=2;BYDAY=MO;COUNT=3",
            ),
            # 2026-12-14 is an OFF week -> no conflict; 2026-12-21 is an ON week -> conflict!
            _ev("off-wk", "Off week", "2026-12-14T14:00:00+07:00", "2026-12-14T15:00:00+07:00", cal="personal"),
            _ev("on-wk", "On week", "2026-12-21T14:30:00+07:00", "2026-12-21T15:30:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=30)
        assert len(c) == 1 and {c[0].event_a_uid, c[0].event_b_uid} == {"biw", "on-wk"}
        return "INTERVAL=2_exact_week=ok"

    def m06_southern_hemisphere_dst_sydney_fallback() -> str:
        # Australia/Sydney falls back on Sun 2026-04-05 (AEDT +11:00 -> AEST +10:00)
        # Mon 2026-04-06 09:00 AEST (+10:00) == 06:00 Asia/Ho_Chi_Minh (+07:00)
        evs = [
            _ev(
                "syd-rec", "Sydney Standup", "2026-03-30T09:00:00+11:00", "2026-03-30T09:30:00+11:00",
                tz="Australia/Sydney", cal="apac", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=3",
            ),
            _ev("vn-early", "Gọi sớm VN", "2026-04-06T06:00:00+07:00", "2026-04-06T06:30:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=21)
        assert len(c) == 1 and c[0].overlap_minutes == 30 and c[0].is_cross_calendar
        return "sydney_southern_dst=30m"

    def m07_europe_london_bst_spring_forward() -> str:
        # Europe/London springs forward Sun 2026-03-29 (GMT +00:00 -> BST +01:00)
        # Mon 2026-03-30 10:00 BST (+01:00) == 16:00 Asia/Ho_Chi_Minh (+07:00)
        evs = [
            _ev(
                "lon-rec", "London Review", "2026-03-23T10:00:00+00:00", "2026-03-23T11:00:00+00:00",
                tz="Europe/London", cal="uk-client", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=3",
            ),
            _ev("vn-pm", "Họp chiều VN", "2026-03-30T16:30:00+07:00", "2026-03-30T17:30:00+07:00", cal="work"),
        ]
        c = detect_calendar_conflicts(evs, window_days=21)
        assert len(c) == 1 and c[0].overlap_minutes == 30
        return "london_bst_spring_forward=30m"

    def m08_ny_us_spring_forward_vs_sydney_overlap() -> str:
        # Both NY (EDT -04:00 on 2026-03-16) and VN (+07:00): 09:00 EDT == 20:00 VN
        evs = [
            _ev(
                "ny-rec", "US Sync", "2026-03-02T09:00:00-05:00", "2026-03-02T10:00:00-05:00",
                tz="America/New_York", cal="us-work", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=4",
            ),
            _ev("vn-night", "Ăn tối", "2026-03-16T19:30:00+07:00", "2026-03-16T21:00:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=30)
        assert len(c) == 1 and c[0].overlap_minutes == 60
        return "ny_edt_vs_vn=60m"

    def m09_exdate_across_dst_prevents_false_conflict() -> str:
        evs = [
            _ev(
                "ny-ex", "US Sync", "2026-03-02T09:00:00-05:00", "2026-03-02T10:00:00-05:00",
                tz="America/New_York", cal="us-work", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=4",
                exdates=["2026-03-16T09:00:00-04:00"],
            ),
            _ev("vn-night", "Ăn tối", "2026-03-16T19:30:00+07:00", "2026-03-16T21:00:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=30)
        assert len(c) == 0
        return "exdate_across_dst=0_false_positive"

    def m10_recurrence_id_cross_calendar_detachment() -> str:
        evs = [
            _ev(
                "w-rec", "Team Sync", "2026-12-14T09:00:00+07:00", "2026-12-14T10:00:00+07:00",
                cal="work", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=3",
            ),
            _ev(
                "w-rec-exc", "Team Sync (dời chiều)", "2026-12-21T15:00:00+07:00", "2026-12-21T16:00:00+07:00",
                cal="work", parent_uid="w-rec", recurrence_id="2026-12-21T09:00:00+07:00",
            ),
            _ev("p-am", "Khám sức khỏe", "2026-12-21T09:00:00+07:00", "2026-12-21T10:00:00+07:00", cal="personal"),
            _ev("p-pm", "Đón con", "2026-12-21T15:30:00+07:00", "2026-12-21T16:30:00+07:00", cal="personal"),
        ]
        c = detect_calendar_conflicts(evs, window_days=21)
        assert len(c) == 1 and {c[0].event_a_uid, c[0].event_b_uid} == {"w-rec-exc", "p-pm"}
        return "recurrence_id_cross_cal=ok"

    def m11_two_recurring_series_colliding_across_calendars() -> str:
        evs = [
            _ev(
                "s1", "Daily Standup", "2026-12-14T09:00:00+07:00", "2026-12-14T09:30:00+07:00",
                cal="work", is_recurring=True, rrule="FREQ=DAILY;COUNT=5",
            ),
            _ev(
                "s2", "Tập thể dục", "2026-12-15T09:15:00+07:00", "2026-12-15T09:45:00+07:00",
                cal="personal", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=TU,TH;COUNT=2",
            ),
        ]
        c = detect_calendar_conflicts(evs, window_days=14)
        assert len(c) == 2 and all(x.is_cross_calendar and x.overlap_minutes == 15 for x in c)
        return "two_rrule_series_collisions=2"

    def m12_stats_calendars_breakdown_and_filter() -> str:
        evs = [
            _ev("a", "A", "2026-12-18T10:00:00+07:00", "2026-12-18T11:00:00+07:00", cal="work"),
            _ev("b", "B", "2026-12-18T10:30:00+07:00", "2026-12-18T11:30:00+07:00", cal="personal"),
            _ev("c", "C", "2026-12-19T10:00:00+07:00", "2026-12-19T11:00:00+07:00", cal="work"),
        ]
        st = compute_calendar_stats(evs, [])
        assert st.calendars_count == {"work": 2, "personal": 1}
        assert st.cross_calendar_conflict_count == 1
        assert len(filter_events(evs, source_calendar="work")) == 2
        return f"calendars={st.calendars_count}, cross={st.cross_calendar_conflict_count}"

    def m13_api_multi_calendar_import_search_and_stats() -> str:
        ics_work = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Work//EN\r\n"
            "BEGIN:VEVENT\r\nUID:w-api-1@slotmend.local\r\nSUMMARY:Họp dự án\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T203000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        ).encode()
        ics_pers = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Personal//EN\r\n"
            "BEGIN:VEVENT\r\nUID:p-api-1@slotmend.local\r\nSUMMARY:Ăn tối gia đình\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T193000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        ).encode()
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "mc.db")) as client:
            r1 = client.post("/api/calendar/import?source_calendar=work", files={"file": ("work.ics", ics_work, "text/calendar")}).json()
            r2 = client.post("/api/calendar/import?source_calendar=personal", files={"file": ("personal.ics", ics_pers, "text/calendar")}).json()
            assert r1["imported_count"] == 1 and r2["imported_count"] == 1
            assert len(r2["import_conflicts"]) == 1 and r2["import_conflicts"][0]["is_cross_calendar"] is True
            w_only = client.get("/api/events/search?source_calendar=work").json()
            assert len(w_only) == 1 and w_only[0]["source_calendar"] == "work"
            st = client.get("/api/calendar/stats").json()
            assert st["cross_calendar_conflict_count"] == 1 and st["calendars_count"] == {"work": 1, "personal": 1}
            return "api_multical_import+search+stats=ok"

    def m14_smbak_preserves_source_calendar() -> str:
        ics_work = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Work//EN\r\n"
            "BEGIN:VEVENT\r\nUID:w-bak-1@slotmend.local\r\nSUMMARY:Họp bảo mật\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T100000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T110000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        ).encode()
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "mcbak.db")) as client:
            client.post("/api/calendar/import?source_calendar=team-alpha", files={"file": ("w.ics", ics_work, "text/calendar")})
            bak = client.post("/api/backup/export", json={"passphrase": "MultiCalPass#2026"}).content
            client.delete("/api/calendar/wipe")
            client.post(
                "/api/backup/restore",
                files={"file": ("b.smbak", bak, "application/octet-stream")},
                data={"passphrase": "MultiCalPass#2026"},
            )
            evs = client.get("/api/events").json()
            assert len(evs) == 1 and evs[0]["source_calendar"] == "team-alpha"
            return "smbak_preserved_source_calendar=team-alpha"

    for name, fn in [
        ("cross_vs_same_calendar_flag", m01_cross_calendar_vs_same_calendar_flag),
        ("byday_neg1_last_friday", m02_last_friday_of_month_byday_neg1),
        ("byday_2tu_second_tuesday", m03_second_tuesday_byday_2tu),
        ("bysetpos_neg1_last_weekday", m04_bysetpos_last_weekday_of_month),
        ("biweekly_interval2_exact", m05_biweekly_interval2_skips_off_week),
        ("southern_dst_sydney_fallback", m06_southern_hemisphere_dst_sydney_fallback),
        ("europe_london_bst_spring", m07_europe_london_bst_spring_forward),
        ("ny_edt_vs_vn_overlap", m08_ny_us_spring_forward_vs_sydney_overlap),
        ("exdate_across_dst_safe", m09_exdate_across_dst_prevents_false_conflict),
        ("recurrence_id_cross_cal", m10_recurrence_id_cross_calendar_detachment),
        ("two_rrule_series_collide", m11_two_recurring_series_colliding_across_calendars),
        ("stats_calendars_breakdown", m12_stats_calendars_breakdown_and_filter),
        ("api_multical_import_search", m13_api_multi_calendar_import_search_and_stats),
        ("smbak_preserves_source_cal", m14_smbak_preserves_source_calendar),
    ]:
        checks.append(_run(name, fn))

    passed = sum(1 for c in checks if c.passed)
    return {
        "passed": passed,
        "total": len(checks),
        "total_latency_ms": round(sum(c.latency_ms for c in checks), 2),
        "checks": [
            {"name": c.name, "passed": c.passed, "latency_ms": c.latency_ms, "detail": c.detail}
            for c in checks
        ],
    }


if __name__ == "__main__":
    summary = run_multical_dst_benchmark()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary["passed"] != summary["total"]:
        raise SystemExit(1)
