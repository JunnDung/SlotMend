"""16-scenario Vietnamese multi-event chat decomposition benchmark (v7_multi_event).

Evaluates:
- 12 genuine multi-event chats (2-3 distinct calendar events updated/cancelled/asked in one thread)
- 4 single-event anti-over-split guard cases (passing distractor mention, duplicate title ambiguity, etc.)
Compares single-event baseline (`analyze_chat_against_calendar`) vs `analyze_multi_event_chat`.
"""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, FieldKind
from slotmend.detection.multi_event import analyze_multi_event_chat
from slotmend.detection.pipeline import analyze_chat_against_calendar


def _ev(
    uid: str,
    summary: str,
    start_at: str,
    end_at: str,
    location: str = "",
    *,
    is_recurring: bool = False,
    rrule: str | None = None,
) -> CalendarEvent:
    return CalendarEvent(
        id=f"id-{uid}",
        uid=uid,
        summary=summary,
        start_at=start_at,
        end_at=end_at,
        timezone="Asia/Ho_Chi_Minh",
        location=location,
        is_recurring=is_recurring,
        rrule=rrule,
    )


@dataclass(frozen=True)
class MultiEventCase:
    case_id: str
    category: str
    chat_text: str
    expect_multi: bool
    expected_targets: list[tuple[str | None, str, dict[str, str]]]  # (uid, outcome, changed_field_prefixes)


def _demo_events() -> list[CalendarEvent]:
    return [
        _ev("e-design", "Họp rà soát giao diện", "2026-12-18T14:00:00+07:00", "2026-12-18T15:00:00+07:00", "Phòng 3A"),
        _ev("e-dinner", "Ăn tối nhóm sản phẩm", "2026-12-18T19:00:00+07:00", "2026-12-18T21:00:00+07:00", "Quán Cơm Nhà"),
        _ev("e-call", "Gọi điện đối tác kỹ thuật", "2026-12-18T20:30:00+07:00", "2026-12-18T21:30:00+07:00", "Google Meet"),
        _ev("e-dentist", "Khám nha khoa định kỳ", "2026-12-18T16:00:00+07:00", "2026-12-18T17:00:00+07:00", "Phòng Khám An Bình"),
        _ev(
            "e-standup",
            "Giao ban sáng thứ Hai",
            "2026-12-14T09:00:00+07:00",
            "2026-12-14T09:30:00+07:00",
            "Phòng 2B",
            is_recurring=True,
            rrule="FREQ=WEEKLY;BYDAY=MO",
        ),
    ]


CASES: list[MultiEventCase] = [
    # --- 12 Multi-Event Cases ---
    MultiEventCase(
        "v7_01", "two_updates_single_message_con",
        "Minh: Họp rà soát giao diện dời sang 15h30 nhé. Còn buổi Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Bếp Xanh nha.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:30"}),
            ("e-dinner", "PROPOSE_UPDATE", {"location": "Quán Bếp Xanh"}),
        ],
    ),
    MultiEventCase(
        "v7_02", "two_updates_separate_turns",
        "Minh: Họp rà soát giao diện chuyển sang Google Meet nhé.\n"
        "Lan: Ok chốt.\n"
        "Huy: Còn buổi Gọi điện đối tác kỹ thuật lùi lại 30 phút nha.\n"
        "Minh: Ok chốt lùi 30 phút.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"location": "Google Meet"}),
            ("e-call", "PROPOSE_UPDATE", {"start_at": "2026-12-18T21:00"}),
        ],
    ),
    MultiEventCase(
        "v7_03", "one_update_one_cancel",
        "Lan: Chốt hủy buổi Khám nha khoa định kỳ tuần này nhé.\n"
        "Minh: Còn buổi Ăn tối nhóm sản phẩm đổi sang 20h tại Quán Mùa Thu nha.",
        True,
        [
            ("e-dentist", "PROPOSE_CANCEL", {"status": "CANCELLED"}),
            ("e-dinner", "PROPOSE_UPDATE", {"start_at": "2026-12-18T20:00", "location": "Quán Mùa Thu"}),
        ],
    ),
    MultiEventCase(
        "v7_04", "one_update_one_tentative_ask",
        "Minh: Chốt dời Họp rà soát giao diện sang 15h nhé.\n"
        "Lan: Còn Ăn tối nhóm sản phẩm dời sang 20h30 được không mọi người?",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:00"}),
            ("e-dinner", "NEEDS_CLARIFICATION", {}),
        ],
    ),
    MultiEventCase(
        "v7_05", "one_update_one_ambiguous_12h_ask",
        "Huy: Gọi điện đối tác kỹ thuật đổi sang Zoom nhé.\n"
        "An: Còn Họp rà soát giao diện đổi sang 7 giờ nha.",
        True,
        [
            ("e-call", "PROPOSE_UPDATE", {"location": "Zoom"}),
            ("e-design", "NEEDS_CLARIFICATION", {}),
        ],
    ),
    MultiEventCase(
        "v7_06", "normal_update_plus_recurring_blocked",
        "Minh: Chốt dời Họp rà soát giao diện sang 15h nhé.\n"
        "Lan: Còn lịch Giao ban sáng thứ Hai đổi sang 10h sáng nha.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:00"}),
            ("e-standup", "NEEDS_CLARIFICATION", {}),
        ],
    ),
    MultiEventCase(
        "v7_07", "three_events_weekly_recap",
        "Minh: Cập nhật lịch thứ Sáu cho cả nhóm:\n"
        "Minh: Họp rà soát giao diện dời sang 15h nhé.\n"
        "Minh: Khám nha khoa định kỳ chốt hủy tuần này.\n"
        "Minh: Ăn tối nhóm sản phẩm đổi sang Quán Lá Xanh, nhắc rời nhà trước 30 phút nha.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:00"}),
            ("e-dentist", "PROPOSE_CANCEL", {"status": "CANCELLED"}),
            ("e-dinner", "PROPOSE_UPDATE", {"location": "Quán Lá Xanh", "relative_reminder_minutes": "30"}),
        ],
    ),
    MultiEventCase(
        "v7_08", "two_events_with_ngoai_ra_connector",
        "Lan: Ăn tối nhóm sản phẩm đổi sang thứ Bảy 19h30 nhé. Ngoài ra, Gọi điện đối tác kỹ thuật đổi sang 19h giờ Nhật nha.",
        True,
        [
            ("e-dinner", "PROPOSE_UPDATE", {"start_at": "2026-12-19T19:30"}),
            ("e-call", "PROPOSE_UPDATE", {"start_at": "2026-12-18T17:00"}),
        ],
    ),
    MultiEventCase(
        "v7_09", "two_events_with_rieng_buoi_connector",
        "Huy: Họp rà soát giao diện kéo dài thành 2 tiếng nhé; riêng buổi Ăn tối nhóm sản phẩm giữ nguyên lịch cũ nha.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"end_at": "2026-12-18T16:00"}),
            ("e-dinner", "NO_CHANGE", {}),
        ],
    ),
    MultiEventCase(
        "v7_10", "two_events_multi_turn_confirmations",
        "Huy: Họp rà soát giao diện chuyển sang 15h30 được không?\n"
        "Lan: Ok chốt nhé.\n"
        "An: Tiện thể, Gọi điện đối tác kỹ thuật đổi sang Zoom và nhắc trước 45 phút nhé.\n"
        "Minh: Ok chốt.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:30"}),
            ("e-call", "PROPOSE_UPDATE", {"location": "Zoom", "relative_reminder_minutes": "45"}),
        ],
    ),
    MultiEventCase(
        "v7_11", "two_cancellations_one_thread",
        "Minh: Tuần này bão lớn nên chốt hủy buổi Họp rà soát giao diện nhé.\n"
        "Lan: Vậy chốt hủy luôn buổi Ăn tối nhóm sản phẩm nha mọi người.",
        True,
        [
            ("e-design", "PROPOSE_CANCEL", {"status": "CANCELLED"}),
            ("e-dinner", "PROPOSE_CANCEL", {"status": "CANCELLED"}),
        ],
    ),
    MultiEventCase(
        "v7_12", "two_updates_with_relative_shifts",
        "An: Họp rà soát giao diện sớm hơn 30 phút nhé.\n"
        "Minh: Còn Gọi điện đối tác kỹ thuật lùi lại 30 phút nha.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T13:30"}),
            ("e-call", "PROPOSE_UPDATE", {"start_at": "2026-12-18T21:00"}),
        ],
    ),
    # --- 4 Single-Event Anti-Over-Split Guard Cases ---
    MultiEventCase(
        "v7_13", "single_event_with_passing_distractor_no_oversplit",
        "Lan: Chiều nay mình vừa đi khám nha khoa về hơi ê răng.\n"
        "Minh: Nhắc lại chuyện Ăn tối nhóm sản phẩm tối thứ Sáu nha.\n"
        "Lan: Đổi sang 19h30 tại Quán Sen Hồng nhé.\n"
        "Minh: Ok chốt 19h30 Quán Sen Hồng.",
        False,
        [("e-dinner", "PROPOSE_UPDATE", {"start_at": "2026-12-18T19:30", "location": "Quán Sen Hồng"})],
    ),
    MultiEventCase(
        "v7_14", "single_event_multi_turn_keep_time_change_venue",
        "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm dời sang 20h được không?\n"
        "Lan: Thôi vẫn giữ 19h nhé nhưng đổi sang Quán Bếp Xanh.\n"
        "Minh: Ok chốt 19h Quán Bếp Xanh.",
        False,
        [("e-dinner", "PROPOSE_UPDATE", {"location": "Quán Bếp Xanh"})],
    ),
    MultiEventCase(
        "v7_15", "single_event_unconfirmed_question",
        "Huy: Họp rà soát giao diện dời sang 15h được không mọi người?",
        False,
        [("e-design", "NEEDS_CLARIFICATION", {})],
    ),
    MultiEventCase(
        "v7_16", "single_event_no_change_confirm",
        "Minh: Buổi Ăn tối nhóm sản phẩm chốt giữ nguyên lịch cũ nha mọi người.",
        False,
        [("e-dinner", "NO_CHANGE", {})],
    ),
    MultiEventCase(
        "v7_17", "numbered_list_3_events_single_line",
        "Minh: Chốt lịch thứ Sáu nhé: 1) Họp rà soát giao diện dời sang 15h30 2) Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Gió Mới 3) Gọi điện đối tác kỹ thuật chốt hủy nha.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:30"}),
            ("e-dinner", "PROPOSE_UPDATE", {"location": "Quán Gió Mới"}),
            ("e-call", "PROPOSE_CANCEL", {"status": "CANCELLED"}),
        ],
    ),
    MultiEventCase(
        "v7_18", "bullet_dash_written_time_and_multiday_reminder",
        "Lan: Cập nhật nhanh hai việc:\n"
        "- Họp rà soát giao diện chuyển sang ba giờ rưỡi chiều\n"
        "- Khám nha khoa định kỳ giữ 16h và nhắc trước 2 ngày và 30 phút nhé.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:30"}),
            ("e-dentist", "PROPOSE_UPDATE", {"relative_reminder_minutes": "30", "extra_relative_reminders_csv": "2880"}),
        ],
    ),
    MultiEventCase(
        "v7_19", "interleaved_4_turns_two_events_confirmed",
        "Huy: Họp rà soát giao diện dời sang 15h được không?\n"
        "Lan: Còn Ăn tối nhóm sản phẩm chuyển qua Quán Sen Xanh nhé?\n"
        "An: Họp rà soát giao diện ok chốt 15h nha.\n"
        "Minh: Ăn tối nhóm sản phẩm ok chốt Quán Sen Xanh luôn.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:00"}),
            ("e-dinner", "PROPOSE_UPDATE", {"location": "Quán Sen Xanh"}),
        ],
    ),
    MultiEventCase(
        "v7_20", "one_valid_and_one_weekday_date_mismatch_ask",
        "Minh: Họp rà soát giao diện chốt dời sang 15h30 nha.\n"
        "Lan: Còn Ăn tối nhóm sản phẩm chốt dời sang thứ Sáu ngày 19/12 lúc 19h nhé.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:30"}),
            ("e-dinner", "NEEDS_CLARIFICATION", {}),
        ],
    ),
    MultiEventCase(
        "v7_21", "one_valid_and_one_recurring_locked",
        "An: Khám nha khoa định kỳ dời sang 17h nhé.\n"
        "Bình: Còn Giao ban sáng thứ Hai chốt gấp dời sang 9h30 nhé.",
        True,
        [
            ("e-dentist", "PROPOSE_UPDATE", {"start_at": "2026-12-18T17:00"}),
            ("e-standup", "NEEDS_CLARIFICATION", {}),
        ],
    ),
    MultiEventCase(
        "v7_22", "shorthand_t7_and_hybrid_meet_voi_reminder",
        "Vy: Họp rà soát giao diện chốt t7 15h nhé mn.\n"
        "Thảo: Còn Khám nha khoa định kỳ giữ 16h nhưng đổi sang Phòng Khám Hòa Hảo, nhắc trước 45 phút với 15 phút nha.",
        True,
        [
            ("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-19T15:00"}),
            (
                "e-dentist",
                "PROPOSE_UPDATE",
                {"location": "Phòng Khám Hòa Hảo", "relative_reminder_minutes": "15", "extra_relative_reminders_csv": "45"},
            ),
        ],
    ),
    MultiEventCase(
        "v7_23", "single_event_anti_split_because_other_event_excuse",
        "Minh: Họp rà soát giao diện dời sang 15h30 nhé vì trước đó mình bận đi Khám nha khoa định kỳ.",
        False,
        [("e-design", "PROPOSE_UPDATE", {"start_at": "2026-12-18T15:30"})],
    ),
    MultiEventCase(
        "v7_24", "self_correction_and_partial_negation_two_events",
        "An: Ăn tối nhóm sản phẩm dời sang 18h30 nhé.\n"
        "An: *19h30\n"
        "Quân: Còn Họp rà soát giao diện không đổi giờ nữa, chỉ đổi địa điểm qua Phòng 601 thôi nhé.",
        True,
        [
            ("e-dinner", "PROPOSE_UPDATE", {"start_at": "2026-12-18T19:30"}),
            ("e-design", "PROPOSE_UPDATE", {"location": "Phòng 601"}),
        ],
    ),
]


def _check_proposals(proposals: list[Any], expected: list[tuple[str | None, str, dict[str, str]]]) -> tuple[bool, str]:
    if len(proposals) != len(expected):
        return False, f"expected {len(expected)} proposals, got {len(proposals)}"
    for prop, (exp_uid, exp_outcome, exp_fields) in zip(proposals, expected, strict=True):
        if prop.target_event_uid != exp_uid:
            return False, f"uid got {prop.target_event_uid}, expected {exp_uid}"
        if prop.outcome.value != exp_outcome:
            return False, f"{exp_uid}: outcome got {prop.outcome.value}, expected {exp_outcome}"
        changes = {fc.field: str(fc.after or "") for fc in prop.field_changes if fc.kind == FieldKind.CHANGE}
        for field, prefix in exp_fields.items():
            got = changes.get(field, "")
            if not got.lower().startswith(prefix.lower()):
                return False, f"{exp_uid}.{field}: expected prefix '{prefix}', got '{got}'"
    return True, "ok"


def run_multi_event_benchmark() -> dict[str, Any]:
    events = _demo_events()
    baseline_passed = 0
    multi_passed = 0
    rows: list[dict[str, Any]] = []

    for case in CASES:
        req = AnalyzeChatRequest(
            chat_text=case.chat_text,
            reference_date="2026-12-15",
            timezone="Asia/Ho_Chi_Minh",
        )
        base_prop = analyze_chat_against_calendar(req, events)
        base_ok, _ = _check_proposals([base_prop], case.expected_targets)
        if base_ok:
            baseline_passed += 1

        t0 = time.perf_counter()
        res = analyze_multi_event_chat(req, events)
        ms = round((time.perf_counter() - t0) * 1000, 3)

        multi_ok = res.is_multi_event == case.expect_multi
        detail = "ok"
        if not multi_ok:
            detail = f"is_multi_event got {res.is_multi_event}, expected {case.expect_multi}"
        else:
            multi_ok, detail = _check_proposals(res.proposals, case.expected_targets)
        if multi_ok:
            multi_passed += 1

        rows.append(
            {
                "id": case.case_id,
                "category": case.category,
                "expect_multi": case.expect_multi,
                "baseline_ok": base_ok,
                "multi_ok": multi_ok,
                "latency_ms": ms,
                "detail": detail,
            }
        )

    # Also verify POST /api/proposals/analyze-batch saves all proposals for independent apply
    with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "v7.db")) as client:
        client.post("/api/calendar/load-demo")
        resp = client.post(
            "/api/proposals/analyze-batch",
            json={
                "chat_text": (
                    "Minh: Họp rà soát giao diện dời sang 15h30 nhé. "
                    "Còn buổi Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Bếp Xanh nha."
                ),
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["is_multi_event"] is True and len(body["proposals"]) == 2
        # Apply BOTH independently!
        for p in body["proposals"]:
            ap = client.post("/api/proposals/apply", json={"proposal_id": p["proposal_id"]}).json()
            assert ap["status"] == "APPLIED"

    multi_total = sum(1 for r in rows if r["expect_multi"])
    single_total = sum(1 for r in rows if not r["expect_multi"])
    return {
        "total": len(CASES),
        "single_event_baseline_passed": baseline_passed,
        "multi_event_engine_passed": multi_passed,
        "multi_cases_baseline": f"{sum(1 for r in rows if r['expect_multi'] and r['baseline_ok'])}/{multi_total}",
        "multi_cases_after": f"{sum(1 for r in rows if r['expect_multi'] and r['multi_ok'])}/{multi_total}",
        "single_guard_after": f"{sum(1 for r in rows if not r['expect_multi'] and r['multi_ok'])}/{single_total}",
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / len(rows), 3),
        "cases": rows,
    }


if __name__ == "__main__":
    report = run_multi_event_benchmark()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report["multi_event_engine_passed"] != report["total"]:
        raise SystemExit(1)
