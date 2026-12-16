"""24 Vietnamese real-world casual shorthand, old orthography (huỷ/toà/hoà), chained time shifts,
relative duration extensions/shortenings, half-hour/quarter idioms & safety guards (v18_casual_chains):
- Family 1: Chained multi-turn time shifts ('14h30' -> 'lùi thêm 30 phút nữa' = 15:00),
            relative duration deltas ('kéo dài thêm 30 phút', 'rút ngắn bớt 30 phút'), 'lùi nửa tiếng'
- Family 2: Old Vietnamese orthography ('huỷ kèo', 'Toà nhà Hoà Bình') & casual shorthand ('đổi wa', 't2 tuần sau', 'cn tuần này')
- Family 3: Quarter/kém idioms & clock shorthand ('19 giờ kém 15', '8h15p sáng', '19g45', 'sớm hơn nửa tiếng')
- Family 4: 3-speaker veto + counter-proposal resolution & keep-venue idioms ('vẫn chỗ cũ', 'giữ chỗ cũ', 'đúng 8h tối')
- Family 5: Casual cancellation ('tuần này nghỉ nha, k đi đc'), no-change confirm, half-hour & multi-tier casual reminders
- Family 6: 4 mandatory ask/safety guards (vague unconfirmed 'gần 8h tối', recurring lock on 'huỷ kèo',
            ambiguous 12h '9 giờ kém 15', unresolved 2-person time clash).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v18_casual_chains_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_tech = _ev(
        "v18-tech@slotmend.local",
        "Họp kỹ thuật hệ thống",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 401",
    )
    e_dinner = _ev(
        "v18-dinner@slotmend.local",
        "Ăn tối nhóm bạn cũ",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Nấm",
    )
    e_piano = _ev(
        "v18-piano@slotmend.local",
        "Lớp học piano buổi tối",
        "2026-12-17T18:00:00+07:00",
        "2026-12-17T19:00:00+07:00",
        "Trung Tâm Âm Nhạc Q3",
    )
    e_coffee = _ev(
        "v18-coffee@slotmend.local",
        "Cà phê cuối tuần nhóm thiết kế",
        "2026-12-19T10:00:00+07:00",
        "2026-12-19T11:30:00+07:00",
        "Quán Góc Phố",
    )
    e_recur = _ev(
        "v18-recur@slotmend.local",
        "Lịch tập gym hằng tuần",
        "2026-12-16T07:00:00+07:00",
        "2026-12-16T08:00:00+07:00",
        "Phòng Tập Q1",
        is_recurring=True,
    )

    # Family 1: Chained multi-turn time shifts & relative duration deltas
    cases.append(
        _case(
            "v18_01", "v18_casual", "v18_fam_01", "chained_time_plus_delta",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật hệ thống chốt dời sang 14h30 nhé.\n"
            "Linh: Thôi lùi thêm 30 phút nữa đi cho chắc nha mọi người.\n"
            "Nam: Ok chốt vậy nhé!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_tech["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_02", "v18_casual", "v18_fam_01", "extend_duration_by_30m",
            [e_dinner, e_tech],
            "Vy: Ăn tối nhóm bạn cũ giữ 19h nha, nhưng kéo dài thêm 30 phút để nói chuyện thêm nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T21:30"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v18_03", "v18_casual", "v18_fam_01", "shorten_duration_by_30m",
            [e_tech, e_piano],
            "Quân: Họp kỹ thuật hệ thống giữ 14h nhé nhưng rút ngắn bớt 30 phút cho gọn.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_tech["uid"],
            changed_fields={"end_at_prefix": "2026-12-17T15:00"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v18_04", "v18_casual", "v18_fam_01", "delay_half_hour_idiom",
            [e_dinner, e_coffee],
            "Huy: Ăn tối nhóm bạn cũ lùi nửa tiếng nha mọi người, đường kẹt quá.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"},
            kept_fields=["location"],
        )
    )

    # Family 2: Old Vietnamese orthography (huỷ/toà/hoà) & casual shorthand (wa, t2 tuần sau, cn tuần này)
    cases.append(
        _case(
            "v18_05", "v18_casual", "v18_fam_02", "old_orthography_huy_keo",
            [e_dinner, e_tech],
            "Mai: Ăn tối nhóm bạn cũ huỷ kèo nha cả nhà, tuần này ai cũng bận hết rồi.",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_dinner["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v18_06", "v18_casual", "v18_fam_02", "casual_doi_wa_old_orthography_venue",
            [e_tech, e_coffee],
            "Tuấn: Họp kỹ thuật hệ thống giữ 14h nhé, đổi wa Toà nhà Hoà Bình nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_tech["uid"],
            changed_fields={"location": "Toà nhà Hoà Bình"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v18_07", "v18_casual", "v18_fam_02", "shorthand_t2_tuan_sau",
            [e_piano, e_dinner],
            "Trang: Lớp học piano buổi tối dời sang t2 tuần sau lúc 18h30 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_piano["uid"],
            changed_fields={"start_at_prefix": "2026-12-21T18:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_08", "v18_casual", "v18_fam_02", "shorthand_cn_tuan_nay",
            [e_tech, e_coffee],
            "Minh: Họp kỹ thuật hệ thống chốt dời sang cn tuần này lúc 10h sáng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_tech["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T10:00"},
            kept_fields=["location"],
        )
    )

    # Family 3: Quarter/kém idioms & clock shorthand
    cases.append(
        _case(
            "v18_09", "v18_casual", "v18_fam_03", "24h_kem_15_idiom",
            [e_dinner, e_piano],
            "Bình: Ăn tối nhóm bạn cũ chốt 19 giờ kém 15 nhé cả nhà.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T18:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_10", "v18_casual", "v18_fam_03", "clock_8h15p_morning_friday",
            [e_tech, e_dinner],
            "Hà: Họp kỹ thuật hệ thống đổi sang 8h15p sáng thứ Sáu nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_tech["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T08:15"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_11", "v18_casual", "v18_fam_03", "clock_19g45_shorthand",
            [e_piano, e_coffee],
            "Lâm: Lớp học piano buổi tối chuyển sang 19g45 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_piano["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T19:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_12", "v18_casual", "v18_fam_03", "earlier_half_hour_idiom",
            [e_dinner, e_tech],
            "Ngọc: Ăn tối nhóm bạn cũ đẩy sớm hơn nửa tiếng nha mọi người.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T18:30"},
            kept_fields=["location"],
        )
    )

    # Family 4: 3-speaker veto + counter-proposal resolution & keep-venue idioms
    cases.append(
        _case(
            "v18_13", "v18_casual", "v18_fam_04", "three_speaker_veto_and_resolve",
            [e_dinner, e_coffee],
            "An: Ăn tối nhóm bạn cũ đổi sang 20h nhé?\n"
            "Bình: 20h em bận mất rồi, 19h30 đi mọi người.\n"
            "Chi: Ok chốt 19h30 nhé!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_14", "v18_casual", "v18_fam_04", "keep_venue_van_cho_cu",
            [e_dinner, e_piano],
            "Đức: Ăn tối nhóm bạn cũ dời sang 20h, vẫn chỗ cũ nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_15", "v18_casual", "v18_fam_04", "keep_venue_giu_cho_cu",
            [e_tech, e_dinner],
            "Kiên: Họp kỹ thuật hệ thống dời sớm 15 phút, giữ chỗ cũ nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_tech["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T13:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v18_16", "v18_casual", "v18_fam_04", "exact_dung_8h_toi_and_venue",
            [e_dinner, e_coffee],
            "Thảo: Ăn tối nhóm bạn cũ chốt đúng 8h tối, đổi sang Quán Sông Xanh nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-18T20:00",
                "location": "Quán Sông Xanh",
            },
        )
    )

    # Family 5: Casual cancellation, no-change confirm & half-hour reminders
    cases.append(
        _case(
            "v18_17", "v18_casual", "v18_fam_05", "casual_cancel_nghi_k_di_dc",
            [e_coffee, e_dinner],
            "Phúc: Cà phê cuối tuần nhóm thiết kế tuần này nghỉ nha, mọi người k đi đc rồi.",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_coffee["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v18_18", "v18_casual", "v18_fam_05", "no_change_van_nhu_cu",
            [e_coffee, e_tech],
            "Yến: Cà phê cuối tuần nhóm thiết kế vẫn như cũ 10h sáng thứ Bảy nha, không đổi gì đâu.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_coffee["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v18_19", "v18_casual", "v18_fam_05", "reminder_half_hour_idiom",
            [e_piano, e_coffee],
            "Sơn: Lớp học piano buổi tối giữ 18h nhé, nhắc trước nửa tiếng nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_piano["uid"],
            changed_fields={"relative_reminder_minutes": 30},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v18_20", "v18_casual", "v18_fam_05", "multitier_reminder_1h_and_half_hour",
            [e_tech, e_dinner],
            "Vũ: Họp kỹ thuật hệ thống chốt dời sang 15h30, nhắc trước 1 tiếng với nửa tiếng nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_tech["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-17T15:30",
                "relative_reminder_minutes": 30,
                "extra_relative_reminders_csv": "60",
            },
            kept_fields=["location"],
        )
    )

    # Family 6: 4 mandatory ask/safety guards
    cases.append(
        _case(
            "v18_21", "v18_casual", "v18_fam_06", "vague_unconfirmed_gan_8h",
            [e_dinner, e_tech],
            "Lan: Ăn tối nhóm bạn cũ gặp nhau tầm gần 8h tối nha, để xem lại chứ chưa chốt hẳn đâu.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v18_22", "v18_casual", "v18_fam_06", "recurring_lock_old_orthography_cancel",
            [e_recur, e_dinner],
            "Hùng: Lịch tập gym hằng tuần huỷ kèo gấp nha mọi người.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_recur["uid"],
        )
    )
    cases.append(
        _case(
            "v18_23", "v18_casual", "v18_fam_06", "ambiguous_12h_9_gio_kem_15",
            [e_tech, e_coffee],
            "An: Họp kỹ thuật hệ thống chốt dời sang 9 giờ kém 15 nha.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v18_24", "v18_casual", "v18_fam_06", "unresolved_two_person_time_clash",
            [e_dinner, e_piano],
            "An: Ăn tối nhóm bạn cũ đổi sang 19h30 đi.\n"
            "Bình: Không, 20h30 em mới kịp tới quán.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )

    return cases


def save_v18_dataset() -> Path:
    out_path = Path(__file__).resolve().parent / "dataset_v18_casual_chains.json"
    cases = build_v18_casual_chains_cases()
    out_path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = save_v18_dataset()
    print(f"Wrote {len(build_v18_casual_chains_cases())} cases to {p}")
