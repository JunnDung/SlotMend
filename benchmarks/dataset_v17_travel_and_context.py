"""24 Vietnamese travel/flight/airport-pickup, pronoun-context, simultaneous 4-field update,
noon/late-night, partial-negation & safety-guard dialogues (v17_travel_and_context):
- Family 1: Travel, flights, airport pickup & hotel check-in shifts ('delay 2 tiếng 15 phút',
            'Cổng B2 Sân bay Tân Sơn Nhất', 'đẩy sớm 40 phút')
- Family 2: Multi-turn pronoun / omitted-subject follow-ups ('buổi đó', 'lịch đó', 'nó')
- Family 3: Simultaneous 3-4 field updates in one sentence (date + time + venue + reminder)
- Family 4: Noon/early-afternoon/late-end & shorten ('12 giờ trưa', '1 giờ rưỡi chiều', 'kéo dài đến 22h30', 'rút ngắn còn 45 phút')
- Family 5: Partial negation keeping other fields ('không đổi giờ nữa, chỉ đổi qua Phòng 601',
            'giữ nguyên quán cũ, chỉ lùi xuống 20h15', 'thôi khỏi dời ngày, chỉ thêm nhắc trước 2 tiếng')
- Family 6: 4 mandatory ask/safety guards (recurring event despite 'chốt gấp', ambiguous 'giờ châu Âu',
            weekday-vs-date mismatch 'Chủ Nhật ngày 19/12', unresolved 2-venue disagreement).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v17_travel_and_context_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_flight = _ev(
        "v17-flight@slotmend.local",
        "Đón đoàn khách ở sân bay",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:30:00+07:00",
        "Cổng A1 Sân bay Tân Sơn Nhất",
    )
    e_hotel = _ev(
        "v17-hotel@slotmend.local",
        "Nhận phòng khách sạn công tác",
        "2026-12-17T13:00:00+07:00",
        "2026-12-17T14:00:00+07:00",
        "Khách Sạn Biển Xanh",
    )
    e_gala = _ev(
        "v17-gala@slotmend.local",
        "Tiệc tối tổng kết đối tác",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Nhà Hàng Hoa Mai",
    )
    e_brief = _ev(
        "v17-brief@slotmend.local",
        "Họp chuẩn bị triển khai quý 1",
        "2026-12-16T10:00:00+07:00",
        "2026-12-16T11:30:00+07:00",
        "Phòng Họp 302",
    )
    e_recur = _ev(
        "v17-recur@slotmend.local",
        "Giao ban vận hành hằng tuần",
        "2026-12-16T08:30:00+07:00",
        "2026-12-16T09:00:00+07:00",
        "Phòng 201",
        is_recurring=True,
    )

    # Family 1: Travel / flight / airport pickup / hotel check-in
    cases.append(
        _case(
            "v17_01", "v17_travel", "v17_fam_01", "flight_delay_2h15m",
            [e_flight, e_hotel],
            "Hùng: Hãng vừa báo chuyến bay tới trễ, lịch Đón đoàn khách ở sân bay delay 2 tiếng 15 phút nha mọi người.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:15"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v17_02", "v17_travel", "v17_fam_01", "airport_gate_switch_keep_time",
            [e_flight, e_gala],
            "Lan: Đón đoàn khách ở sân bay giữ 14h nhưng đổi sang Cổng B2 Sân bay Tân Sơn Nhất nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"location": "Cổng B2 Sân bay Tân Sơn Nhất"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v17_03", "v17_travel", "v17_fam_01", "hotel_checkin_shift_3pm",
            [e_hotel, e_brief],
            "An: Nhận phòng khách sạn công tác dời sang 3 giờ chiều nha, đoàn xuống tàu muộn.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_hotel["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v17_04", "v17_travel", "v17_fam_01", "pickup_earlier_40m",
            [e_flight, e_brief],
            "Nam: Đón đoàn khách ở sân bay đẩy sớm 40 phút cho kịp giờ làm thủ tục nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T13:20"},
            kept_fields=["location"],
        )
    )

    # Family 2: Multi-turn pronoun / omitted-subject follow-ups
    cases.append(
        _case(
            "v17_05", "v17_travel", "v17_fam_02", "pronoun_buoi_do_shift_and_venue",
            [e_gala, e_brief],
            "Minh: Về Tiệc tối tổng kết đối tác thứ Sáu này nhé.\n"
            "Lan: Buổi đó dời sang 19h30 được không anh?\n"
            "Minh: Ok chốt 19h30 luôn, đổi qua Quán Bếp Xanh nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_gala["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30", "location": "Quán Bếp Xanh"},
        )
    )
    cases.append(
        _case(
            "v17_06", "v17_travel", "v17_fam_02", "pronoun_lich_do_2day_reminder",
            [e_flight, e_hotel],
            "Vy: Mọi người nhớ lịch Đón đoàn khách ở sân bay nhé.\n"
            "Huy: Lịch đó giữ 14h nha, nhắc trước 2 ngày để đặt xe trước nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"relative_reminder_minutes": 2880},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v17_07", "v17_travel", "v17_fam_02", "pronoun_cancel_confirmed",
            [e_brief, e_gala],
            "Chi: Họp chuẩn bị triển khai quý 1 sáng mai nhé.\n"
            "Tuấn: Cả nhóm đã thống nhất xong qua tài liệu rồi, chốt hủy buổi đó đi nhé.\n"
            "Chi: Ok chốt hủy.",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_brief["uid"],
            changed_fields={"status": "CANCELLED"},
        )
    )
    cases.append(
        _case(
            "v17_08", "v17_travel", "v17_fam_02", "pronoun_keep_time_switch_online",
            [e_brief, e_hotel],
            "Dũng: Họp chuẩn bị triển khai quý 1 ngày mai nha.\n"
            "Ngọc: Buổi đó vẫn giữ 10h sáng nhưng chuyển qua họp Google Meet cho tiện nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_brief["uid"],
            changed_fields={"location": "Google Meet"},
            kept_fields=["start_at"],
        )
    )

    # Family 3: Simultaneous 3-4 field updates in one compact sentence
    cases.append(
        _case(
            "v17_09", "v17_travel", "v17_fam_03", "four_field_update_date_time_venue_rem",
            [e_gala, e_flight],
            "Minh: Tiệc tối tổng kết đối tác chốt dời sang thứ Bảy 18h30 tại Quán Bếp Việt và nhắc trước 45 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_gala["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-19T18:30",
                "location": "Quán Bếp Việt",
                "relative_reminder_minutes": 45,
            },
        )
    )
    cases.append(
        _case(
            "v17_10", "v17_travel", "v17_fam_03", "three_field_explicit_date_time_room",
            [e_brief, e_gala],
            "Lan: Họp chuẩn bị triển khai quý 1 chuyển sang ngày 18/12 lúc 15h tại Phòng Họp 5B nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_brief["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:00", "location": "Phòng Họp 5B"},
        )
    )
    cases.append(
        _case(
            "v17_11", "v17_travel", "v17_fam_03", "multi_tier_plus_venue_and_time",
            [e_hotel, e_flight],
            "Huy: Nhận phòng khách sạn công tác dời sang 14h30 tại Khách Sạn Sông Hàn, nhắc trước 2 tiếng với 30 phút nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_hotel["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-17T14:30",
                "location": "Khách Sạn Sông Hàn",
                "relative_reminder_minutes": 30,
                "extra_relative_reminders_csv": "120",
            },
        )
    )
    cases.append(
        _case(
            "v17_12", "v17_travel", "v17_fam_03", "next_day_time_and_zoom",
            [e_brief, e_hotel],
            "An: Họp chuẩn bị triển khai quý 1 dời sang thứ Năm 11h sáng qua Zoom nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_brief["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T11:00", "location": "Zoom"},
        )
    )

    # Family 4: Noon / early afternoon / late end / shorten duration
    cases.append(
        _case(
            "v17_13", "v17_travel", "v17_fam_04", "twelve_thirty_noon",
            [e_hotel, e_gala],
            "Khánh: Nhận phòng khách sạn công tác đẩy lên 12h30 trưa nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_hotel["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T12:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v17_14", "v17_travel", "v17_fam_04", "one_thirty_pm_written",
            [e_flight, e_brief],
            "Thảo: Đón đoàn khách ở sân bay chuyển sang một giờ rưỡi chiều nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T13:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v17_15", "v17_travel", "v17_fam_04", "extend_until_22h30",
            [e_gala, e_hotel],
            "Minh: Tiệc tối tổng kết đối tác giữ 19h nhưng kéo dài đến 22h30 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_gala["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T22:30"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v17_16", "v17_travel", "v17_fam_04", "shorten_to_45m",
            [e_brief, e_flight],
            "Lan: Họp chuẩn bị triển khai quý 1 giữ 10h nhưng rút ngắn còn 45 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_brief["uid"],
            changed_fields={"end_at_prefix": "2026-12-16T10:45"},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 5: Partial negation keeping other fields cleanly
    cases.append(
        _case(
            "v17_17", "v17_travel", "v17_fam_05", "partial_neg_no_time_change_only_room",
            [e_brief, e_gala],
            "Quân: Họp chuẩn bị triển khai quý 1 không đổi giờ nữa, chỉ đổi địa điểm qua Phòng 601 thôi nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_brief["uid"],
            changed_fields={"location": "Phòng 601"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v17_18", "v17_travel", "v17_fam_05", "partial_neg_keep_venue_only_shift_time",
            [e_gala, e_hotel],
            "Mai: Tiệc tối tổng kết đối tác giữ nguyên quán cũ, chỉ lùi giờ sang 20h15 nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_gala["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:15"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v17_19", "v17_travel", "v17_fam_05", "partial_neg_no_day_shift_only_reminder",
            [e_flight, e_brief],
            "Bình: Đón đoàn khách ở sân bay thôi khỏi dời ngày, chỉ thêm nhắc trước 2 tiếng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"relative_reminder_minutes": 120},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v17_20", "v17_travel", "v17_fam_05", "not_cancelled_keep_all_no_change",
            [e_gala, e_flight],
            "Huy: Tiệc tối tổng kết đối tác có hủy không?\n"
            "Lan: Không hủy đâu nhé, vẫn giữ nguyên lịch cũ không đổi gì hết.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_gala["uid"],
        )
    )

    # Family 6: 4 mandatory safety / clarification guards
    cases.append(
        _case(
            "v17_21", "v17_travel", "v17_fam_06", "guard_recurring_even_with_urgent_chot",
            [e_recur, e_brief],
            "Minh: Giao ban vận hành hằng tuần chốt gấp dời sang 9h30 sáng nhé!",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_recur["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v17_22", "v17_travel", "v17_fam_06", "guard_ambiguous_europe_timezone",
            [e_brief, e_gala],
            "An: Họp chuẩn bị triển khai quý 1 chốt dời sang 14h giờ châu Âu nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_brief["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v17_23", "v17_travel", "v17_fam_06", "guard_sunday_19_dec_mismatch",
            [e_gala, e_hotel],
            "Lan: Tiệc tối tổng kết đối tác chốt dời sang Chủ Nhật ngày 19/12 lúc 19h nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_gala["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v17_24", "v17_travel", "v17_fam_06", "guard_unresolved_two_venues_conflict",
            [e_gala, e_brief],
            "Huy: Tiệc tối tổng kết đối tác đổi sang Quán Bờ Sông nhé?\n"
            "Ngọc: Mình thấy Quán Sân Vườn tiện hơn chứ?\n"
            "Vy: Hai quán khác nhau quá, chưa chốt được đâu.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_gala["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )

    return cases


def save_v17_dataset(out_path: str | Path = "benchmarks/dataset_v17_travel_and_context.json") -> Path:
    path = Path(out_path)
    cases = build_v17_travel_and_context_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v17_dataset()
    print(f"Saved {len(build_v17_travel_and_context_cases())} v17_travel cases to {p}")
