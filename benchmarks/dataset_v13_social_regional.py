"""24 Vietnamese family, friend-group & regional-dialect dialogues (v13_social_regional):
- Southern/Northern/Central relative days ('bữa mốt', 'sáng mốt', 'chiều mốt', 'bữa kia')
- Colloquial spoken times ('7 rưỡi tối', '9 kém 15 sáng', '3 giờ rưỡi chiều', '11 giờ 45 trưa')
- Regional time shifts & keep-time phrases ('trễ lại 45p', 'sớm lại 30 phút', 'dời xuống 20p', 'giữ y chang giờ cũ', 'khỏi dời giờ')
- Slang cancellation ('bể kèo', 'xù kèo', 'hủy kèo') vs retracted/negated fake cancellation ('tưởng bể kèo mà không nha')
- Alley/floor Vietnamese addresses ('Hẻm 42 Lê Lợi, Phường Bến Nghé', 'Tầng 5 TTTM Vincom')
- Regional vague/ambiguous safety guards ('xế chiều', 'tầm chiều', tentative 'có khi nào bể kèo không ta?', bare '7 rưỡi' without AM/PM).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026 (so 'mốt' / 'bữa mốt' / 'bữa kia' = Thu 2026-12-17)


def build_v13_social_regional_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_cafe = _ev(
        "v13-cafe@slotmend.local",
        "Cà phê hội bạn đại học",
        "2026-12-17T15:00:00+07:00",
        "2026-12-17T17:00:00+07:00",
        "Quán Cà Phê Cũ",
    )
    e_family = _ev(
        "v13-family@slotmend.local",
        "Tiệc sinh nhật nội bộ gia đình",
        "2026-12-19T18:00:00+07:00",
        "2026-12-19T20:30:00+07:00",
        "Nhà Hàng Biển Xanh",
    )
    e_sport = _ev(
        "v13-sport@slotmend.local",
        "Đá cầu lông cuối tuần",
        "2026-12-20T08:00:00+07:00",
        "2026-12-20T10:00:00+07:00",
        "Sân Cầu Lông Kỳ Hòa",
    )
    e_clinic = _ev(
        "v13-clinic@slotmend.local",
        "Tái khám nha khoa định kỳ",
        "2026-12-16T09:30:00+07:00",
        "2026-12-16T10:30:00+07:00",
        "Phòng Khám Nụ Cười",
    )
    e_recur = _ev(
        "v13-yoga@slotmend.local",
        "Tập yoga sáng thứ Tư",
        "2026-12-16T06:30:00+07:00",
        "2026-12-16T07:30:00+07:00",
        "Phòng Tập Ánh Sáng",
        is_recurring=True,
        rrule="FREQ=WEEKLY;BYDAY=WE",
    )

    # Family 1: Southern/regional relative days ('bữa mốt', 'sáng mốt', 'chiều mốt', 'bữa kia')
    cases.append(
        _case(
            "v13_01", "v13_regional", "v13_fam_01", "regional_bua_mot_10h_sang",
            [e_clinic, e_cafe],
            "Thảo: Tái khám nha khoa định kỳ dời qua bữa mốt 10h sáng nha mọi người.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T10:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_02", "v13_regional", "v13_fam_01", "regional_sang_mot_8h30",
            [e_clinic, e_sport],
            "Khoa: Tái khám nha khoa định kỳ chốt sang sáng mốt 8h30 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T08:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_03", "v13_regional", "v13_fam_01", "regional_chieu_bua_kia_16h",
            [e_cafe, e_family],
            "Hùng: Cà phê hội bạn đại học dời sang chiều bữa kia 16h nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_cafe["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_04", "v13_regional", "v13_fam_01", "regional_chieu_mot_17h30",
            [e_family, e_cafe],
            "Vy: Tiệc sinh nhật nội bộ gia đình đổi qua chiều mốt 17h30 giùm tui nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_family["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T17:30"},
            kept_fields=["location"],
        )
    )

    # Family 2: Colloquial spoken times ('7 rưỡi tối', '9 kém 15 sáng', '3 giờ rưỡi chiều', '11 giờ 45 trưa')
    cases.append(
        _case(
            "v13_05", "v13_regional", "v13_fam_02", "spoken_7_ruoi_toi",
            [e_family, e_cafe],
            "Minh: Tiệc sinh nhật nội bộ gia đình chốt dời sang 7 rưỡi tối thứ Bảy nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_family["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T19:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_06", "v13_regional", "v13_fam_02", "spoken_9_kem_15_sang",
            [e_sport, e_clinic],
            "Lan: Đá cầu lông cuối tuần dời lên 9 kém 15 sáng Chủ Nhật nha cả nhà.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sport["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T08:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_07", "v13_regional", "v13_fam_02", "spoken_3_gio_ruoi_chieu",
            [e_cafe, e_sport],
            "Tuấn: Cà phê hội bạn đại học chốt 3 giờ rưỡi chiều thứ Năm đi.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_cafe["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_08", "v13_regional", "v13_fam_02", "spoken_11_gio_45_trua",
            [e_clinic, e_family],
            "Mai: Tái khám nha khoa định kỳ đổi sang 11 giờ 45 trưa thứ Tư nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T11:45"},
            kept_fields=["location"],
        )
    )

    # Family 3: Regional shift phrasing & keep-time idioms
    cases.append(
        _case(
            "v13_09", "v13_regional", "v13_fam_03", "regional_tre_lai_45p",
            [e_cafe, e_family],
            "Khoa: Cà phê hội bạn đại học trễ lại 45p nha mọi người, đường kẹt xe quá.\nVy: ok chốt",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_cafe["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_10", "v13_regional", "v13_fam_03", "regional_som_lai_30_phut",
            [e_sport, e_cafe],
            "Hùng: Đá cầu lông cuối tuần sớm lại 30 phút cho đỡ nắng nhé.\nMai: duyệt luôn",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sport["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T07:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_11", "v13_regional", "v13_fam_03", "regional_doi_xuong_20p",
            [e_family, e_sport],
            "Thảo: Tiệc sinh nhật nội bộ gia đình dời xuống 20p nha cả nhà.\nTuấn: ok chốt",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_family["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T18:20"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_12", "v13_regional", "v13_fam_03", "regional_giu_y_chang_doi_hem",
            [e_cafe, e_family],
            "Vy: Cà phê hội bạn đại học giữ y chang giờ cũ nha, chỉ đổi qua Hẻm 42 Lê Lợi, Phường Bến Nghé giùm tui.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_cafe["uid"],
            changed_fields={"location": "Hẻm 42 Lê Lợi, Phường Bến Nghé"},
            kept_fields=["start_at"],
        )
    )

    # Family 4: Slang cancellations ('bể kèo', 'xù kèo') & retracted cancellation
    cases.append(
        _case(
            "v13_13", "v13_regional", "v13_fam_04", "slang_cancel_be_keo",
            [e_cafe, e_sport],
            "Khoa: Cà phê hội bạn đại học bể kèo rồi mấy đứa ơi, tuần này hủy kèo nhé.\nVy: ừ hủy đi",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_cafe["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v13_14", "v13_regional", "v13_fam_04", "slang_cancel_xu_keo",
            [e_sport, e_family],
            "Hùng: Đá cầu lông cuối tuần mưa lớn quá, xù kèo luôn nha mọi người.\nTuấn: ok đồng ý",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_sport["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v13_15", "v13_regional", "v13_fam_04", "retracted_be_keo_no_change",
            [e_cafe, e_clinic],
            "Mai: Tưởng bể kèo mà không nha, Cà phê hội bạn đại học vẫn giữ 15h như cũ, không hủy đâu.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_cafe["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v13_16", "v13_regional", "v13_fam_04", "khoi_doi_gio_doi_tang_vincom",
            [e_family, e_cafe],
            "Thảo: Khỏi dời giờ nha, Tiệc sinh nhật nội bộ gia đình vẫn 18h nhưng đổi sang Tầng 5 TTTM Vincom nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_family["uid"],
            changed_fields={"location": "Tầng 5 TTTM Vincom"},
            kept_fields=["start_at"],
        )
    )

    # Family 5: Multi-turn social chatter, reminder, venue & recurring protection
    cases.append(
        _case(
            "v13_17", "v13_regional", "v13_fam_05", "multiturn_hoi_nay_tinh_ma_thoi_chot",
            [e_family, e_cafe],
            "Tuấn: Hồi nãy tính dời Tiệc sinh nhật nội bộ gia đình sang 19h30.\n"
            "Mai: Mà thôi chốt 19h đi cho mấy bác về sớm.\n"
            "Tuấn: Ok chốt 19h thứ Bảy, giữ nguyên nhà hàng cũ.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_family["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T19:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v13_18", "v13_regional", "v13_fam_05", "quen_nua_doi_san_cau_long",
            [e_sport, e_clinic],
            "Vy: Quên nữa, Đá cầu lông cuối tuần giữ 8h sáng nhưng đổi qua Sân Cầu Lông Phú Thọ giùm tui.\n"
            "Khoa: ok đã note",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sport["uid"],
            changed_fields={"location": "Sân Cầu Lông Phú Thọ"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v13_19", "v13_regional", "v13_fam_05", "regional_nhac_tui_45p",
            [e_cafe, e_family],
            "Lan: Cà phê hội bạn đại học giữ 15h nha, nhắc tui trước 45 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_cafe["uid"],
            changed_fields={"relative_reminder_minutes": 45},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v13_20", "v13_regional", "v13_fam_05", "regional_khoi_doi_gi_het_no_change",
            [e_clinic, e_recur],
            "Hùng: Tái khám nha khoa định kỳ giữ nguyên 9h30 sáng thứ Tư, khỏi đổi gì hết nha.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_clinic["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 6: Regional ambiguous / tentative safety guards -> NEEDS_CLARIFICATION (4/4)
    cases.append(
        _case(
            "v13_21", "v13_regional", "v13_fam_06", "vague_xe_chieu_ask",
            [e_cafe, e_family],
            "Khoa: Cà phê hội bạn đại học dời sang xế chiều thứ Năm nha.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_cafe["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v13_22", "v13_regional", "v13_fam_06", "vague_tam_chieu_ask",
            [e_family, e_sport],
            "Vy: Tiệc sinh nhật nội bộ gia đình chuyển qua tầm chiều thứ Bảy đi mọi người.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_family["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v13_23", "v13_regional", "v13_fam_06", "tentative_be_keo_question_ask",
            [e_sport, e_cafe],
            "Thảo: Đá cầu lông cuối tuần có khi nào bể kèo không ta? Để tối xem dự báo thời tiết đã.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_sport["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v13_24", "v13_regional", "v13_fam_06", "ambiguous_bare_7_ruoi_ask",
            [e_clinic, e_cafe],
            "Mai: Tái khám nha khoa định kỳ dời sang 7 rưỡi bữa mốt nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_clinic["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )

    return cases


def save_v13_dataset(path: Path = Path("benchmarks/dataset_v13_social_regional.json")) -> Path:
    cases = build_v13_social_regional_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v13_dataset()
    print(f"Saved {len(build_v13_social_regional_cases())} v13_social_regional cases to {p}")
