"""24 Vietnamese written-number time, instant self-correction ('*19h30', 'nhầm, ...'),
hybrid online/in-person switching & spoken relative-shift dialogues (v16_written_time):
- Family 1: Pure Vietnamese spoken/written clock times ('bảy giờ tối', 'tám rưỡi sáng',
            'chín giờ kém mười lăm sáng', 'hai giờ rưỡi chiều')
- Family 2: Spoken-word relative shifts & durations ('lùi một tiếng', 'sớm hai tiếng',
            'trễ ba mươi phút', 'kéo dài thêm một tiếng')
- Family 3: Instant typo self-corrections ('*19h30', 'gõ nhầm, 20h mới đúng',
            'nhầm quán, ý mình là Quán Mây Trắng', 'nhầm ngày, Chủ Nhật mới đúng')
- Family 4: Hybrid online <-> in-person switches ('chuyển qua họp online Google Meet',
            'không họp Zoom nữa, gặp trực tiếp tại Phòng Họp 5A', 'đổi qua Microsoft Teams')
- Family 5: Combined written-time + multi-tier reminders & keep-clauses
- Family 6: Ambiguous written-time & unresolved correction safety guards (4 ask cases:
            'bảy giờ nhé' without AM/PM, 'cuối tuần này' Sat-vs-Sun ambiguity,
            'nhầm rồi để mai tính lại', 'bảy giờ tối hay tám giờ tối?').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v16_written_time_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_dinner = _ev(
        "v16-dinner@slotmend.local",
        "Ăn tối mừng hoàn thành dự án",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Bờ Kè",
    )
    e_standup = _ev(
        "v16-standup@slotmend.local",
        "Họp đồng bộ kỹ thuật tuần",
        "2026-12-17T09:00:00+07:00",
        "2026-12-17T10:00:00+07:00",
        "Zoom Link Nội Bộ",
    )
    e_demo = _ev(
        "v16-demo@slotmend.local",
        "Trình bày bản thử nghiệm sản phẩm",
        "2026-12-16T14:00:00+07:00",
        "2026-12-16T15:30:00+07:00",
        "Phòng Họp 3B",
    )
    e_coffee = _ev(
        "v16-coffee@slotmend.local",
        "Cà phê trao đổi kế hoạch quý 1",
        "2026-12-19T08:00:00+07:00",
        "2026-12-19T09:30:00+07:00",
        "Quán Cà Phê Vườn Sáng",
    )

    # Family 1: Pure Vietnamese written clock times
    cases.append(
        _case(
            "v16_01", "v16_written_time", "v16_fam_01", "written_eight_pm_dinner",
            [e_dinner, e_demo],
            "Minh: Ăn tối mừng hoàn thành dự án chốt dời sang tám giờ tối nhé mọi người.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_02", "v16_written_time", "v16_fam_01", "written_eight_thirty_am_coffee",
            [e_coffee, e_standup],
            "Lan: Cà phê trao đổi kế hoạch quý 1 chuyển sang tám rưỡi sáng nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_coffee["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T08:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_03", "v16_written_time", "v16_fam_01", "written_quarter_to_ten_am",
            [e_standup, e_demo],
            "Huy: Họp đồng bộ kỹ thuật tuần dời sang mười giờ kém mười lăm sáng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_standup["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T09:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_04", "v16_written_time", "v16_fam_01", "written_three_thirty_pm_demo",
            [e_demo, e_dinner],
            "Vy: Trình bày bản thử nghiệm sản phẩm chốt sang ba giờ rưỡi chiều nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T15:30"},
            kept_fields=["location"],
        )
    )

    # Family 2: Spoken-word relative shifts & durations
    cases.append(
        _case(
            "v16_05", "v16_written_time", "v16_fam_02", "spoken_delay_one_hour",
            [e_demo, e_coffee],
            "Tuấn: Trình bày bản thử nghiệm sản phẩm lùi một tiếng nhé cả nhà.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T15:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_06", "v16_written_time", "v16_fam_02", "spoken_early_thirty_minutes",
            [e_standup, e_dinner],
            "Ngọc: Họp đồng bộ kỹ thuật tuần đẩy sớm ba mươi phút nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_standup["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T08:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_07", "v16_written_time", "v16_fam_02", "spoken_delay_forty_five_minutes",
            [e_dinner, e_coffee],
            "Khánh: Ăn tối mừng hoàn thành dự án trễ thêm bốn mươi lăm phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_08", "v16_written_time", "v16_fam_02", "spoken_extend_one_hour",
            [e_demo, e_standup],
            "Dũng: Trình bày bản thử nghiệm sản phẩm giữ 14h nhưng kéo dài thêm một tiếng nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"end_at_prefix": "2026-12-16T16:30"},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 3: Instant typo self-corrections ('*19h30', 'nhầm, ...', 'ý mình là ...')
    cases.append(
        _case(
            "v16_09", "v16_written_time", "v16_fam_03", "asterisk_typo_correction_time",
            [e_dinner, e_demo],
            "An: Ăn tối mừng hoàn thành dự án dời sang 18h30 nhé.\n"
            "An: *19h30\n"
            "Lan: Ok chốt 19h30.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_10", "v16_written_time", "v16_fam_03", "oops_wrong_time_correction",
            [e_demo, e_coffee],
            "Bình: Trình bày bản thử nghiệm sản phẩm đổi sang 15h nhé.\n"
            "Bình: gõ nhầm, 16h mới đúng nha mọi người.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_11", "v16_written_time", "v16_fam_03", "oops_wrong_venue_correction",
            [e_dinner, e_standup],
            "Chi: Ăn tối mừng hoàn thành dự án giữ 19h đổi sang Quán Mây Xanh nhé.\n"
            "Chi: nhầm quán, ý mình là Quán Mây Trắng nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Mây Trắng"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v16_12", "v16_written_time", "v16_fam_03", "oops_wrong_weekday_correction",
            [e_coffee, e_dinner],
            "Hùng: Cà phê trao đổi kế hoạch quý 1 dời sang thứ Sáu 9h sáng nhé.\n"
            "Hùng: gõ nhầm, không phải thứ Sáu mà là Chủ Nhật 9h sáng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_coffee["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T09:00"},
            kept_fields=["location"],
        )
    )

    # Family 4: Hybrid online <-> in-person venue switches
    cases.append(
        _case(
            "v16_13", "v16_written_time", "v16_fam_04", "switch_inperson_to_google_meet",
            [e_demo, e_dinner],
            "Thảo: Trình bày bản thử nghiệm sản phẩm giữ 14h nhưng chuyển qua họp online Google Meet nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"location": "Google Meet"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v16_14", "v16_written_time", "v16_fam_04", "switch_zoom_to_inperson_room",
            [e_standup, e_coffee],
            "Nam: Họp đồng bộ kỹ thuật tuần giữ 9h, không họp Zoom nữa, gặp trực tiếp tại Phòng Họp 5A nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_standup["uid"],
            changed_fields={"location": "Phòng Họp 5A"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v16_15", "v16_written_time", "v16_fam_04", "switch_to_ms_teams_and_shift",
            [e_demo, e_standup],
            "Quân: Trình bày bản thử nghiệm sản phẩm dời sang 15h và đổi sang họp trực tuyến Microsoft Teams nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T15:00", "location": "Microsoft Teams"},
        )
    )
    cases.append(
        _case(
            "v16_16", "v16_written_time", "v16_fam_04", "switch_inperson_to_zoom_keep_time",
            [e_coffee, e_demo],
            "Mai: Cà phê trao đổi kế hoạch quý 1 trời mưa quá, vẫn giữ 8h sáng nhưng chuyển qua họp Zoom nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_coffee["uid"],
            changed_fields={"location": "Zoom"},
            kept_fields=["start_at"],
        )
    )

    # Family 5: Combined written-time + reminders + explicit dates + cancel confirmation
    cases.append(
        _case(
            "v16_17", "v16_written_time", "v16_fam_05", "written_time_plus_reminder_words",
            [e_dinner, e_standup],
            "Minh: Ăn tối mừng hoàn thành dự án chốt bảy rưỡi tối tại Quán Tre Việt, nhắc trước ba mươi phút nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-18T19:30",
                "location": "Quán Tre Việt",
                "relative_reminder_minutes": 30,
            },
        )
    )
    cases.append(
        _case(
            "v16_18", "v16_written_time", "v16_fam_05", "written_eleven_am_with_date",
            [e_standup, e_demo],
            "Lan: Họp đồng bộ kỹ thuật tuần chuyển sang ngày 18/12 lúc mười một giờ sáng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_standup["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T11:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v16_19", "v16_written_time", "v16_fam_05", "asterisk_cancel_negated_no_change",
            [e_dinner, e_coffee],
            "Hùng: Ăn tối mừng hoàn thành dự án tối nay hủy nha.\n"
            "Hùng: nhầm nhóm, không hủy đâu mọi người, vẫn giữ nguyên lịch cũ nhé!",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v16_20", "v16_written_time", "v16_fam_05", "written_six_fifteen_pm_and_venue",
            [e_dinner, e_demo],
            "Vy: Ăn tối mừng hoàn thành dự án đẩy lên sáu giờ mười lăm tối tại Quán Sông Xanh nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T18:15", "location": "Quán Sông Xanh"},
        )
    )

    # Family 6: Safety ask cases (ambiguous written time, vague weekend, unresolved oops, open choice)
    cases.append(
        _case(
            "v16_21", "v16_written_time", "v16_fam_06", "ask_ambiguous_written_seven_oclock",
            [e_dinner, e_coffee],
            "An: Ăn tối mừng hoàn thành dự án dời sang bảy giờ nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v16_22", "v16_written_time", "v16_fam_06", "ask_vague_this_weekend_no_day",
            [e_demo, e_standup],
            "Bình: Trình bày bản thử nghiệm sản phẩm dời sang cuối tuần này nhé mọi người.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_demo["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v16_23", "v16_written_time", "v16_fam_06", "ask_oops_deferred_recheck",
            [e_standup, e_dinner],
            "Chi: Họp đồng bộ kỹ thuật tuần dời sang 10h30 sáng nhé.\n"
            "Chi: khoan nhầm rồi, chưa chốt được, để chiều hỏi lại cả nhóm sau nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_standup["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v16_24", "v16_written_time", "v16_fam_06", "ask_written_time_conflict_choice",
            [e_dinner, e_coffee],
            "Minh: Ăn tối mừng hoàn thành dự án đổi sang bảy giờ tối hay tám giờ tối thì tiện hơn nhỉ?",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )

    return cases


def save_v16_dataset(out_path: str | Path = "benchmarks/dataset_v16_written_time_and_corrections.json") -> Path:
    path = Path(out_path)
    cases = build_v16_written_time_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v16_dataset()
    print(f"Saved {len(build_v16_written_time_cases())} v16_written_time cases to {p}")
