"""24 hard Vietnamese long-thread (6-10 turns) & chained-reminder dialogues (v6_long_threads)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev


def build_v6_long_threads_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist = _ev(
        "v6-dist@slotmend.local",
        "Khám nha khoa định kỳ",
        "2026-12-18T16:00:00+07:00",
        "2026-12-18T17:00:00+07:00",
        "Phòng Khám An Bình",
    )
    e_design = _ev(
        "v6-design@slotmend.local",
        "Họp thiết kế sản phẩm",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Phòng Sáng Tạo 2B",
    )
    e_dinner = _ev(
        "v6-dinner@slotmend.local",
        "Ăn tối nhóm sản phẩm",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Cơm Nhà",
    )
    e_dinner_rem30 = _ev(
        "v6-dinner-rem30@slotmend.local",
        "Ăn tối nhóm sản phẩm",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Cơm Nhà",
        relative_reminder_minutes=30,
    )
    e_design_rem45 = _ev(
        "v6-design-rem45@slotmend.local",
        "Họp thiết kế sản phẩm",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Phòng Sáng Tạo 2B",
        relative_reminder_minutes=45,
    )
    e_partner = _ev(
        "v6-partner@slotmend.local",
        "Gọi điện đối tác kỹ thuật",
        "2026-12-18T20:30:00+07:00",
        "2026-12-18T21:30:00+07:00",
        "Google Meet",
    )

    # Family 1: Compound Vietnamese relative reminders & long-thread reminder refinement
    cases.append(
        _case(
            "v6_01", "v6_long_threads", "v6_fam_01", "reminder_half_hour_phrase",
            [e_dinner, dist],
            "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm vẫn giữ 19h nhé.\n"
            "Lan: Đường giờ đó hay kẹt xe lắm.\n"
            "Huy: Ừ nên báo mọi người sớm chút.\n"
            "Minh: Vậy chốt nhắc rời nhà trước nửa tiếng nha.\n"
            "Lan: Ok duyệt.\n"
            "Huy: Nhất trí.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"relative_reminder_minutes": 30},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v6_02", "v6_long_threads", "v6_fam_01", "reminder_one_and_half_hour",
            [e_dinner, dist],
            "Lan: Quán mới hơi xa trung tâm.\n"
            "Minh: Ăn tối nhóm sản phẩm vẫn giữ 19h nha mọi người.\n"
            "Huy: Đi từ quận 7 lên chắc mất gần tiếng.\n"
            "An: Vậy phải báo sớm để còn kịp thay đồ.\n"
            "Lan: Chốt nhắc rời nhà trước 1 tiếng rưỡi nhé.\n"
            "Minh: Ok chốt.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"relative_reminder_minutes": 90},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v6_03", "v6_long_threads", "v6_fam_01", "reminder_1h15_compact",
            [e_design, dist],
            "An: Buổi Họp thiết kế sản phẩm chiều thứ Sáu nhiều slide lắm.\n"
            "Huy: Mọi người nhớ đọc tài liệu trước.\n"
            "Lan: Để khỏi quên thì đặt nhắc trước 1h15 đi.\n"
            "Minh: Nghe hợp lý đó.\n"
            "An: Ok chốt nhắc trước 1h15 nhé.\n"
            "Huy: Đã rõ.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"relative_reminder_minutes": 75},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v6_04", "v6_long_threads", "v6_fam_01", "long_thread_chained_reminder_refinement",
            [e_dinner_rem30, dist],
            "Minh: Ăn tối nhóm sản phẩm thứ Sáu đang nhắc trước 30 phút.\n"
            "Lan: Hôm đó mưa to chắc kẹt xe, hay nhắc trước 60 phút được không?\n"
            "Huy: 60 phút sớm quá sợ quên lại.\n"
            "An: Tầm 45 phút là vừa đẹp.\n"
            "Lan: Ừ 45 phút cũng ổn.\n"
            "Minh: Ok chốt nhắc rời nhà trước 45 phút nhé.\n"
            "Huy: Chốt 45 phút.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner_rem30["uid"],
            changed_fields={"relative_reminder_minutes": 45},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 2: Clearing / disabling relative reminders in long threads
    cases.append(
        _case(
            "v6_05", "v6_long_threads", "v6_fam_02", "clear_relative_reminder_confirmed",
            [e_dinner_rem30, dist],
            "Minh: Quán Cơm Nhà ngay cạnh văn phòng luôn mà.\n"
            "Lan: Đi bộ 3 phút là tới rồi.\n"
            "Huy: Vậy Ăn tối nhóm sản phẩm đâu cần báo sớm nữa.\n"
            "An: Đỡ kêu chuông phiền lúc đang họp.\n"
            "Minh: Ok chốt bỏ nhắc rời nhà đi nhé.\n"
            "Lan: Đồng ý.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner_rem30["uid"],
            changed_fields={"relative_reminder_minutes": None},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v6_06", "v6_long_threads", "v6_fam_02", "disable_reminder_no_longer_needed",
            [e_design_rem45, dist],
            "Huy: Họp thiết kế sản phẩm mọi người đều ngồi chung tầng rồi.\n"
            "An: Chuông nhắc trước 45 phút kêu hơi sớm.\n"
            "Lan: Có cần để nhắc tương đối nữa không?\n"
            "Minh: Thôi không cần nhắc trước nữa nhé, mình tự nhớ.\n"
            "Huy: Ok chốt không cần nhắc trước nữa.\n"
            "Lan: Rồi nha.",
            outcome="PROPOSE_UPDATE", target_uid=e_design_rem45["uid"],
            changed_fields={"relative_reminder_minutes": None},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v6_07", "v6_long_threads", "v6_fam_02", "clear_reminder_and_reschedule_time",
            [e_design_rem45, dist],
            "Lan: Chiều thứ Sáu 14h mình bận đón khách.\n"
            "Minh: Hay dời Họp thiết kế sản phẩm sang 16h nhé.\n"
            "Huy: 16h mình rảnh, mà họp ngay phòng bên cạnh nên tắt nhắc tương đối đi.\n"
            "An: Ok 16h ổn.\n"
            "Lan: Chốt dời sang 16h và tắt nhắc tương đối nhé.\n"
            "Minh: Chốt!",
            outcome="PROPOSE_UPDATE", target_uid=e_design_rem45["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:00", "relative_reminder_minutes": None},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v6_08", "v6_long_threads", "v6_fam_02", "tentative_clear_reminder_ask",
            [e_dinner_rem30, dist],
            "Minh: Mọi người ơi buổi Ăn tối nhóm sản phẩm thứ Sáu này.\n"
            "Lan: Sao thế Minh?\n"
            "Minh: Quán gần văn phòng rồi, bỏ nhắc rời nhà đi được không mọi người?\n"
            "Huy: Để mình xem lại đã.\n"
            "An: Chưa chắc nữa.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner_rem30["uid"],
        )
    )

    # Family 3: Tentative reminder guard, conflicting tentative reminders, & standalone confirmation
    cases.append(
        _case(
            "v6_09", "v6_long_threads", "v6_fam_03", "tentative_reminder_only_ask",
            [e_dinner, dist],
            "Lan: Thứ Sáu này đi ăn tối nhóm sản phẩm trời có thể mưa.\n"
            "Huy: Ừ dự báo có mưa rào chiều tối.\n"
            "Lan: Hay đặt nhắc rời nhà trước 45 phút được không mọi người?\n"
            "Minh: Để lát mình check đường.\n"
            "An: Chờ mọi người phản hồi thêm nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v6_10", "v6_long_threads", "v6_fam_03", "conflicting_tentative_reminders_ask",
            [e_design, dist],
            "Huy: Buổi Họp thiết kế sản phẩm thứ Sáu nên nhắc trước bao lâu nhỉ?\n"
            "Minh: Hay nhắc trước 15 phút được không?\n"
            "Lan: Mình thấy nhắc trước 45 phút được không?\n"
            "An: Mỗi người một ý quá, chọn cái nào đây?\n"
            "Huy: Để họp sáng mai rồi quyết sau nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_design["uid"],
        )
    )
    cases.append(
        _case(
            "v6_11", "v6_long_threads", "v6_fam_03", "long_thread_standalone_confirm_reminder",
            [e_dinner, dist],
            "Minh: Thứ Sáu ăn tối nhóm sản phẩm mọi người đi từ xa không?\n"
            "Lan: Mình đi từ Bình Thạnh nên hay kẹt xe lắm.\n"
            "Lan: Đặt nhắc rời nhà trước 45 phút được không?\n"
            "Huy: Mình cũng đi xa, thấy ổn đó.\n"
            "An: Mình cũng đồng ý.\n"
            "Minh: Ok duyệt nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"relative_reminder_minutes": 45},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v6_12", "v6_long_threads", "v6_fam_03", "shift_time_and_update_reminder_together",
            [e_dinner_rem30, dist],
            "Huy: Tối thứ Sáu mình họp trễ tới 19h30 mới xong.\n"
            "Minh: Vậy Ăn tối nhóm sản phẩm dời sang 20h30 cho thong thả.\n"
            "Lan: Muộn hơn chút nhưng đi xa nên nhắc sớm hơn đi.\n"
            "An: Nhắc trước 45 phút là đẹp.\n"
            "Huy: Ok mình kịp 20h30.\n"
            "Minh: Chốt dời sang 20h30 và nhắc rời nhà trước 45 phút nhé.\n"
            "Lan: Ok chốt.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner_rem30["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:30", "relative_reminder_minutes": 45},
            kept_fields=["location"],
        )
    )

    # Family 4: Chained explicit time + subsequent relative delta, and 3-step cumulative deltas
    cases.append(
        _case(
            "v6_13", "v6_long_threads", "v6_fam_04", "explicit_time_then_relative_delay",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm dời sang 15h nhé mọi người.\n"
            "Lan: Ok 15h mình rảnh.\n"
            "Huy: Đã ghi nhận 15h.\n"
            "An: Khoan, cuộc họp trước của mình bị kéo dài rồi.\n"
            "An: Chốt lùi thêm 30 phút nữa nha mọi người.\n"
            "Minh: Ok chốt lùi thêm 30 phút nữa.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v6_14", "v6_long_threads", "v6_fam_04", "explicit_time_then_relative_earlier",
            [e_dinner, dist],
            "Lan: Ăn tối nhóm sản phẩm thứ Sáu dời sang 20h nhé.\n"
            "Minh: Ok 20h.\n"
            "Huy: Quán đóng bếp sớm lúc 21h30 đó mọi người.\n"
            "An: Thế mình đi sớm chút cho thoải mái.\n"
            "Lan: Vậy chốt sớm hơn 15 phút nữa đi.\n"
            "Minh: Ok chốt sớm lại 15 phút nha.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v6_15", "v6_long_threads", "v6_fam_04", "three_step_cumulative_relative_shift",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm lùi lại 30 phút nhé.\n"
            "Lan: Ok lùi 30 phút.\n"
            "Huy: Mình đang kẹt ngoài đường, lùi thêm 15 phút nữa nhé.\n"
            "An: Mình cũng chưa kịp tải file.\n"
            "Minh: Thôi chốt lùi thêm 15 phút nữa cho mọi người thở.\n"
            "Lan: Ok chốt.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v6_16", "v6_long_threads", "v6_fam_04", "relative_delta_overridden_by_later_explicit_time",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm lùi lại 30 phút nhé.\n"
            "Lan: Lùi 30 phút vẫn sát giờ demo của mình.\n"
            "Huy: Vậy chuyển hẳn sang cuối chiều luôn đi.\n"
            "An: 16h30 mọi người rảnh hết không?\n"
            "Lan: Rảnh nha.\n"
            "Minh: Ok chốt hẳn 16h30 luôn nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:30"},
            kept_fields=["location"],
        )
    )

    # Family 5: Long 7-10 turn multi-field evolution, revert to original, & unresolved debate
    cases.append(
        _case(
            "v6_17", "v6_long_threads", "v6_fam_05", "eight_turn_four_field_evolution",
            [e_dinner, dist],
            "Huy: Tối thứ Sáu ăn tối nhóm sản phẩm có ai bận không?\n"
            "Lan: Thứ Sáu mình tăng ca, hay dời sang thứ Bảy được không?\n"
            "Minh: Thứ Bảy mình rảnh, tầm 20h nhé?\n"
            "An: 20h hơi trễ, 19h30 đi mọi người.\n"
            "Lan: Ừ 19h30 đẹp hơn, đổi qua Quán Mộc Nhiên cho rộng.\n"
            "Huy: Quán đó xa hơn chút nên đặt nhắc trước 30 phút nhé.\n"
            "Minh: @all vậy chốt thứ Bảy 19h30 tại Quán Mộc Nhiên, nhắc trước 30 phút nhé.\n"
            "An: Ok chốt toàn bộ!",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-19T19:30",
                "location": "Quán Mộc Nhiên",
                "relative_reminder_minutes": 30,
            },
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v6_18", "v6_long_threads", "v6_fam_05", "eight_turn_banter_then_revert_no_change",
            [e_dinner, dist],
            "Huy: Thứ Sáu ăn tối nhóm sản phẩm đổi sang 20h được không?\n"
            "Lan: Mình lại bận sau 20h mất rồi.\n"
            "An: Hay dời qua thứ Bảy?\n"
            "Minh: Thứ Bảy mình về quê không đi được.\n"
            "Huy: Đổi qua Quán Sông Xanh thử không?\n"
            "Lan: Quán đó hết bàn rồi bạn ơi.\n"
            "Minh: Thôi rối quá, chốt giữ nguyên lịch cũ nha mọi người.\n"
            "Huy: Ok vậy giữ nguyên như cũ.",
            outcome="NO_CHANGE", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v6_19", "v6_long_threads", "v6_fam_05", "long_thread_keep_start_change_duration_venue_reminder",
            [e_design, dist],
            "An: Buổi Họp thiết kế sản phẩm thứ Sáu nhiều hạng mục cần rà.\n"
            "Minh: Vẫn giữ 14h nhé mọi người, đừng đổi giờ bắt đầu.\n"
            "Lan: 1 tiếng chắc không đủ, kéo dài thành 2 tiếng đi.\n"
            "Huy: Phòng 2B bị đặt sau 15h, chuyển sang Phòng Hội Thảo 5A nhé.\n"
            "An: Đặt thêm nhắc trước 20 phút cho mọi người mang laptop.\n"
            "Minh: Ok chốt vẫn giữ 14h, kéo dài thành 2 tiếng, đổi sang Phòng Hội Thảo 5A, nhắc trước 20 phút nhé.\n"
            "Lan: Duyệt luôn.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={
                "end_at_prefix": "2026-12-18T16:00",
                "location": "Phòng Hội Thảo 5A",
                "relative_reminder_minutes": 20,
            },
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v6_20", "v6_long_threads", "v6_fam_05", "nine_turn_unresolved_two_way_split",
            [e_dinner, dist],
            "Huy: Ăn tối nhóm sản phẩm thứ Sáu này mọi người đi mấy giờ?\n"
            "Lan: Mình đề xuất 19h30 được không?\n"
            "Minh: 19h30 mình chưa tan làm.\n"
            "Minh: Hay đổi sang 20h30 được không?\n"
            "An: 20h30 thì mình phải về đón con sớm.\n"
            "Lan: Vậy 19h30 có ai kẹt nữa không?\n"
            "Minh: Mình vẫn kẹt tới 20h mới ra được.\n"
            "Huy: Căng nhỉ, hai khung giờ đều có người kẹt.\n"
            "An: Để tối nay bàn tiếp nha.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )

    # Family 6: Cancel reversal, multi-step escalation to cancel, distractor mention, & multi-tz + reminder
    cases.append(
        _case(
            "v6_21", "v6_long_threads", "v6_fam_06", "cancel_proposed_then_reversed_to_online",
            [e_design, dist],
            "Lan: Trời mưa ngập đường quá, Họp thiết kế sản phẩm hủy luôn được không?\n"
            "Huy: Đừng hủy, tuần sau ra mắt sản phẩm rồi.\n"
            "An: Đúng rồi, không hủy được đâu.\n"
            "Minh: Vậy không hủy nữa, chuyển sang Google Meet nhé.\n"
            "Lan: Ừ họp online thì mình tham gia được.\n"
            "Huy: Ok chốt không hủy, đổi sang Google Meet nha.\n"
            "An: Nhất trí.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"location": "Google Meet"},
            kept_fields=["start_at", "status"],
        )
    )
    cases.append(
        _case(
            "v6_22", "v6_long_threads", "v6_fam_06", "multi_reschedule_attempts_then_cancel",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm dời sang 15h được không?\n"
            "Lan: 15h mình bận gặp khách hàng.\n"
            "Huy: Hay 16h30 nhé?\n"
            "An: 16h30 mình ra sân bay rồi.\n"
            "Minh: Thứ Bảy mọi người cũng bận hết.\n"
            "Lan: Thôi không sắp được giờ chung rồi.\n"
            "Minh: Vậy chốt hủy buổi Họp thiết kế sản phẩm nhé.\n"
            "Huy: Ok chốt hủy.",
            outcome="PROPOSE_CANCEL", target_uid=e_design["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v6_23", "v6_long_threads", "v6_fam_06", "long_thread_with_passing_distractor_mention",
            [e_dinner, dist],
            "Lan: Chiều nay mình vừa đi khám nha khoa về hơi ê răng.\n"
            "Huy: Khổ thân, tối nay nghỉ ngơi đi.\n"
            "Minh: Nhắc lại chuyện Ăn tối nhóm sản phẩm tối thứ Sáu nha.\n"
            "Lan: Đến thứ Sáu mình ăn bình thường rồi, đổi sang 19h30 nhé.\n"
            "An: Đổi qua Quán Sen Hồng cho có món cháo mềm.\n"
            "Minh: Chu đáo quá, ok chốt 19h30 tại Quán Sen Hồng nha.\n"
            "Huy: Chốt 19h30 Quán Sen Hồng.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30", "location": "Quán Sen Hồng"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v6_24", "v6_long_threads", "v6_fam_06", "long_thread_multitz_venue_and_reminder",
            [e_partner, dist],
            "An: Đối tác bên Tokyo vừa nhắn lại về buổi Gọi điện đối tác kỹ thuật.\n"
            "Huy: Họ muốn dời giờ hả?\n"
            "An: Ừ họ xin đổi sang 19h giờ Nhật nhé.\n"
            "Minh: 19h giờ Nhật là 17h giờ Việt Nam, mình rảnh.\n"
            "Lan: Họ cũng muốn chuyển sang Zoom cho ổn định.\n"
            "Huy: Vậy đặt nhắc trước 30 phút để kịp mở máy test mic.\n"
            "An: Ok chốt đổi sang 19h giờ Nhật, đổi sang Zoom, nhắc trước 30 phút nhé.\n"
            "Minh: Đã rõ, chốt!",
            outcome="PROPOSE_UPDATE", target_uid=e_partner["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-18T17:00",
                "location": "Zoom",
                "relative_reminder_minutes": 30,
            },
            kept_fields=[],
        )
    )

    return cases


def save_v6_dataset_json(path: Path | None = None) -> Path:
    out = path or (Path(__file__).parent / "dataset_v6_long_threads.json")
    cases = build_v6_long_threads_cases()
    out.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = save_v6_dataset_json()
    print(f"Saved {len(build_v6_long_threads_cases())} v6_long_threads cases to {p}")
