"""24 real-world Vietnamese group-chat dialogues (v11_realworld_chains):
- Real typing errors & shorthand ('19h3o', '18g45', '19gio30', 'k doi gio')
- Chained multi-speaker no-diacritic relative shifts ('day len 15p', 'lui lai 1 tieng ruoi', 'som hon nua tieng')
- No-diacritic week/day phrases ('t5 tuan sau', 'thu 7 tuan nay', 'cn tuan sau', 'sang mai')
- Joke cancel retractions & no-diacritic cancel shorthand ('đùa thôi không hủy', 'huy k di nua', 'đừng đổi')
- Multi-event mention where ONLY one event changes (anti-bleed targeting)
- Ambiguous '7g', conflicting unconfirmed times, combined '19g00' + reminder, recurring event protection.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v11_realworld_chains_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_dinner = _ev(
        "v11-dinner@slotmend.local",
        "Ăn tối nhóm sản phẩm",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Cũ Trung Tâm",
    )
    e_qa = _ev(
        "v11-qa@slotmend.local",
        "Họp kiểm thử",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:00:00+07:00",
        "Phòng Họp 3B",
    )
    e_dentist = _ev(
        "v11-dentist@slotmend.local",
        "Khám nha khoa",
        "2026-12-19T09:00:00+07:00",
        "2026-12-19T10:00:00+07:00",
        "Phòng Khám An Bình",
    )
    e_recur = _ev(
        "v11-recur@slotmend.local",
        "Họp giao ban tuần",
        "2026-12-16T08:30:00+07:00",
        "2026-12-16T09:00:00+07:00",
        "Phòng 1A",
        is_recurring=True,
        rrule="FREQ=WEEKLY;BYDAY=WE",
    )

    # Family 1: Typing errors & shorthand ('19h3o', '18g45', '19gio30', 'k doi gio')
    cases.append(
        _case(
            "v11_01", "v11_realworld", "v11_fam_01", "typo_letter_o_for_zero_19h3o",
            [e_dinner, e_qa],
            "Minh: Ăn tối nhóm sản phẩm chốt dời sang 19h3o nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_02", "v11_realworld", "v11_fam_01", "southern_g_hour_18g45",
            [e_qa, e_dinner],
            "Lan: Họp kiểm thử chốt dời sang 18g45 thứ Năm nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_qa["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T18:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_03", "v11_realworld", "v11_fam_01", "glued_gio_nodiacritic_19gio30_and_venue",
            [e_dinner, e_dentist],
            "An: an toi nhom san pham chot doi sang 19gio30 tai Quan Lua Moi nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30", "location": "Quan Lua Moi"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v11_04", "v11_realworld", "v11_fam_01", "shorthand_k_doi_gio_change_venue_only",
            [e_dinner, e_qa],
            "Huy: an toi nhom san pham k doi gio, giu 19h chi doi sang Quan Bo Kho nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quan Bo Kho"},
            kept_fields=["start_at"],
        )
    )

    # Family 2: Chained multi-speaker & no-diacritic relative shifts
    cases.append(
        _case(
            "v11_05", "v11_realworld", "v11_fam_02", "nodiacritic_day_len_15p",
            [e_qa, e_dinner],
            "An: hop kiem thu day len 15p nha\nMinh: ok chot",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_qa["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T13:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_06", "v11_realworld", "v11_fam_02", "chained_two_speaker_delay_to_14h45",
            [e_qa, e_dinner],
            "Minh: Họp kiểm thử lùi lại 30 phút nhé\n"
            "Lan: Kẹt xe quá, lùi thêm 15 phút nữa thành 14h45 đi\n"
            "Minh: ok chốt 14h45",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_qa["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T14:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_07", "v11_realworld", "v11_fam_02", "nodiacritic_lui_lai_1_tieng_ruoi",
            [e_dentist, e_dinner],
            "Huy: kham nha khoa lui lai 1 tieng ruoi nhe\nAn: ok chot",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dentist["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T10:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_08", "v11_realworld", "v11_fam_02", "nodiacritic_som_hon_nua_tieng",
            [e_dinner, e_qa],
            "Lan: an toi nhom san pham chot som hon nua tieng nhe\nMinh: ok chot",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T18:30"},
            kept_fields=["location"],
        )
    )

    # Family 3: No-diacritic week & day references (ref = Tue 2026-12-15)
    cases.append(
        _case(
            "v11_09", "v11_realworld", "v11_fam_03", "nodiacritic_t5_tuan_sau",
            [e_qa, e_dinner],
            "Minh: hop kiem thu chot doi sang t5 tuan sau luc 15h nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_qa["uid"],
            changed_fields={"start_at_prefix": "2026-12-24T15:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_10", "v11_realworld", "v11_fam_03", "nodiacritic_thu_7_tuan_nay_10h_sang",
            [e_dentist, e_dinner],
            "An: kham nha khoa doi sang thu 7 tuan nay 10h sang nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dentist["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T10:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_11", "v11_realworld", "v11_fam_03", "nodiacritic_cn_tuan_sau_9h_sang",
            [e_dentist, e_qa],
            "Lan: kham nha khoa chot doi sang cn tuan sau 9h sang nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dentist["uid"],
            changed_fields={"start_at_prefix": "2026-12-27T09:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_12", "v11_realworld", "v11_fam_03", "nodiacritic_sang_mai_8h30",
            [e_qa, e_dinner],
            "Huy: hop kiem thu chot doi len sang mai 8h30 nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_qa["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T08:30"},
            kept_fields=["location"],
        )
    )

    # Family 4: Joke cancel retraction, no-diacritic cancel shorthand & explicit keep
    cases.append(
        _case(
            "v11_13", "v11_realworld", "v11_fam_04", "joke_cancel_retracted_and_venue_change",
            [e_dinner, e_qa],
            "Huy: Hay hủy ăn tối nhóm sản phẩm đi\n"
            "Minh: Đùa thôi không hủy đâu, vẫn giữ 19h nhưng đổi sang Quán Đèn Lồng nhé\n"
            "Lan: ok chốt",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Đèn Lồng"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v11_14", "v11_realworld", "v11_fam_04", "nodiacritic_huy_k_di_nua",
            [e_dentist, e_dinner],
            "An: kham nha khoa huy k di nua nhe, bac si bao nghi\nMinh: ok da huy",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_dentist["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v11_15", "v11_realworld", "v11_fam_04", "reject_time_shift_and_keep_original",
            [e_dinner, e_qa],
            "Lan: Đổi ăn tối nhóm sản phẩm sang 20h30 nhé?\n"
            "Minh: Khoan đã, đừng đổi sang 20h30, giữ nguyên 19h và quán cũ đi\n"
            "Lan: ok giữ nguyên",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_dinner["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v11_16", "v11_realworld", "v11_fam_04", "tentative_cancel_question_asks",
            [e_qa, e_dinner],
            "Huy: Chắc hủy họp kiểm thử quá ha?\nLan: Để xem sếp có rảnh không đã",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_qa["uid"],
        )
    )

    # Family 5: Multi-event mention where ONLY one event changes (anti-bleed)
    cases.append(
        _case(
            "v11_17", "v11_realworld", "v11_fam_05", "one_kept_one_changed_target_changed",
            [e_dinner, e_qa],
            "Minh: Họp kiểm thử vẫn giữ 14h như cũ nha. "
            "Còn buổi Ăn tối nhóm sản phẩm thì chốt đổi sang 20h tại Quán Gió Mới nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00", "location": "Quán Gió Mới"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v11_18", "v11_realworld", "v11_fam_05", "one_unconfirmed_one_confirmed_target_confirmed",
            [e_dinner, e_dentist],
            "Lan: Ăn tối nhóm sản phẩm chưa chốt đâu để chiều bàn. "
            "Riêng lịch Khám nha khoa chốt dời sang 10h30 sáng thứ Bảy nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dentist["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T10:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v11_19", "v11_realworld", "v11_fam_05", "negated_wrong_event_update_right_event",
            [e_dentist, e_qa],
            "An: Không phải đổi lịch Khám nha khoa đâu, "
            "mà là đổi Họp kiểm thử sang Phòng Tầng 5 lúc 15h30 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_qa["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:30", "location": "Phòng Tầng 5"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v11_20", "v11_realworld", "v11_fam_05", "explicit_no_change_for_event",
            [e_dinner, e_qa],
            "Huy: Buổi Ăn tối nhóm sản phẩm giữ nguyên như cũ nha, không có gì đổi.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_dinner["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 6: Ambiguous '7g', conflicting times, '19g00' + reminder, recurring event protection
    cases.append(
        _case(
            "v11_21", "v11_realworld", "v11_fam_06", "ambiguous_7g_without_period_asks",
            [e_qa, e_dinner],
            "Minh: Họp kiểm thử đổi sang 7g nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_qa["uid"],
        )
    )
    cases.append(
        _case(
            "v11_22", "v11_realworld", "v11_fam_06", "conflicting_two_times_unconfirmed_asks",
            [e_dinner, e_qa],
            "Lan: Ăn tối nhóm sản phẩm đổi sang 18h30 đi\nHuy: 20h mới kịp ăn tối nhóm sản phẩm",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v11_23", "v11_realworld", "v11_fam_06", "keep_19g00_venue_and_relative_reminder_45m",
            [e_dinner, e_qa],
            "Minh: Ăn tối nhóm sản phẩm giữ 19g00, đổi sang Quán Bến Sông và nhớ rời nhà trước 45 phút nhé\nLan: ok chốt",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Bến Sông", "relative_reminder_minutes": 45},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v11_24", "v11_realworld", "v11_fam_06", "recurring_nodiacritic_cancel_blocked",
            [e_recur, e_qa],
            "An: hop giao ban tuan huy k hop nua nhe",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_recur["uid"],
        )
    )

    return cases


def save_v11_dataset_json(path: Path | None = None) -> Path:
    out = path or (Path(__file__).parent / "dataset_v11_realworld_chains.json")
    cases = build_v11_realworld_chains_cases()
    out.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = save_v11_dataset_json()
    print(f"Saved {len(build_v11_realworld_chains_cases())} v11_realworld_chains cases to {p}")
