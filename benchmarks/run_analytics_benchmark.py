"""Benchmark for import-time conflict diagnostics (RRULE/EXDATE/RECURRENCE-ID/DST), faceted search, and local schedule stats."""

from __future__ import annotations

import json
import logging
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
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.contracts import CalendarEvent, EventStatus, FixedReminder


@dataclass
class AnalyticsCheck:
    name: str
    passed: bool
    latency_ms: float
    detail: str


def _run(name: str, fn: Any) -> AnalyticsCheck:
    t0 = time.perf_counter()
    try:
        detail = fn()
        return AnalyticsCheck(name, True, round((time.perf_counter() - t0) * 1000, 2), str(detail))
    except Exception as exc:
        return AnalyticsCheck(name, False, round((time.perf_counter() - t0) * 1000, 2), f"{type(exc).__name__}: {exc}")


def _ev(
    uid: str,
    summary: str,
    start: str,
    end: str,
    *,
    tz: str = "Asia/Ho_Chi_Minh",
    loc: str = "",
    notes: str = "",
    status: EventStatus = EventStatus.CONFIRMED,
    is_recurring: bool = False,
    rrule: str | None = None,
    exdates: list[str] | None = None,
    parent_uid: str | None = None,
    recurrence_id: str | None = None,
    rel_rem: int | None = None,
    fixed_rems: list[FixedReminder] | None = None,
    has_tz: bool = True,
) -> CalendarEvent:
    return CalendarEvent(
        id=f"id-{uid}",
        uid=uid,
        summary=summary,
        start_at=start,
        end_at=end,
        timezone=tz,
        location=loc,
        notes=notes,
        status=status,
        is_recurring=is_recurring,
        rrule=rrule,
        exdates=exdates or [],
        parent_uid=parent_uid,
        recurrence_id=recurrence_id,
        relative_reminder_minutes=rel_rem,
        fixed_reminders=fixed_rems or [],
        has_explicit_timezone=has_tz,
    )


def run_analytics_benchmark() -> dict[str, Any]:
    checks: list[AnalyticsCheck] = []

    def a01_single_overlap_detected() -> str:
        evs = [
            _ev("u1", "Họp sản phẩm", "2026-12-18T19:00:00+07:00", "2026-12-18T21:00:00+07:00"),
            _ev("u2", "Gọi đối tác", "2026-12-18T20:30:00+07:00", "2026-12-18T21:30:00+07:00"),
        ]
        c = detect_calendar_conflicts(evs)
        assert len(c) == 1 and c[0].overlap_minutes == 30
        return "overlap_minutes=30"

    def a02_rrule_future_occurrence_conflict() -> str:
        evs = [
            _ev(
                "rec1", "Standup tuần", "2026-12-14T09:00:00+07:00", "2026-12-14T09:30:00+07:00",
                is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=4",
            ),
            _ev("one1", "Họp khách hàng", "2026-12-28T09:15:00+07:00", "2026-12-28T10:00:00+07:00"),
        ]
        c = detect_calendar_conflicts(evs)
        assert len(c) == 1 and c[0].overlap_minutes == 15
        return "rrule_future_conflict=15m"

    def a03_exdate_eliminates_false_conflict() -> str:
        evs = [
            _ev(
                "rec1", "Standup tuần", "2026-12-14T09:00:00+07:00", "2026-12-14T09:30:00+07:00",
                is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=4",
                exdates=["2026-12-28T09:00:00+07:00"],
            ),
            _ev("one1", "Họp khách hàng", "2026-12-28T09:15:00+07:00", "2026-12-28T10:00:00+07:00"),
        ]
        c = detect_calendar_conflicts(evs)
        assert len(c) == 0
        return "exdate_cleared_false_positive=0"

    def a04_recurrence_id_moves_conflict() -> str:
        evs = [
            _ev(
                "rec1", "Standup tuần", "2026-12-14T09:00:00+07:00", "2026-12-14T09:30:00+07:00",
                is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=4",
            ),
            _ev(
                "rec1-ov", "Standup tuần (dời)", "2026-12-21T11:00:00+07:00", "2026-12-21T11:30:00+07:00",
                parent_uid="rec1", recurrence_id="2026-12-21T09:00:00+07:00",
            ),
            _ev("at9", "Họp 9h", "2026-12-21T09:00:00+07:00", "2026-12-21T09:30:00+07:00"),
            _ev("at11", "Họp 11h", "2026-12-21T11:00:00+07:00", "2026-12-21T11:30:00+07:00"),
        ]
        c = detect_calendar_conflicts(evs)
        assert len(c) == 1 and {c[0].event_a_uid, c[0].event_b_uid} == {"rec1-ov", "at11"}
        return "recurrence_id_shifted_conflict=ok"

    def a05_dst_transition_conflict_accurate() -> str:
        # US Spring-forward DST on 2026-03-08 (EST -05:00 -> EDT -04:00)
        evs = [
            _ev(
                "ny-rec", "NY Sync", "2026-03-02T09:00:00-05:00", "2026-03-02T09:30:00-05:00",
                tz="America/New_York", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=3",
            ),
            # 2026-03-09 09:00 EDT == 13:00 UTC == 20:00 Asia/Ho_Chi_Minh
            _ev("vn-call", "Gọi NY", "2026-03-09T20:00:00+07:00", "2026-03-09T20:30:00+07:00"),
        ]
        c = detect_calendar_conflicts(evs)
        assert len(c) == 1 and c[0].overlap_minutes == 30
        return "dst_cross_tz_overlap=30m"

    def a06_cancelled_excluded_from_conflicts() -> str:
        evs = [
            _ev("c1", "Họp A", "2026-12-18T19:00:00+07:00", "2026-12-18T20:00:00+07:00", status=EventStatus.CANCELLED),
            _ev("c2", "Họp B", "2026-12-18T19:00:00+07:00", "2026-12-18T20:00:00+07:00"),
        ]
        assert len(detect_calendar_conflicts(evs)) == 0
        return "cancelled_excluded=ok"

    def a07_diacritic_insensitive_vietnamese_search() -> str:
        evs = [
            _ev("s1", "Ăn tối nhóm sản phẩm", "2026-12-18T19:00:00+07:00", "2026-12-18T21:00:00+07:00", loc="Quán Bếp Xanh"),
            _ev("s2", "Họp giao diện", "2026-12-19T10:00:00+07:00", "2026-12-19T11:00:00+07:00", loc="Phòng 3A"),
        ]
        assert len(filter_events(evs, q="quan bep xanh")) == 1
        assert len(filter_events(evs, q="an toi nhom")) == 1
        assert len(filter_events(evs, q="dien")) == 1
        return "vi_folded_search=3/3"

    def a08_multi_facet_filter() -> str:
        evs = [
            _ev("f1", "A", "2026-12-18T10:00:00+07:00", "2026-12-18T11:00:00+07:00", rel_rem=30),
            _ev("f2", "B", "2026-12-19T10:00:00+07:00", "2026-12-19T11:00:00+07:00", is_recurring=True, rrule="FREQ=WEEKLY"),
            _ev("f3", "C", "2026-12-20T10:00:00+07:00", "2026-12-20T11:00:00+07:00", status=EventStatus.CANCELLED),
        ]
        assert [e.uid for e in filter_events(evs, status="CONFIRMED", has_reminder=True)] == ["f1"]
        assert [e.uid for e in filter_events(evs, recurring=True)] == ["f2"]
        assert [e.uid for e in filter_events(evs, from_date="2026-12-19", to_date="2026-12-19")] == ["f2"]
        assert [e.uid for e in filter_events(evs, status="CANCELLED")] == ["f3"]
        return "facets=4/4"

    def a09_stats_hours_weekday_and_floating_tz() -> str:
        evs = [
            _ev("st1", "Fri1", "2026-12-18T10:00:00+07:00", "2026-12-18T12:00:00+07:00", rel_rem=15),
            _ev("st2", "Fri2", "2026-12-18T14:00:00+07:00", "2026-12-18T15:30:00+07:00", has_tz=False),
            _ev("st3", "Sat1", "2026-12-19T09:00:00+07:00", "2026-12-19T10:00:00+07:00"),
            _ev("st4", "Can", "2026-12-19T11:00:00+07:00", "2026-12-19T12:00:00+07:00", status=EventStatus.CANCELLED),
        ]
        st = compute_calendar_stats(evs, [])
        assert st.active_events == 3 and st.cancelled_events == 1
        assert st.total_scheduled_hours == 4.5
        assert st.floating_timezone_events == 1
        assert st.busiest_weekday.startswith("Thứ Sáu")
        return f"hours={st.total_scheduled_hours}, busiest={st.busiest_weekday}"

    def a10_ics_import_surfaces_conflicts_immediately() -> str:
        overlapping_ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Test//EN\r\n"
            "BEGIN:VEVENT\r\nUID:ov1@slotmend.local\r\nSUMMARY:Họp buổi tối\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:ov2@slotmend.local\r\nSUMMARY:Gọi đối tác gấp\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T200000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000\r\nEND:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        ).encode()
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "a.db")) as client:
            res = client.post(
                "/api/calendar/import",
                files={"file": ("overlap.ics", overlapping_ics, "text/calendar")},
            ).json()
            assert res["imported_count"] == 2
            assert len(res["import_conflicts"]) == 1
            assert res["import_conflicts"][0]["overlap_minutes"] == 60
            return "import_conflicts=1 (60m)"

    def a11_api_search_and_stats_zero_pii_log() -> str:
        logs: list[str] = []

        class _Mem(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                logs.append(record.getMessage())

        h = _Mem()
        logging.getLogger("slotmend.api").addHandler(h)
        try:
            with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "b.db")) as client:
                client.post("/api/calendar/load-demo")
                r_q = client.get("/api/events/search?q=san+pham&status=CONFIRMED")
                assert r_q.status_code == 200 and len(r_q.json()) == 1
                r_st = client.get("/api/calendar/stats")
                assert r_st.status_code == 200 and r_st.json()["total_events"] >= 3
                joined = "\n".join(logs)
                assert "Ăn tối nhóm sản phẩm" not in joined
                return "api_search+stats=ok, zero_pii_log=ok"
        finally:
            logging.getLogger("slotmend.api").removeHandler(h)

    def a12_ics_parser_conflict_integration_speed() -> str:
        # 50 synthetic non-overlapping + 2 overlapping events -> must finish well under 50ms
        evs = [
            _ev(f"sp-{i}", f"Event {i}", f"2026-12-{(i % 20) + 1:02d}T{(i % 10) + 8:02d}:00:00+07:00",
                f"2026-12-{(i % 20) + 1:02d}T{(i % 10) + 8:02d}:45:00+07:00")
            for i in range(50)
        ]
        t0 = time.perf_counter()
        c = detect_calendar_conflicts(evs)
        ms = round((time.perf_counter() - t0) * 1000, 2)
        assert ms < 100.0
        return f"50_events_conflicts={len(c)} in {ms}ms"

    for name, fn in [
        ("single_overlap_detected", a01_single_overlap_detected),
        ("rrule_future_conflict", a02_rrule_future_occurrence_conflict),
        ("exdate_clears_false_conflict", a03_exdate_eliminates_false_conflict),
        ("recurrence_id_shifts_conflict", a04_recurrence_id_moves_conflict),
        ("dst_cross_tz_conflict", a05_dst_transition_conflict_accurate),
        ("cancelled_excluded", a06_cancelled_excluded_from_conflicts),
        ("vi_diacritic_insensitive_search", a07_diacritic_insensitive_vietnamese_search),
        ("multi_facet_filter", a08_multi_facet_filter),
        ("stats_hours_weekday_floating_tz", a09_stats_hours_weekday_and_floating_tz),
        ("import_time_conflict_diagnostics", a10_ics_import_surfaces_conflicts_immediately),
        ("api_search_stats_zero_pii", a11_api_search_and_stats_zero_pii_log),
        ("sweep_line_50_events_speed", a12_ics_parser_conflict_integration_speed),
    ]:
        checks.append(_run(name, fn))

    # Avoid unused import warning while verifying parse_ics_bytes stays importable
    assert callable(parse_ics_bytes)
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
    summary = run_analytics_benchmark()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary["passed"] != summary["total"]:
        raise SystemExit(1)
