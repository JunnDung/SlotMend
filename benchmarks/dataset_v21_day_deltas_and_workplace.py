"""24 Vietnamese real-world event-relative day deltas ('lùi lại 1 ngày', 'đẩy sớm lên 1 ngày', 'dời sang hôm sau'),
workplace duration phrasing ('họp gọn trong 30 phút', 'cắt ngắn xuống 45 phút', 'tăng lên 2 tiếng'),
noon/afternoon clock idioms ('12h30 trưa', '1h trưa', '5h30 chiều'), multi-day reminders & invalid-clock guards (v21_day_deltas_and_workplace):
- Family 1: Event-relative day delays ('lùi lại 1 ngày', 'lùi 2 ngày sang 19h', 'dời sang hôm sau lúc 15h', 'chiều hôm sau lúc 16h')
- Family 2: Event-relative early day shifts ('đẩy sớm lên 1 ngày', 'dời lên sớm 2 ngày', 'dời trước 1 ngày ở Quán Bếp Xanh', 'sớm hơn 1 ngày lúc 14h30')
- Family 3: Workplace duration phrasing ('họp gọn trong 30 phút', 'cắt ngắn xuống 45 phút', 'tăng lên 2 tiếng', 'họp ngắn lại còn 45 phút')
- Family 4: Vietnamese noon/afternoon clock & room transitions ('12h30 trưa', '1h trưa', 'chuyển từ Phòng 401 sang Phòng 505', 'đổi lịch từ thứ Năm sang thứ Bảy lúc 10h sáng')
- Family 5: Multi-day reminder combos, reminder clear, unaccented day-delta ('lui 1 ngay luc 15h30') & 'vẫn chỗ cũ nhưng dời sớm 1 ngày'
- Family 6: 4 mandatory ask/safety guards (vague day shift 'sớm hơn mấy ngày', invalid clock hour '25h30',
            invalid clock minute '15h80', unresolved cancel-vs-day-shift question 'hủy hay lùi 1 ngày?').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v21_day_deltas_and_workplace_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_tech = _ev(
        "v21-tech@slotmend.local",
        "Họp kỹ thuật hệ thống",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 401",
    )
    e_dinner = _ev(
        "v21-dinner@slotmend.local",
        "Ăn tối nhóm bạn cũ",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Nấm",
    )
    e_piano = _ev(
        "v21-piano@slotmend.local",
        "Lớp học piano",
        "2026-12-17T18:00:00+07:00",
        "2026-12-17T19:00:00+07:00",
        "Trung Tâm Âm Nhạc Q3",
    )
    e_lunch = _ev(
        "v21-lunch@slotmend.local",
        "Ăn trưa đối tác",
        "2026-12-18T11:30:00+07:00",
        "2026-12-18T12:30:00+07:00",
        "Nhà hàng Sen",
        relative_reminder_minutes=30,
    )

    # --- Family 1: Event-relative day delays & 'hôm sau' ---
    cases.append(
        _case(
            "v21_01",
            "eval",
            "v21_day_delay",
            "lui_lai_1_ngay_keep_time",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật thứ Năm lùi lại 1 ngày nhé\nLan: Ok chốt nhé!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-18T14:00:00+07:00",
                "end_at": "2026-12-18T15:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_02",
            "eval",
            "v21_day_delay",
            "lui_2_ngay_with_new_time",
            [e_piano, e_tech],
            "Mai: Lớp học piano dời lùi 2 ngày sang 19h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2026-12-19T19:00:00+07:00",
                "end_at": "2026-12-19T20:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_03",
            "eval",
            "v21_day_delay",
            "doi_sang_hom_sau_luc_15h",
            [e_tech, e_piano],
            "Lan: Họp kỹ thuật dời sang hôm sau lúc 15h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-18T15:00:00+07:00",
                "end_at": "2026-12-18T16:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_04",
            "eval",
            "v21_day_delay",
            "chieu_hom_sau_luc_16h_and_room",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật chuyển sang chiều hôm sau lúc 16h ở Phòng 408 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-18T16:00:00+07:00",
                "end_at": "2026-12-18T17:30:00+07:00",
                "location": "Phòng 408",
            },
        )
    )

    # --- Family 2: Event-relative early day shifts ---
    cases.append(
        _case(
            "v21_05",
            "eval",
            "v21_day_early",
            "day_som_len_1_ngay",
            [e_dinner, e_tech],
            "Huy: Ăn tối nhóm bạn cũ đẩy sớm lên 1 ngày nhé\nAn: Ok chốt vậy nha!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-17T19:00:00+07:00",
                "end_at": "2026-12-17T21:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_06",
            "eval",
            "v21_day_early",
            "doi_len_som_2_ngay",
            [e_dinner, e_piano],
            "Lan: Ăn tối nhóm bạn cũ dời lên sớm 2 ngày nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-16T19:00:00+07:00",
                "end_at": "2026-12-16T21:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_07",
            "eval",
            "v21_day_early",
            "doi_truoc_1_ngay_and_venue",
            [e_dinner, e_tech],
            "Vy: Ăn tối nhóm bạn cũ dời sớm 1 ngày và đổi sang Quán Bếp Xanh nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-17T19:00:00+07:00",
                "end_at": "2026-12-17T21:00:00+07:00",
                "location": "Quán Bếp Xanh",
            },
        )
    )
    cases.append(
        _case(
            "v21_08",
            "eval",
            "v21_day_early",
            "som_hon_1_ngay_and_time",
            [e_tech, e_piano],
            "Tuấn: Họp kỹ thuật đổi sớm hơn 1 ngày lúc 14h30 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-16T14:30:00+07:00",
                "end_at": "2026-12-16T16:00:00+07:00",
            },
        )
    )

    # --- Family 3: Workplace duration phrasing ---
    cases.append(
        _case(
            "v21_09",
            "eval",
            "v21_workplace_dur",
            "hop_gon_trong_30_phut",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật thứ Năm họp gọn trong 30 phút thôi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "end_at": "2026-12-17T14:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_10",
            "eval",
            "v21_workplace_dur",
            "cat_ngan_xuong_45_phut",
            [e_tech, e_piano],
            "Linh: Họp kỹ thuật cắt ngắn xuống 45 phút nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "end_at": "2026-12-17T14:45:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_11",
            "eval",
            "v21_workplace_dur",
            "tang_len_2_tieng",
            [e_tech, e_lunch],
            "Minh: Họp kỹ thuật tăng thời lượng lên 2 tiếng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "end_at": "2026-12-17T16:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_12",
            "eval",
            "v21_workplace_dur",
            "hop_ngan_lai_con_45_phut",
            [e_tech, e_dinner],
            "Tuấn: Họp kỹ thuật họp ngắn lại còn 45 phút thôi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "end_at": "2026-12-17T14:45:00+07:00",
            },
        )
    )

    # --- Family 4: Noon/afternoon clocks & 'từ X sang Y' transitions ---
    cases.append(
        _case(
            "v21_13",
            "eval",
            "v21_clocks_transitions",
            "noon_12h30_trua",
            [e_lunch, e_tech],
            "Lan: Ăn trưa đối tác dời sang 12h30 trưa nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_lunch["uid"],
            changed_fields={
                "start_at": "2026-12-18T12:30:00+07:00",
                "end_at": "2026-12-18T13:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_14",
            "eval",
            "v21_clocks_transitions",
            "afternoon_1h_trua",
            [e_lunch, e_dinner],
            "Huy: Ăn trưa đối tác chuyển sang 1h trưa nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_lunch["uid"],
            changed_fields={
                "start_at": "2026-12-18T13:00:00+07:00",
                "end_at": "2026-12-18T14:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_15",
            "eval",
            "v21_clocks_transitions",
            "room_from_401_to_505",
            [e_tech, e_lunch],
            "Mai: Họp kỹ thuật chuyển từ Phòng 401 sang Phòng 505 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "location": "Phòng 505",
            },
        )
    )
    cases.append(
        _case(
            "v21_16",
            "eval",
            "v21_clocks_transitions",
            "day_from_thu_nam_to_thu_bay_10h_sang",
            [e_tech, e_piano],
            "Nam: Họp kỹ thuật đổi lịch từ thứ Năm sang thứ Bảy lúc 10h sáng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-19T10:00:00+07:00",
                "end_at": "2026-12-19T11:30:00+07:00",
            },
        )
    )

    # --- Family 5: Multi-day reminder, clear reminder, unaccented day-delta & keep-venue + early day ---
    cases.append(
        _case(
            "v21_17",
            "eval",
            "v21_combos",
            "multiday_3_days_and_1_hour_reminder",
            [e_tech, e_dinner],
            "Linh: Họp kỹ thuật vẫn 14h thứ Năm, nhớ nhắc trước 3 ngày và 1 tiếng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "relative_reminder_minutes": 60,
                "extra_relative_reminders_csv": "4320",
            },
        )
    )
    cases.append(
        _case(
            "v21_18",
            "eval",
            "v21_combos",
            "clear_existing_reminder_on_lunch",
            [e_lunch, e_tech],
            "Minh: Ăn trưa đối tác giữ nguyên 11h30 nhưng bỏ lịch nhắc trước đi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_lunch["uid"],
            changed_fields={
                "relative_reminder_minutes": None,
            },
        )
    )
    cases.append(
        _case(
            "v21_19",
            "eval",
            "v21_combos",
            "unaccented_lui_1_ngay_luc_15h30",
            [e_tech, e_dinner],
            "Tuấn: Hop ky thuat lui 1 ngay luc 15h30 nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-18T15:30:00+07:00",
                "end_at": "2026-12-18T17:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v21_20",
            "eval",
            "v21_combos",
            "keep_venue_shift_1_day_earlier",
            [e_dinner, e_tech],
            "Lan: Ăn tối nhóm bạn cũ vẫn ở chỗ cũ nhưng dời sớm 1 ngày nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-17T19:00:00+07:00",
                "end_at": "2026-12-17T21:00:00+07:00",
            },
            kept_fields=["location"],
        )
    )

    # --- Family 6: 4 Mandatory Ask / Safety Guards ---
    cases.append(
        _case(
            "v21_21",
            "eval",
            "v21_safety_ask",
            "ask_vague_som_hon_may_ngay",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật dời lên sớm hơn mấy ngày nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v21_22",
            "eval",
            "v21_safety_ask",
            "ask_invalid_clock_25h30",
            [e_dinner, e_tech],
            "Minh: Ăn tối nhóm bạn cũ đổi sang 25h30 nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v21_23",
            "eval",
            "v21_safety_ask",
            "ask_invalid_clock_15h80",
            [e_tech, e_piano],
            "Lan: Họp kỹ thuật chuyển sang 15h80 nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v21_24",
            "eval",
            "v21_safety_ask",
            "ask_unresolved_cancel_or_delay_1_day",
            [e_piano, e_tech],
            "Mai: Lớp học piano thứ Năm mình hủy luôn hay lùi 1 ngày mọi người?",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_piano["uid"],
        )
    )

    assert len(cases) == 24, f"Expected 24 cases, got {len(cases)}"
    return cases


def save_v21_dataset(
    path: Path = Path("benchmarks/dataset_v21_day_deltas_and_workplace.json"),
) -> Path:
    cases = build_v21_day_deltas_and_workplace_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v21_dataset()
    print(f"Saved {p} with {len(build_v21_day_deltas_and_workplace_cases())} cases")
