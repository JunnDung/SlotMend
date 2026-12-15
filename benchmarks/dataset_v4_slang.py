"""24 hard Vietnamese teencode, slang, typo, timestamp-header, and 4-turn interleaved dialogues (v4_slang)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev


def build_v4_slang_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist = _ev(
        "v4-dist@slotmend.local",
        "Họp kế toán tháng",
        "2026-12-18T19:30:00+07:00",
        "2026-12-18T20:30:00+07:00",
        "Phòng 105",
    )

    # v4_fam_01: Teencode negations, confirmations, typos
    e1 = _ev(
        "v4-f01-team@slotmend.local",
        "Họp nhóm vận hành",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Quán Cà Phê Mộc",
    )
    cases.append(
        _case(
            "v4_01", "v4_slang", "v4_fam_01", "teencode_khum_huy_y_cu",
            [e1, dist],
            "An: mn ơi Họp nhóm vận hành khum hủy đâu nha, vẫn y cũ nhé.",
            outcome="NO_CHANGE", target_uid=e1["uid"],
        )
    )
    cases.append(
        _case(
            "v4_02", "v4_slang", "v4_fam_01", "teencode_dc_k_then_okla",
            [e1, dist],
            "An: Họp nhóm vận hành dời sang 16:00 đc k mn?\nLan: okla chốt",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_03", "v4_slang", "v4_fam_01", "typo_cho_cu_and_delay_30p",
            [e1, dist],
            "An: Họp nhóm vận hành ko đổi chổ đâu nha, giữ quán củ, chốt lùi 30p thôi.",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:30"}, kept_fields=["location"],
        )
    )

    # v4_fam_02: Slang cancels & typos
    e2 = _ev(
        "v4-f02-bbq@slotmend.local",
        "Nướng cuối tuần nhóm cũ",
        "2026-12-19T18:30:00+07:00",
        "2026-12-19T21:00:00+07:00",
        "Quán Sân Vườn",
    )
    cases.append(
        _case(
            "v4_04", "v4_slang", "v4_fam_02", "slang_be_so_dep_keo",
            [e2, dist],
            "Bình: Nướng cuối tuần nhóm cũ tuần này bể sô rồi mn ơi, dẹp kèo nha.",
            outcome="PROPOSE_CANCEL", target_uid=e2["uid"],
            changed_fields={"status": "CANCELLED"},
        )
    )
    cases.append(
        _case(
            "v4_05", "v4_slang", "v4_fam_02", "typo_zoi_and_trc_reminder",
            [e2, dist],
            "Bình: Nướng cuối tuần nhóm cũ chốt zời sang 20h nhé, nhắc trc 25p.",
            outcome="PROPOSE_UPDATE", target_uid=e2["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T20:00", "relative_reminder_minutes": 25},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_06", "v4_slang", "v4_fam_02", "typo_doi_cho",
            [e2, dist],
            "Bình: Nướng cuối tuần nhóm cũ chốt đổi chổ sang Quán Góc Phố nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e2["uid"],
            changed_fields={"location": "Quán Góc Phố"}, kept_fields=["start_at"],
        )
    )

    # v4_fam_03: Chat export timestamps in speaker headers (MUST NOT leak into event time!)
    e3 = _ev(
        "v4-f03-export@slotmend.local",
        "Ăn tối nhóm thiết kế web",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Cũ Trung Tâm",
    )
    cases.append(
        _case(
            "v4_07", "v4_slang", "v4_fam_03", "header_paren_timestamp_ignored",
            [e3, dist],
            "An (19:02): Ăn tối nhóm thiết kế web chốt đổi sang Quán Bến Sông nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e3["uid"],
            changed_fields={"location": "Quán Bến Sông"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v4_08", "v4_slang", "v4_fam_03", "header_bracket_timestamp_ignored",
            [e3, dist],
            "[08:15] Bình: Ăn tối nhóm thiết kế web chốt đổi sang Phòng VIP 404 nha.",
            outcome="PROPOSE_UPDATE", target_uid=e3["uid"],
            changed_fields={"location": "Phòng VIP 404"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v4_09", "v4_slang", "v4_fam_03", "header_dash_timestamp_cancel",
            [e3, dist],
            "14:22 - Chi: Ăn tối nhóm thiết kế web chốt xù kèo tuần này nhé.",
            outcome="PROPOSE_CANCEL", target_uid=e3["uid"],
            changed_fields={"status": "CANCELLED"},
        )
    )

    # v4_fam_04: 4-turn interleaved multi-speaker discussions
    e4 = _ev(
        "v4-f04-interleaved@slotmend.local",
        "Liên hoan đội di động",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Phố",
    )
    cases.append(
        _case(
            "v4_10", "v4_slang", "v4_fam_04", "four_turn_reject_counter_okla",
            [e4, dist],
            "An: Liên hoan đội di động hay đổi sang 20h nhé?\n"
            "Bình: 20h mình kẹt rồi mn ơi.\n"
            "Chi: Vậy giữ 19h đi, đổi sang Quán Sân Thượng nhé.\n"
            "An: okla chốt",
            outcome="PROPOSE_UPDATE", target_uid=e4["uid"],
            changed_fields={"location": "Quán Sân Thượng"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v4_11", "v4_slang", "v4_fam_04", "four_turn_weekday_counter_uki",
            [e4, dist],
            "An: Liên hoan đội di động đổi sang thứ Bảy đc k?\n"
            "Bình: t7 mình bận việc nhà rồi.\n"
            "Chi: Thế chuyển sang cn lúc 10:00 nha?\n"
            "Bình: uki chốt",
            outcome="PROPOSE_UPDATE", target_uid=e4["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T10:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_12", "v4_slang", "v4_fam_04", "three_turn_unconfirmed_conflict",
            [e4, dist],
            "An: Liên hoan đội di động hay đổi sang 20h?\n"
            "Bình: 20h k kịp đâu.\n"
            "Chi: Hay 18h30?",
            outcome="NEEDS_CLARIFICATION", target_uid=e4["uid"],
        )
    )

    # v4_fam_05: Casual time-of-day phrases & g-notation
    e5 = _ev(
        "v4-f05-casual@slotmend.local",
        "Ôn thi chứng chỉ mây",
        "2026-12-18T18:00:00+07:00",
        "2026-12-18T19:30:00+07:00",
        "Thư viện Khu B",
    )
    cases.append(
        _case(
            "v4_13", "v4_slang", "v4_fam_05", "g_notation_7g30_toi",
            [e5, dist],
            "Dũng: Ôn thi chứng chỉ mây chốt dời sang 7g30 tối nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e5["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_14", "v4_slang", "v4_fam_05", "sang_mai_09h",
            [e5, dist],
            "Dũng: Ôn thi chứng chỉ mây chốt chuyển sang sáng mai 09:00 nha.",
            outcome="PROPOSE_UPDATE", target_uid=e5["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T09:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_15", "v4_slang", "v4_fam_05", "chieu_nay_16h",
            [e5, dist],
            "Dũng: Ôn thi chứng chỉ mây chốt dời sang chiều nay 16h nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e5["uid"],
            changed_fields={"start_at_prefix": "2026-12-15T16:00"}, kept_fields=["location"],
        )
    )

    # v4_fam_06: Teencode relative shifts & trc reminder
    e6 = _ev(
        "v4-f06-shift@slotmend.local",
        "Họp chuẩn bị hội nghị",
        "2026-12-18T10:00:00+07:00",
        "2026-12-18T11:30:00+07:00",
        "Phòng 201",
    )
    cases.append(
        _case(
            "v4_16", "v4_slang", "v4_fam_06", "casual_delay_20p",
            [e6, dist],
            "Giang: Họp chuẩn bị hội nghị kẹt xe quá mn, chốt lùi 20p nha.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T10:20"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_17", "v4_slang", "v4_fam_06", "casual_earlier_45p",
            [e6, dist],
            "Giang: Họp chuẩn bị hội nghị chốt đẩy lên sớm 45p nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T09:15"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_18", "v4_slang", "v4_fam_06", "teencode_roi_nha_trc_35p",
            [e6, dist],
            "Giang: Họp chuẩn bị hội nghị nhớ rời nhà trc 35p nha.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"relative_reminder_minutes": 35}, kept_fields=["start_at", "location"],
        )
    )

    # v4_fam_07: Teencode ambiguous & tentative guards
    e7 = _ev(
        "v4-f07-guard@slotmend.local",
        "Thử nghiệm ứng dụng nội bộ",
        "2026-12-18T15:00:00+07:00",
        "2026-12-18T16:00:00+07:00",
        "Phòng Lab 3",
    )
    cases.append(
        _case(
            "v4_19", "v4_slang", "v4_fam_07", "teencode_tentative_8g_dc_k",
            [e7, dist],
            "Huy: Thử nghiệm ứng dụng nội bộ đổi sang 8g đc k mn?",
            outcome="NEEDS_CLARIFICATION", target_uid=e7["uid"],
        )
    )
    cases.append(
        _case(
            "v4_20", "v4_slang", "v4_fam_07", "ambiguous_6g_no_period",
            [e7, dist],
            "Huy: Thử nghiệm ứng dụng nội bộ chốt dời sang 6g nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e7["uid"],
        )
    )
    cases.append(
        _case(
            "v4_21", "v4_slang", "v4_fam_07", "teencode_k_chac_tentative",
            [e7, dist],
            "Huy: Thử nghiệm ứng dụng nội bộ hay là đổi sang t7 nha, k chắc nữa.",
            outcome="NEEDS_CLARIFICATION", target_uid=e7["uid"],
        )
    )

    # v4_fam_08: Multi-field casual + hong huy + unrelated with header timestamp
    e8 = _ev(
        "v4-f08-mixed@slotmend.local",
        "Review mã nguồn tuần",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 5B",
    )
    cases.append(
        _case(
            "v4_22", "v4_slang", "v4_fam_08", "keep_time_change_room_and_trc_reminder",
            [e8, dist],
            "Kiên: mn ơi buổi Review mã nguồn tuần giữ nguyên 14h, chỉ đổi sang Phòng 6A và nhắc trc 15p nha.",
            outcome="PROPOSE_UPDATE", target_uid=e8["uid"],
            changed_fields={"location": "Phòng 6A", "relative_reminder_minutes": 15},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v4_23", "v4_slang", "v4_fam_08", "hong_huy_shift_weekday",
            [e8, dist],
            "Kiên: Review mã nguồn tuần hong hủy đâu nha, chốt dời từ t5 sang t6 thôi.",
            outcome="PROPOSE_UPDATE", target_uid=e8["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v4_24", "v4_slang", "v4_fam_08", "unrelated_with_header_timestamp",
            [e8, dist],
            "An (10:45): Tối t6 đi coi bóng đá lúc 19:30 nha mn.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )

    return cases


def save_v4_json(path: Path | None = None) -> Path:
    out_path = path or (Path(__file__).parent / "dataset_v4_slang.json")
    cases = build_v4_slang_cases()
    out_path.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = save_v4_json()
    print(f"Wrote {len(build_v4_slang_cases())} v4_slang cases to {p}")
