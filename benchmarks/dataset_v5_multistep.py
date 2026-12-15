"""24 hard Vietnamese multi-step, scoped-negation, conditional, and counter-proposal dialogues (v5_multistep)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev


def build_v5_multistep_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist = _ev(
        "v5-dist@slotmend.local",
        "Khám nha khoa định kỳ",
        "2026-12-18T16:00:00+07:00",
        "2026-12-18T17:00:00+07:00",
        "Phòng Khám An Bình",
    )

    # Family 1: Multi-step chained time & date shifts
    e_design = _ev(
        "v5-design@slotmend.local",
        "Họp thiết kế sản phẩm",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Phòng Sáng Tạo 2B",
    )
    cases.append(
        _case(
            "v5_01", "v5_multistep", "v5_fam_01", "chained_two_step_time_shift",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm đổi sang 15h nhé.\n"
            "Lan: Thôi 15h phòng kín rồi, chốt dời sang 16h30 đi.\n"
            "Minh: Ok chốt 16h30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v5_02", "v5_multistep", "v5_fam_01", "chained_cumulative_relative_shift",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm lùi lại 30 phút nhé.\n"
            "Minh: Ấy mình vẫn kẹt xe, chốt lùi thêm 30 phút nữa nha.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v5_03", "v5_multistep", "v5_fam_01", "three_step_date_bounce",
            [e_design, dist],
            "Lan: Họp thiết kế sản phẩm định dời thứ Bảy, mà thứ Bảy nhiều người bận, chốt về Chủ Nhật 10h sáng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-20T10:00"}, kept_fields=["location"],
        )
    )

    # Family 2: Scoped negation (don't cancel / don't change one field, DO change another)
    e_dinner = _ev(
        "v5-dinner@slotmend.local",
        "Ăn tối nhóm dự án",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Xưa",
    )
    cases.append(
        _case(
            "v5_04", "v5_multistep", "v5_fam_02", "scoped_dont_cancel_only_shift_time",
            [e_dinner, dist],
            "Huy: Đừng hủy buổi Ăn tối nhóm dự án nhé, chỉ dời sang 20h00 thôi.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v5_05", "v5_multistep", "v5_fam_02", "scoped_no_time_change_only_venue",
            [e_dinner, dist],
            "Huy: Không đổi giờ buổi Ăn tối nhóm dự án đâu nha, vẫn 19h, chỉ đổi sang Quán Gió Mới thôi.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Gió Mới"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v5_06", "v5_multistep", "v5_fam_02", "scoped_no_venue_change_only_time",
            [e_dinner, dist],
            "Huy: Không đổi quán đâu, giữ nguyên Quán Lẩu Xưa, nhưng chốt dời Ăn tối nhóm dự án sang 20h30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:30"}, kept_fields=["location"],
        )
    )

    # Family 3: Conditional / Hypothetical ("nếu ... thì mới ...") -> MUST ask, never mutate!
    e_run = _ev(
        "v5-run@slotmend.local",
        "Chạy bộ công viên",
        "2026-12-19T06:30:00+07:00",
        "2026-12-19T07:30:00+07:00",
        "Công Viên Thống Nhất",
    )
    e_wrap = _ev(
        "v5-wrap@slotmend.local",
        "Họp tổng kết quý",
        "2026-12-18T15:30:00+07:00",
        "2026-12-18T16:30:00+07:00",
        "Phòng Hội Nghị A",
    )
    cases.append(
        _case(
            "v5_07", "v5_multistep", "v5_fam_03", "conditional_rain_venue",
            [e_run, dist],
            "An: Nếu trời mưa thì mới đổi buổi Chạy bộ công viên sang Phòng Gym Trung Tâm nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_run["uid"],
        )
    )
    cases.append(
        _case(
            "v5_08", "v5_multistep", "v5_fam_03", "conditional_boss_late_time",
            [e_wrap, dist],
            "Minh: Nếu sếp về trễ thì dời Họp tổng kết quý sang 17h00, để mai báo lại.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_wrap["uid"],
        )
    )
    cases.append(
        _case(
            "v5_09", "v5_multistep", "v5_fam_03", "conditional_traffic_relative_shift",
            [e_wrap, dist],
            "Minh: Lỡ kẹt xe thì lùi Họp tổng kết quý lại 15 phút nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_wrap["uid"],
        )
    )

    # Family 4: Partial revert back to original value -> NO_CHANGE!
    cases.append(
        _case(
            "v5_10", "v5_multistep", "v5_fam_04", "revert_venue_back_to_original",
            [e_dinner, dist],
            "Lan: Lúc nãy định đổi Ăn tối nhóm dự án sang Quán Biển Xanh, nhưng thôi quay lại Quán Lẩu Xưa như cũ nhé.",
            outcome="NO_CHANGE", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v5_11", "v5_multistep", "v5_fam_04", "revert_time_back_to_original",
            [e_design, dist],
            "Lan: Lúc nãy định dời Họp thiết kế sản phẩm sang 16h, giờ hết kẹt rồi chốt giữ nguyên 14h như lịch cũ nhé.",
            outcome="NO_CHANGE", target_uid=e_design["uid"],
        )
    )
    cases.append(
        _case(
            "v5_12", "v5_multistep", "v5_fam_04", "revert_cancel_back_to_keep",
            [e_design, dist],
            "Lan: Hôm qua định hủy Họp thiết kế sản phẩm nhưng giờ làm tiếp, không hủy nữa nhé, vẫn y cũ.",
            outcome="NO_CHANGE", target_uid=e_design["uid"],
        )
    )

    # Family 5: Unresolved counter-proposal / conflicting confirmed times
    cases.append(
        _case(
            "v5_13", "v5_multistep", "v5_fam_05", "counter_proposal_after_confirm_unresolved",
            [e_dinner, dist],
            "Minh: Chốt dời Ăn tối nhóm dự án sang 20h00 nhé.\n"
            "Lan: Khoan, 20h00 mình bận rồi, hay 19h30 được không?",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v5_14", "v5_multistep", "v5_fam_05", "venue_rejected_with_two_options_unresolved",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm dự án đổi sang Quán Biển Đỏ nhé.\n"
            "Lan: Quán Biển Đỏ đóng cửa rồi, đổi sang Quán Cây Xanh hay Quán Sông Trăng nhỉ?",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v5_15", "v5_multistep", "v5_fam_05", "two_speakers_conflicting_times_unresolved",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm dự án chốt đổi sang 19h30 nhé.\n"
            "Huy: Không, chốt 20h30 nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )

    # Family 6: Multi-field compound updates (day + time + duration + venue / online + reminder)
    cases.append(
        _case(
            "v5_16", "v5_multistep", "v5_fam_06", "compound_day_time_duration_venue",
            [e_design, dist],
            "Minh: Chốt dời Họp thiết kế sản phẩm sang thứ Bảy 10h00 sáng, kéo dài thành 2 tiếng, đổi sang Phòng Hội Thảo B nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-19T10:00",
                "end_at_prefix": "2026-12-19T12:00",
                "location": "Phòng Hội Thảo B",
            },
        )
    )
    cases.append(
        _case(
            "v5_17", "v5_multistep", "v5_fam_06", "keep_time_switch_zoom_and_reminder",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm giữ nguyên 14h thứ Sáu, chuyển sang họp online Zoom và nhắc trước 15 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"location": "Zoom", "relative_reminder_minutes": 15},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v5_18", "v5_multistep", "v5_fam_06", "earlier_45m_and_reminder",
            [e_run, dist],
            "An: Buổi Chạy bộ công viên chốt đẩy sớm hơn 45 phút nhé, nhắc chuẩn bị trước 20 phút.",
            outcome="PROPOSE_UPDATE", target_uid=e_run["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T05:45", "relative_reminder_minutes": 20},
            kept_fields=["location"],
        )
    )

    # Family 7: Cancel polarity flip across turns
    cases.append(
        _case(
            "v5_19", "v5_multistep", "v5_fam_07", "negated_cancel_then_confirmed_cancel",
            [e_wrap, dist],
            "Minh: Họp tổng kết quý tuần này không hủy đâu nha.\n"
            "Lan: Vừa có thông báo gấp từ ban giám đốc, chốt hủy buổi Họp tổng kết quý luôn nhé.",
            outcome="PROPOSE_CANCEL", target_uid=e_wrap["uid"],
            changed_fields={"status": "CANCELLED"},
        )
    )
    cases.append(
        _case(
            "v5_20", "v5_multistep", "v5_fam_07", "tentative_cancel_then_confirmed_keep",
            [e_wrap, dist],
            "Minh: Chắc hủy buổi Họp tổng kết quý quá.\n"
            "Lan: Đừng hủy, chốt vẫn họp bình thường như cũ nhé.",
            outcome="NO_CHANGE", target_uid=e_wrap["uid"],
        )
    )
    cases.append(
        _case(
            "v5_21", "v5_multistep", "v5_fam_07", "tentative_cancel_unresolved",
            [e_wrap, dist],
            "Minh: Họp tổng kết quý chắc để xem có nên hủy không nhỉ?",
            outcome="NEEDS_CLARIFICATION", target_uid=e_wrap["uid"],
        )
    )

    # Family 8: Counter-proposal resolved + noon explicit date
    cases.append(
        _case(
            "v5_22", "v5_multistep", "v5_fam_08", "counter_proposal_resolved_in_turn3",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm dự án dời sang 20h00 được không?\n"
            "Lan: 20h00 mình kẹt, 19h30 nhé?\n"
            "Minh: Ok chốt 19h30 luôn.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v5_23", "v5_multistep", "v5_fam_08", "explicit_noon_date_shift",
            [e_design, dist],
            "Minh: Chốt dời Họp thiết kế sản phẩm sang 12h trưa ngày 21/12 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-21T12:00"}, kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v5_24", "v5_multistep", "v5_fam_08", "explicit_noon_half_date_and_room",
            [e_design, dist],
            "Minh: Chốt dời Họp thiết kế sản phẩm sang 12h30 trưa ngày 22/12 ở Phòng 402 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-22T12:30", "location": "Phòng 402"},
        )
    )

    return cases


def write_dataset(path: Path | None = None) -> Path:
    out = path or (Path(__file__).resolve().parent / "dataset_v5_multistep.json")
    cases = build_v5_multistep_cases()
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = write_dataset()
    print(f"Wrote {len(build_v5_multistep_cases())} v5_multistep cases to {p}")
