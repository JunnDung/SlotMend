"""24 hard Vietnamese idiomatic time/date/duration dialogues (v8_idioms)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev


def build_v8_idioms_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist = _ev(
        "v8-dist@slotmend.local",
        "Khám nha khoa định kỳ",
        "2026-12-18T16:00:00+07:00",
        "2026-12-18T17:00:00+07:00",
        "Phòng Khám An Bình",
    )
    e_design = _ev(
        "v8-design@slotmend.local",
        "Họp thiết kế sản phẩm",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Phòng Sáng Tạo 2B",
    )
    e_dinner = _ev(
        "v8-dinner@slotmend.local",
        "Ăn tối nhóm sản phẩm",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Cơm Nhà",
    )
    e_call = _ev(
        "v8-call@slotmend.local",
        "Gọi điện đối tác kỹ thuật",
        "2026-12-18T20:30:00+07:00",
        "2026-12-18T21:30:00+07:00",
        "Google Meet",
    )

    # Family 1: Vietnamese "kém" clock expressions (8h kém 15 tối = 19:45, etc.)
    cases.append(
        _case(
            "v8_01", "v8_idioms", "v8_fam_01", "kem_evening_time",
            [e_dinner, dist],
            "Minh: Chốt dời Ăn tối nhóm sản phẩm sang 8h kém 15 tối thứ Sáu nhé.\n"
            "Lan: Ok chốt 8h kém 15 tối.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_02", "v8_idioms", "v8_fam_01", "kem_morning_time",
            [e_design, dist],
            "Huy: Họp thiết kế sản phẩm chốt chuyển lên 7 giờ kém 10 sáng thứ Sáu nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T06:50"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_03", "v8_idioms", "v8_fam_01", "kem_afternoon_time",
            [e_design, dist],
            "Lan: Chốt đổi Họp thiết kế sản phẩm sang 3h kém 20 chiều nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:40"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_04", "v8_idioms", "v8_fam_01", "kem_ambiguous_12h_ask",
            [e_design, dist],
            "An: Họp thiết kế sản phẩm đổi sang 8h kém 15 nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_design["uid"],
        )
    )

    # Family 2: Fractional natural Vietnamese time deltas (nửa tiếng, 1 tiếng rưỡi)
    cases.append(
        _case(
            "v8_05", "v8_idioms", "v8_fam_02", "delay_half_hour",
            [e_call, dist],
            "An: Gọi điện đối tác kỹ thuật chốt lùi lại nửa tiếng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T21:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_06", "v8_idioms", "v8_fam_02", "early_half_hour",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm chốt đẩy lên sớm nửa tiếng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T13:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_07", "v8_idioms", "v8_fam_02", "delay_one_and_half_hour",
            [e_design, dist],
            "Lan: Họp thiết kế sản phẩm chốt lùi lại 1 tiếng rưỡi nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_08", "v8_idioms", "v8_fam_02", "early_one_and_half_hour",
            [e_call, dist],
            "Huy: Gọi điện đối tác kỹ thuật chốt sớm hơn 1 tiếng rưỡi nha.",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:00"},
            kept_fields=["location"],
        )
    )

    # Family 3: Relative duration deltas (kéo dài thêm 30 phút, rút ngắn bớt 15 phút)
    cases.append(
        _case(
            "v8_09", "v8_idioms", "v8_fam_03", "extend_duration_by_30m",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm vẫn giữ 14h nhưng chốt kéo dài thêm 30 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T15:30"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v8_10", "v8_idioms", "v8_fam_03", "extend_duration_by_1h",
            [e_design, dist],
            "Lan: Nhiều nội dung quá, Họp thiết kế sản phẩm chốt kéo dài thêm 1 tiếng nữa nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T16:00"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v8_11", "v8_idioms", "v8_fam_03", "shorten_duration_by_15m",
            [e_design, dist],
            "Huy: Họp thiết kế sản phẩm chốt rút ngắn bớt 15 phút nhé để kịp buổi sau.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T14:45"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v8_12", "v8_idioms", "v8_fam_03", "extend_duration_by_half_hour",
            [e_dinner, dist],
            "An: Ăn tối nhóm sản phẩm giữ 19h, chốt kéo dài thêm nửa tiếng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T21:30"},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 4: Vietnamese date & noon idioms (đầu tuần sau, giữa trưa, thứ 6 tuần tới, 2 ngày nữa)
    cases.append(
        _case(
            "v8_13", "v8_idioms", "v8_fam_04", "start_of_next_week_monday",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm chốt dời sang đầu tuần sau lúc 9h sáng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-21T09:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_14", "v8_idioms", "v8_fam_04", "exact_noon_idiom",
            [e_design, dist],
            "Lan: Chốt đổi Họp thiết kế sản phẩm sang giữa trưa thứ Sáu nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T12:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_15", "v8_idioms", "v8_fam_04", "next_friday_tuan_toi",
            [e_design, dist],
            "Huy: Họp thiết kế sản phẩm chốt dời sang thứ 6 tuần tới lúc 15h nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-25T15:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_16", "v8_idioms", "v8_fam_04", "offset_in_two_days",
            [e_design, dist],
            "An: Họp thiết kế sản phẩm chốt dời sang 2 ngày nữa lúc 16h nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T16:00"},
            kept_fields=["location"],
        )
    )

    # Family 5: Vague idiomatic time/date MUST ask clarification (never guess!)
    cases.append(
        _case(
            "v8_17", "v8_idioms", "v8_fam_05", "vague_weekend_ask",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm sản phẩm chốt dời sang cuối tuần này nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v8_18", "v8_idioms", "v8_fam_05", "vague_after_work_ask",
            [e_dinner, dist],
            "Lan: Ăn tối nhóm sản phẩm chốt đổi sang sau giờ làm nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v8_19", "v8_idioms", "v8_fam_05", "vague_late_afternoon_ask",
            [e_design, dist],
            "Huy: Họp thiết kế sản phẩm chốt dời sang chiều muộn thứ Sáu nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_design["uid"],
        )
    )
    cases.append(
        _case(
            "v8_20", "v8_idioms", "v8_fam_05", "vague_next_week_no_day_ask",
            [e_design, dist],
            "An: Họp thiết kế sản phẩm chốt dời sang tuần sau nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_design["uid"],
        )
    )

    # Family 6: Combined idioms + venue + reminders in multi-turn conversations
    cases.append(
        _case(
            "v8_21", "v8_idioms", "v8_fam_06", "kem_time_venue_and_half_hour_reminder",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm sản phẩm đổi sang 8h kém 15 tối tại Quán Tre Xanh nhé.\n"
            "Lan: Đường hơi xa nên nhắc rời nhà trước nửa tiếng nha.\n"
            "Minh: Ok chốt 8h kém 15 tối tại Quán Tre Xanh, nhắc trước nửa tiếng.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-18T19:45",
                "location": "Quán Tre Xanh",
                "relative_reminder_minutes": 30,
            },
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v8_22", "v8_idioms", "v8_fam_06", "keep_start_extend_30m_switch_meet",
            [e_design, dist],
            "Huy: Họp thiết kế sản phẩm giữ 14h, kéo dài thêm 30 phút và chuyển sang Google Meet nhé.\n"
            "Lan: Ok chốt.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={
                "end_at_prefix": "2026-12-18T15:30",
                "location": "Google Meet",
            },
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v8_23", "v8_idioms", "v8_fam_06", "delay_half_hour_and_reminder_45m",
            [e_call, dist],
            "An: Gọi điện đối tác kỹ thuật chốt lùi lại nửa tiếng và nhắc trước 45 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-18T21:00",
                "relative_reminder_minutes": 45,
            },
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v8_24", "v8_idioms", "v8_fam_06", "extend_1h_only_keep_start_and_venue",
            [e_design, dist],
            "Minh: Buổi Họp thiết kế sản phẩm vẫn giữ 14h ở phòng cũ, chỉ kéo dài thêm 1 tiếng thôi nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T16:00"},
            kept_fields=["start_at", "location"],
        )
    )

    return cases


def save_v8_dataset_json(path: Path | None = None) -> Path:
    out = path or (Path(__file__).parent / "dataset_v8_idioms.json")
    cases = build_v8_idioms_cases()
    out.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = save_v8_dataset_json()
    print(f"Saved {len(build_v8_idioms_cases())} v8_idioms cases to {p}")
