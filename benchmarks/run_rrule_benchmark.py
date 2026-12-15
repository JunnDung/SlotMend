"""Benchmark for RRULE/EXDATE/RECURRENCE-ID occurrence expansion & conflict detection."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from slotmend.calendar_core.ics_codec import export_ics_copy, parse_ics_bytes
from slotmend.detection.validator import _find_schedule_conflicts


@dataclass(frozen=True)
class RRuleCase:
    case_id: str
    description: str
    ics_text: str
    target_uid: str
    proposed_start: str
    proposed_end: str
    expect_conflict: bool
    expect_conflict_summary: str | None = None


def _wrap_ics(vevents: str) -> str:
    return (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//SlotMend//RRuleBench//VN\r\n"
        f"{vevents}"
        "END:VCALENDAR\r\n"
    )


def _target_vevent(
    uid: str = "target-evt",
    summary: str = "Họp khách hàng",
    dtstart: str = "TZID=Asia/Ho_Chi_Minh:20260401T140000",
    dtend: str = "TZID=Asia/Ho_Chi_Minh:20260401T150000",
) -> str:
    return (
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"DTSTART;{dtstart}\r\n"
        f"DTEND;{dtend}\r\n"
        "STATUS:CONFIRMED\r\n"
        "END:VEVENT\r\n"
    )


def build_cases() -> list[RRuleCase]:
    return [
        RRuleCase(
            case_id="rr_01_weekly_future_hit",
            description="Weekly standup (Wed 09:00) conflicts with target moved to Week +3 Wed 09:30",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-weekly\r\n"
                "SUMMARY:Daily Standup Tuần\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-22T09:30:00+07:00",
            proposed_end="2026-04-22T10:30:00+07:00",
            expect_conflict=True,
            expect_conflict_summary="Daily Standup Tuần",
        ),
        RRuleCase(
            case_id="rr_02_exdate_single_suppresses",
            description="EXDATE on Week +3 Wed suppresses conflict on that date",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-ex1\r\n"
                "SUMMARY:Standup Ngoại Lệ\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
                "EXDATE;TZID=Asia/Ho_Chi_Minh:20260422T090000\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-22T09:00:00+07:00",
            proposed_end="2026-04-22T10:00:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_03_exdate_multiple_lines",
            description="Multiple EXDATE lines (Week +2 and Week +4) suppress Week +4",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-ex2\r\n"
                "SUMMARY:Họp Nhóm\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
                "EXDATE;TZID=Asia/Ho_Chi_Minh:20260415T090000\r\n"
                "EXDATE;TZID=Asia/Ho_Chi_Minh:20260429T090000\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-29T09:15:00+07:00",
            proposed_end="2026-04-29T10:15:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_04_exdate_other_week_still_hits",
            description="EXDATE on Week +2 does NOT suppress Week +3",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-ex3\r\n"
                "SUMMARY:Họp Nhóm\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
                "EXDATE;TZID=Asia/Ho_Chi_Minh:20260415T090000\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-22T09:15:00+07:00",
            proposed_end="2026-04-22T10:15:00+07:00",
            expect_conflict=True,
            expect_conflict_summary="Họp Nhóm",
        ),
        RRuleCase(
            case_id="rr_05_count_boundary_expired",
            description="RRULE COUNT=3 ends Apr 15, so Apr 29 has no conflict",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-cnt\r\n"
                "SUMMARY:Khóa Học 3 Buổi\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;COUNT=3\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-29T09:00:00+07:00",
            proposed_end="2026-04-29T10:00:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_06_until_boundary_expired",
            description="RRULE UNTIL=20260420T235959Z ends before Apr 29",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-until\r\n"
                "SUMMARY:Chuỗi Tạm Thời\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;UNTIL=20260420T235959Z\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-29T09:00:00+07:00",
            proposed_end="2026-04-29T10:00:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_07_biweekly_off_week_clear",
            description="INTERVAL=2 biweekly starting Apr 1 has no occurrence on Apr 8",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:biweekly-1\r\n"
                "SUMMARY:Review Sprint 2 Tuần\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T150000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T160000\r\n"
                "RRULE:FREQ=WEEKLY;INTERVAL=2\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-08T15:00:00+07:00",
            proposed_end="2026-04-08T16:00:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_08_biweekly_on_week_hit",
            description="INTERVAL=2 biweekly starting Apr 1 conflicts on Apr 15",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:biweekly-2\r\n"
                "SUMMARY:Review Sprint 2 Tuần\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T150000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T160000\r\n"
                "RRULE:FREQ=WEEKLY;INTERVAL=2\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-15T15:30:00+07:00",
            proposed_end="2026-04-15T16:30:00+07:00",
            expect_conflict=True,
            expect_conflict_summary="Review Sprint 2 Tuần",
        ),
        RRuleCase(
            case_id="rr_09_byday_mwf_friday_hit",
            description="BYDAY=MO,WE,FR hits on Friday Week +2 (Apr 17)",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:mwf-1\r\n"
                "SUMMARY:Tập Thể Dục\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T180000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T190000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-17T18:15:00+07:00",
            proposed_end="2026-04-17T19:15:00+07:00",
            expect_conflict=True,
            expect_conflict_summary="Tập Thể Dục",
        ),
        RRuleCase(
            case_id="rr_10_byday_mwf_thursday_clear",
            description="BYDAY=MO,WE,FR does NOT hit on Thursday (Apr 16)",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:mwf-2\r\n"
                "SUMMARY:Tập Thể Dục\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T180000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T190000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-16T18:15:00+07:00",
            proposed_end="2026-04-16T19:15:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_11_monthly_bymonthday_hit",
            description="MONTHLY;BYMONTHDAY=15 conflicts on May 15",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:monthly-15\r\n"
                "SUMMARY:Chốt Số Hàng Tháng\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260415T100000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260415T110000\r\n"
                "RRULE:FREQ=MONTHLY;BYMONTHDAY=15\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-05-15T10:30:00+07:00",
            proposed_end="2026-05-15T11:30:00+07:00",
            expect_conflict=True,
            expect_conflict_summary="Chốt Số Hàng Tháng",
        ),
        RRuleCase(
            case_id="rr_12_daily_count_hit",
            description="DAILY;COUNT=10 hits Day +5 (Apr 6)",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:daily-10\r\n"
                "SUMMARY:Đồng Bộ Nhanh\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T083000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T084500\r\n"
                "RRULE:FREQ=DAILY;COUNT=10\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-06T08:00:00+07:00",
            proposed_end="2026-04-06T09:00:00+07:00",
            expect_conflict=True,
            expect_conflict_summary="Đồng Bộ Nhanh",
        ),
        RRuleCase(
            case_id="rr_13_recurrence_id_moved_frees_old_slot",
            description="RECURRENCE-ID moves Apr 15 standup from 09:00 to 11:00 -> 09:00 slot is free",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-rec\r\n"
                "SUMMARY:Standup Tuần\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
                "END:VEVENT\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:standup-rec\r\n"
                "RECURRENCE-ID;TZID=Asia/Ho_Chi_Minh:20260415T090000\r\n"
                "SUMMARY:Standup Tuần (Dời 11h)\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260415T110000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260415T120000\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-15T09:00:00+07:00",
            proposed_end="2026-04-15T10:00:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_14_recurrence_id_moved_hits_new_slot",
            description="RECURRENCE-ID moved Apr 15 standup to 11:00 -> 11:00 slot conflicts",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-rec2\r\n"
                "SUMMARY:Standup Tuần\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
                "END:VEVENT\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:standup-rec2\r\n"
                "RECURRENCE-ID;TZID=Asia/Ho_Chi_Minh:20260415T090000\r\n"
                "SUMMARY:Standup Tuần (Dời 11h)\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260415T110000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260415T120000\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-15T11:30:00+07:00",
            proposed_end="2026-04-15T12:30:00+07:00",
            expect_conflict=True,
            expect_conflict_summary="Standup Tuần (Dời 11h)",
        ),
        RRuleCase(
            case_id="rr_15_recurrence_id_cancelled_frees_slot",
            description="RECURRENCE-ID with STATUS:CANCELLED frees Apr 15 09:00 slot",
            ics_text=_wrap_ics(
                _target_vevent()
                + "BEGIN:VEVENT\r\n"
                "UID:standup-rec3\r\n"
                "SUMMARY:Standup Tuần\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260401T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260401T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=WE\r\n"
                "END:VEVENT\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:standup-rec3\r\n"
                "RECURRENCE-ID;TZID=Asia/Ho_Chi_Minh:20260415T090000\r\n"
                "SUMMARY:Standup Tuần\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20260415T090000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20260415T100000\r\n"
                "STATUS:CANCELLED\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-04-15T09:00:00+07:00",
            proposed_end="2026-04-15T10:00:00+07:00",
            expect_conflict=False,
        ),
        RRuleCase(
            case_id="rr_16_dst_wall_clock_ny_spring_forward",
            description="America/New_York weekly Mon 09:00 preserves local 09:00 EDT after DST spring-forward (2026-03-08)",
            ics_text=_wrap_ics(
                _target_vevent(
                    dtstart="TZID=America/New_York:20260302T140000",
                    dtend="TZID=America/New_York:20260302T150000",
                )
                + "BEGIN:VEVENT\r\n"
                "UID:ny-standup\r\n"
                "SUMMARY:NY Weekly Sync\r\n"
                "DTSTART;TZID=America/New_York:20260302T090000\r\n"
                "DTEND;TZID=America/New_York:20260302T100000\r\n"
                "RRULE:FREQ=WEEKLY;BYDAY=MO\r\n"
                "END:VEVENT\r\n"
            ),
            target_uid="target-evt",
            proposed_start="2026-03-16T09:15:00-04:00",
            proposed_end="2026-03-16T10:15:00-04:00",
            expect_conflict=True,
            expect_conflict_summary="NY Weekly Sync",
        ),
    ]


def run_benchmark() -> dict[str, object]:
    cases = build_cases()
    passed = 0
    failures: list[dict[str, object]] = []
    latencies_ms: list[float] = []

    for case in cases:
        events, _issues = parse_ics_bytes(case.ics_text.encode("utf-8"))
        target = next(ev for ev in events if ev.uid == case.target_uid)
        t0 = time.perf_counter()
        conflicts = _find_schedule_conflicts(target, case.proposed_start, case.proposed_end, events)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        got_conflict = len(conflicts) > 0
        summary_ok = (
            not case.expect_conflict
            or case.expect_conflict_summary is None
            or any(c.conflicting_summary == case.expect_conflict_summary for c in conflicts)
        )
        if got_conflict == case.expect_conflict and summary_ok:
            passed += 1
        else:
            failures.append(
                {
                    "case_id": case.case_id,
                    "expect_conflict": case.expect_conflict,
                    "got_conflict": got_conflict,
                    "conflicts": [c.conflicting_summary for c in conflicts],
                }
            )

    # Also check EXDATE round-trip preservation
    ex_ics = cases[2].ics_text.encode("utf-8")
    ev_in, _ = parse_ics_bytes(ex_ics)
    exported = export_ics_copy(ev_in)
    exdate_preserved = "EXDATE" in exported.ics_content

    latencies_ms.sort()
    p50 = latencies_ms[len(latencies_ms) // 2]
    p95 = latencies_ms[min(len(latencies_ms) - 1, int(len(latencies_ms) * 0.95))]
    return {
        "total": len(cases),
        "passed": passed,
        "failed": len(failures),
        "exdate_roundtrip_preserved": exdate_preserved,
        "latency_p50_ms": round(p50, 3),
        "latency_p95_ms": round(p95, 3),
        "failures": failures,
    }


if __name__ == "__main__":
    report = run_benchmark()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    out_path = Path("D:/temp/rrule_bench_last.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
