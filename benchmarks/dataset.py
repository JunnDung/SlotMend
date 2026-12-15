"""60 synthetic Vietnamese multi-turn benchmark dialogues split strictly by scenario family (30 dev / 30 eval)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from slotmend.contracts import CalendarEvent, EventStatus


def _ev(
    uid: str,
    summary: str,
    start_at: str,
    end_at: str,
    location: str = "",
    *,
    tz: str = "Asia/Ho_Chi_Minh",
    is_recurring: bool = False,
    rrule: str | None = None,
    has_explicit_timezone: bool = True,
    status: EventStatus = EventStatus.CONFIRMED,
    relative_reminder_minutes: int | None = None,
) -> dict[str, Any]:
    return CalendarEvent(
        id=f"id-{uid}",
        uid=uid,
        summary=summary,
        start_at=start_at,
        end_at=end_at,
        timezone=tz,
        location=location,
        status=status,
        is_recurring=is_recurring,
        rrule=rrule,
        has_explicit_timezone=has_explicit_timezone,
        relative_reminder_minutes=relative_reminder_minutes,
    ).model_dump()


def _case(
    case_id: str,
    split: str,
    family_id: str,
    category: str,
    events: list[dict[str, Any]],
    chat_text: str,
    *,
    reference_date: str | None = "2026-12-15",
    timezone: str | None = "Asia/Ho_Chi_Minh",
    outcome: str,
    target_uid: str | None,
    changed_fields: dict[str, Any] | None = None,
    kept_fields: list[str] | None = None,
) -> dict[str, Any]:
    should_ask = outcome == "NEEDS_CLARIFICATION"
    return {
        "id": case_id,
        "split": split,
        "family_id": family_id,
        "category": category,
        "calendar_events": events,
        "chat_text": chat_text,
        "reference_date": reference_date,
        "timezone": timezone,
        "expected": {
            "outcome": outcome,
            "target_uid": target_uid,
            "changed_fields": changed_fields or {},
            "kept_fields": kept_fields or [],
            "should_ask": should_ask,
            "sufficient_info": not should_ask,
        },
    }


def build_benchmark_cases() -> list[dict[str, Any]]:
    """Build 60 synthetic dialogues: 30 dev (10 families) + 30 eval (10 disjoint families)."""
    cases: list[dict[str, Any]] = []

    # =========================================================================
    # DEV SPLIT (30 dialogues across 10 disjoint families: dev_fam_01..dev_fam_10)
    # =========================================================================
    dev_distractor_a = _ev(
        "dev-dist-01@slotmend.local",
        "Họp ngân sách quý",
        "2026-12-16T10:00:00+07:00",
        "2026-12-16T11:00:00+07:00",
        "Phòng 501",
    )
    dev_distractor_b = _ev(
        "dev-dist-02@slotmend.local",
        "Đi siêu thị cuối tuần",
        "2026-12-20T09:00:00+07:00",
        "2026-12-20T10:30:00+07:00",
        "Trung tâm thương mại Đông",
    )

    # dev_fam_01: Ăn tối nhóm thiết kế
    f1_ev = _ev(
        "dev-f01-dinner@slotmend.local",
        "Ăn tối nhóm thiết kế",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Gió Bắc",
    )
    cases.append(
        _case(
            "dev_01", "dev", "dev_fam_01", "keep_time_change_location",
            [f1_ev, dev_distractor_a],
            "An: Tối t6 ăn tối nhóm thiết kế giữ 19h nhé, đổi sang Quán Nắng Mai nha.",
            outcome="PROPOSE_UPDATE", target_uid=f1_ev["uid"],
            changed_fields={"location": "Quán Nắng Mai"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "dev_02", "dev", "dev_fam_01", "confirmed_over_tentative",
            [f1_ev, dev_distractor_a],
            "An: Ăn tối nhóm thiết kế hay là dời sang 20:00 được không?\n"
            "Bình: 20h trễ quá, giữ 19h đi nhưng đổi sang Quán Lá Xanh nhé.\n"
            "An: Ok chốt giữ 19h, sang Quán Lá Xanh nha.",
            outcome="PROPOSE_UPDATE", target_uid=f1_ev["uid"],
            changed_fields={"location": "Quán Lá Xanh"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "dev_03", "dev", "dev_fam_01", "location_and_reminder",
            [f1_ev, dev_distractor_a],
            "Bình: Ăn tối nhóm thiết kế chốt đổi sang Quán Bến Sông nhé, nhớ rời nhà trước 30 phút.",
            outcome="PROPOSE_UPDATE", target_uid=f1_ev["uid"],
            changed_fields={"location": "Quán Bến Sông", "relative_reminder_minutes": 30},
            kept_fields=["start_at"],
        )
    )

    # dev_fam_02: Họp rà soát lộ trình
    f2_ev = _ev(
        "dev-f02-roadmap@slotmend.local",
        "Họp rà soát lộ trình",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 2B",
    )
    cases.append(
        _case(
            "dev_04", "dev", "dev_fam_02", "reschedule_weekday",
            [f2_ev, dev_distractor_b],
            "Chi: Họp rà soát lộ trình chốt dời từ t5 sang t6 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=f2_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "dev_05", "dev", "dev_fam_02", "reschedule_explicit_date",
            [f2_ev, dev_distractor_b],
            "Chi: Buổi Họp rà soát lộ trình chuyển sang ngày 22/12 nhé mọi người.",
            outcome="PROPOSE_UPDATE", target_uid=f2_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-22T14:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "dev_06", "dev", "dev_fam_02", "tentative_question",
            [f2_ev, dev_distractor_b],
            "Dũng: Họp rà soát lộ trình dời sang thứ Sáu được ko mọi người?",
            outcome="NEEDS_CLARIFICATION", target_uid=f2_ev["uid"],
        )
    )

    # dev_fam_03: Cà phê trao đổi dự án
    f3_ev = _ev(
        "dev-f03-coffee@slotmend.local",
        "Cà phê trao đổi dự án",
        "2026-12-19T09:30:00+07:00",
        "2026-12-19T10:30:00+07:00",
        "Tiệm Hạt Rang",
    )
    cases.append(
        _case(
            "dev_07", "dev", "dev_fam_03", "cancel_confirmed",
            [f3_ev, dev_distractor_a],
            "Giang: Cà phê trao đổi dự án sáng t7 bận việc nhà rồi, hủy nhé.\nHuy: Ok chốt hủy nha.",
            outcome="PROPOSE_CANCEL", target_uid=f3_ev["uid"],
            changed_fields={"status": "CANCELLED"},
        )
    )
    cases.append(
        _case(
            "dev_08", "dev", "dev_fam_03", "negated_cancel",
            [f3_ev, dev_distractor_a],
            "Giang: Cà phê trao đổi dự án không hủy nữa đâu, vẫn gặp bình thường nhé.",
            outcome="NO_CHANGE", target_uid=f3_ev["uid"],
        )
    )
    cases.append(
        _case(
            "dev_09", "dev", "dev_fam_03", "ambiguous_12h_time",
            [f3_ev, dev_distractor_a],
            "Huy: Cà phê trao đổi dự án chốt dời sang 7 giờ nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=f3_ev["uid"],
        )
    )

    # dev_fam_04: Tập cầu lông cuối tuần
    f4_ev = _ev(
        "dev-f04-badminton@slotmend.local",
        "Tập cầu lông cuối tuần",
        "2026-12-19T17:00:00+07:00",
        "2026-12-19T18:30:00+07:00",
        "Sân Thể Thao Bắc",
    )
    cases.append(
        _case(
            "dev_10", "dev", "dev_fam_04", "reschedule_time",
            [f4_ev, dev_distractor_a],
            "Khánh: Tập cầu lông cuối tuần chốt lùi sang 18h30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=f4_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T18:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "dev_11", "dev", "dev_fam_04", "unresolved_conflict",
            [f4_ev, dev_distractor_a],
            "Khánh: Tập cầu lông cuối tuần hay là đổi sang 18:00 được ko?\n"
            "Linh: Hay là 16:00 cho mát hơn nhỉ?",
            outcome="NEEDS_CLARIFICATION", target_uid=f4_ev["uid"],
        )
    )
    cases.append(
        _case(
            "dev_12", "dev", "dev_fam_04", "repasted_no_change",
            [f4_ev, dev_distractor_a],
            "Khánh: Tập cầu lông cuối tuần chốt 17h ở Sân Thể Thao Bắc nhé.",
            outcome="NO_CHANGE", target_uid=f4_ev["uid"],
        )
    )

    # dev_fam_05: Họp đồng bộ sáng (duplicate summaries)
    f5_a = _ev(
        "dev-f05-sync-a@slotmend.local",
        "Họp đồng bộ sáng",
        "2026-12-17T09:00:00+07:00",
        "2026-12-17T09:45:00+07:00",
        "Phòng Bắc",
    )
    f5_b = _ev(
        "dev-f05-sync-b@slotmend.local",
        "Họp đồng bộ sáng",
        "2026-12-18T09:00:00+07:00",
        "2026-12-18T09:45:00+07:00",
        "Phòng Nam",
    )
    cases.append(
        _case(
            "dev_13", "dev", "dev_fam_05", "duplicate_ambiguous",
            [f5_a, f5_b],
            "Mai: Họp đồng bộ sáng chốt lùi sang 10:00 nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )
    cases.append(
        _case(
            "dev_14", "dev", "dev_fam_05", "duplicate_disambiguated_by_location",
            [f5_a, f5_b],
            "Mai: Họp đồng bộ sáng ở Phòng Bắc chốt lùi sang 10:00 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=f5_a["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T10:00"},
        )
    )
    cases.append(
        _case(
            "dev_15", "dev", "dev_fam_05", "duplicate_disambiguated_by_weekday",
            [f5_a, f5_b],
            "Mai: Buổi Họp đồng bộ sáng t6 chốt dời sang 10:30 nha.",
            outcome="PROPOSE_UPDATE", target_uid=f5_b["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T10:30"},
        )
    )

    # dev_fam_06: Học tiếng Anh giao tiếp
    f6_ev = _ev(
        "dev-f06-english@slotmend.local",
        "Học tiếng Anh giao tiếp",
        "2026-12-18T18:30:00+07:00",
        "2026-12-18T20:00:00+07:00",
        "Trung tâm Tri Thức",
    )
    cases.append(
        _case(
            "dev_16", "dev", "dev_fam_06", "abbrev_7r_evening",
            [f6_ev, dev_distractor_a],
            "Nga: Lớp Học tiếng Anh giao tiếp chốt dời sang 7r tối nhé.",
            outcome="PROPOSE_UPDATE", target_uid=f6_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"},
        )
    )
    cases.append(
        _case(
            "dev_17", "dev", "dev_fam_06", "next_week_weekday",
            [f6_ev, dev_distractor_a],
            "Nga: Học tiếng Anh giao tiếp chốt dời sang t7 tuần sau nha.",
            outcome="PROPOSE_UPDATE", target_uid=f6_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-26T18:30"},
        )
    )
    cases.append(
        _case(
            "dev_18", "dev", "dev_fam_06", "missing_reference_date",
            [f6_ev, dev_distractor_a],
            "Nga: Học tiếng Anh giao tiếp chốt dời sang thứ Bảy nhé.",
            reference_date=None,
            outcome="NEEDS_CLARIFICATION", target_uid=f6_ev["uid"],
        )
    )

    # dev_fam_07: Điểm tin đầu tuần (recurring)
    f7_ev = _ev(
        "dev-f07-recurring@slotmend.local",
        "Điểm tin đầu tuần",
        "2026-12-16T08:30:00+07:00",
        "2026-12-16T09:00:00+07:00",
        "Sảnh A",
        is_recurring=True,
        rrule="FREQ=WEEKLY;BYDAY=MO,WE",
    )
    cases.append(
        _case(
            "dev_19", "dev", "dev_fam_07", "recurring_time_blocked",
            [f7_ev, dev_distractor_b],
            "Phong: Điểm tin đầu tuần chốt dời sang 09:00 nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=f7_ev["uid"],
        )
    )
    cases.append(
        _case(
            "dev_20", "dev", "dev_fam_07", "recurring_cancel_blocked",
            [f7_ev, dev_distractor_b],
            "Phong: Điểm tin đầu tuần chốt hủy nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=f7_ev["uid"],
        )
    )
    cases.append(
        _case(
            "dev_21", "dev", "dev_fam_07", "recurring_location_blocked",
            [f7_ev, dev_distractor_b],
            "Phong: Điểm tin đầu tuần chốt đổi sang Phòng 102 nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=f7_ev["uid"],
        )
    )

    # dev_fam_08: Khám mắt định kỳ (floating TZ)
    f8_ev = _ev(
        "dev-f08-eye@slotmend.local",
        "Khám mắt định kỳ",
        "2026-12-21T09:00:00+07:00",
        "2026-12-21T10:00:00+07:00",
        "Phòng khám Ánh Sáng",
        has_explicit_timezone=False,
    )
    cases.append(
        _case(
            "dev_22", "dev", "dev_fam_08", "missing_timezone",
            [f8_ev, dev_distractor_a],
            "Quân: Khám mắt định kỳ chốt đổi sang 10:30 nhé.",
            timezone=None,
            outcome="NEEDS_CLARIFICATION", target_uid=f8_ev["uid"],
        )
    )
    cases.append(
        _case(
            "dev_23", "dev", "dev_fam_08", "explicit_timezone_resolves",
            [f8_ev, dev_distractor_a],
            "Quân: Khám mắt định kỳ chốt đổi sang 10:30 nhé.",
            timezone="Asia/Ho_Chi_Minh",
            outcome="PROPOSE_UPDATE", target_uid=f8_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-21T10:30"},
        )
    )
    cases.append(
        _case(
            "dev_24", "dev", "dev_fam_08", "explicit_no_change",
            [f8_ev, dev_distractor_a],
            "Quân: Khám mắt định kỳ giữ nguyên lịch cũ nhé, không đổi gì.",
            timezone="Asia/Ho_Chi_Minh",
            outcome="NO_CHANGE", target_uid=f8_ev["uid"],
        )
    )

    # dev_fam_09: Họp bàn giao tài liệu
    f9_ev = _ev(
        "dev-f09-handover@slotmend.local",
        "Họp bàn giao tài liệu",
        "2026-12-17T13:30:00+07:00",
        "2026-12-17T14:30:00+07:00",
        "Phòng 4C",
    )
    cases.append(
        _case(
            "dev_25", "dev", "dev_fam_09", "change_date_and_time",
            [f9_ev, dev_distractor_b],
            "Sơn: Họp bàn giao tài liệu chốt dời sang t6 lúc 15h30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=f9_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:30"},
        )
    )
    cases.append(
        _case(
            "dev_26", "dev", "dev_fam_09", "multi_turn_standalone_confirm",
            [f9_ev, dev_distractor_b],
            "Sơn: Họp bàn giao tài liệu hay là chuyển sang Phòng 4D được không?\n"
            "Trang: Ok chốt nha",
            outcome="PROPOSE_UPDATE", target_uid=f9_ev["uid"],
            changed_fields={"location": "Phòng 4D"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "dev_27", "dev", "dev_fam_09", "no_matching_event_never_creates",
            [f9_ev, dev_distractor_b],
            "Trang: Tối thứ Sáu đi xem phim ở Rạp Trăng Tròn lúc 20:00 nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )

    # dev_fam_10: Ăn trưa đồng nghiệp
    f10_ev = _ev(
        "dev-f10-lunch@slotmend.local",
        "Ăn trưa đồng nghiệp",
        "2026-12-17T12:00:00+07:00",
        "2026-12-17T13:00:00+07:00",
        "Quán Bún Đậu Phố",
    )
    cases.append(
        _case(
            "dev_28", "dev", "dev_fam_10", "keep_location_change_time",
            [f10_ev, dev_distractor_a],
            "Vy: Ăn trưa đồng nghiệp không đổi quán đâu, chốt dời sang 12h30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=f10_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T12:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "dev_29", "dev", "dev_fam_10", "casual_location_change",
            [f10_ev, dev_distractor_a],
            "Vy: Ăn trưa đồng nghiệp chốt qua Quán Cơm Nhà nha.",
            outcome="PROPOSE_UPDATE", target_uid=f10_ev["uid"],
            changed_fields={"location": "Quán Cơm Nhà"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "dev_30", "dev", "dev_fam_10", "location_conflict_unconfirmed",
            [f10_ev, dev_distractor_a],
            "Vy: Ăn trưa đồng nghiệp hay là qua Quán Cơm Nhà?\n"
            "Tuấn: Hay là qua Quán Phở Bắc nhỉ?",
            outcome="NEEDS_CLARIFICATION", target_uid=f10_ev["uid"],
        )
    )

    # =========================================================================
    # EVAL SPLIT (30 dialogues across 10 COMPLETELY DISJOINT families: eval_fam_01..eval_fam_10)
    # =========================================================================
    eval_dist_a = _ev(
        "eval-dist-01@slotmend.local",
        "Nộp hồ sơ thuế",
        "2026-12-16T15:00:00+07:00",
        "2026-12-16T16:00:00+07:00",
        "Chi cục hành chính",
    )
    eval_dist_b = _ev(
        "eval-dist-02@slotmend.local",
        "Lấy đồ giặt ủi",
        "2026-12-20T17:00:00+07:00",
        "2026-12-20T17:30:00+07:00",
        "Tiệm Sạch Thơm",
    )

    # eval_fam_01: Tiệc sinh nhật nhóm vận hành
    e1_ev = _ev(
        "eval-f01-party@slotmend.local",
        "Tiệc sinh nhật nhóm vận hành",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:30:00+07:00",
        "Nhà hàng Hương Biển",
    )
    cases.append(
        _case(
            "eval_01", "eval", "eval_fam_01", "confirmed_over_tentative",
            [e1_ev, eval_dist_a],
            "Hải: Tiệc sinh nhật nhóm vận hành t6 hay là dời qua 20:30 được không?\n"
            "Yến: 20h30 muộn quá, giữ 19h đi nhưng đổi sang Quán Mây Trắng nhé.\n"
            "Hải: Nhất trí giữ 19h, đổi sang Quán Mây Trắng nha.",
            outcome="PROPOSE_UPDATE", target_uid=e1_ev["uid"],
            changed_fields={"location": "Quán Mây Trắng"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "eval_02", "eval", "eval_fam_01", "relative_reminder_only",
            [e1_ev, eval_dist_a],
            "Yến: Tiệc sinh nhật nhóm vận hành chốt nhắc rời nhà trước 45 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e1_ev["uid"],
            changed_fields={"relative_reminder_minutes": 45}, kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "eval_03", "eval", "eval_fam_01", "repasted_no_change",
            [e1_ev, eval_dist_a],
            "Hải: Tiệc sinh nhật nhóm vận hành giữ 19h ở Nhà hàng Hương Biển nha.",
            outcome="NO_CHANGE", target_uid=e1_ev["uid"],
        )
    )

    # eval_fam_02: Họp nghiệm thu sản phẩm
    e2_ev = _ev(
        "eval-f02-accept@slotmend.local",
        "Họp nghiệm thu sản phẩm",
        "2026-12-16T14:30:00+07:00",
        "2026-12-16T16:00:00+07:00",
        "Phòng Hội Thảo 1",
    )
    cases.append(
        _case(
            "eval_04", "eval", "eval_fam_02", "reschedule_weekday",
            [e2_ev, eval_dist_b],
            "Khoa: Họp nghiệm thu sản phẩm chốt dời từ t4 sang t6 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e2_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "eval_05", "eval", "eval_fam_02", "reschedule_explicit_date",
            [e2_ev, eval_dist_b],
            "Khoa: Họp nghiệm thu sản phẩm chuyển sang ngày 24/12 nha.",
            outcome="PROPOSE_UPDATE", target_uid=e2_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-24T14:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "eval_06", "eval", "eval_fam_02", "tentative_poll",
            [e2_ev, eval_dist_b],
            "Đức: Họp nghiệm thu sản phẩm hay là dời sang 16:00 được không mọi người?",
            outcome="NEEDS_CLARIFICATION", target_uid=e2_ev["uid"],
        )
    )

    # eval_fam_03: Gặp đối tác phân phối
    e3_ev = _ev(
        "eval-f03-partner@slotmend.local",
        "Gặp đối tác phân phối",
        "2026-12-18T10:00:00+07:00",
        "2026-12-18T11:30:00+07:00",
        "Tòa nhà Hòa Bình",
    )
    cases.append(
        _case(
            "eval_07", "eval", "eval_fam_03", "cancel_confirmed",
            [e3_ev, eval_dist_a],
            "Cường: Gặp đối tác phân phối bên kia hoãn rồi, chốt hủy lịch này nhé.",
            outcome="PROPOSE_CANCEL", target_uid=e3_ev["uid"],
            changed_fields={"status": "CANCELLED"},
        )
    )
    cases.append(
        _case(
            "eval_08", "eval", "eval_fam_03", "negated_cancel",
            [e3_ev, eval_dist_a],
            "Cường: Gặp đối tác phân phối đừng hủy nhé, vẫn họp bình thường.",
            outcome="NO_CHANGE", target_uid=e3_ev["uid"],
        )
    )
    cases.append(
        _case(
            "eval_09", "eval", "eval_fam_03", "ambiguous_12h_time",
            [e3_ev, eval_dist_a],
            "Cường: Gặp đối tác phân phối chốt dời sang 8 giờ nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e3_ev["uid"],
        )
    )

    # eval_fam_04: Chạy bộ công viên
    e4_ev = _ev(
        "eval-f04-jogging@slotmend.local",
        "Chạy bộ công viên",
        "2026-12-19T06:00:00+07:00",
        "2026-12-19T07:00:00+07:00",
        "Công viên Thống Nhất",
    )
    cases.append(
        _case(
            "eval_10", "eval", "eval_fam_04", "reschedule_time",
            [e4_ev, eval_dist_b],
            "Thảo: Chạy bộ công viên sáng t7 chốt lùi sang 06:30 nha.",
            outcome="PROPOSE_UPDATE", target_uid=e4_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T06:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "eval_11", "eval", "eval_fam_04", "unresolved_conflict",
            [e4_ev, eval_dist_b],
            "Thảo: Chạy bộ công viên hay là 06:30 được ko?\n"
            "Vũ: Hay là 07:00 sáng nhỉ?",
            outcome="NEEDS_CLARIFICATION", target_uid=e4_ev["uid"],
        )
    )
    cases.append(
        _case(
            "eval_12", "eval", "eval_fam_04", "abbrev_cn",
            [e4_ev, eval_dist_b],
            "Vũ: Chạy bộ công viên chốt dời sang cn nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e4_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T06:00"},
        )
    )

    # eval_fam_05: Trao đổi kỹ thuật (duplicate summaries)
    e5_a = _ev(
        "eval-f05-tech-a@slotmend.local",
        "Trao đổi kỹ thuật",
        "2026-12-17T15:00:00+07:00",
        "2026-12-17T16:00:00+07:00",
        "Phòng Lab 1",
    )
    e5_b = _ev(
        "eval-f05-tech-b@slotmend.local",
        "Trao đổi kỹ thuật",
        "2026-12-18T15:00:00+07:00",
        "2026-12-18T16:00:00+07:00",
        "Phòng Lab 2",
    )
    cases.append(
        _case(
            "eval_13", "eval", "eval_fam_05", "duplicate_ambiguous",
            [e5_a, e5_b],
            "Hoàng: Trao đổi kỹ thuật chốt lùi sang 16:30 nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )
    cases.append(
        _case(
            "eval_14", "eval", "eval_fam_05", "duplicate_disambiguated_by_room",
            [e5_a, e5_b],
            "Hoàng: Trao đổi kỹ thuật tại Phòng Lab 2 chốt lùi sang 16:30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e5_b["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:30"},
        )
    )
    cases.append(
        _case(
            "eval_15", "eval", "eval_fam_05", "duplicate_disambiguated_by_weekday",
            [e5_a, e5_b],
            "Hoàng: Buổi Trao đổi kỹ thuật t5 chốt dời sang 16:00 nha.",
            outcome="PROPOSE_UPDATE", target_uid=e5_a["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T16:00"},
        )
    )

    # eval_fam_06: Lớp nấu ăn cuối tuần
    e6_ev = _ev(
        "eval-f06-cooking@slotmend.local",
        "Lớp nấu ăn cuối tuần",
        "2026-12-19T15:00:00+07:00",
        "2026-12-19T17:00:00+07:00",
        "Bếp Mộc",
    )
    cases.append(
        _case(
            "eval_16", "eval", "eval_fam_06", "afternoon_period_time",
            [e6_ev, eval_dist_a],
            "Nhi: Lớp nấu ăn cuối tuần chốt đẩy lên 2h chiều nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e6_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T14:00"},
        )
    )
    cases.append(
        _case(
            "eval_17", "eval", "eval_fam_06", "relative_day_mot",
            [e6_ev, eval_dist_a],
            "Nhi: Lớp nấu ăn cuối tuần chốt dời sang ngày mốt nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e6_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:00"},
        )
    )
    cases.append(
        _case(
            "eval_18", "eval", "eval_fam_06", "missing_reference_date",
            [e6_ev, eval_dist_a],
            "Nhi: Lớp nấu ăn cuối tuần chốt dời sang ngày mai nhé.",
            reference_date=None,
            outcome="NEEDS_CLARIFICATION", target_uid=e6_ev["uid"],
        )
    )

    # eval_fam_07: Báo cáo định kỳ (recurring)
    e7_ev = _ev(
        "eval-f07-recurring@slotmend.local",
        "Báo cáo định kỳ",
        "2026-12-16T09:00:00+07:00",
        "2026-12-16T09:45:00+07:00",
        "Phòng Họp Chung",
        is_recurring=True,
        rrule="FREQ=WEEKLY;BYDAY=WE",
    )
    cases.append(
        _case(
            "eval_19", "eval", "eval_fam_07", "recurring_time_blocked",
            [e7_ev, eval_dist_b],
            "Kiên: Báo cáo định kỳ chốt đổi sang 10:00 nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e7_ev["uid"],
        )
    )
    cases.append(
        _case(
            "eval_20", "eval", "eval_fam_07", "recurring_room_blocked",
            [e7_ev, eval_dist_b],
            "Kiên: Báo cáo định kỳ chốt đổi sang Phòng 205 nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=e7_ev["uid"],
        )
    )
    cases.append(
        _case(
            "eval_21", "eval", "eval_fam_07", "recurring_cancel_blocked",
            [e7_ev, eval_dist_b],
            "Kiên: Báo cáo định kỳ tuần này hủy nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e7_ev["uid"],
        )
    )

    # eval_fam_08: Bảo dưỡng xe máy (floating TZ)
    e8_ev = _ev(
        "eval-f08-service@slotmend.local",
        "Bảo dưỡng xe máy",
        "2026-12-21T08:00:00+07:00",
        "2026-12-21T09:30:00+07:00",
        "Trạm Kỹ Thuật Đông",
        has_explicit_timezone=False,
    )
    cases.append(
        _case(
            "eval_22", "eval", "eval_fam_08", "missing_timezone",
            [e8_ev, eval_dist_a],
            "Long: Bảo dưỡng xe máy chốt dời sang 09:30 nhé.",
            timezone=None,
            outcome="NEEDS_CLARIFICATION", target_uid=e8_ev["uid"],
        )
    )
    cases.append(
        _case(
            "eval_23", "eval", "eval_fam_08", "explicit_timezone_resolves",
            [e8_ev, eval_dist_a],
            "Long: Bảo dưỡng xe máy chốt dời sang 09:30 nhé.",
            timezone="Asia/Ho_Chi_Minh",
            outcome="PROPOSE_UPDATE", target_uid=e8_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-21T09:30"},
        )
    )
    cases.append(
        _case(
            "eval_24", "eval", "eval_fam_08", "global_no_change",
            [e8_ev, eval_dist_a],
            "Long: Bảo dưỡng xe máy không đổi gì nữa, giữ nguyên lịch nha.",
            timezone="Asia/Ho_Chi_Minh",
            outcome="NO_CHANGE", target_uid=e8_ev["uid"],
        )
    )

    # eval_fam_09: Họp tổng kết tháng
    e9_ev = _ev(
        "eval-f09-monthly@slotmend.local",
        "Họp tổng kết tháng",
        "2026-12-18T16:00:00+07:00",
        "2026-12-18T17:30:00+07:00",
        "Hội trường B",
    )
    cases.append(
        _case(
            "eval_25", "eval", "eval_fam_09", "change_date_and_time",
            [e9_ev, eval_dist_b],
            "Oanh: Họp tổng kết tháng chốt dời sang t7 lúc 10h sáng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e9_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T10:00"},
        )
    )
    cases.append(
        _case(
            "eval_26", "eval", "eval_fam_09", "multi_turn_standalone_confirm",
            [e9_ev, eval_dist_b],
            "Oanh: Họp tổng kết tháng hay là đổi sang Phòng 301 được không?\n"
            "Phúc: Đồng ý nhé",
            outcome="PROPOSE_UPDATE", target_uid=e9_ev["uid"],
            changed_fields={"location": "Phòng 301"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "eval_27", "eval", "eval_fam_09", "unknown_event_never_creates",
            [e9_ev, eval_dist_b],
            "Phúc: Sáng Chủ Nhật đi dã ngoại hồ nước lúc 08:00 nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=None,
        )
    )

    # eval_fam_10: Trà chiều câu lạc bộ
    e10_ev = _ev(
        "eval-f10-tea@slotmend.local",
        "Trà chiều câu lạc bộ",
        "2026-12-19T15:30:00+07:00",
        "2026-12-19T17:00:00+07:00",
        "Tiệm Trà Sen",
    )
    cases.append(
        _case(
            "eval_28", "eval", "eval_fam_10", "keep_time_change_location",
            [e10_ev, eval_dist_a],
            "Quỳnh: Trà chiều câu lạc bộ giữ 15h30 nhé, đổi sang Quán Góc Phố nha.",
            outcome="PROPOSE_UPDATE", target_uid=e10_ev["uid"],
            changed_fields={"location": "Quán Góc Phố"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "eval_29", "eval", "eval_fam_10", "keep_location_change_time",
            [e10_ev, eval_dist_a],
            "Quỳnh: Trà chiều câu lạc bộ vẫn giữ quán cũ, chốt lùi sang 16h30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e10_ev["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T16:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "eval_30", "eval", "eval_fam_10", "conflicting_locations_unconfirmed",
            [e10_ev, eval_dist_a],
            "Quỳnh: Trà chiều câu lạc bộ đổi sang Quán Góc Phố.\n"
            "Trung: Qua Quán Lá Mùa Thu đi.",
            outcome="NEEDS_CLARIFICATION", target_uid=e10_ev["uid"],
        )
    )

    return cases


def save_dataset_json(path: Path | None = None) -> Path:
    out_path = path or (Path(__file__).parent / "dataset.json")
    cases = build_benchmark_cases()
    out_path.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = save_dataset_json()
    print(f"Wrote {len(build_benchmark_cases())} cases to {p}")
