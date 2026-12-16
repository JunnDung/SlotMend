"""24 Vietnamese multi-person group consensus, voting, multi-bubble typing & shorthand dialogues (v15_group_consensus):
- Group voting & majority consensus ('+1 20h', 'vote 15h30', 'chốt theo số đông', 'đủ kèo 10h')
- Multi-bubble rapid typing (same speaker splitting 1 sentence across 3-4 consecutive lines)
- Key-person veto & counter-proposal resolution
- Ultra-compact mobile shorthand ('hnay', 'ngmai', 't6 16h', 'cn 18h30', 't7 15h', 'ko huy dau')
- Tie-vote / split-consensus safety guards ('+1 19h30' vs '+1 20h30', 'mỗi người một giờ', 'vote chưa đều', 'chờ quyết định').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v15_group_consensus_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_team = _ev(
        "v15-team@slotmend.local",
        "Liên hoan tổng kết cuối năm",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Nướng Phố Cổ",
    )
    e_review = _ev(
        "v15-review@slotmend.local",
        "Rà soát kiến trúc quý 4",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng Họp 4C",
    )
    e_picnic = _ev(
        "v15-picnic@slotmend.local",
        "Dã ngoại công viên cuối tuần",
        "2026-12-20T08:00:00+07:00",
        "2026-12-20T12:00:00+07:00",
        "Công Viên Gia Định",
    )
    e_workshop = _ev(
        "v15-workshop@slotmend.local",
        "Hội thảo tối ưu hiệu năng",
        "2026-12-16T09:30:00+07:00",
        "2026-12-16T11:00:00+07:00",
        "Hội Trường B",
    )

    # Family 1: Group voting & majority consensus
    cases.append(
        _case(
            "v15_01", "v15_consensus", "v15_fam_01", "group_vote_plus1_20h_confirmed",
            [e_team, e_review],
            "An: Liên hoan tổng kết cuối năm dời sang 20h nhé?\n"
            "Bình: +1 20h\n"
            "Chi: +1 20h luôn\n"
            "An: Ok chốt theo số đông 20h tối thứ Sáu nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_team["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_02", "v15_consensus", "v15_fam_01", "group_vote_15h30_keep_room",
            [e_review, e_workshop],
            "Dũng: Rà soát kiến trúc quý 4 hay dời sang 15h30?\n"
            "Hà: vote 15h30\n"
            "Khánh: vote 15h30 nhé\n"
            "Dũng: Chốt 15h30 thứ Năm, vẫn giữ Phòng Họp 4C.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_03", "v15_consensus", "v15_fam_01", "group_everyone_ok_8h30",
            [e_picnic, e_team],
            "Lan: Dã ngoại công viên cuối tuần dời sang 8h30 sáng Chủ Nhật được không?\n"
            "Minh: 8h30 hợp lý\n"
            "Nga: Ai cũng ok 8h30 rồi, chốt luôn nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_picnic["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T08:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_04", "v15_consensus", "v15_fam_01", "group_du_keo_10h_confirmed",
            [e_workshop, e_review],
            "Phúc: Hội thảo tối ưu hiệu năng chuyển sang 10h sáng thứ Tư nhé?\n"
            "Quân: Đủ kèo 10h rồi, chốt 10h sáng thứ Tư nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_workshop["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T10:00"},
            kept_fields=["location"],
        )
    )

    # Family 2: Multi-bubble rapid typing (same speaker splitting 1 sentence across 3-4 lines)
    cases.append(
        _case(
            "v15_05", "v15_consensus", "v15_fam_02", "multibubble_same_speaker_time_and_venue",
            [e_team, e_picnic],
            "Minh: Liên hoan tổng kết cuối năm\n"
            "Minh: chốt dời sang 19h30\n"
            "Minh: đổi qua Quán Sen Vàng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_team["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30", "location": "Quán Sen Vàng"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v15_06", "v15_consensus", "v15_fam_02", "multibubble_same_speaker_keep_time_switch_room",
            [e_review, e_team],
            "Lan: Rà soát kiến trúc quý 4\n"
            "Lan: giữ nguyên 14h\n"
            "Lan: nhưng đổi sang Phòng Họp 5A\n"
            "Lan: nhé cả nhóm",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"location": "Phòng Họp 5A"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v15_07", "v15_consensus", "v15_fam_02", "multibubble_same_speaker_cancel",
            [e_picnic, e_workshop],
            "Huy: Dã ngoại công viên cuối tuần\n"
            "Huy: trời mưa lớn quá\n"
            "Huy: hủy lịch luôn nhé\n"
            "An: ok hủy",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_picnic["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v15_08", "v15_consensus", "v15_fam_02", "multibubble_same_speaker_reminder",
            [e_workshop, e_review],
            "Vy: Hội thảo tối ưu hiệu năng\n"
            "Vy: giữ nguyên 9h30\n"
            "Vy: nhắc mình trước 30 phút nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_workshop["uid"],
            changed_fields={"relative_reminder_minutes": 30},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 3: Key-person veto & counter-proposal resolution
    cases.append(
        _case(
            "v15_09", "v15_consensus", "v15_fam_03", "veto_16h_counter_16h30_confirmed",
            [e_review, e_team],
            "An: Rà soát kiến trúc quý 4 đổi sang 16h nhé?\n"
            "Bình: Mình bận 16h rồi, chỉ rảnh 16h30 thôi.\n"
            "An: Vậy chốt 16h30 thứ Năm cho đủ mặt nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T16:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_10", "v15_consensus", "v15_fam_03", "veto_20h30_counter_19h30_confirmed",
            [e_team, e_picnic],
            "Chi: Liên hoan tổng kết cuối năm sang 20h30 nhé?\n"
            "Dũng: Muộn quá, chốt 19h30 thôi kẻo quán đóng cửa.\n"
            "Chi: Ok nghe theo Dũng, chốt 19h30 thứ Sáu.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_team["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_11", "v15_consensus", "v15_fam_03", "veto_zoom_switch_room_c2",
            [e_workshop, e_review],
            "Hà: Hội thảo tối ưu hiệu năng đổi qua Zoom được không?\n"
            "Khánh: Không online đâu, chuyển sang Phòng Hội Thảo C2 nhé.\n"
            "Hà: Ok chốt Phòng Hội Thảo C2, giữ 9h30.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_workshop["uid"],
            changed_fields={"location": "Phòng Hội Thảo C2"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v15_12", "v15_consensus", "v15_fam_03", "veto_saturday_keep_sunday_switch_park",
            [e_picnic, e_team],
            "Minh: Dã ngoại công viên cuối tuần hay dời sang thứ Bảy?\n"
            "Nga: Thứ Bảy mình bận, vẫn giữ Chủ Nhật 8h nhưng đổi qua Công Viên Tao Đàn nhé.\n"
            "Minh: Ok chốt Công Viên Tao Đàn.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_picnic["uid"],
            changed_fields={"location": "Công Viên Tao Đàn"},
            kept_fields=["start_at"],
        )
    )

    # Family 4: Ultra-compact mobile shorthand ('t6 16h', 'ngmai', 'cn 18h30', 'hnay')
    cases.append(
        _case(
            "v15_13", "v15_consensus", "v15_fam_04", "shorthand_t6_16h",
            [e_review, e_workshop],
            "An: Rà soát kiến trúc quý 4 chốt t6 16h nhé mn.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_14", "v15_consensus", "v15_fam_04", "shorthand_ngmai_10h30_sang",
            [e_workshop, e_picnic],
            "Bình: Hội thảo tối ưu hiệu năng dời sang ngmai 10h30 sáng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_workshop["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T10:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_15", "v15_consensus", "v15_fam_04", "shorthand_cn_18h30",
            [e_team, e_review],
            "Chi: Liên hoan tổng kết cuối năm dời qua cn 18h30 nhé cả nhà.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_team["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T18:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v15_16", "v15_consensus", "v15_fam_04", "shorthand_hnay_16h30",
            [e_review, e_team],
            "Dũng: Rà soát kiến trúc quý 4 dời lên hnay 16h30 nha team.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2026-12-15T16:30"},
            kept_fields=["location"],
        )
    )

    # Family 5: Negated cancel shorthand, multi-tier reminder, duration extend & t7+room
    cases.append(
        _case(
            "v15_17", "v15_consensus", "v15_fam_05", "shorthand_ko_huy_dau_no_change",
            [e_picnic, e_workshop],
            "Hà: Dã ngoại công viên cuối tuần ko huy dau nha mn, vẫn giữ 8h Chủ Nhật như cũ.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_picnic["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v15_18", "v15_consensus", "v15_fam_05", "multitier_reminder_1h_and_15m",
            [e_team, e_review],
            "Khánh: Liên hoan tổng kết cuối năm giữ 19h nha, nhắc trước 1 tiếng và trước 15 phút.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_team["uid"],
            changed_fields={"relative_reminder_minutes": 15, "extra_relative_reminders_csv": "60"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v15_19", "v15_consensus", "v15_fam_05", "workshop_extend_45m",
            [e_workshop, e_picnic],
            "Lan: Hội thảo tối ưu hiệu năng giữ 9h30 nhưng kéo dài thêm 45 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_workshop["uid"],
            changed_fields={"end_at_prefix": "2026-12-16T11:45"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v15_20", "v15_consensus", "v15_fam_05", "shorthand_t7_15h_and_room_6b",
            [e_review, e_team],
            "Minh: Rà soát kiến trúc quý 4 chốt t7 15h tại Phòng Họp 6B nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T15:00", "location": "Phòng Họp 6B"},
            kept_fields=[],
        )
    )

    # Family 6: Tie-vote / split-opinion / deferred consensus safety guards (4/4 timely_ask!)
    cases.append(
        _case(
            "v15_21", "v15_consensus", "v15_fam_06", "tie_vote_19h30_vs_20h30_asks",
            [e_team, e_review],
            "An: Liên hoan tổng kết cuối năm 19h30 nhé?\n"
            "Bình: +1 19h30\n"
            "Chi: Mình vote 20h30\n"
            "Dũng: +1 20h30",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_team["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v15_22", "v15_consensus", "v15_fam_06", "split_opinions_each_person_different_time_asks",
            [e_review, e_workshop],
            "Hà: Rà soát kiến trúc quý 4 chuyển 15h được không?\n"
            "Khánh: Mình thích 16h hơn.\n"
            "Lan: Mỗi người một giờ, chốt giờ nào đây mọi người?",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_review["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v15_23", "v15_consensus", "v15_fam_06", "deferred_vote_not_finalized_asks",
            [e_picnic, e_team],
            "Minh: Dã ngoại công viên cuối tuần có nên đổi sang Công Viên Lê Thị Riêng không?\n"
            "Nga: Để cuối tuần biểu quyết lại nhé, chưa chốt.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_picnic["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v15_24", "v15_consensus", "v15_fam_06", "uneven_vote_wait_for_lead_asks",
            [e_workshop, e_review],
            "Phúc: Hội thảo tối ưu hiệu năng hay chuyển sang 14h?\n"
            "Quân: Hay để 15h?\n"
            "An: Vote chưa đều, chờ trưởng nhóm quyết định nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_workshop["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )

    return cases


def save_v15_dataset(path: Path = Path("benchmarks/dataset_v15_group_consensus.json")) -> Path:
    cases = build_v15_group_consensus_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v15_dataset()
    print(f"Saved {len(build_v15_group_consensus_cases())} v15_group_consensus cases to {p}")
