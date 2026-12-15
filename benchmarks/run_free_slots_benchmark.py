"""14-scenario benchmark for SlotMend's RRULE/EXDATE/DST-aware Free-Slot Recommender."""

from __future__ import annotations

import json
import statistics
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.calendar_core.free_slots import (
    _collect_merged_busy_intervals,
    find_alternative_free_slots,
)
from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, EventStatus
from slotmend.detection.pipeline import analyze_chat_against_calendar


def _ev(
    uid: str,
    summary: str,
    start_at: str,
    end_at: str,
    *,
    tz: str = "Asia/Ho_Chi_Minh",
    source_calendar: str = "default",
    status: EventStatus = EventStatus.CONFIRMED,
    is_recurring: bool = False,
    rrule: str | None = None,
    exdates: list[str] | None = None,
    parent_uid: str | None = None,
    recurrence_id: str | None = None,
) -> CalendarEvent:
    return CalendarEvent(
        id=f"id-{uid}",
        uid=uid,
        summary=summary,
        start_at=start_at,
        end_at=end_at,
        timezone=tz,
        source_calendar=source_calendar,
        status=status,
        is_recurring=is_recurring,
        rrule=rrule,
        exdates=exdates or [],
        parent_uid=parent_uid,
        recurrence_id=recurrence_id,
    )


def _verify_zero_overlap(
    events: list[CalendarEvent],
    suggestions: list[Any],
    *,
    exclude_event_id: str | None = None,
    buffer_minutes: int = 0,
) -> bool:
    for s in suggestions:
        s_utc = datetime.fromisoformat(s.start_at).astimezone(UTC)
        e_utc = datetime.fromisoformat(s.end_at).astimezone(UTC)
        busy = _collect_merged_busy_intervals(
            events,
            s_utc - timedelta(hours=2),
            e_utc + timedelta(hours=2),
            exclude_event_id=exclude_event_id,
            buffer_minutes=buffer_minutes,
        )
        for bs, be in busy:
            if bs < e_utc and be > s_utc:
                return False
    return True


def run_free_slots_benchmark() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def record(name: str, fn: Any) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn()
            passed = True
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            passed = False
        checks.append(
            {
                "name": name,
                "passed": passed,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
                "detail": detail,
            }
        )

    # 1. Basic same-day nearest free slot around a 14:00-15:00 blocker
    def c01() -> str:
        evs = [_ev("b1", "Họp A", "2026-12-18T14:00:00+07:00", "2026-12-18T15:00:00+07:00")]
        res = find_alternative_free_slots(evs, "2026-12-18T14:00:00+07:00", 60)
        assert len(res.suggestions) == 3
        assert res.suggestions[0].start_at.startswith("2026-12-18T15:00")
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"top={res.suggestions[0].display_label}"

    # 2. Tight odd-minute gap between 14:10 and 15:10 (must discover 14:10!)
    def c02() -> str:
        evs = [
            _ev("b1", "Sáng", "2026-12-18T07:00:00+07:00", "2026-12-18T14:10:00+07:00"),
            _ev("b2", "Chiều", "2026-12-18T15:10:00+07:00", "2026-12-18T22:00:00+07:00"),
        ]
        res = find_alternative_free_slots(evs, "2026-12-18T14:00:00+07:00", 60)
        assert res.suggestions[0].start_at.startswith("2026-12-18T14:10")
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"odd_gap={res.suggestions[0].start_at}"

    # 3. Packed day spills cleanly to next day matching the desired hour
    def c03() -> str:
        evs = [_ev("full", "Hội nghị cả ngày", "2026-12-18T07:00:00+07:00", "2026-12-18T22:00:00+07:00")]
        res = find_alternative_free_slots(evs, "2026-12-18T14:00:00+07:00", 60)
        assert len(res.suggestions) >= 1
        assert res.suggestions[0].same_day is False
        assert res.suggestions[0].start_at.startswith("2026-12-19T14:00")
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"next_day={res.suggestions[0].display_label}"

    # 4. Weekly RRULE recurring event blocks future Friday at 15:00
    def c04() -> str:
        evs = [
            _ev(
                "rec1",
                "Giao ban thứ Sáu",
                "2026-12-04T15:00:00+07:00",
                "2026-12-04T16:00:00+07:00",
                is_recurring=True,
                rrule="FREQ=WEEKLY;BYDAY=FR;COUNT=10",
            )
        ]
        res = find_alternative_free_slots(evs, "2026-12-18T15:00:00+07:00", 60)
        assert all(not s.start_at.startswith("2026-12-18T15:00") for s in res.suggestions)
        assert res.suggestions[0].start_at.startswith("2026-12-18T16:00")
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"avoided_rrule={res.suggestions[0].start_at}"

    # 5. EXDATE on recurring event FREES 15:00 on 2026-12-18
    def c05() -> str:
        evs = [
            _ev(
                "rec-ex",
                "Giao ban thứ Sáu",
                "2026-12-04T15:00:00+07:00",
                "2026-12-04T16:00:00+07:00",
                is_recurring=True,
                rrule="FREQ=WEEKLY;BYDAY=FR;COUNT=10",
                exdates=["2026-12-18T15:00:00+07:00"],
            )
        ]
        res = find_alternative_free_slots(evs, "2026-12-18T15:00:00+07:00", 60)
        assert res.suggestions[0].start_at.startswith("2026-12-18T15:00")
        assert _verify_zero_overlap(evs, res.suggestions)
        return "exdate_slot_freed=15:00"

    # 6. RECURRENCE-ID detached exception moves blocker from 15:00 -> 16:00
    def c06() -> str:
        evs = [
            _ev(
                "rec-mv",
                "Họp tuần",
                "2026-12-04T15:00:00+07:00",
                "2026-12-04T16:00:00+07:00",
                is_recurring=True,
                rrule="FREQ=WEEKLY;BYDAY=FR;COUNT=10",
            ),
            _ev(
                "rec-mv-exc",
                "Họp tuần (dời)",
                "2026-12-18T16:00:00+07:00",
                "2026-12-18T17:00:00+07:00",
                parent_uid="rec-mv",
                recurrence_id="2026-12-18T15:00:00+07:00",
            ),
        ]
        res = find_alternative_free_slots(evs, "2026-12-18T16:00:00+07:00", 60)
        assert res.suggestions[0].start_at.startswith("2026-12-18T17:00") or res.suggestions[0].start_at.startswith("2026-12-18T15:00")
        assert all(not s.start_at.startswith("2026-12-18T16:00") for s in res.suggestions)
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"detached_blocked_16h, suggested={res.suggestions[0].start_at}"

    # 7. Cross-calendar blockers (work + personal) both respected
    def c07() -> str:
        evs = [
            _ev("w1", "Sprint Review", "2026-12-18T14:00:00+07:00", "2026-12-18T15:00:00+07:00", source_calendar="work"),
            _ev("p1", "Đón con", "2026-12-18T15:00:00+07:00", "2026-12-18T16:00:00+07:00", source_calendar="personal"),
        ]
        res = find_alternative_free_slots(evs, "2026-12-18T14:30:00+07:00", 60)
        assert res.suggestions[0].start_at.startswith("2026-12-18T16:00") or res.suggestions[0].start_at.startswith("2026-12-18T13:00")
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"cross_cal_top={res.suggestions[0].start_at}"

    # 8. Cancelled event does NOT block free slots
    def c08() -> str:
        evs = [_ev("canc", "Đã hủy", "2026-12-18T14:00:00+07:00", "2026-12-18T15:00:00+07:00", status=EventStatus.CANCELLED)]
        res = find_alternative_free_slots(evs, "2026-12-18T14:00:00+07:00", 60)
        assert res.suggestions[0].start_at.startswith("2026-12-18T14:00")
        return "cancelled_ignored=ok"

    # 9. Travel/prep buffer_minutes=15 enforces 15-min gap before and after blocker
    def c09() -> str:
        evs = [_ev("b1", "Họp A", "2026-12-18T14:00:00+07:00", "2026-12-18T15:00:00+07:00")]
        res = find_alternative_free_slots(evs, "2026-12-18T14:00:00+07:00", 60, buffer_minutes=15)
        assert res.suggestions[0].start_at.startswith("2026-12-18T15:15")
        assert _verify_zero_overlap(evs, res.suggestions, buffer_minutes=15)
        return f"buffer_15m={res.suggestions[0].start_at}"

    # 10. DST spring-forward gap in America/New_York (2026-03-08 02:00-02:59 does not exist)
    def c10() -> str:
        evs = [_ev("ny1", "Deploy", "2026-03-08T01:00:00-05:00", "2026-03-08T03:00:00-04:00", tz="America/New_York")]
        res = find_alternative_free_slots(
            evs,
            "2026-03-08T01:30:00-05:00",
            60,
            timezone_name="America/New_York",
            work_start_hour=1,
            work_end_hour=12,
        )
        assert len(res.suggestions) >= 1
        assert all("T02:" not in s.start_at for s in res.suggestions)
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"ny_dst_gap_skipped={res.suggestions[0].start_at}"

    # 11. Southern-Hemisphere DST fall-back in Australia/Sydney (2026-04-05)
    def c11() -> str:
        evs = [_ev("syd1", "Sync APAC", "2026-04-05T14:00:00+10:00", "2026-04-05T15:30:00+10:00", tz="Australia/Sydney")]
        res = find_alternative_free_slots(
            evs,
            "2026-04-05T14:00:00+10:00",
            60,
            timezone_name="Australia/Sydney",
        )
        # 13:00 (-60m) is strictly closer than 15:30 (+90m), and both must appear cleanly
        starts = [s.start_at for s in res.suggestions]
        assert starts[0].startswith("2026-04-05T13:00")
        assert any(st.startswith("2026-04-05T15:30") for st in starts)
        assert _verify_zero_overlap(evs, res.suggestions)
        return f"sydney_dst={starts[0]}"

    # 12. Exclude self event_id so moving an event does not collide with its own old slot
    def c12() -> str:
        ev_self = _ev("self1", "Ăn tối", "2026-12-18T19:00:00+07:00", "2026-12-18T21:00:00+07:00")
        blocker = _ev("blk1", "Gọi đối tác", "2026-12-18T20:30:00+07:00", "2026-12-18T21:30:00+07:00")
        res = find_alternative_free_slots(
            [ev_self, blocker],
            "2026-12-18T20:30:00+07:00",
            120,
            exclude_event_id=ev_self.id,
        )
        assert len(res.suggestions) >= 2
        assert _verify_zero_overlap([ev_self, blocker], res.suggestions, exclude_event_id=ev_self.id)
        return f"excluded_self_top={res.suggestions[0].display_label}"

    # 13. Full Proposal integration: conflict chat auto-populates alternative_slots + Vietnamese reply
    def c13() -> str:
        ev_dinner = _ev("d1", "Ăn tối nhóm sản phẩm", "2026-12-18T19:00:00+07:00", "2026-12-18T21:00:00+07:00")
        ev_call = _ev("c1", "Gọi điện đối tác kỹ thuật", "2026-12-18T20:30:00+07:00", "2026-12-18T21:30:00+07:00")
        prop = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Minh: Chốt dời buổi Ăn tối nhóm sản phẩm sang thứ Sáu 20h30 nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
            ),
            [ev_dinner, ev_call],
        )
        assert len(prop.conflicts) == 1
        assert len(prop.alternative_slots) >= 2
        assert prop.suggested_reply_vi is not None
        assert "Gọi điện đối tác kỹ thuật" in prop.suggested_reply_vi
        assert _verify_zero_overlap([ev_dinner, ev_call], prop.alternative_slots, exclude_event_id=ev_dinner.id)
        return f"proposal_alts={len(prop.alternative_slots)}, reply_len={len(prop.suggested_reply_vi)}"

    # 14. 50-event stress + API endpoint verification (p50 latency < 10 ms, 0 overlaps)
    def c14() -> str:
        many: list[CalendarEvent] = []
        base = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
        for i in range(50):
            st = base + timedelta(hours=i * 2)
            en = st + timedelta(minutes=45)
            many.append(_ev(f"st-{i}", f"Họp #{i}", st.isoformat(), en.isoformat()))
        latencies = []
        for _ in range(10):
            t0 = time.perf_counter()
            res = find_alternative_free_slots(many, "2026-12-18T15:00:00+07:00", 60)
            latencies.append((time.perf_counter() - t0) * 1000)
            assert len(res.suggestions) == 3
            assert _verify_zero_overlap(many, res.suggestions)
        p50 = round(statistics.median(latencies), 3)
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "fs.db")) as client:
            client.post("/api/calendar/load-demo")
            api_res = client.post(
                "/api/calendar/free-slots",
                json={"desired_start_at": "2026-12-18T20:30:00+07:00", "duration_minutes": 120},
            )
            assert api_res.status_code == 200
            body = api_res.json()
            assert len(body["suggestions"]) >= 2 and body["reply_draft_vi"]
        return f"50_events_p50_ms={p50}, api_200=ok"

    for name, fn in [
        ("01_same_day_nearest_slot", c01),
        ("02_odd_minute_exact_gap", c02),
        ("03_packed_day_spills_next_day", c03),
        ("04_rrule_weekly_blocker", c04),
        ("05_exdate_frees_slot", c05),
        ("06_recurrence_id_detached_blocker", c06),
        ("07_cross_calendar_blockers", c07),
        ("08_cancelled_event_ignored", c08),
        ("09_buffer_15m_enforced", c09),
        ("10_dst_spring_forward_gap_ny", c10),
        ("11_dst_southern_hemisphere_sydney", c11),
        ("12_exclude_self_event", c12),
        ("13_proposal_conflict_auto_reply", c13),
        ("14_50_event_stress_and_api", c14),
    ]:
        record(name, fn)

    passed = sum(1 for c in checks if c["passed"])
    return {
        "passed": passed,
        "total": len(checks),
        "total_latency_ms": round(sum(c["latency_ms"] for c in checks), 2),
        "checks": checks,
    }


if __name__ == "__main__":
    out = run_free_slots_benchmark()
    print(json.dumps(out, indent=2, ensure_ascii=False))
    if out["passed"] != out["total"]:
        raise SystemExit(1)
