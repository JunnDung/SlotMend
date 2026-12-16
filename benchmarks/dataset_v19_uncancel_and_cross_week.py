"""24 Vietnamese real-world un-cancel reversals, multi-week cross-year dates, Vietnamese-word offsets,
concrete vs vague mid-day windows, compound half-hour shifts & SGT timezone cases (v19_uncancel_and_cross_week):
- Family 1: Un-cancel + reschedule reversals ('hủy đi' -> 'khoan, đừng hủy, dời sang 16h nhé')
- Family 2: Multi-week cross-year dates ('thứ Năm tuần sau nữa', 'thứ Sáu 2 tuần nữa'),
            Vietnamese-word day offsets ('ba ngày nữa'), 'chiều mốt'
- Family 3: Concrete mid-day windows ('đầu giờ chiều lúc 13h30', 'cuối giờ sáng 11h') &
            compound half-hour shifts ('lùi 1 tiếng rưỡi', 'đẩy sớm 1 tiếng rưỡi')
- Family 4: Multi-turn 'đổi lại thành' / 'chốt lại là' retractions, SGT timezone ('16h SGT' -> 15:00 ICT),
            'kéo dài thêm 1 tiếng rưỡi'
- Family 5: Pure un-cancel keep ('thôi đừng hủy, vẫn họp như cũ'), 'sáng thứ Hai tuần sau nữa',
            'nhắc trước 1 tiếng rưỡi', 'sớm hơn 1 tiếng 15 phút'
- Family 6: 4 mandatory ask/safety guards (vague 'đầu giờ chiều', vague 'lúc tan làm',
            unresolved cancel-vs-reschedule question, bare 'tuần sau nữa' without weekday).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v19_uncancel_and_cross_week_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_tech = _ev(
        "v19-tech@slotmend.local",
        "Họp kỹ thuật hệ thống",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 401",
    )
    e_dinner = _ev(
        "v19-dinner@slotmend.local",
        "Ăn tối nhóm bạn cũ",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Nấm",
    )
    e_piano = _ev(
        "v19-piano@slotmend.local",
        "Lớp học piano buổi tối",
        "2026-12-17T18:00:00+07:00",
        "2026-12-17T19:00:00+07:00",
        "Trung Tâm Âm Nhạc Q3",
    )
    e_coffee = _ev(
        "v19-coffee@slotmend.local",
        "Cà phê thiết kế giao diện",
        "2026-12-16T09:30:00+07:00",
        "2026-12-16T10:30:00+07:00",
        "Quán Cà Phê Góc Phố",
    )

    # --- Family 1: Un-cancel + reschedule reversals ---
    cases.append(
        _case(
            "v19_01",
            "eval",
            "v19_uncancel",
            "uncancel_reschedule_time",
            [e_tech, e_dinner],
            "Nam: Hủy buổi họp kỹ thuật thứ Năm đi nhé\n"
            "Lan: Khoan, đừng hủy, dời sang 16h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T16:00:00+07:00",
                "end_at": "2026-12-17T17:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_02",
            "eval",
            "v19_uncancel",
            "uncancel_reschedule_time_and_location",
            [e_dinner, e_tech],
            "Minh: Thứ Sáu hủy kèo ăn tối nhóm bạn cũ nha\n"
            "An: Thôi không hủy nữa, chuyển sang 20h ở Quán Nướng Mộc nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-18T20:00:00+07:00",
                "end_at": "2026-12-18T22:00:00+07:00",
                "location": "Quán Nướng Mộc",
            },
        )
    )
    cases.append(
        _case(
            "v19_03",
            "eval",
            "v19_uncancel",
            "uncancel_retract_tentative_and_shift",
            [e_piano, e_coffee],
            "Huy: Chắc hủy lớp học piano thứ Năm mất\n"
            "Mai: Không hủy đâu, lùi sang 19h30 đi",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2026-12-17T19:30:00+07:00",
                "end_at": "2026-12-17T20:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_04",
            "eval",
            "v19_uncancel",
            "uncancel_change_day_time_location",
            [e_tech, e_coffee],
            "Tuấn: Tuần này nghỉ họp kỹ thuật nha\n"
            "Linh: À nhầm, đừng hủy, đổi sang thứ Sáu 14h30 ở Phòng 405 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-18T14:30:00+07:00",
                "end_at": "2026-12-18T16:00:00+07:00",
                "location": "Phòng 405",
            },
        )
    )

    # --- Family 2: Multi-week cross-year dates & Vietnamese-word day offsets ---
    cases.append(
        _case(
            "v19_05",
            "eval",
            "v19_multiweek",
            "weekday_tuan_sau_nua",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật dời sang thứ Năm tuần sau nữa lúc 15h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-31T15:00:00+07:00",
                "end_at": "2026-12-31T16:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_06",
            "eval",
            "v19_multiweek",
            "weekday_2_tuan_nua_cross_year",
            [e_piano, e_tech],
            "Mai: Lớp học piano chuyển sang thứ Sáu 2 tuần nữa lúc 18h30 nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2027-01-01T18:30:00+07:00",
                "end_at": "2027-01-01T19:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_07",
            "eval",
            "v19_multiweek",
            "vietnamese_word_ba_ngay_nua",
            [e_coffee, e_dinner],
            "An: Cà phê thiết kế dời sang ba ngày nữa lúc 10h30 sáng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_coffee["uid"],
            changed_fields={
                "start_at": "2026-12-18T10:30:00+07:00",
                "end_at": "2026-12-18T11:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_08",
            "eval",
            "v19_multiweek",
            "chieu_mot_with_time_location",
            [e_tech, e_coffee],
            "Lan: Họp kỹ thuật chuyển sang chiều mốt lúc 15h30 ở Phòng 302 nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T15:30:00+07:00",
                "end_at": "2026-12-17T17:00:00+07:00",
                "location": "Phòng 302",
            },
        )
    )

    # --- Family 3: Concrete mid-day windows & compound half-hour shifts ---
    cases.append(
        _case(
            "v19_09",
            "eval",
            "v19_windows_deltas",
            "dau_gio_chieu_with_exact_time",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật chuyển sang đầu giờ chiều lúc 13h30 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T13:30:00+07:00",
                "end_at": "2026-12-17T15:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_10",
            "eval",
            "v19_windows_deltas",
            "cuoi_gio_sang_with_exact_time",
            [e_coffee, e_tech],
            "Linh: Cà phê thiết kế dời sang cuối giờ sáng 11h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_coffee["uid"],
            changed_fields={
                "start_at": "2026-12-16T11:00:00+07:00",
                "end_at": "2026-12-16T12:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_11",
            "eval",
            "v19_windows_deltas",
            "lui_1_tieng_ruoi",
            [e_tech, e_piano],
            "Nam: Họp kỹ thuật lùi 1 tiếng rưỡi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T15:30:00+07:00",
                "end_at": "2026-12-17T17:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_12",
            "eval",
            "v19_windows_deltas",
            "day_som_1_tieng_ruoi",
            [e_dinner, e_tech],
            "Huy: Ăn tối nhóm bạn cũ đẩy sớm 1 tiếng rưỡi nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-18T17:30:00+07:00",
                "end_at": "2026-12-18T19:30:00+07:00",
            },
        )
    )

    # --- Family 4: Multi-turn retractions, SGT timezone & half-hour duration extend ---
    cases.append(
        _case(
            "v19_13",
            "eval",
            "v19_retraction_tz",
            "multiturn_doi_lai_thanh_time_loc_rem",
            [e_tech, e_coffee],
            "Nam: Họp kỹ thuật dời sang 15h ở Phòng 402\n"
            "Nam: À nhầm, đổi lại thành 16h30 ở Phòng 408, nhắc trước 45 phút nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T16:30:00+07:00",
                "end_at": "2026-12-17T18:00:00+07:00",
                "location": "Phòng 408",
                "relative_reminder_minutes": 45,
            },
        )
    )
    cases.append(
        _case(
            "v19_14",
            "eval",
            "v19_retraction_tz",
            "multiturn_chot_lai_la_keep_day",
            [e_coffee, e_dinner],
            "Mai: Cà phê thiết kế 10h sáng ở Highlands được không?\n"
            "An: Chốt lại là 10h30 sáng ở The Coffee House Lê Lợi, giữ lịch thứ Tư nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_coffee["uid"],
            changed_fields={
                "start_at": "2026-12-16T10:30:00+07:00",
                "end_at": "2026-12-16T11:30:00+07:00",
                "location": "The Coffee House Lê Lợi",
            },
        )
    )
    cases.append(
        _case(
            "v19_15",
            "eval",
            "v19_retraction_tz",
            "sgt_timezone_conversion",
            [e_tech, e_coffee],
            "Tuấn: Đối tác chốt họp kỹ thuật dời sang 16h SGT thứ Năm nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T15:00:00+07:00",
                "end_at": "2026-12-17T16:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_16",
            "eval",
            "v19_retraction_tz",
            "keo_dai_them_1_tieng_ruoi",
            [e_coffee, e_tech],
            "Linh: Cà phê thiết kế kéo dài thêm 1 tiếng rưỡi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_coffee["uid"],
            changed_fields={
                "end_at": "2026-12-16T12:00:00+07:00",
            },
        )
    )

    # --- Family 5: Pure un-cancel keep, next-next Monday, half-hour reminder & 1h15m early ---
    cases.append(
        _case(
            "v19_17",
            "eval",
            "v19_keep_combos",
            "pure_uncancel_keep_no_change",
            [e_tech, e_dinner],
            "Nam: Có nên hủy buổi họp kỹ thuật thứ Năm không?\n"
            "Lan: Thôi đừng hủy, vẫn họp như cũ nhé",
            reference_date=REF_TUE,
            outcome="NO_CHANGE",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v19_18",
            "eval",
            "v19_keep_combos",
            "sang_thu_hai_tuan_sau_nua",
            [e_tech, e_piano],
            "Minh: Họp kỹ thuật đổi sang sáng thứ Hai tuần sau nữa lúc 9h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-28T09:00:00+07:00",
                "end_at": "2026-12-28T10:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v19_19",
            "eval",
            "v19_keep_combos",
            "keep_time_move_venue_and_90m_reminder",
            [e_dinner, e_coffee],
            "An: Ăn tối nhóm bạn cũ giữ 19h thứ Sáu nhưng dời qua Quán Ốc Đào, nhắc trước 1 tiếng rưỡi nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "location": "Quán Ốc Đào",
                "relative_reminder_minutes": 90,
            },
        )
    )
    cases.append(
        _case(
            "v19_20",
            "eval",
            "v19_keep_combos",
            "early_1h15m_delta",
            [e_piano, e_tech],
            "Mai: Lớp học piano đổi sớm hơn 1 tiếng 15 phút nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2026-12-17T16:45:00+07:00",
                "end_at": "2026-12-17T17:45:00+07:00",
            },
        )
    )

    # --- Family 6: 4 Mandatory Ask / Safety Guards ---
    cases.append(
        _case(
            "v19_21",
            "eval",
            "v19_safety_ask",
            "ask_vague_dau_gio_chieu",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật dời sang đầu giờ chiều thứ Năm nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v19_22",
            "eval",
            "v19_safety_ask",
            "ask_vague_luc_tan_lam",
            [e_coffee, e_tech],
            "Linh: Cà phê thiết kế chuyển sang lúc tan làm thứ Tư nha",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_coffee["uid"],
        )
    )
    cases.append(
        _case(
            "v19_23",
            "eval",
            "v19_safety_ask",
            "ask_unresolved_cancel_or_reschedule",
            [e_tech, e_dinner],
            "Tuấn: Họp kỹ thuật thứ Năm mình hủy luôn hay dời sang 16h mọi người?",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v19_24",
            "eval",
            "v19_safety_ask",
            "ask_vague_bare_tuan_sau_nua",
            [e_tech, e_piano],
            "Lan: Họp kỹ thuật dời sang tuần sau nữa nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )

    assert len(cases) == 24, f"Expected 24 cases, got {len(cases)}"
    return cases


def save_v19_dataset(
    path: Path = Path("benchmarks/dataset_v19_uncancel_and_cross_week.json"),
) -> Path:
    cases = build_v19_uncancel_and_cross_week_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v19_dataset()
    print(f"Saved {p} with {len(build_v19_uncancel_and_cross_week_cases())} cases")
