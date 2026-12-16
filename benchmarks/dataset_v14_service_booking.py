"""24 Vietnamese service-booking, clinic, flight, class & weekday-date mismatch dialogues (v14_service_booking):
- Compound hour+minute shifts ('delay 1 tiếng 15 phút', 'trễ 1h20p', 'sớm hơn 1 tiếng 10 phút', 'kéo dài thêm 1 tiếng 15 phút')
- Service locations (clinics, lecture halls, airport gates, garages) & matching weekday+date confirmation ('thứ Sáu ngày 18/12')
- 1-day & compound reminders ('nhắc mình trước 1 ngày', 'rời nhà trước 1 tiếng 15 phút', 'nhắc trước 2 tiếng')
- Transition 'từ thứ Năm sang ngày 19/12' (must NOT false-trigger weekday mismatch!)
- Weekday-vs-calendar-date contradiction safety guards ('thứ Sáu ngày 19/12', 'Chủ Nhật ngày 18/12', 'thứ Hai ngày 20/12') & invalid date '31/11'.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v14_service_booking_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_clinic = _ev(
        "v14-clinic@slotmend.local",
        "Khám tổng quát định kỳ",
        "2026-12-17T09:00:00+07:00",
        "2026-12-17T10:00:00+07:00",
        "Phòng Khám 101",
    )
    e_flight = _ev(
        "v14-flight@slotmend.local",
        "Đón chuyến bay công tác",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:30:00+07:00",
        "Cổng A2 - Ga Quốc Nội",
    )
    e_class = _ev(
        "v14-class@slotmend.local",
        "Học thực hành kiến trúc hệ thống",
        "2026-12-16T13:30:00+07:00",
        "2026-12-16T15:30:00+07:00",
        "Phòng A102 - Giảng đường 1",
    )
    e_car = _ev(
        "v14-car@slotmend.local",
        "Bảo dưỡng xe định kỳ",
        "2026-12-19T10:00:00+07:00",
        "2026-12-19T11:30:00+07:00",
        "Xưởng Dịch Vụ Bình Thạnh",
    )

    # Family 1: Compound hour+minute relative shifts
    cases.append(
        _case(
            "v14_01", "v14_booking", "v14_fam_01", "compound_delay_1_tieng_15_phut",
            [e_flight, e_clinic],
            "Hãng bay: Đón chuyến bay công tác delay 1 tiếng 15 phút nha mọi người.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:15"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v14_02", "v14_booking", "v14_fam_01", "compound_tre_1h20p",
            [e_clinic, e_car],
            "Lễ tân: Khám tổng quát định kỳ bác sĩ bận nên trễ 1h20p nha anh.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T10:20"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v14_03", "v14_booking", "v14_fam_01", "compound_som_hon_1_tieng_10_phut",
            [e_class, e_flight],
            "Giảng viên: Học thực hành kiến trúc hệ thống đẩy sớm hơn 1 tiếng 10 phút nhé cả lớp.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_class["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T12:20"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v14_04", "v14_booking", "v14_fam_01", "compound_extend_1_tieng_15_phut",
            [e_car, e_clinic],
            "Kỹ thuật viên: Bảo dưỡng xe định kỳ giữ 10h nhưng kéo dài thêm 1 tiếng 15 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_car["uid"],
            changed_fields={"end_at_prefix": "2026-12-19T12:45"},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 2: Service venues & valid matching weekday+date confirmations
    cases.append(
        _case(
            "v14_05", "v14_booking", "v14_fam_02", "matching_friday_18_12_and_clinic_room",
            [e_clinic, e_class],
            "Lễ tân: Khám tổng quát định kỳ chốt sang thứ Sáu ngày 18/12 lúc 14h15 tại Phòng Khám 204 - Tầng 2 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:15", "location": "Phòng Khám 204 - Tầng 2"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v14_06", "v14_booking", "v14_fam_02", "lecture_hall_room_switch",
            [e_class, e_car],
            "Lớp trưởng: Học thực hành kiến trúc hệ thống giữ 13h30, đổi sang Phòng B204 - Giảng đường 2 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_class["uid"],
            changed_fields={"location": "Phòng B204 - Giảng đường 2"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v14_07", "v14_booking", "v14_fam_02", "airport_gate_switch",
            [e_flight, e_car],
            "Tài xế: Đón chuyến bay công tác vẫn giữ 14h, đổi sang Cổng B5 - Ga Quốc Nội nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"location": "Cổng B5 - Ga Quốc Nội"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v14_08", "v14_booking", "v14_fam_02", "matching_sunday_20_12",
            [e_car, e_flight],
            "Cố vấn: Bảo dưỡng xe định kỳ đổi sang Chủ Nhật ngày 20/12 lúc 8h30 sáng nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_car["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T08:30"},
            kept_fields=["location"],
        )
    )

    # Family 3: 1-day & compound reminders + lab switch
    cases.append(
        _case(
            "v14_09", "v14_booking", "v14_fam_03", "reminder_1_day_before",
            [e_car, e_clinic],
            "Trợ lý: Bảo dưỡng xe định kỳ giữ 10h thứ Bảy, nhắc mình trước 1 ngày nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_car["uid"],
            changed_fields={"relative_reminder_minutes": 1440},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v14_10", "v14_booking", "v14_fam_03", "reminder_1_tieng_15_phut",
            [e_flight, e_class],
            "Huy: Đón chuyến bay công tác giữ 14h nha, nhớ rời nhà trước 1 tiếng 15 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"relative_reminder_minutes": 75},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v14_11", "v14_booking", "v14_fam_03", "reminder_2_tieng_before",
            [e_clinic, e_flight],
            "Lan: Khám tổng quát định kỳ giữ 9h nhé, nhắc trước 2 tiếng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"relative_reminder_minutes": 120},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v14_12", "v14_booking", "v14_fam_03", "class_time_and_lab_room",
            [e_class, e_clinic],
            "Minh: Học thực hành kiến trúc hệ thống đổi sang 15h thứ Tư, chuyển sang Phòng Lab 305 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_class["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T15:00", "location": "Phòng Lab 305"},
            kept_fields=[],
        )
    )

    # Family 4: From-old-weekday-to-new-date transition (no false mismatch!), cancel & no-change
    cases.append(
        _case(
            "v14_13", "v14_booking", "v14_fam_04", "from_thursday_to_19_12_no_false_mismatch",
            [e_clinic, e_car],
            "Lễ tân: Khám tổng quát định kỳ dời từ thứ Năm sang ngày 19/12 lúc 10h30 sáng nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T10:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v14_14", "v14_booking", "v14_fam_04", "class_cancelled_confirmed",
            [e_class, e_flight],
            "Giảng viên: Học thực hành kiến trúc hệ thống tuần này hủy lịch nhé cả lớp.\nLớp trưởng: Dạ ok hủy buổi này.",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_class["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v14_15", "v14_booking", "v14_fam_04", "car_service_no_change",
            [e_car, e_clinic],
            "Kỹ thuật viên: Bảo dưỡng xe định kỳ vẫn giữ nguyên 10h thứ Bảy, không đổi gì nhé.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_car["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v14_16", "v14_booking", "v14_fam_04", "flight_explicit_date_time",
            [e_flight, e_car],
            "Tài xế: Đón chuyến bay công tác chốt dời sang 16h30 ngày 18/12 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:30"},
            kept_fields=["location"],
        )
    )

    # Family 5: Multi-turn negotiation, noon boundary & garage switch
    cases.append(
        _case(
            "v14_17", "v14_booking", "v14_fam_05", "multiturn_clinic_negotiation_matching_date",
            [e_clinic, e_flight],
            "Lễ tân: Khám tổng quát định kỳ hay đổi sang 15h được không ạ?\n"
            "Minh: Mình bận 15h, cho mình 16h thứ Năm nhé.\n"
            "Lễ tân: Dạ chốt 16h thứ Năm 17/12 tại Phòng Khám 101 ạ.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_clinic["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v14_18", "v14_booking", "v14_fam_05", "noon_12h15_trua",
            [e_class, e_car],
            "Huy: Học thực hành kiến trúc hệ thống đổi sang 12h15 trưa thứ Tư nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_class["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T12:15"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v14_19", "v14_booking", "v14_fam_05", "shorten_by_30m_confirmed",
            [e_flight, e_clinic],
            "An: Đón chuyến bay công tác giữ 14h nhưng rút ngắn bớt 30 phút nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_flight["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T15:00"},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v14_20", "v14_booking", "v14_fam_05", "garage_location_switch",
            [e_car, e_class],
            "Vy: Bảo dưỡng xe định kỳ giữ 10h nha, đổi địa điểm sang Xưởng Dịch Vụ Thủ Đức nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_car["uid"],
            changed_fields={"location": "Xưởng Dịch Vụ Thủ Đức"},
            kept_fields=["start_at"],
        )
    )

    # Family 6: Weekday-vs-Date contradiction & invalid calendar date safety guards (4/4 timely_ask!)
    cases.append(
        _case(
            "v14_21", "v14_booking", "v14_fam_06", "mismatch_friday_19_12_asks",
            [e_clinic, e_car],
            "Lễ tân: Khám tổng quát định kỳ chốt dời sang thứ Sáu ngày 19/12 lúc 10h sáng nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_clinic["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v14_22", "v14_booking", "v14_fam_06", "mismatch_sunday_18_12_asks",
            [e_class, e_flight],
            "Giảng viên: Học thực hành kiến trúc hệ thống dời sang Chủ Nhật ngày 18/12 lúc 14h nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_class["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v14_23", "v14_booking", "v14_fam_06", "mismatch_monday_20_12_asks",
            [e_car, e_clinic],
            "Cố vấn: Bảo dưỡng xe định kỳ dời sang thứ Hai ngày 20/12 lúc 9h sáng nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_car["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v14_24", "v14_booking", "v14_fam_06", "invalid_date_31_11_asks",
            [e_flight, e_class],
            "Tài xế: Đón chuyến bay công tác chuyển sang ngày 31/11 lúc 14h nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_flight["uid"],
            changed_fields={},
            kept_fields=[],
        )
    )

    return cases


def save_v14_dataset(path: Path = Path("benchmarks/dataset_v14_service_booking.json")) -> Path:
    cases = build_v14_service_booking_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v14_dataset()
    print(f"Saved {len(build_v14_service_booking_cases())} v14_service_booking cases to {p}")
