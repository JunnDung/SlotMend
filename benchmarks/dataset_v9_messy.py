"""24 messy real-world Vietnamese chat dialogues (v9_messy):
no-diacritics + abbreviations, emoji/stickers, quoted replies, En-Vi lingo,
chained domino shifts + midnight rollover, and multi-speaker debate vs moderator finality.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev


def build_v9_messy_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist = _ev(
        "v9-dist@slotmend.local",
        "Khám mắt định kỳ",
        "2026-12-18T16:30:00+07:00",
        "2026-12-18T17:30:00+07:00",
        "Phòng Khám Ánh Dương",
    )
    e_design = _ev(
        "v9-design@slotmend.local",
        "Họp thiết kế sản phẩm",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Phòng Sáng Tạo 2B",
    )
    e_dinner = _ev(
        "v9-dinner@slotmend.local",
        "Ăn tối nhóm sản phẩm",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Cơm Nhà",
    )
    e_call = _ev(
        "v9-call@slotmend.local",
        "Gọi điện đối tác kỹ thuật",
        "2026-12-18T20:30:00+07:00",
        "2026-12-18T21:30:00+07:00",
        "Google Meet",
    )

    # Family 1: Zero-diacritics + abbreviations + typos
    cases.append(
        _case(
            "v9_01", "v9_messy", "v9_fam_01", "no_diacritics_time_and_room",
            [e_design, dist],
            "Minh: t6 hop thiet ke san pham doi sang 15h30 o phong 402 nha\n"
            "Lan: ok chot",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:30", "location": "phong 402"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v9_02", "v9_messy", "v9_fam_01", "no_diacritics_abbrev_sp_delay_30p",
            [e_dinner, dist],
            "Huy: an toi nhom sp lui 30p nhe mn\n"
            "An: ok chot lui 30p",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v9_03", "v9_messy", "v9_fam_01", "no_diacritics_cancel_keo",
            [e_dinner, dist],
            "Lan: huy keo an toi nhom sp t6 nhe, mn ban het r\n"
            "Minh: ok chot huy",
            outcome="PROPOSE_CANCEL", target_uid=e_dinner["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v9_04", "v9_messy", "v9_fam_01", "no_diacritics_abbrev_kt_switch_zoom",
            [e_call, dist],
            "An: goi dien doi tac kt doi qua zoom nhung van giu 20h30 nha",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={"location": "Zoom"},
            kept_fields=["start_at"],
        )
    )

    # Family 2: Emoji, stickers & reaction noise
    cases.append(
        _case(
            "v9_05", "v9_messy", "v9_fam_02", "inline_emoji_and_sticker_turns",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm sản phẩm chốt đổi sang 20h tại Quán Mùa Thu nhé 🎉🍜\n"
            "Lan: [Sticker]\n"
            "Huy: 👍👍",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00", "location": "Quán Mùa Thu"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v9_06", "v9_messy", "v9_fam_02", "question_then_emoji_and_confirm",
            [e_design, dist],
            "An: Họp thiết kế sản phẩm dời sang 16h được không mọi người? 🤔\n"
            "Minh: 👍\n"
            "Lan: OK chốt 16h 🔥",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v9_07", "v9_messy", "v9_fam_02", "venue_with_emoji_and_reaction_banner",
            [e_dinner, dist],
            "Huy: Ăn tối nhóm sản phẩm giữ nguyên 19h nhé, đổi sang Quán Bếp Xanh thôi 😋\n"
            "Lan: Đã thả cảm xúc ❤️",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Bếp Xanh"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v9_08", "v9_messy", "v9_fam_02", "question_with_only_sticker_still_asks",
            [e_call, dist],
            "Minh: Gọi điện đối tác kỹ thuật dời sang 21h được không? 😅\n"
            "Lan: [Sticker]\n"
            "Huy: 🤔",
            outcome="NEEDS_CLARIFICATION", target_uid=e_call["uid"],
        )
    )

    # Family 3: Zalo/Messenger quoted-reply blocks
    cases.append(
        _case(
            "v9_09", "v9_messy", "v9_fam_03", "markdown_quote_old_time_and_venue",
            [e_dinner, dist],
            "> Minh: Ăn tối nhóm sản phẩm tối thứ Sáu 19h tại Quán Cơm Nhà\n"
            "Lan: Chốt đổi sang 20h ở Quán Tre Xanh nhé mọi người.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00", "location": "Quán Tre Xanh"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v9_10", "v9_messy", "v9_fam_03", "zalo_reply_header_keep_time_switch_meet",
            [e_design, dist],
            "Trả lời Huy: Họp thiết kế sản phẩm lúc 14h ở Phòng Sáng Tạo 2B\n"
            "An: Chốt chuyển sang Google Meet nhé, vẫn giữ 14h.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"location": "Google Meet"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v9_11", "v9_messy", "v9_fam_03", "quote_rejected_time_keep_19h_new_venue",
            [e_dinner, dist],
            "> Lan: Ăn tối nhóm sản phẩm đổi sang 20h được không?\n"
            "Minh: Mình bận 20h rồi, giữ nguyên 19h nhưng đổi sang Quán Lá Xanh nha.\n"
            "Lan: Ok chốt.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Lá Xanh"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v9_12", "v9_messy", "v9_fam_03", "quote_old_time_then_relative_delay",
            [e_call, dist],
            "> An: Gọi điện đối tác kỹ thuật lúc 20h30 nhé\n"
            "Huy: Chốt lùi lại 45 phút nhé cả nhóm.",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T21:15"},
            kept_fields=["location"],
        )
    )

    # Family 4: Mixed English-Vietnamese office lingo
    cases.append(
        _case(
            "v9_13", "v9_messy", "v9_fam_04", "envi_move_and_confirmed",
            [e_design, dist],
            "Minh: Team ơi, move buổi Họp thiết kế sản phẩm sang 15h30 thứ Sáu nhé.\n"
            "Lan: Confirmed!",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v9_14", "v9_messy", "v9_fam_04", "envi_cancel_confirmed",
            [e_dinner, dist],
            "Huy: Cancel buổi Ăn tối nhóm sản phẩm tối thứ Sáu giúp mình nhé, cả nhóm đi công tác rồi.\n"
            "An: Noted, cancel luôn.",
            outcome="PROPOSE_CANCEL", target_uid=e_dinner["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v9_15", "v9_messy", "v9_fam_04", "envi_keep_19h_change_venue",
            [e_dinner, dist],
            "Lan: Buổi Ăn tối nhóm sản phẩm keep 19h nhưng đổi venue sang Quán Mây Trắng nha.\n"
            "Minh: Ok chốt.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Mây Trắng"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v9_16", "v9_messy", "v9_fam_04", "envi_reschedule_still_on_meet",
            [e_call, dist],
            "An: Reschedule buổi Gọi điện đối tác kỹ thuật sang 21h30 nhé, vẫn ở Google Meet.\n"
            "Huy: Okie.",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T21:30"},
            kept_fields=["location"],
        )
    )

    # Family 5: Chained domino reschedules & midnight rollover
    cases.append(
        _case(
            "v9_17", "v9_messy", "v9_fam_05", "domino_sat_10h_plus_1h",
            [e_design, dist],
            "Minh: Họp thiết kế sản phẩm dời sang thứ Bảy 10h sáng nhé.\n"
            "Lan: Thứ Bảy 10h mình bận đón con, lùi thêm 1 tiếng nữa đi.\n"
            "Minh: Ok chốt lùi thêm 1 tiếng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T11:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v9_18", "v9_messy", "v9_fam_05", "domino_midnight_rollover",
            [e_call, dist],
            "Huy: Gọi điện đối tác kỹ thuật chốt dời sang 23h30 thứ Sáu nhé.\n"
            "An: Đối tác xin trễ thêm 45 phút.\n"
            "Huy: Ok chốt trễ thêm 45 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={"start_at_prefix": "2026-12-19T00:15"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v9_19", "v9_messy", "v9_fam_05", "domino_19h30_plus_30m_and_venue",
            [e_dinner, dist],
            "Lan: Ăn tối nhóm sản phẩm chốt đổi sang 19h30.\n"
            "Minh: Thôi lùi thêm 30 phút nữa cho mọi người tan làm kịp.\n"
            "Lan: Ok chốt lùi thêm 30 phút, và đổi sang Quán Sông Xanh nha.",
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00", "location": "Quán Sông Xanh"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v9_20", "v9_messy", "v9_fam_05", "chained_duration_extend_30m_plus_15m",
            [e_design, dist],
            "An: Họp thiết kế sản phẩm vẫn giữ 14h nhưng chốt kéo dài thêm 30 phút nhé.\n"
            "Huy: À kéo dài thêm 15 phút nữa cho phần Q&A đi.\n"
            "An: Ok chốt thêm 15 phút nữa nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T15:45"},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 6: Multi-speaker hesitation/deferral vs explicit moderator finality
    cases.append(
        _case(
            "v9_21", "v9_messy", "v9_fam_06", "deferral_de_xem_chua_chac_asks",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm sản phẩm dời sang 20h nhé?\n"
            "Lan: Để mình xem lại lịch đã.\n"
            "Huy: Để tính sau đi, chưa chắc đâu.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v9_22", "v9_messy", "v9_fam_06", "three_way_debate_resolved_by_moderator",
            [e_design, dist],
            "An: Họp thiết kế sản phẩm đổi sang 15h được không?\n"
            "Huy: 16h thì sao?\n"
            "Lan: Hay 15h30?\n"
            "Minh: Chốt cuối cùng: 15h30 tại Phòng Sáng Tạo 2B nhé mọi người.",
            outcome="PROPOSE_UPDATE", target_uid=e_design["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v9_23", "v9_messy", "v9_fam_06", "conflicting_days_unconfirmed_asks",
            [e_dinner, dist],
            "Minh: Ăn tối nhóm sản phẩm đổi sang thứ Bảy nhé.\n"
            "Lan: Mình chỉ rảnh Chủ Nhật thôi.\n"
            "Huy: Thứ Bảy hay Chủ Nhật đều chưa chốt được, hỏi lại cả nhóm sau nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e_dinner["uid"],
        )
    )
    cases.append(
        _case(
            "v9_24", "v9_messy", "v9_fam_06", "two_speakers_debate_then_unified_confirm",
            [e_call, dist],
            "Huy: Gọi điện đối tác kỹ thuật chuyển sang 21h nhé.\n"
            "An: Mình nghĩ 21h30 hợp lý hơn.\n"
            "Minh: Cả nhóm thống nhất chốt 21h30 và nhắc trước 20 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e_call["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T21:30", "relative_reminder_minutes": 20},
            kept_fields=["location"],
        )
    )

    return cases


def save_v9_dataset_json(path: Path | None = None) -> Path:
    out = path or (Path(__file__).parent / "dataset_v9_messy.json")
    cases = build_v9_messy_cases()
    out.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = save_v9_dataset_json()
    print(f"Saved {len(build_v9_messy_cases())} v9_messy cases to {p}")
