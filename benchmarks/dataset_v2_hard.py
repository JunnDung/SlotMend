"""18 harder adversarial Vietnamese dialogues (v2_hard):
- Relative time shifts ("lùi lại 30 phút", "sớm hơn 1 tiếng", "trễ thêm 15p")
- Unaccented mobile Vietnamese ("doi sang Quan Bep Xanh", "huy lich nhe", "doi tu t5 sang t6")
- Unrelated events sharing exact weekday/hour with calendar distractors (must NOT falsely match!)
- Noisy multi-turn group chat chatter with late confirmation
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev


def build_hard_v2_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist_sun = _ev(
        "v2-dist-sun@slotmend.local",
        "Đón người thân ở ga",
        "2026-12-20T08:00:00+07:00",
        "2026-12-20T09:00:00+07:00",
        "Ga Trung Tâm",
    )
    dist_fri = _ev(
        "v2-dist-fri@slotmend.local",
        "Họp tài chính nội bộ",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T20:00:00+07:00",
        "Phòng 901",
    )

    # Family v2_fam_01: Relative time shifts (+30m, -60m, +15m)
    e1 = _ev(
        "v2-f01-mentor@slotmend.local",
        "Trao đổi cố vấn nghề nghiệp",
        "2026-12-18T15:00:00+07:00",
        "2026-12-18T16:00:00+07:00",
        "Phòng 204",
    )
    cases.append(
        _case(
            "hard_01", "v2_hard", "v2_fam_01", "relative_shift_delay_30m",
            [e1, dist_fri],
            "Khang: Buổi Trao đổi cố vấn nghề nghiệp chốt lùi lại 30 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "hard_02", "v2_hard", "v2_fam_01", "relative_shift_earlier_1h",
            [e1, dist_fri],
            "Khang: Trao đổi cố vấn nghề nghiệp đẩy sớm hơn 1 tiếng nha mọi người.",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "hard_03", "v2_hard", "v2_fam_01", "relative_shift_delay_15p",
            [e1, dist_fri],
            "My: Trao đổi cố vấn nghề nghiệp kẹt xe chút, dời trễ thêm 15p nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:15"}, kept_fields=["location"],
        )
    )

    # Family v2_fam_02: Unaccented Vietnamese mobile typing
    e2 = _ev(
        "v2-f02-lunch@slotmend.local",
        "Ăn trưa nhóm kiểm thử",
        "2026-12-17T12:00:00+07:00",
        "2026-12-17T13:00:00+07:00",
        "Quán Bún Bò Huế",
    )
    cases.append(
        _case(
            "hard_04", "v2_hard", "v2_fam_02", "unaccented_location_change",
            [e2, dist_fri],
            "Tung: An trua nhom kiem thu chot doi sang Quan Com Tam nha.",
            outcome="PROPOSE_UPDATE", target_uid=e2["uid"],
            changed_fields={"location": "Quan Com Tam"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "hard_05", "v2_hard", "v2_fam_02", "unaccented_cancel",
            [e2, dist_fri],
            "Tung: An trua nhom kiem thu hom nay ban het roi, chot huy lich nhe.",
            outcome="PROPOSE_CANCEL", target_uid=e2["uid"],
            changed_fields={"status": "CANCELLED"},
        )
    )
    cases.append(
        _case(
            "hard_06", "v2_hard", "v2_fam_02", "unaccented_weekday_shift",
            [e2, dist_fri],
            "Tung: An trua nhom kiem thu chot doi tu t5 sang t6 nhe.",
            outcome="PROPOSE_UPDATE", target_uid=e2["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T12:00"}, kept_fields=["location"],
        )
    )

    # Family v2_fam_03: Unrelated events sharing EXACT weekday + hour with existing events (must ask, NEVER false-match!)
    cases.append(
        _case(
            "hard_07", "v2_hard", "v2_fam_03", "unrelated_same_sunday_and_hour",
            [dist_sun, dist_fri],
            "Hòa: Chủ Nhật lúc 08:00 đi leo núi ngoại thành nhé mọi người.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )
    cases.append(
        _case(
            "hard_08", "v2_hard", "v2_fam_03", "unrelated_same_friday_and_19h",
            [dist_sun, dist_fri],
            "Hòa: Tối thứ Sáu lúc 19:00 đi xem hòa nhạc ngoài trời nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )
    cases.append(
        _case(
            "hard_09", "v2_hard", "v2_fam_03", "unrelated_cancel_unknown",
            [dist_sun, dist_fri],
            "Hòa: Chuyến cắm trại cuối tuần hủy rồi nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )

    # Family v2_fam_04: Noisy multi-turn group chat with banter before final confirmation
    e4 = _ev(
        "v2-f04-workshop@slotmend.local",
        "Thực hành kiến trúc hệ thống",
        "2026-12-19T14:00:00+07:00",
        "2026-12-19T16:30:00+07:00",
        "Phòng Đào Tạo 2",
    )
    cases.append(
        _case(
            "hard_10", "v2_hard", "v2_fam_04", "noisy_banter_then_confirmed_change",
            [e4, dist_sun],
            "Bảo: Mọi người ăn trưa chưa?\n"
            "Linh: Ăn rồi nha.\n"
            "Bảo: Về buổi Thực hành kiến trúc hệ thống t7, hay là dời sang 15:00 được không?\n"
            "Linh: 15h hơi trễ, thôi giữ 14:00 nhưng đổi sang Phòng Đào Tạo 5 nhé.\n"
            "Minh: Ok chốt giữ 14:00, sang Phòng Đào Tạo 5 nha.",
            outcome="PROPOSE_UPDATE", target_uid=e4["uid"],
            changed_fields={"location": "Phòng Đào Tạo 5"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "hard_11", "v2_hard", "v2_fam_04", "noisy_banter_relative_delay_and_reminder",
            [e4, dist_sun],
            "Bảo: Trời mưa quá mọi người ơi.\n"
            "Linh: Buổi Thực hành kiến trúc hệ thống chốt lùi lại 30 phút nhé, nhắc trước 20 phút nha.",
            outcome="PROPOSE_UPDATE", target_uid=e4["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T14:30", "relative_reminder_minutes": 20},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "hard_12", "v2_hard", "v2_fam_04", "unaccented_tentative_poll",
            [e4, dist_sun],
            "Bao: Thuc hanh kien truc he thong doi sang 15h dc ko moi nguoi?",
            outcome="NEEDS_CLARIFICATION", target_uid=e4["uid"],
        )
    )

    # Family v2_fam_05: Keep time + relative reminder + unaccented negation
    e5 = _ev(
        "v2-f05-music@slotmend.local",
        "Tập ban nhạc cuối tuần",
        "2026-12-19T18:00:00+07:00",
        "2026-12-19T20:00:00+07:00",
        "Phòng Tập Âm Thanh A",
    )
    cases.append(
        _case(
            "hard_13", "v2_hard", "v2_fam_05", "unaccented_negated_cancel",
            [e5, dist_fri],
            "Hieu: Tap ban nhac cuoi tuan ko huy dau nha, van giu nguyen lich.",
            outcome="NO_CHANGE", target_uid=e5["uid"],
        )
    )
    cases.append(
        _case(
            "hard_14", "v2_hard", "v2_fam_05", "relative_shift_earlier_30p",
            [e5, dist_fri],
            "Hieu: Tập ban nhạc cuối tuần chốt sớm hơn 30 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e5["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T17:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "hard_15", "v2_hard", "v2_fam_05", "ambiguous_unaccented_7h",
            [e5, dist_fri],
            "Hieu: Tap ban nhac cuoi tuan chot doi sang 7h nhe.",
            outcome="NEEDS_CLARIFICATION", target_uid=e5["uid"],
        )
    )

    # Family v2_fam_06: Combined date + relative shift or keep location
    e6 = _ev(
        "v2-f06-bookclub@slotmend.local",
        "Câu lạc bộ đọc sách",
        "2026-12-20T10:00:00+07:00",
        "2026-12-20T11:30:00+07:00",
        "Thư viện Góc Yên",
    )
    cases.append(
        _case(
            "hard_16", "v2_hard", "v2_fam_06", "relative_shift_delay_1h",
            [e6, dist_sun],
            "Vy: Câu lạc bộ đọc sách chốt lùi 1 tiếng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T11:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "hard_17", "v2_hard", "v2_fam_06", "unaccented_keep_time_change_place",
            [e6, dist_sun],
            "Vy: Cau lac bo doc sach giu 10:00 nhe, doi sang Quan Tra Sach nha.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"location": "Quan Tra Sach"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "hard_18", "v2_hard", "v2_fam_06", "tentative_relative_shift",
            [e6, dist_sun],
            "Vy: Câu lạc bộ đọc sách lùi lại 30 phút có được không mọi người?",
            outcome="NEEDS_CLARIFICATION", target_uid=e6["uid"],
        )
    )

    return cases


def save_hard_v2_json(path: Path | None = None) -> Path:
    out_path = path or (Path(__file__).parent / "dataset_v2_hard.json")
    cases = build_hard_v2_cases()
    out_path.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = save_hard_v2_json()
    print(f"Wrote {len(build_hard_v2_cases())} hard v2 cases to {p}")
