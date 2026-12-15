"""24 Vietnamese edge-calendar dialogues (v10_edge_calendar):
cross-year/cross-month dates, UK/EU/Australia timezones, 4-field combined edits,
'rưỡi'/'kém' idioms, double negation, 'ngày DD tháng MM' / 'DD-MM-YYYY', and invalid dates.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_YEAR_END = "2026-12-28"  # Monday, Dec 28, 2026


def build_v10_edge_calendar_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist = _ev(
        "v10-dist@slotmend.local",
        "Bảo dưỡng xe định kỳ",
        "2026-12-30T08:00:00+07:00",
        "2026-12-30T09:00:00+07:00",
        "Trạm Dịch Vụ Bình An",
    )
    e_review = _ev(
        "v10-review@slotmend.local",
        "Họp tổng kết năm",
        "2026-12-30T10:00:00+07:00",
        "2026-12-30T11:00:00+07:00",
        "Phòng Hội Thảo 2A",
    )
    e_yearend = _ev(
        "v10-yearend@slotmend.local",
        "Ăn tất niên nhóm",
        "2026-12-30T19:00:00+07:00",
        "2026-12-30T21:00:00+07:00",
        "Quán Làng Quê",
    )
    e_intl = _ev(
        "v10-intl@slotmend.local",
        "Gọi đối tác quốc tế",
        "2026-12-30T20:00:00+07:00",
        "2026-12-30T21:00:00+07:00",
        "Google Meet",
    )

    # Family 1: Cross-year / cross-month Vietnamese dates (ref = 2026-12-28)
    cases.append(
        _case(
            "v10_01", "v10_edge", "v10_fam_01", "cross_year_short_slash_date",
            [e_review, dist],
            "Minh: Họp tổng kết năm chốt dời sang ngày 2/1 lúc 9h sáng nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2027-01-02T09:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_02", "v10_edge", "v10_fam_01", "cross_year_mung_ngay_thang",
            [e_yearend, dist],
            "Lan: Ăn tất niên nhóm chốt dời sang mùng 3 tháng 1 lúc 18h30 tại Quán Bếp Xanh nha.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_yearend["uid"],
            changed_fields={"start_at_prefix": "2027-01-03T18:30", "location": "Quán Bếp Xanh"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v10_03", "v10_edge", "v10_fam_01", "cross_year_weekday_friday_jan1",
            [e_review, dist],
            "Huy: Họp tổng kết năm chốt dời sang thứ Sáu lúc 14h nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2027-01-01T14:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_04", "v10_edge", "v10_fam_01", "cross_year_in_five_days",
            [e_yearend, dist],
            "An: Ăn tất niên nhóm chốt dời sang 5 ngày nữa lúc 19h30 nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_yearend["uid"],
            changed_fields={"start_at_prefix": "2027-01-02T19:30"},
            kept_fields=["location"],
        )
    )

    # Family 2: UK / Europe / Australia timezones + ambiguous Europe ask
    cases.append(
        _case(
            "v10_05", "v10_edge", "v10_fam_02", "tz_uk_gmt_to_vn",
            [e_intl, dist],
            "Minh: Gọi đối tác quốc tế chốt dời sang 9h sáng giờ Anh (GMT) ngày 30/12 nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_intl["uid"],
            changed_fields={"start_at_prefix": "2026-12-30T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_06", "v10_edge", "v10_fam_02", "tz_france_cet_to_vn",
            [e_intl, dist],
            "Lan: Gọi đối tác quốc tế chốt dời sang 10h sáng giờ Pháp (CET) ngày 30/12 nha.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_intl["uid"],
            changed_fields={"start_at_prefix": "2026-12-30T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_07", "v10_edge", "v10_fam_02", "tz_sydney_aedt_to_vn",
            [e_intl, dist],
            "Huy: Gọi đối tác quốc tế chốt dời sang 18h giờ Sydney (AEDT) ngày 30/12 nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_intl["uid"],
            changed_fields={"start_at_prefix": "2026-12-30T14:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_08", "v10_edge", "v10_fam_02", "tz_ambiguous_europe_ask",
            [e_intl, dist],
            "An: Gọi đối tác quốc tế chốt đổi sang 10h sáng giờ châu Âu nhé.",
            reference_date=REF_YEAR_END,
            outcome="NEEDS_CLARIFICATION", target_uid=e_intl["uid"],
        )
    )

    # Family 3: 4-field combined edits (start + duration + venue + reminder)
    cases.append(
        _case(
            "v10_09", "v10_edge", "v10_fam_03", "four_field_start_extend_venue_reminder",
            [e_review, dist],
            "Minh: Họp tổng kết năm chốt dời sang 15h ngày 30/12, kéo dài thêm 30 phút ở Phòng Hội Thảo A và nhắc trước 20 phút nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-30T15:00",
                "end_at_prefix": "2026-12-30T16:30",
                "location": "Phòng Hội Thảo A",
                "relative_reminder_minutes": 20,
            },
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v10_10", "v10_edge", "v10_fam_03", "kem_shorten_30m_and_venue",
            [e_yearend, dist],
            "Lan: Ăn tất niên nhóm chốt dời sang 8h kém 15 tối ngày 31/12, rút ngắn bớt 30 phút và chuyển qua Quán Sông Xanh nha.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_yearend["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-31T19:45",
                "end_at_prefix": "2026-12-31T21:15",
                "location": "Quán Sông Xanh",
            },
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v10_11", "v10_edge", "v10_fam_03", "keep_start_duration_90m_zoom_reminder",
            [e_intl, dist],
            "Huy: Gọi đối tác quốc tế giữ 20h, kéo dài thành 90 phút trên Zoom và nhắc trước nửa tiếng nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_intl["uid"],
            changed_fields={
                "end_at_prefix": "2026-12-30T21:30",
                "location": "Zoom",
                "relative_reminder_minutes": 30,
            },
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v10_12", "v10_edge", "v10_fam_03", "delay_1h30_shorten_15m_reminder_15m",
            [e_review, dist],
            "An: Họp tổng kết năm chốt lùi lại 1 tiếng rưỡi, rút ngắn bớt 15 phút và nhắc trước 15 phút nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-30T11:30",
                "end_at_prefix": "2026-12-30T12:15",
                "relative_reminder_minutes": 15,
            },
            kept_fields=["location"],
        )
    )

    # Family 4: Vietnamese 'rưỡi' without 'h' & 'kém 5 / kém 25'
    cases.append(
        _case(
            "v10_13", "v10_edge", "v10_fam_04", "bare_ruoi_evening",
            [e_yearend, dist],
            "Minh: Ăn tất niên nhóm chốt đổi sang 7 rưỡi tối ngày 30/12 nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_yearend["uid"],
            changed_fields={"start_at_prefix": "2026-12-30T19:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_14", "v10_edge", "v10_fam_04", "kem_5_morning",
            [e_review, dist],
            "Lan: Họp tổng kết năm chốt dời sang 10h kém 5 sáng ngày 30/12 nha.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2026-12-30T09:55"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_15", "v10_edge", "v10_fam_04", "kem_25_evening",
            [e_yearend, dist],
            "Huy: Ăn tất niên nhóm chốt dời sang 9h kém 25 tối ngày 30/12 nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_yearend["uid"],
            changed_fields={"start_at_prefix": "2026-12-30T20:35"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_16", "v10_edge", "v10_fam_04", "bare_ruoi_afternoon_and_room",
            [e_review, dist],
            "An: Họp tổng kết năm chốt đổi sang 2 rưỡi chiều ngày 30/12 tại Phòng 501 nha.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2026-12-30T14:30", "location": "Phòng 501"},
            kept_fields=[],
        )
    )

    # Family 5: Double negation / keep-not-cancel & vague month-boundary guards
    cases.append(
        _case(
            "v10_17", "v10_edge", "v10_fam_05", "rumor_cancel_denied_no_change",
            [e_yearend, dist],
            "Minh: Tưởng buổi Ăn tất niên nhóm bị hủy?\n"
            "Lan: Không hủy đâu, vẫn giữ nguyên lịch cũ nhé!",
            reference_date=REF_YEAR_END,
            outcome="NO_CHANGE", target_uid=e_yearend["uid"],
        )
    )
    cases.append(
        _case(
            "v10_18", "v10_edge", "v10_fam_05", "dont_cancel_only_switch_meet",
            [e_review, dist],
            "Huy: Đừng hủy buổi Họp tổng kết năm nha, chỉ đổi sang Google Meet thôi, giữ nguyên 10h.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"location": "Google Meet"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v10_19", "v10_edge", "v10_fam_05", "vague_end_of_next_month_ask",
            [e_review, dist],
            "An: Họp tổng kết năm chốt dời sang cuối tháng sau nhé.",
            reference_date=REF_YEAR_END,
            outcome="NEEDS_CLARIFICATION", target_uid=e_review["uid"],
        )
    )
    cases.append(
        _case(
            "v10_20", "v10_edge", "v10_fam_05", "vague_start_of_next_month_ask",
            [e_yearend, dist],
            "Minh: Ăn tất niên nhóm chốt dời sang đầu tháng sau nhé.",
            reference_date=REF_YEAR_END,
            outcome="NEEDS_CLARIFICATION", target_uid=e_yearend["uid"],
        )
    )

    # Family 6: Written 'ngày DD tháng MM', hyphen 'DD-MM-YYYY', full 'DD/MM/YYYY' & invalid '31/02/2027'
    cases.append(
        _case(
            "v10_21", "v10_edge", "v10_fam_06", "written_ngay_5_thang_1",
            [e_review, dist],
            "Minh: Họp tổng kết năm chốt dời sang ngày 5 tháng 1 lúc 10h30 sáng nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_review["uid"],
            changed_fields={"start_at_prefix": "2027-01-05T10:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_22", "v10_edge", "v10_fam_06", "hyphen_date_31_12_2026_and_venue",
            [e_yearend, dist],
            "Lan: Ăn tất niên nhóm chốt dời sang 31-12-2026 lúc 20h tại Quán Phố Cổ nha.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_yearend["uid"],
            changed_fields={"start_at_prefix": "2026-12-31T20:00", "location": "Quán Phố Cổ"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v10_23", "v10_edge", "v10_fam_06", "full_slash_date_04_01_2027",
            [e_intl, dist],
            "Huy: Gọi đối tác quốc tế chốt dời sang 04/01/2027 lúc 21h nhé.",
            reference_date=REF_YEAR_END,
            outcome="PROPOSE_UPDATE", target_uid=e_intl["uid"],
            changed_fields={"start_at_prefix": "2027-01-04T21:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v10_24", "v10_edge", "v10_fam_06", "invalid_date_31_02_2027_ask",
            [e_review, dist],
            "An: Họp tổng kết năm chốt dời sang ngày 31/02/2027 lúc 10h nhé.",
            reference_date=REF_YEAR_END,
            outcome="NEEDS_CLARIFICATION", target_uid=e_review["uid"],
        )
    )

    return cases


def save_v10_dataset_json(path: Path | None = None) -> Path:
    out = path or (Path(__file__).parent / "dataset_v10_edge_calendar.json")
    cases = build_v10_edge_calendar_cases()
    out.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = save_v10_dataset_json()
    print(f"Saved {len(build_v10_edge_calendar_cases())} v10_edge_calendar cases to {p}")
