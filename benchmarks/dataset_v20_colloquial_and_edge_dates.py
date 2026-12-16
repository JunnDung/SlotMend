"""24 Vietnamese real-world colloquial shorthand, 'mùng/mồng' dates, half-hour & compound explicit durations,
written minutes ('mười lăm', 'bốn lăm', 'kém 10'), online<->in-person reversals & safety guards (v20_colloquial_and_edge_dates):
- Family 1: 'mùng/mồng' & full-year explicit dates ('mùng 2/1', 'mồng 5 tháng 1', 'ngày 4 tháng 1 năm 2027', 'mung 3/1')
- Family 2: Compound & half-hour explicit durations ('họp 2 tiếng rưỡi', 'kéo dài thành 1 tiếng rưỡi',
            'rút ngắn còn nửa tiếng', 'họp 1 tiếng 15 phút')
- Family 3: Written minutes & 'kém' clock idioms ('8 giờ mười lăm sáng', '3 giờ bốn lăm chiều',
            '20h kém 10', '7 giờ kém mười lăm tối')
- Family 4: Unaccented colloquial reversals & shorthand ('k huy nua, doi sang 15h30', 't5 tuan sau nua',
            'nhac trc 1h30p', 'khong doi gio, chi doi phong 305')
- Family 5: Online <-> in-person venue reversals, multi-turn range extension ('14h30-16h' -> 'kéo dài tới 17h'),
            'hẹn lại 20h', 'chốt 16h30 ở Phòng 502'
- Family 6: 4 mandatory ask/safety guards (contradictory 2-speaker dates without resolution, invalid calendar date '31/11',
            ambiguous 12h '8 giờ kém 15' without AM/PM, vague 'tuần sau rảnh hôm nào').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v20_colloquial_and_edge_dates_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_tech = _ev(
        "v20-tech@slotmend.local",
        "Họp kỹ thuật hệ thống",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 401",
    )
    e_dinner = _ev(
        "v20-dinner@slotmend.local",
        "Ăn tối nhóm bạn cũ",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Nấm",
    )
    e_piano = _ev(
        "v20-piano@slotmend.local",
        "Lớp học piano",
        "2026-12-17T18:00:00+07:00",
        "2026-12-17T19:00:00+07:00",
        "Trung Tâm Âm Nhạc Q3",
    )
    e_online = _ev(
        "v20-online@slotmend.local",
        "Họp rà soát sản phẩm",
        "2026-12-16T09:30:00+07:00",
        "2026-12-16T10:30:00+07:00",
        "Google Meet",
    )

    # --- Family 1: 'mùng/mồng' & cross-year explicit dates ---
    cases.append(
        _case(
            "v20_01",
            "eval",
            "v20_mung_dates",
            "mung_2_slash_1_cross_year",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật dời sang mùng 2/1 lúc 14h30 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2027-01-02T14:30:00+07:00",
                "end_at": "2027-01-02T16:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_02",
            "eval",
            "v20_mung_dates",
            "mong_5_thang_1_cross_year",
            [e_dinner, e_tech],
            "Lan: Ăn tối nhóm bạn cũ chuyển sang mồng 5 tháng 1 lúc 19h30 ở Quán Bếp Việt nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2027-01-05T19:30:00+07:00",
                "end_at": "2027-01-05T21:30:00+07:00",
                "location": "Quán Bếp Việt",
            },
        )
    )
    cases.append(
        _case(
            "v20_03",
            "eval",
            "v20_mung_dates",
            "full_year_ngay_4_thang_1_nam_2027",
            [e_online, e_tech],
            "Minh: Họp rà soát sản phẩm đổi sang ngày 4 tháng 1 năm 2027 lúc 10h sáng nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_online["uid"],
            changed_fields={
                "start_at": "2027-01-04T10:00:00+07:00",
                "end_at": "2027-01-04T11:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_04",
            "eval",
            "v20_mung_dates",
            "unaccented_mung_3_thang_1",
            [e_piano, e_dinner],
            "Mai: Lop hoc piano doi sang mung 3 thang 1 luc 18h30 nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2027-01-03T18:30:00+07:00",
                "end_at": "2027-01-03T19:30:00+07:00",
            },
        )
    )

    # --- Family 2: Half-hour & compound explicit durations ---
    cases.append(
        _case(
            "v20_05",
            "eval",
            "v20_durations",
            "hop_2_tieng_ruoi",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật vẫn 14h thứ Năm nhưng họp 2 tiếng rưỡi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "end_at": "2026-12-17T16:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_06",
            "eval",
            "v20_durations",
            "keo_dai_thanh_1_tieng_ruoi",
            [e_online, e_tech],
            "Linh: Họp rà soát sản phẩm kéo dài thành 1 tiếng rưỡi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_online["uid"],
            changed_fields={
                "end_at": "2026-12-16T11:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_07",
            "eval",
            "v20_durations",
            "rut_ngan_con_nua_tieng",
            [e_online, e_dinner],
            "An: Họp rà soát sản phẩm rút ngắn còn nửa tiếng thôi nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_online["uid"],
            changed_fields={
                "end_at": "2026-12-16T10:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_08",
            "eval",
            "v20_durations",
            "hop_1_tieng_15_phut",
            [e_online, e_piano],
            "Tuấn: Họp rà soát sản phẩm hôm nay họp 1 tiếng 15 phút nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_online["uid"],
            changed_fields={
                "end_at": "2026-12-16T10:45:00+07:00",
            },
        )
    )

    # --- Family 3: Written minutes & 'kém' clock idioms ---
    cases.append(
        _case(
            "v20_09",
            "eval",
            "v20_written_minutes",
            "written_8_gio_muoi_lam_sang",
            [e_online, e_tech],
            "Mai: Họp rà soát sản phẩm dời sang 8 giờ mười lăm sáng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_online["uid"],
            changed_fields={
                "start_at": "2026-12-16T08:15:00+07:00",
                "end_at": "2026-12-16T09:15:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_10",
            "eval",
            "v20_written_minutes",
            "written_3_gio_bon_lam_chieu",
            [e_tech, e_dinner],
            "Huy: Họp kỹ thuật chuyển sang 3 giờ bốn lăm chiều nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T15:45:00+07:00",
                "end_at": "2026-12-17T17:15:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_11",
            "eval",
            "v20_written_minutes",
            "kem_10_clock_20h",
            [e_dinner, e_tech],
            "Lan: Ăn tối nhóm bạn cũ đổi sang 20h kém 10 nha mọi người",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-18T19:50:00+07:00",
                "end_at": "2026-12-18T21:50:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_12",
            "eval",
            "v20_written_minutes",
            "written_7_gio_kem_muoi_lam_toi",
            [e_piano, e_online],
            "An: Lớp học piano dời sang 7 giờ kém mười lăm tối nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2026-12-17T18:45:00+07:00",
                "end_at": "2026-12-17T19:45:00+07:00",
            },
        )
    )

    # --- Family 4: Unaccented colloquial shorthand & reminders ---
    cases.append(
        _case(
            "v20_13",
            "eval",
            "v20_unaccented",
            "unaccented_k_huy_nua_reschedule",
            [e_tech, e_dinner],
            "Nam: Huy buoi hop ky thuat thu Nam di nha\n"
            "Lan: Thoi k huy nua, doi sang 15h30 nhe",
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
            "v20_14",
            "eval",
            "v20_unaccented",
            "unaccented_t5_tuan_sau_nua",
            [e_tech, e_piano],
            "Minh: Hop ky thuat doi qua t5 tuan sau nua luc 16h nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-31T16:00:00+07:00",
                "end_at": "2026-12-31T17:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_15",
            "eval",
            "v20_unaccented",
            "unaccented_nhac_trc_1h30p",
            [e_dinner, e_online],
            "Vy: An toi nhom ban cu van 19h thu 6, nhac trc 1h30p nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "relative_reminder_minutes": 90,
            },
        )
    )
    cases.append(
        _case(
            "v20_16",
            "eval",
            "v20_unaccented",
            "unaccented_khong_doi_gio_chi_doi_phong",
            [e_tech, e_online],
            "Tuấn: Hop ky thuat khong doi gio, chi doi phong 305 thoi nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "location": "phong 305",
            },
        )
    )

    # --- Family 5: Online <-> in-person reversal, multi-turn range extend & 'hẹn lại' ---
    cases.append(
        _case(
            "v20_17",
            "eval",
            "v20_venue_range",
            "online_to_inperson_phong_301",
            [e_online, e_tech],
            "Lan: Họp rà soát sản phẩm chuyển từ online sang gặp trực tiếp ở Phòng 301 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_online["uid"],
            changed_fields={
                "location": "Phòng 301",
            },
        )
    )
    cases.append(
        _case(
            "v20_18",
            "eval",
            "v20_venue_range",
            "inperson_to_zoom_online",
            [e_tech, e_online],
            "Minh: Trời mưa quá, họp kỹ thuật chuyển sang online trên Zoom nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "location": "Zoom",
            },
        )
    )
    cases.append(
        _case(
            "v20_19",
            "eval",
            "v20_venue_range",
            "multiturn_range_then_extend_end",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật đổi sang 14h30-16h nhé\n"
            "An: Ok, kéo dài tới 17h nhé cho kịp demo",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T14:30:00+07:00",
                "end_at": "2026-12-17T17:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v20_20",
            "eval",
            "v20_venue_range",
            "chot_16h30_o_phong_502",
            [e_tech, e_piano],
            "Linh: Họp kỹ thuật chốt 16h30 ở Phòng 502 nhé mọi người",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T16:30:00+07:00",
                "end_at": "2026-12-17T18:00:00+07:00",
                "location": "Phòng 502",
            },
        )
    )

    # --- Family 6: 4 Mandatory Ask / Safety Guards ---
    cases.append(
        _case(
            "v20_21",
            "eval",
            "v20_safety_ask",
            "ask_contradictory_two_speaker_dates",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật chốt thứ Năm 15h nhé\n"
            "Lan: Ủa tưởng thứ Sáu 15h chứ, cuối cùng thứ Năm hay thứ Sáu vậy mọi người?",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v20_22",
            "eval",
            "v20_safety_ask",
            "ask_invalid_calendar_date_31_11",
            [e_tech, e_piano],
            "Minh: Họp kỹ thuật dời sang ngày 31/11 lúc 14h nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v20_23",
            "eval",
            "v20_safety_ask",
            "ask_ambiguous_12h_8_gio_kem_15",
            [e_piano, e_online],
            "Mai: Lớp học piano đổi sang 8 giờ kém 15 nha",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_piano["uid"],
        )
    )
    cases.append(
        _case(
            "v20_24",
            "eval",
            "v20_safety_ask",
            "ask_vague_tuan_sau_ranh_hom_nao",
            [e_tech, e_dinner],
            "An: Họp kỹ thuật dời sang tuần sau rảnh hôm nào thì báo mình nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )

    assert len(cases) == 24, f"Expected 24 cases, got {len(cases)}"
    return cases


def save_v20_dataset(
    path: Path = Path("benchmarks/dataset_v20_colloquial_and_edge_dates.json"),
) -> Path:
    cases = build_v20_colloquial_and_edge_dates_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v20_dataset()
    print(f"Saved {p} with {len(build_v20_colloquial_and_edge_dates_cases())} cases")
