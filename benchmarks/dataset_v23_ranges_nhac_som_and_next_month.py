"""24 Vietnamese real-world time ranges with 'rưỡi'/'kém'/period inheritance,
'nhắc sớm'/'báo sớm' reminder-vs-timeshift disambiguation, 'nửa đêm' (00:00),
relative-month explicit dates ('mùng 5 tháng sau' cross-year rollover) & approximate 'gì đó' guards
(v23_ranges_nhac_som_and_next_month):
- Family 1: Time ranges with 'rưỡi', 'kém', and AM/PM period inheritance
- Family 2: 'nhắc sớm' / 'báo sớm' reminder phrases (MUST set reminder, NEVER shift event time)
- Family 3: 'nửa đêm' (00:00), 'kéo dài đến ... rưỡi', and PM range inheritance ('7h tối đến 9h')
- Family 4: Relative-month explicit dates ('mùng 5 tháng sau', 'ngày 10 tháng sau', 'ngày 26 tháng này')
- Family 5: Multi-turn compound range + next-month + 'nhắc sớm' + unaccented chats
- Family 6: 4 mandatory ask/safety guards (approximate 'khoảng 15h-16h gì đó', 'tầm 15h gì đó',
            vague bare 'dời sang tháng sau', inverted 'rưỡi' range '16h30 đến 15h rưỡi').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v23_ranges_nhac_som_and_next_month_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_tech = _ev(
        "v23-tech@slotmend.local",
        "Họp kỹ thuật hệ thống",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 401",
    )
    e_dinner = _ev(
        "v23-dinner@slotmend.local",
        "Ăn tối nhóm bạn cũ",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Nấm",
    )
    e_piano = _ev(
        "v23-piano@slotmend.local",
        "Lớp học piano",
        "2026-12-17T18:00:00+07:00",
        "2026-12-17T19:00:00+07:00",
        "Trung Tâm Âm Nhạc Q3",
    )
    e_deploy = _ev(
        "v23-deploy@slotmend.local",
        "Bảo trì máy chủ đêm",
        "2026-12-19T01:00:00+07:00",
        "2026-12-19T02:00:00+07:00",
        "Google Meet",
    )

    # --- Family 1: Time ranges with 'rưỡi', 'kém', and AM/PM inheritance ---
    cases.append(
        _case(
            "v23_01",
            "eval",
            "v23_range_ruoi",
            "range_14h30_toi_16h_ruoi",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật hệ thống dời sang 14h30 tới 16h rưỡi nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T14:30:00+07:00",
                "end_at": "2026-12-17T16:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_02",
            "eval",
            "v23_range_ruoi",
            "range_8h_ruoi_sang_den_10h",
            [e_tech, e_dinner],
            "Lan: Họp kỹ thuật hệ thống dời sang từ 8h rưỡi sáng đến 10h nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T08:30:00+07:00",
                "end_at": "2026-12-17T10:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_03",
            "eval",
            "v23_range_ruoi",
            "range_14h_ruoi_den_16h",
            [e_tech, e_dinner],
            "An: Họp kỹ thuật hệ thống chuyển sang từ 14h rưỡi đến 16h nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T14:30:00+07:00",
                "end_at": "2026-12-17T16:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_04",
            "eval",
            "v23_range_kem",
            "range_14h_kem_15_den_15h30",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật hệ thống đổi sang 14h kém 15 đến 15h30 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T13:45:00+07:00",
                "end_at": "2026-12-17T15:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_05",
            "eval",
            "v23_range_kem",
            "range_14h15_den_16h_kem_15",
            [e_tech, e_dinner],
            "An: Họp kỹ thuật hệ thống dời sang 14h15 đến 16h kém 15 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T14:15:00+07:00",
                "end_at": "2026-12-17T15:45:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_06",
            "eval",
            "v23_range_ruoi",
            "range_19h_ruoi_dash_21h_ruoi",
            [e_tech, e_dinner],
            "Huy: Ăn tối nhóm bạn cũ dời sang 19h rưỡi - 21h rưỡi nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-18T19:30:00+07:00",
                "end_at": "2026-12-18T21:30:00+07:00",
            },
        )
    )

    # --- Family 2: 'nhắc sớm' / 'báo sớm' reminder-not-timeshift ---
    cases.append(
        _case(
            "v23_07",
            "eval",
            "v23_nhac_som",
            "nhac_som_45_phut_keeps_time",
            [e_tech, e_dinner],
            "Huy: Ăn tối nhóm bạn cũ nhắc sớm 45 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={"relative_reminder_minutes": "45"},
        )
    )
    cases.append(
        _case(
            "v23_08",
            "eval",
            "v23_nhac_som",
            "nhac_som_1_tieng_keeps_time",
            [e_tech, e_dinner],
            "Minh: Ăn tối nhóm bạn cũ nhắc sớm 1 tiếng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={"relative_reminder_minutes": "60"},
        )
    )
    cases.append(
        _case(
            "v23_09",
            "eval",
            "v23_nhac_som",
            "bao_som_20_phut_keeps_time",
            [e_tech, e_piano],
            "Lan: Lớp học piano báo sớm 20 phút giúp mình nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={"relative_reminder_minutes": "20"},
        )
    )
    cases.append(
        _case(
            "v23_10",
            "eval",
            "v23_nhac_som",
            "nhac_minh_som_nua_tieng_keeps_time",
            [e_tech, e_dinner],
            "An: Họp kỹ thuật hệ thống nhắc mình sớm nửa tiếng nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={"relative_reminder_minutes": "30"},
        )
    )

    # --- Family 3: 'nửa đêm', extend-to-rưỡi, and PM period inheritance ---
    cases.append(
        _case(
            "v23_11",
            "eval",
            "v23_midnight_extend",
            "doi_sang_nua_dem_00_00",
            [e_tech, e_deploy],
            "Huy: Bảo trì máy chủ đêm dời sang nửa đêm nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_deploy["uid"],
            changed_fields={
                "start_at": "2026-12-19T00:00:00+07:00",
                "end_at": "2026-12-19T01:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_12",
            "eval",
            "v23_midnight_extend",
            "keo_dai_den_16h_ruoi",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật hệ thống kéo dài đến 16h rưỡi nhé.",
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
            "v23_13",
            "eval",
            "v23_midnight_extend",
            "range_8h_toi_den_10h_pm_inherit",
            [e_tech, e_dinner],
            "An: Ăn tối nhóm bạn cũ đổi sang 8h tối đến 10h nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-18T20:00:00+07:00",
                "end_at": "2026-12-18T22:00:00+07:00",
            },
        )
    )

    # --- Family 4: Relative-month explicit dates (including Dec->Jan rollover) ---
    cases.append(
        _case(
            "v23_14",
            "eval",
            "v23_relative_month",
            "mung_5_thang_sau_cross_year",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật hệ thống dời sang mùng 5 tháng sau lúc 14h nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2027-01-05T14:00:00+07:00",
                "end_at": "2027-01-05T15:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_15",
            "eval",
            "v23_relative_month",
            "ngay_10_thang_sau_19h30",
            [e_tech, e_dinner],
            "Lan: Ăn tối nhóm bạn cũ chuyển sang ngày 10 tháng sau lúc 19h30 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2027-01-10T19:30:00+07:00",
                "end_at": "2027-01-10T21:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_16",
            "eval",
            "v23_relative_month",
            "ngay_26_thang_nay_18h30",
            [e_tech, e_piano],
            "An: Lớp học piano dời sang ngày 26 tháng này lúc 18h30 nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2026-12-26T18:30:00+07:00",
                "end_at": "2026-12-26T19:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v23_17",
            "eval",
            "v23_relative_month",
            "mong_8_thang_toi_9h_sang",
            [e_tech, e_dinner],
            "Huy: Họp kỹ thuật hệ thống chuyển sang mồng 8 tháng tới lúc 9h sáng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2027-01-08T09:00:00+07:00",
                "end_at": "2027-01-08T10:30:00+07:00",
            },
        )
    )

    # --- Family 5: Multi-turn compound + unaccented ---
    cases.append(
        _case(
            "v23_18",
            "eval",
            "v23_compound",
            "multiturn_next_month_ruoi_range_nhac_som",
            [e_tech, e_dinner],
            (
                "Huy: Ăn tối nhóm bạn cũ dời sang ngày 3 tháng sau nhé.\n"
                "Lan: Ok, 19h rưỡi đến 21h rưỡi luôn nha, nhắc sớm 30 phút."
            ),
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2027-01-03T19:30:00+07:00",
                "end_at": "2027-01-03T21:30:00+07:00",
                "relative_reminder_minutes": "30",
            },
        )
    )
    cases.append(
        _case(
            "v23_19",
            "eval",
            "v23_compound",
            "multiturn_venue_14h30_toi_16h_ruoi_bao_som",
            [e_tech, e_dinner],
            (
                "Minh: Họp kỹ thuật hệ thống đổi sang Phòng 502 nhé.\n"
                "An: Đồng ý, họp từ 14h30 tới 16h rưỡi và báo sớm 15 phút nha."
            ),
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T14:30:00+07:00",
                "end_at": "2026-12-17T16:30:00+07:00",
                "location": "Phòng 502",
                "relative_reminder_minutes": "15",
            },
        )
    )
    cases.append(
        _case(
            "v23_20",
            "eval",
            "v23_compound",
            "unaccented_ngay_12_thang_sau_ruoi_nhac_som",
            [e_tech, e_dinner],
            "Minh: Hop ky thuat he thong doi sang ngay 12 thang sau tu 14h den 15h ruoi va nhac som 45 phut nhe.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2027-01-12T14:00:00+07:00",
                "end_at": "2027-01-12T15:30:00+07:00",
                "relative_reminder_minutes": "45",
            },
        )
    )

    # --- Family 6: 4 mandatory ask / safety guards ---
    cases.append(
        _case(
            "v23_21",
            "eval",
            "v23_safety_ask",
            "approx_khoang_15h_16h_gi_do",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật hệ thống dời sang khoảng 15h-16h gì đó nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
            changed_fields={},
        )
    )
    cases.append(
        _case(
            "v23_22",
            "eval",
            "v23_safety_ask",
            "approx_tam_15h_gi_do",
            [e_tech, e_dinner],
            "Lan: Họp kỹ thuật hệ thống dời sang tầm 15h gì đó nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
            changed_fields={},
        )
    )
    cases.append(
        _case(
            "v23_23",
            "eval",
            "v23_safety_ask",
            "vague_bare_doi_sang_thang_sau",
            [e_tech, e_dinner],
            "An: Họp kỹ thuật hệ thống dời sang tháng sau nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
            changed_fields={},
        )
    )
    cases.append(
        _case(
            "v23_24",
            "eval",
            "v23_safety_ask",
            "inverted_ruoi_range_16h30_den_15h_ruoi",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật hệ thống dời sang 16h30 đến 15h rưỡi nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
            changed_fields={},
        )
    )

    return cases


if __name__ == "__main__":
    data = build_v23_ranges_nhac_som_and_next_month_cases()
    out = Path(__file__).with_suffix(".json")
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(data)} cases -> {out}")
