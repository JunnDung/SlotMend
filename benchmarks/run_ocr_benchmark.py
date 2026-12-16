"""Offline local OCR benchmark on 26 synthetic Vietnamese mobile chat screenshots.

Generates 26 synthetic PNG/JPEG screenshots via headless Chrome/Edge (100% fictional data,
saved only in a temporary directory and never committed) covering:
1) Standard light chats (8 cases)
2) Dark-mode, low-contrast dark, compact small-font, date dividers, multi-screenshot stitching (6 cases)
3) Mixed Messenger colored bubbles, compressed JPEG (q=35), v8 idioms, slight tilt, multi-event (6 cases)
4) Out-of-focus Gaussian blur, heavy emoji/sticker cards, Zalo quoted-reply bubble, dark wallpaper
   gradient, compact unaccented abbreviations & dark+tilt+blur combo (6 cases)
"""

from __future__ import annotations

import json
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, sync_playwright

from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.contracts import AnalyzeChatRequest
from slotmend.demo_data import load_demo_ics_bytes
from slotmend.detection.multi_event import analyze_multi_event_chat
from slotmend.detection.pipeline import analyze_chat_against_calendar
from slotmend.ocr.vision_ocr import extract_chat_from_image


@dataclass(frozen=True)
class SyntheticOcrCase:
    case_id: str
    header_title: str
    messages: list[tuple[str, str, str]]  # (speaker, text, bubble_time)
    expected_outcome: str
    expected_field_contains: dict[str, str]
    reference_date: str = "2026-12-15"
    theme: str = "light"  # "light" | "dark" | "dark_low_contrast" | "messenger_mixed"
    compact: bool = False
    date_divider: str | None = None
    reaction_pill: str | None = None
    screenshot_slices: tuple[tuple[int, int], ...] | None = None  # (start, end) slices into messages
    jpeg_quality: int | None = None
    rotate_deg: float = 0.0
    blur_px: float = 0.0
    wallpaper: bool = False
    reply_quote: str | None = None
    sticker_after_first: bool = False
    bottom_input_bar: bool = False
    recalled_after_first: bool = False
    watermark: bool = False
    shadow_vignette: bool = False
    forwarded_header: str | None = None
    ultra_compact: bool = False
    wide_desktop: bool = False
    expected_multi_count: int | None = None
    expected_multi_outcomes: tuple[str, ...] | None = None


CASES: list[SyntheticOcrCase] = [
    SyntheticOcrCase(
        case_id="ocr_01_keep_time_change_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Tối thứ Sáu ăn tối nhóm sản phẩm vẫn giữ 19h nhé.", "18:02"),
            ("Lan", "Ok chốt đổi sang Quán Bếp Xanh nha mọi người.", "18:05"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Bếp Xanh"},
    ),
    SyntheticOcrCase(
        case_id="ocr_02_reschedule_day_and_hour",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Chốt dời buổi Họp rà soát giao diện sang thứ Sáu 15h30 nhé.", "09:14"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T15:30"},
    ),
    SyntheticOcrCase(
        case_id="ocr_03_relative_shift_30m",
        header_title="Kỹ Thuật",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật lùi lại 30 phút nhé, mình kẹt xe.", "19:40"),
            ("Minh", "Ok chốt lùi 30 phút nha.", "19:41"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:00"},
    ),
    SyntheticOcrCase(
        case_id="ocr_04_confirmed_cancel",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Lan", "Mọi người bận hết rồi, chốt hủy buổi Ăn tối nhóm sản phẩm nhé.", "11:20"),
        ],
        expected_outcome="PROPOSE_CANCEL",
        expected_field_contains={"status": "CANCELLED"},
    ),
    SyntheticOcrCase(
        case_id="ocr_05_ambiguous_12h_ask",
        header_title="Họp Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện đổi sang 7 giờ nha.", "10:05"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
    ),
    SyntheticOcrCase(
        case_id="ocr_06_switch_to_online_meet",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Trời mưa to quá, Họp rà soát giao diện đổi sang Google Meet nhé.", "13:15"),
            ("Lan", "Ok chốt họp Google Meet.", "13:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Google Meet"},
    ),
    SyntheticOcrCase(
        case_id="ocr_07_relative_reminder_and_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm giữ 19h, đổi sang Quán Lá Xanh, nhắc rời nhà trước 30 phút nhé.", "16:30"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Lá Xanh", "relative_reminder_minutes": "30"},
    ),
    SyntheticOcrCase(
        case_id="ocr_08_unconfirmed_question_ask",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm dời sang 20h30 được không mọi người?", "15:10"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
    ),
    SyntheticOcrCase(
        case_id="ocr_09_dark_mode_zalo",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Tối thứ Sáu ăn tối nhóm sản phẩm đổi sang 20h nhé.", "19:02"),
            ("Lan", "Ok chốt 20h tại Quán Mùa Thu nha.", "19:05"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:00", "location": "Mùa Thu"},
        theme="dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_10_dark_low_contrast_noise",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Họp rà soát giao diện dời sang thứ Sáu 16h nhé mọi người.", "10:12"),
            ("An", "Ok chốt thứ Sáu 16h tại Phòng 402.", "10:15"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T16:00", "location": "402"},
        theme="dark_low_contrast",
        date_divider="Hôm nay · Chưa đọc",
        reaction_pill="👍 3",
    ),
    SyntheticOcrCase(
        case_id="ocr_11_compact_small_font",
        header_title="Kỹ Thuật",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật đổi sang 21h30 nhé.", "18:20"),
            ("Minh", "Ok chốt 21h30.", "18:22"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:30"},
        compact=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_12_date_divider_and_reply_banner",
        header_title="Họp Giao Diện",
        messages=[
            ("Lan", "Họp rà soát giao diện chuyển sang Zoom nhé, vẫn giữ 14h.", "08:30"),
            ("Huy", "Ok chốt họp Zoom lúc 14h.", "08:32"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Zoom"},
        date_divider="Thứ Ba, 15/12/2026",
        reaction_pill="❤️ 2",
    ),
    SyntheticOcrCase(
        case_id="ocr_13_stitched_two_screenshots",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Tối thứ Sáu ăn tối nhóm sản phẩm dời sang 20h được không?", "17:01"),
            ("Minh", "Mình bận sau 20h, hay vẫn giữ 19h nhé.", "17:04"),
            ("Lan", "Vậy giữ 19h nhưng đổi qua Quán Hoa Sứ cho rộng.", "17:07"),
            ("Huy", "Ok chốt 19h ở Quán Hoa Sứ nhé.", "17:09"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Hoa Sứ"},
        screenshot_slices=((0, 3), (2, 4)),
    ),
    SyntheticOcrCase(
        case_id="ocr_14_stitched_three_dark_screenshots",
        header_title="Kỹ Thuật",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật tối thứ Sáu lùi lại 30 phút nhé.", "18:00"),
            ("Huy", "Nhắc trước 45 phút để chuẩn bị tài liệu nha.", "18:02"),
            ("Minh", "Ok chốt lùi 30 phút và nhắc trước 45 phút.", "18:04"),
            ("An", "Đã ghi nhận, hẹn cả nhóm 21h nhé.", "18:05"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:00", "relative_reminder_minutes": "45"},
        theme="dark",
        screenshot_slices=((0, 2), (1, 3), (2, 4)),
    ),
    SyntheticOcrCase(
        case_id="ocr_15_messenger_colored_bubbles",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm thứ Sáu vẫn giữ 19h nhé.", "17:45"),
            ("Lan", "Ok chốt đổi sang Quán Tre Xanh nha mọi người.", "17:48"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Tre Xanh"},
        theme="messenger_mixed",
    ),
    SyntheticOcrCase(
        case_id="ocr_16_jpeg_low_quality_q35",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Họp rà soát giao diện dời sang thứ Sáu 16h30 nhé.", "08:15"),
            ("An", "Ok chốt 16h30 tại Phòng 305.", "08:18"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T16:30", "location": "305"},
        jpeg_quality=35,
    ),
    SyntheticOcrCase(
        case_id="ocr_17_dark_vietnamese_kem_idiom",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt dời sang 8h kém 15 tối thứ Sáu nhé.", "19:10"),
            ("Lan", "Ok chốt 8h kém 15 tối.", "19:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:45"},
        theme="dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_18_compact_half_hour_delay_idiom",
        header_title="Kỹ Thuật",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật chốt lùi lại nửa tiếng nhé.", "18:40"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:00"},
        compact=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_19_slight_tilt_camera_capture",
        header_title="Họp Giao Diện",
        messages=[
            ("Lan", "Họp rà soát giao diện giữ 14h và chốt kéo dài thêm 30 phút nhé.", "11:05"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"end_at": "2026-12-17T16:00"},
        rotate_deg=2.2,
    ),
    SyntheticOcrCase(
        case_id="ocr_20_multi_event_single_screenshot",
        header_title="Lịch Thứ Sáu",
        messages=[
            ("Minh", "Họp rà soát giao diện chốt dời sang 15h30 nhé.", "09:00"),
            ("Lan", "Còn Ăn tối nhóm sản phẩm vẫn giữ 19h nhưng đổi sang Quán Bếp Xanh nha.", "09:05"),
        ],
        expected_outcome="MULTI_EVENT_2",
        expected_field_contains={},
        expected_multi_count=2,
    ),
    SyntheticOcrCase(
        case_id="ocr_21_gaussian_blur_camera_shot",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt đổi sang 20h tại Quán Hoa Mai nhé.", "18:10"),
            ("Lan", "Ok chốt 20h tại Quán Hoa Mai.", "18:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:00", "location": "Hoa Mai"},
        blur_px=0.9,
    ),
    SyntheticOcrCase(
        case_id="ocr_22_heavy_emoji_and_sticker_card",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm giữ 19h nhé, đổi sang Quán Bếp Xanh 🎉🍜", "17:30"),
            ("Lan", "Ok chốt Quán Bếp Xanh 🔥👍", "17:32"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Bếp Xanh"},
        sticker_after_first=True,
        reaction_pill="🎉 4 · ❤️ 2",
    ),
    SyntheticOcrCase(
        case_id="ocr_23_zalo_reply_quote_bubble",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Lan", "Chốt đổi sang 20h ở Quán Tre Xanh nhé mọi người.", "18:25"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:00", "location": "Tre Xanh"},
        reply_quote="Trả lời Minh: Ăn tối nhóm sản phẩm tối thứ Sáu 19h tại Quán Phố Nhỏ",
    ),
    SyntheticOcrCase(
        case_id="ocr_24_dark_gradient_wallpaper_bg",
        header_title="Kỹ Thuật",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật chốt dời sang 21h30 nhé.", "19:00"),
            ("Huy", "Ok chốt 21h30 và nhắc trước 30 phút nha.", "19:02"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:30", "relative_reminder_minutes": "30"},
        theme="dark",
        wallpaper=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_25_compact_no_diacritics_abbrev",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "hop ra soat giao dien doi sang t6 15h30 o phong 402 nha", "08:40"),
            ("An", "ok chot 15h30 phong 402", "08:42"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T15:30", "location": "402"},
        compact=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_26_dark_tilt_blur_combo",
        header_title="Họp Giao Diện",
        messages=[
            ("Lan", "Họp rà soát giao diện chốt chuyển sang Google Meet nhé, vẫn giữ 14h.", "10:20"),
            ("Minh", "Ok chốt họp Google Meet lúc 14h.", "10:22"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Google Meet"},
        theme="dark",
        rotate_deg=2.5,
        blur_px=0.7,
    ),
    SyntheticOcrCase(
        case_id="ocr_27_bottom_input_bar_chrome",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm giữ 19h nhé, đổi sang Quán Lá Xanh.", "18:01"),
            ("Lan", "Ok chốt Quán Lá Xanh", "18:03"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Lá Xanh"},
        bottom_input_bar=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_28_washed_out_light_glare",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Họp rà soát giao diện chốt dời sang thứ Sáu 16h30 nhé.", "09:10"),
            ("An", "Ok chốt thứ Sáu 16h30 tại Phòng 405.", "09:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T16:30", "location": "405"},
        theme="light_glare",
    ),
    SyntheticOcrCase(
        case_id="ocr_29_strong_tilt_3_5_deg_multi_field",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt dời sang 8h kém 15 tối, rút ngắn bớt 30 phút và chuyển qua Quán Sông Xanh nha.", "17:15"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:45", "end_at": "2026-12-18T21:15", "location": "Sông Xanh"},
        rotate_deg=3.5,
    ),
    SyntheticOcrCase(
        case_id="ocr_30_stitched_four_screenshots_long",
        header_title="Kỹ Thuật",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật tối thứ Sáu dời sang 21h được không?", "16:01"),
            ("Huy", "21h hơi gấp, lùi thêm 30 phút thành 21h30 nhé.", "16:04"),
            ("Minh", "Ok 21h30 hợp lý đó, họp trên Zoom nha.", "16:07"),
            ("Lan", "Nhắc trước 30 phút để kiểm tra slide nhé mọi người.", "16:10"),
            ("An", "Ok chốt 21h30 trên Zoom và nhắc trước 30 phút.", "16:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:30", "location": "Zoom", "relative_reminder_minutes": "30"},
        screenshot_slices=((0, 2), (1, 3), (2, 4), (3, 5)),
        bottom_input_bar=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_31_night_shift_warm_amber_theme",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt đổi sang 19g30 tại Quán Trúc Xanh nhé.", "18:15"),
            ("Lan", "Ok chốt 19g30 ở Quán Trúc Xanh nha.", "18:17"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:30", "location": "Trúc Xanh"},
        theme="night_shift",
    ),
    SyntheticOcrCase(
        case_id="ocr_32_heavy_jpeg_q24_lowres_330px",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Họp rà soát giao diện chốt đổi sang 18g45 tại Phòng 502 nhé.", "09:30"),
            ("An", "Ok chốt 18g45 Phòng 502.", "09:32"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T18:45", "location": "502"},
        compact=True,
        jpeg_quality=24,
    ),
    SyntheticOcrCase(
        case_id="ocr_33_recalled_message_and_photo_card",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm vẫn giữ 19h nhé mọi người.", "17:40"),
            ("Lan", "Chốt đổi sang Quán Gió Mới nha.", "17:44"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Gió Mới"},
        recalled_after_first=True,
        bottom_input_bar=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_34_negative_tilt_minus_3_8_dark_accented_names",
        header_title="Kỹ Thuật",
        messages=[
            ("Huyền", "Gọi điện đối tác kỹ thuật chốt dời sang 21h45 nhé.", "19:10"),
            ("Dũng", "Ok chốt 21h45 và nhắc trước 30 phút nha.", "19:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:45", "relative_reminder_minutes": "30"},
        theme="dark",
        rotate_deg=-3.8,
    ),
    SyntheticOcrCase(
        case_id="ocr_35_diagonal_watermark_pattern_bg",
        header_title="Họp Giao Diện",
        messages=[
            ("Thủy", "Họp rà soát giao diện chốt lùi lại 30 phút thành 14h30 nhé.", "10:15"),
            ("Minh", "Ok chốt 14h30 trên Google Meet.", "10:17"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T14:30", "location": "Google Meet"},
        watermark=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_36_night_shift_blur_jpeg_multi_event",
        header_title="Lịch Tuần Này",
        messages=[
            ("Minh", "Họp rà soát giao diện chốt dời sang 16h nhé.", "08:50"),
            ("Lan", "Còn Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Bến Sông nha.", "08:55"),
        ],
        expected_outcome="MULTI_EVENT_2",
        expected_field_contains={},
        theme="night_shift",
        blur_px=0.6,
        jpeg_quality=32,
        bottom_input_bar=True,
        expected_multi_count=2,
    ),
    SyntheticOcrCase(
        case_id="ocr_37_slack_dark_aubergine_bilingual",
        header_title="#product-sync · Slack",
        messages=[
            ("Minh", "Họp rà soát giao diện chốt move sang 3:30pm ở Phòng 12A nhé team.", "10:05"),
            ("Lan", "Sounds good, confirmed!", "10:07"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T15:30", "location": "12A"},
        theme="slack_dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_38_teams_violet_unread_divider",
        header_title="Microsoft Teams · Giao Diện",
        messages=[
            ("Huy", "Họp rà soát giao diện giữ 14h, switch sang Microsoft Teams và extend 30 mins nhé.", "11:12"),
            ("An", "Ok confirmed 30 mins trên Teams.", "11:14"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"end_at": "2026-12-17T16:00", "location": "Microsoft Teams"},
        theme="teams_light",
        date_divider="Unread messages · Today",
    ),
    SyntheticOcrCase(
        case_id="ocr_39_street_address_with_district_numbers",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm giữ 19h nhé, đổi địa điểm sang 125 Nguyễn Huệ, Quận 1.", "17:20"),
            ("Lan", "Ok chốt 125 Nguyễn Huệ, Quận 1 nha.", "17:22"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "125"},
    ),
    SyntheticOcrCase(
        case_id="ocr_40_tall_scrolling_8_turn_thread",
        header_title="Kỹ Thuật · Kênh Chung",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật tối thứ Sáu dời sang 21h được không mọi người?", "15:01"),
            ("Huy", "21h mình hơi sát giờ tan làm.", "15:03"),
            ("Minh", "Hay push back 30 mins thành 21h30 nhé?", "15:05"),
            ("Lan", "21h30 hợp lý đó, đổi sang họp Zoom cho ổn định.", "15:07"),
            ("Huy", "Ok 21h30 trên Zoom mình tham gia được.", "15:09"),
            ("An", "Nhớ remind 30 mins before để mở slide trước nha.", "15:11"),
            ("Minh", "Chốt 21h30 trên Zoom và nhắc 30m trước nhé team.", "15:13"),
            ("Lan", "Ok chốt!", "15:14"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:30", "location": "Zoom", "relative_reminder_minutes": "30"},
    ),
    SyntheticOcrCase(
        case_id="ocr_41_extreme_sepia_blur_q26_bilingual",
        header_title="Họp Giao Diện",
        messages=[
            ("Lan", "Họp rà soát giao diện push back 30 mins nha mọi người.", "09:40"),
            ("Minh", "Ok chốt lùi 30 phút thành 14h30.", "09:42"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T14:30"},
        theme="night_shift",
        blur_px=0.85,
        jpeg_quality=26,
    ),
    SyntheticOcrCase(
        case_id="ocr_42_stitched_five_screenshots_bilingual",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm thứ Sáu move sang 20h được không?", "16:00"),
            ("Lan", "20h hơi muộn, giữ 19h đi nhưng switch venue qua Quán Đèn Lồng nhé.", "16:03"),
            ("Huy", "Quán Đèn Lồng gần công ty, đi bộ qua được.", "16:05"),
            ("An", "Nhớ nhắc rời nhà trước 30 phút nha mọi người.", "16:08"),
            ("Minh", "Vậy chốt giữ 19h, đổi sang Quán Đèn Lồng và nhắc trước 30 phút nhé.", "16:10"),
            ("Lan", "Sounds good, ok chốt!", "16:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Đèn Lồng", "relative_reminder_minutes": "30"},
        screenshot_slices=((0, 2), (1, 3), (2, 4), (3, 5), (4, 6)),
        bottom_input_bar=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_43_shadow_vignette_camera_photo",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt đổi sang 20h15 tại Quán Vườn Trúc nhé.", "18:05"),
            ("Lan", "Ok chốt 20h15 ở Quán Vườn Trúc nha.", "18:07"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:15", "location": "Vườn Trúc"},
        shadow_vignette=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_44_tiny_10px_multi_tier_reminders",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Họp rà soát giao diện giữ 14h nhé, nhắc trước 1 tiếng và rời nhà trước 20 phút.", "09:15"),
            ("An", "Ok chốt nhắc trước 1 tiếng và 20 phút.", "09:17"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"relative_reminder_minutes": "20"},
        ultra_compact=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_45_telegram_dark_forwarded_header",
        header_title="Telegram · Kỹ Thuật",
        messages=[
            ("Lan", "Gọi điện đối tác kỹ thuật chốt dời sang 21h15 trên Google Meet nhé.", "19:30"),
            ("Minh", "Ok confirmed 21h15 Google Meet.", "19:32"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:15", "location": "Google Meet"},
        theme="telegram_dark",
        forwarded_header="Forwarded from Minh",
    ),
    SyntheticOcrCase(
        case_id="ocr_46_all_caps_urgent_vietnamese",
        header_title="THÔNG BÁO GẤP",
        messages=[
            ("Minh", "ĂN TỐI NHÓM SẢN PHẨM CHỐT DỜI SANG 20H30 TẠI QUÁN PHỐ MỚI NHÉ!", "17:50"),
            ("Lan", "OK CHỐT 20H30 QUÁN PHỐ MỚI!", "17:51"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:30", "location": "PHỐ MỚI"},
    ),
    SyntheticOcrCase(
        case_id="ocr_47_wide_desktop_crop_address_and_g_hour",
        header_title="Kênh Họp Dự Án — Desktop",
        messages=[
            ("Huy", "Họp rà soát giao diện chốt đổi sang 18g45 tại 125 Nguyễn Huệ, Quận 1 nhé mọi người.", "10:40"),
            ("An", "Ok chốt 18g45 ở 125 Nguyễn Huệ, Quận 1.", "10:42"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T18:45", "location": "125"},
        wide_desktop=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_48_extreme_tilt_4_2_deg_dark_jpeg_q28",
        header_title="Họp Giao Diện",
        messages=[
            ("Lan", "Họp rà soát giao diện push back 30 mins nha mọi người.", "08:50"),
            ("Minh", "Ok chốt 14h30 nhé.", "08:52"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T14:30"},
        theme="dark",
        rotate_deg=4.2,
        jpeg_quality=28,
    ),
    SyntheticOcrCase(
        case_id="ocr_49_whatsapp_green_regional_bua_mot",
        header_title="Nhóm Sản Phẩm",
        date_divider="Today",
        messages=[
            ("Vy", "Họp rà soát giao diện dời qua bữa mốt 3 giờ rưỡi chiều nha.", "09:10"),
            ("Khoa", "Ok chốt 15h30 tại Hẻm 42 Lê Lợi, Phường Bến Nghé giùm tui.", "09:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T15:30", "location": "42"},
        theme="whatsapp_green",
    ),
    SyntheticOcrCase(
        case_id="ocr_50_viber_purple_slang_cancel_be_keo",
        header_title="Đối Tác Miền Nam",
        messages=[
            ("Hùng", "Gọi điện đối tác bể kèo rồi mọi người ơi, hủy kèo luôn nhé.", "11:05"),
            ("Thảo", "Ok đồng ý hủy kèo nhé.", "11:07"),
        ],
        expected_outcome="PROPOSE_CANCEL",
        expected_field_contains={"status": "CANCELLED"},
        theme="viber_purple",
        compact=True,
        jpeg_quality=22,
    ),
    SyntheticOcrCase(
        case_id="ocr_51_extreme_neg_tilt_4_5_dark_7_ruoi_toi",
        header_title="Ăn Tối Nhóm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt dời sang 7 rưỡi tối thứ Sáu nhé.", "16:40"),
            ("Lan", "Ok chốt 19h30 tối thứ Sáu nha.", "16:42"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:30"},
        theme="dark",
        compact=True,
        rotate_deg=-4.5,
        jpeg_quality=26,
    ),
    SyntheticOcrCase(
        case_id="ocr_52_unread_badge_sepia_floor_address",
        header_title="Nhóm Sản Phẩm",
        date_divider="3 tin nhắn mới · Hôm nay",
        messages=[
            ("Thảo", "Khỏi dời giờ nha, Ăn tối nhóm sản phẩm giữ 19h nhưng đổi qua Tầng 5 TTTM Vincom nhé.", "14:20"),
            ("Tuấn", "Ok chốt Tầng 5 TTTM Vincom.", "14:22"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Vincom"},
        theme="night_shift",
        bottom_input_bar=True,
        shadow_vignette=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_53_glare_jpeg_q22_delay_shift",
        header_title="Họp Giao Diện",
        messages=[
            ("Khoa", "Họp rà soát giao diện dời xuống 20p nha cả nhà.", "13:15"),
            ("Mai", "Ok chốt 14h20 nhé.", "13:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T14:20"},
        theme="light_glare",
        jpeg_quality=22,
    ),
    SyntheticOcrCase(
        case_id="ocr_54_stitched_6_screenshots_multi_turn_and_reminders",
        header_title="Nhóm Sản Phẩm",
        date_divider="Hôm nay",
        messages=[
            ("Minh", "Tối thứ Sáu ăn tối nhóm sản phẩm mọi người đi đủ không?", "17:00"),
            ("Lan", "Đi đủ nhé, mà quán cũ đông quá.", "17:02"),
            ("Huy", "Hay đổi sang Quán Gió Mới cho thoáng?", "17:04"),
            ("An", "Quán Gió Mới gần công ty đó, tiện lắm.", "17:06"),
            ("Minh", "Vẫn giữ 19h đúng không mọi người?", "17:08"),
            ("Lan", "Đúng rồi, giữ nguyên 19h nhé.", "17:10"),
            ("Huy", "Vậy chốt Ăn tối nhóm sản phẩm giữ 19h, đổi qua Quán Gió Mới nha.", "17:12"),
            ("An", "Ok chốt Quán Gió Mới, nhắc tui trước 45 phút nhé.", "17:14"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Gió Mới", "relative_reminder_minutes": "45"},
        screenshot_slices=((0, 3), (1, 4), (2, 5), (3, 6), (4, 7), (5, 8)),
    ),
    SyntheticOcrCase(
        case_id="ocr_55_compound_shift_1_tieng_15_phut_clinic_room",
        header_title="Lịch Hẹn Dịch Vụ",
        date_divider="Today",
        messages=[
            ("Minh", "Họp rà soát giao diện delay 1 tiếng 15 phút nha mọi người.", "08:30"),
            ("Lan", "Ok chốt chuyển sang Phòng Khám 204 - Tầng 2 nhé.", "08:32"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T15:15", "location": "204"},
        theme="whatsapp_green",
    ),
    SyntheticOcrCase(
        case_id="ocr_56_dark_blur_0_7px_lecture_hall",
        header_title="Nhóm Thực Hành",
        messages=[
            ("Huy", "Họp rà soát giao diện giữ 14h, đổi sang Phòng B204 - Giảng đường 2 nhé.", "09:00"),
            ("An", "Ok chốt Phòng B204 - Giảng đường 2.", "09:02"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "B204"},
        theme="dark",
        blur_px=0.7,
    ),
    SyntheticOcrCase(
        case_id="ocr_57_weekday_date_mismatch_asks_from_screenshot",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt dời sang thứ Sáu ngày 19/12 lúc 19h nhé.", "10:15"),
            ("Lan", "Ok đã nhận.", "10:16"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
    ),
    SyntheticOcrCase(
        case_id="ocr_58_messenger_forwarded_compound_reminder_75m",
        header_title="Nhóm Sản Phẩm",
        forwarded_header="Chuyển tiếp từ Lan",
        reaction_pill="🔥 4",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm giữ 19h nha, nhớ rời nhà trước 1 tiếng 15 phút nhé.", "15:10"),
            ("An", "Ok chốt nhắc trước 1 tiếng 15 phút.", "15:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"relative_reminder_minutes": "75"},
        theme="messenger_mixed",
    ),
    SyntheticOcrCase(
        case_id="ocr_59_ultra_compact_320px_1day_reminder",
        header_title="Đối Tác Kỹ Thuật",
        messages=[
            ("Minh", "Gọi điện đối tác kỹ thuật giữ 20h nhé, nhắc mình trước 1 ngày nha.", "11:20"),
            ("Lan", "Ok nhắc trước 1 ngày.", "11:21"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"relative_reminder_minutes": "1440"},
        ultra_compact=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_60_three_events_single_screenshot",
        header_title="Lịch Tuần Này",
        date_divider="Hôm nay",
        messages=[
            ("Minh", "Họp rà soát giao diện chốt dời sang 15h30 thứ Năm nhé.", "16:00"),
            ("Lan", "Còn Ăn tối nhóm sản phẩm giữ 19h nhưng đổi sang Quán Gió Mới nha.", "16:02"),
            ("Huy", "Và Gọi điện đối tác kỹ thuật dời sang 21h tối thứ Sáu nhé.", "16:04"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={},
        expected_multi_count=3,
    ),
    SyntheticOcrCase(
        case_id="ocr_61_dark_self_correction_asterisk_and_venue",
        header_title="Nhóm Sản Phẩm",
        reaction_pill="❤️ 2",
        messages=[
            ("An", "Ăn tối nhóm sản phẩm dời sang 18h30 tại Quán Mây Xanh nhé.", "17:01"),
            ("An", "*19h30, nhầm quán, ý mình là Quán Mây Trắng nha.", "17:02"),
            ("Lan", "Ok chốt 19h30 tại Quán Mây Trắng.", "17:04"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:30", "location": "Mây Trắng"},
        theme="dark",
        jpeg_quality=32,
    ),
    SyntheticOcrCase(
        case_id="ocr_62_written_vietnamese_time_tilted_messenger",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt dời sang tám giờ tối nhé mọi người.", "15:10"),
            ("Lan", "Ok chốt tám giờ tối.", "15:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:00"},
        theme="messenger_mixed",
        rotate_deg=3.5,
    ),
    SyntheticOcrCase(
        case_id="ocr_63_shorthand_t6_16h_low_jpeg_watermark",
        header_title="Họp Giao Diện",
        messages=[
            ("An", "Họp rà soát giao diện chốt t6 16h nhé mn.", "10:15"),
            ("Huy", "Ok chốt t6 16h.", "10:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T16:00"},
        jpeg_quality=24,
        watermark=True,
        compact=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_64_group_vote_plus1_cross_turn_ampm_nightshift",
        header_title="Kỹ Thuật",
        messages=[
            ("Minh", "Họp rà soát giao diện dời sang 8h30 sáng thứ Sáu nhé?", "09:10"),
            ("Lan", "+1", "09:11"),
            ("Huy", "Ai cũng ok 8h30 rồi, chốt luôn nha.", "09:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T08:30"},
        theme="night_shift",
        bottom_input_bar=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_65_hybrid_google_meet_and_voi_multitier_slack",
        header_title="#product-sync",
        messages=[
            ("Thảo", "Họp rà soát giao diện giữ 14h nhưng chuyển qua họp online Google Meet, nhắc trước 45 phút với 15 phút nha.", "13:05"),
            ("Nam", "Ok chốt Google Meet.", "13:07"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={
            "location": "Google Meet",
            "relative_reminder_minutes": "15",
            "extra_relative_reminders_csv": "45",
        },
        theme="slack_dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_66_recalled_mid_thread_and_written_ambiguous_ask",
        header_title="Nhóm Dự Án",
        date_divider="Thứ Ba, 15/12/2026",
        recalled_after_first=True,
        messages=[
            ("An", "Ăn tối nhóm sản phẩm dời sang bảy giờ nhé.", "16:20"),
            ("Bình", "Khoan, 7h sáng hay 7h tối vậy bạn?", "16:22"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="dark",
        shadow_vignette=True,
    ),
    SyntheticOcrCase(
        case_id="ocr_67_whatsapp_delay_2h15m_and_venue_low_jpeg",
        header_title="Nhóm Đối Tác",
        messages=[
            ("Hùng", "Họp rà soát giao diện delay 2 tiếng 15 phút nha mọi người.", "11:10"),
            ("Lan", "Ok chốt lùi 2 tiếng 15 phút.", "11:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T16:15"},
        theme="whatsapp_light",
        jpeg_quality=26,
    ),
    SyntheticOcrCase(
        case_id="ocr_68_dark_blur_tilted_4field_date_time_venue_rem",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm chốt dời sang thứ Bảy 18h30 tại Quán Bếp Việt và nhắc trước 45 phút nhé.", "16:40"),
            ("An", "Ok chốt thứ Bảy 18h30 tại Quán Bếp Việt.", "16:41"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={
            "start_at": "2026-12-19T18:30",
            "location": "Bếp Việt",
            "relative_reminder_minutes": "45",
        },
        theme="dark",
        blur_px=0.6,
        rotate_deg=-3.2,
    ),
    SyntheticOcrCase(
        case_id="ocr_69_viber_purple_2day_and_30m_multitier_q24",
        header_title="Kỹ Thuật",
        messages=[
            ("Vy", "Gọi điện đối tác kỹ thuật giữ 20h nha, nhắc trước 2 ngày và 30 phút nhé.", "10:05"),
            ("Huy", "Ok chốt nhắc trước 2 ngày và 30 phút.", "10:06"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={
            "relative_reminder_minutes": "30",
            "extra_relative_reminders_csv": "2880",
        },
        theme="viber_purple",
        jpeg_quality=24,
    ),
    SyntheticOcrCase(
        case_id="ocr_70_two_part_stitch_pronoun_buoi_do_context",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Về Ăn tối nhóm sản phẩm thứ Sáu này nhé mọi người.", "17:00"),
            ("Lan", "Buổi đó dời sang 19h30 được không anh?", "17:02"),
            ("Huy", "Em thấy 19h30 ổn, đổi sang Quán Tre Việt đi.", "17:04"),
            ("Minh", "Ok chốt 19h30 tại Quán Tre Việt nha.", "17:05"),
        ],
        screenshot_slices=((0, 3), (2, 4)),
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:30", "location": "Tre Việt"},
    ),
    SyntheticOcrCase(
        case_id="ocr_71_teams_partial_negation_keep_time_only_room_601",
        header_title="Product Review",
        date_divider="Unread messages",
        bottom_input_bar=True,
        messages=[
            ("Quân", "Họp rà soát giao diện không đổi giờ nữa, chỉ đổi địa điểm qua Phòng 601 thôi nhé.", "14:15"),
            ("Lan", "Ok chốt Phòng 601.", "14:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Phòng 601"},
        theme="teams_light",
    ),
    SyntheticOcrCase(
        case_id="ocr_72_messenger_dark_sunday_19dec_mismatch_ask",
        header_title="Nhóm Sản Phẩm",
        reaction_pill="👍 2",
        messages=[
            ("Lan", "Ăn tối nhóm sản phẩm chốt dời sang Chủ Nhật ngày 19/12 lúc 19h nhé.", "18:10"),
            ("Hùng", "Ok đã ghi nhận.", "18:11"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_73_dark_numbered_list_2_events_single_bubble",
        header_title="Kế Hoạch Tuần",
        messages=[
            (
                "Minh",
                "Chốt lịch nhé: 1) Họp rà soát giao diện dời sang 15h30 2) Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Gió Mới nha.",
                "16:00",
            ),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={},
        expected_multi_count=2,
        theme="dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_74_whatsapp_bullets_written_time_and_2day_rem_2_events",
        header_title="Lịch Công Việc",
        messages=[
            ("Lan", "Họp rà soát giao diện chuyển sang ba giờ rưỡi chiều nha.", "14:10"),
            ("Huy", "Còn Gọi điện đối tác kỹ thuật giữ 20h, nhắc trước 2 ngày và 30 phút nhé.", "14:12"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={},
        expected_multi_count=2,
        theme="whatsapp_light",
    ),
    SyntheticOcrCase(
        case_id="ocr_75_multi_event_valid_plus_recurring_locked",
        header_title="Nhóm Vận Hành",
        messages=[
            ("An", "Ăn tối nhóm sản phẩm dời sang 20h nhé.", "17:10"),
            ("Bình", "Còn Điểm tin đầu ngày chốt gấp dời sang 10h sáng nhé.", "17:12"),
        ],
        expected_outcome="MULTI_EVENT_2",
        expected_field_contains={},
        expected_multi_count=2,
        expected_multi_outcomes=("PROPOSE_UPDATE", "NEEDS_CLARIFICATION"),
        theme="teams_light",
    ),
    SyntheticOcrCase(
        case_id="ocr_76_light_glare_standalone_asterisk_correction",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("An", "Ăn tối nhóm sản phẩm dời sang 18h30 tại Quán Bếp Việt nhé.", "18:00"),
            ("An", "*19h30", "18:01"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:30", "location": "Bếp Việt"},
        theme="light_glare",
    ),
    SyntheticOcrCase(
        case_id="ocr_77_q22_tilted_4deg_delay_2h15m_excuse_guard",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Hùng", "Họp rà soát giao diện delay 2 tiếng 15 phút nha vì trước đó mình bận đi Ăn tối nhóm sản phẩm.", "10:15"),
            ("Lan", "Ok chốt lùi 2 tiếng 15 phút.", "10:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T16:15"},
        jpeg_quality=22,
        rotate_deg=4.0,
    ),
    SyntheticOcrCase(
        case_id="ocr_78_three_part_stitch_6_turns_venue_and_reminder",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Mọi người ơi lịch Ăn tối nhóm sản phẩm thứ Sáu này sao rồi?", "17:00"),
            ("Lan", "Mình thấy 20h hơi muộn, vẫn giữ 19h nhé.", "17:01"),
            ("Huy", "Vậy giữ 19h nhưng đổi sang Quán Tre Việt cho rộng.", "17:02"),
            ("An", "Đồng ý Quán Tre Việt, nhớ nhắc trước 45 phút nha.", "17:03"),
            ("Vy", "+1", "17:04"),
            ("Minh", "Ok chốt 19h tại Quán Tre Việt và nhắc trước 45 phút nhé.", "17:05"),
        ],
        screenshot_slices=((0, 3), (2, 5), (4, 6)),
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Tre Việt", "relative_reminder_minutes": "45"},
    ),
    SyntheticOcrCase(
        case_id="ocr_79_zalo_q22_chained_14h30_plus_30m_tilted",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Nam", "Họp rà soát giao diện chốt dời sang 14h30 nhé.", "09:10"),
            ("Linh", "Thôi lùi thêm 30 phút nữa đi cho chắc nha mọi người.", "09:12"),
            ("Nam", "Ok chốt vậy nhé!", "09:13"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T15:00"},
        jpeg_quality=22,
        rotate_deg=2.8,
    ),
    SyntheticOcrCase(
        case_id="ocr_80_messenger_old_orthography_huy_keo_cancel",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Mai", "Ăn tối nhóm sản phẩm huỷ kèo nha cả nhà, tuần này ai cũng bận hết rồi.", "16:20"),
            ("Minh", "Ok vậy huỷ nha.", "16:21"),
        ],
        expected_outcome="PROPOSE_CANCEL",
        expected_field_contains={"status": "CANCELLED"},
        theme="messenger_blue",
    ),
    SyntheticOcrCase(
        case_id="ocr_81_whatsapp_dark_extend_duration_30m",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Vy", "Ăn tối nhóm sản phẩm giữ 19h nha, nhưng kéo dài thêm 30 phút nhé.", "17:30"),
            ("An", "Ok chốt kéo dài thêm 30 phút.", "17:31"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"end_at": "2026-12-18T21:30"},
        theme="dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_82_telegram_dark_three_speaker_veto_resolve",
        header_title="Nhóm Sản Phẩm",
        date_divider="Forwarded from Minh",
        messages=[
            ("An", "Ăn tối nhóm sản phẩm đổi sang 20h nhé?", "18:00"),
            ("Bình", "20h em bận mất rồi, 19h30 đi mọi người.", "18:02"),
            ("Chi", "Ok chốt 19h30 nhé!", "18:03"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:30"},
        theme="telegram_dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_83_slack_dark_tilted_19_gio_kem_15_doi_wa",
        header_title="#product-team",
        messages=[
            ("Thảo", "Ăn tối nhóm sản phẩm chốt 19 giờ kém 15, đổi wa Quán Sông Xanh nha.", "16:50"),
            ("Huy", "Ok chốt Quán Sông Xanh.", "16:51"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T18:45", "location": "Sông Xanh"},
        theme="slack_dark",
        rotate_deg=3.5,
    ),
    SyntheticOcrCase(
        case_id="ocr_84_viber_purple_vague_gan_8h_unconfirmed_ask",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Lan", "Ăn tối nhóm sản phẩm gặp nhau tầm gần 8h tối nha, để xem lại chứ chưa chốt hẳn đâu.", "15:15"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="viber_purple",
        jpeg_quality=24,
    ),
    SyntheticOcrCase(
        case_id="ocr_85_dark_uncancel_reschedule_16h",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Nam", "Họp rà soát giao diện hủy đi nhé.", "10:05"),
            ("Lan", "Khoan, đừng hủy, dời sang 16h nhé.", "10:06"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T16:00"},
        theme="dark",
    ),
    SyntheticOcrCase(
        case_id="ocr_86_q20_tilted_neg4deg_tuan_sau_nua",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện đổi sang thứ Năm tuần sau nữa lúc 15h nhé.", "11:10"),
            ("An", "Ok chốt thứ Năm tuần sau nữa 15h.", "11:11"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-31T15:00"},
        jpeg_quality=20,
        rotate_deg=-4.2,
    ),
    SyntheticOcrCase(
        case_id="ocr_87_night_shift_lui_1_tieng_ruoi_and_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm lùi 1 tiếng rưỡi và đổi sang Quán Bếp Xưa nhé.", "16:40"),
            ("Mai", "Ok chốt Quán Bếp Xưa.", "16:41"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:30", "location": "Bếp Xưa"},
        theme="night_shift",
    ),
    SyntheticOcrCase(
        case_id="ocr_88_whatsapp_sgt_timezone_and_reminder",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Tuấn", "Họp rà soát giao diện đối tác chốt dời sang 16h SGT thứ Năm, nhắc trước 45 phút nhé.", "14:20"),
            ("Linh", "Ok chốt 16h SGT và nhắc trước 45 phút.", "14:21"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T15:00", "relative_reminder_minutes": "45"},
        theme="whatsapp_green",
        jpeg_quality=24,
    ),
    SyntheticOcrCase(
        case_id="ocr_89_two_part_stitch_reply_quote_chot_lai_la",
        header_title="Nhóm Sản Phẩm",
        reply_quote="Trả lời Minh: Ăn tối thứ Sáu 19h",
        messages=[
            ("An", "Ăn tối nhóm sản phẩm dời sang 19h30 ở Quán Phố Cổ nha.", "17:10"),
            ("An", "À nhầm, đổi lại thành 20h ở Quán Vườn Trúc nhé.", "17:12"),
            ("Vy", "Ok chốt 20h Quán Vườn Trúc.", "17:13"),
        ],
        screenshot_slices=((0, 2), (1, 3)),
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T20:00", "location": "Vườn Trúc"},
    ),
    SyntheticOcrCase(
        case_id="ocr_90_dark_low_contrast_vague_dau_gio_chieu_ask",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Nam", "Họp rà soát giao diện dời sang đầu giờ chiều thứ Năm nhé.", "09:45"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="dark_low_contrast",
    ),
    SyntheticOcrCase(
        case_id="ocr_91_telegram_dark_tilted_unaccented_k_huy_nua",
        header_title="Nhom Giao Dien",
        messages=[
            ("Nam", "Huy buoi hop ra soat giao dien thu Nam di nha.", "10:12"),
            ("Lan", "Thoi k huy nua, doi sang 15h30 nhe.", "10:13"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T15:30"},
        theme="telegram_dark",
        rotate_deg=-3.6,
    ),
    SyntheticOcrCase(
        case_id="ocr_92_whatsapp_q20_20h_kem_10_and_1h30p_reminder",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Lan", "Ăn tối nhóm sản phẩm đổi sang 20h kém 10, nhắc trước 1h30p nhé.", "17:20"),
            ("An", "Ok chốt 20h kém 10.", "17:21"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T19:50", "relative_reminder_minutes": "90"},
        theme="whatsapp_green",
        jpeg_quality=20,
    ),
    SyntheticOcrCase(
        case_id="ocr_93_viber_purple_tilted_mung_2_1_cross_year",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện dời sang mùng 2/1 lúc 14h30 nhé.", "11:05"),
            ("Huy", "Ok chốt mùng 2/1.", "11:06"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2027-01-02T14:30"},
        theme="viber_purple",
        rotate_deg=3.8,
    ),
    SyntheticOcrCase(
        case_id="ocr_94_teams_blur_online_to_phong_301",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Linh", "Họp rà soát giao diện chuyển từ online sang gặp trực tiếp ở Phòng 301 nhé.", "08:50"),
            ("Tuấn", "Ok chốt Phòng 301.", "08:51"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "301"},
        theme="teams_light",
        blur_px=0.5,
    ),
    SyntheticOcrCase(
        case_id="ocr_95_slack_dark_q22_hop_2_tieng_ruoi",
        header_title="#design-review",
        messages=[
            ("Nam", "Họp rà soát giao diện giữ 14h thứ Năm nhưng họp 2 tiếng rưỡi nhé.", "13:10"),
            ("Mai", "Ok chốt họp 2 tiếng rưỡi.", "13:11"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"end_at": "2026-12-17T16:30"},
        theme="slack_dark",
        jpeg_quality=22,
    ),
    SyntheticOcrCase(
        case_id="ocr_96_night_shift_invalid_date_31_11_ask",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện dời sang ngày 31/11 lúc 14h nhé.", "15:40"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="night_shift",
    ),
    SyntheticOcrCase(
        case_id="ocr_97_dark_tilted_lui_lai_1_ngay_15h",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Nam", "Họp rà soát giao diện lùi lại 1 ngày lúc 15h nhé.", "09:15"),
            ("Lan", "Ok chốt lùi lại 1 ngày 15h.", "09:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T15:00"},
        theme="dark",
        rotate_deg=-3.4,
    ),
    SyntheticOcrCase(
        case_id="ocr_98_whatsapp_q20_day_som_len_1_ngay_and_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm đẩy sớm lên 1 ngày và đổi sang Quán Bếp Xanh nha.", "16:30"),
            ("An", "Ok chốt Quán Bếp Xanh.", "16:31"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T19:00", "location": "Bếp Xanh"},
        theme="whatsapp_green",
        jpeg_quality=20,
    ),
    SyntheticOcrCase(
        case_id="ocr_99_telegram_dark_q22_hom_sau_16h_hop_gon_45p",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện dời sang hôm sau lúc 16h, họp gọn trong 45 phút nhé.", "11:20"),
            ("Linh", "Ok chốt hôm sau 16h họp gọn 45 phút.", "11:21"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T16:00", "end_at": "2026-12-18T16:45"},
        theme="telegram_dark",
        jpeg_quality=22,
    ),
    SyntheticOcrCase(
        case_id="ocr_100_viber_purple_tilted_vague_som_hon_may_ngay_ask",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Nam", "Họp rà soát giao diện dời lên sớm hơn mấy ngày nhé.", "14:05"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="viber_purple",
        rotate_deg=3.2,
    ),
    SyntheticOcrCase(
        case_id="ocr_101_dark_tilted_lui_lai_1_tuan",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Nam", "Họp rà soát giao diện lùi lại 1 tuần nhé.", "09:20"),
            ("Lan", "Ok chốt lùi lại 1 tuần.", "09:21"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-24T14:00"},
        theme="dark",
        rotate_deg=-3.5,
    ),
    SyntheticOcrCase(
        case_id="ocr_102_whatsapp_q20_hom_truoc_15h",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện dời lên hôm trước lúc 15h nhé.", "10:15"),
            ("An", "Ok chốt hôm trước 15h.", "10:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-16T15:00"},
        theme="whatsapp_green",
        jpeg_quality=20,
    ),
    SyntheticOcrCase(
        case_id="ocr_103_viber_purple_nhac_truoc_hai_tieng",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Vy", "Ăn tối nhóm sản phẩm vẫn 19h thứ Sáu, nhắc trước hai tiếng nha.", "16:40"),
            ("Huy", "Ok chốt nhắc trước hai tiếng.", "16:41"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"relative_reminder_minutes": "120"},
        theme="viber_purple",
        jpeg_quality=24,
    ),
    SyntheticOcrCase(
        case_id="ocr_104_slack_dark_q22_lui_lai_hai_ngay",
        header_title="#design-review",
        messages=[
            ("Linh", "Họp rà soát giao diện lùi lại hai ngày nhé.", "13:30"),
            ("Tuấn", "Ok chốt lùi lại hai ngày.", "13:31"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-19T14:00"},
        theme="slack_dark",
        jpeg_quality=22,
    ),
    SyntheticOcrCase(
        case_id="ocr_105_telegram_dark_day_som_len_1_tuan_and_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm đẩy sớm lên 1 tuần và đổi sang Quán Tre Việt nha.", "17:10"),
            ("Mai", "Ok chốt Quán Tre Việt.", "17:11"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-11T19:00", "location": "Tre Việt"},
        theme="telegram_dark",
        rotate_deg=2.8,
    ),
    SyntheticOcrCase(
        case_id="ocr_106_teams_blur_non_leap_29_02_2027_ask",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện dời sang ngày 29/02/2027 lúc 14h nhé.", "11:05"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="teams_light",
        blur_px=0.5,
    ),
    SyntheticOcrCase(
        case_id="ocr_107_dark_tilted_14h30_toi_16h_ruoi",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện dời sang 14h30 tới 16h rưỡi nhé.", "09:15"),
            ("Lan", "Ok chốt 14h30 tới 16h rưỡi.", "09:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T14:30", "end_at": "2026-12-17T16:30"},
        theme="dark",
        rotate_deg=-3.4,
    ),
    SyntheticOcrCase(
        case_id="ocr_108_whatsapp_q20_nhac_som_45_phut",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm nhắc sớm 45 phút nhé.", "14:20"),
            ("An", "Ok chốt nhắc sớm 45 phút.", "14:21"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"relative_reminder_minutes": "45"},
        theme="whatsapp_green",
        jpeg_quality=20,
    ),
    SyntheticOcrCase(
        case_id="ocr_109_viber_purple_mung_5_thang_sau_14h",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện dời sang mùng 5 tháng sau lúc 14h nhé.", "15:10"),
            ("Vy", "Ok chốt mùng 5 tháng sau 14h.", "15:11"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2027-01-05T14:00"},
        theme="viber_purple",
        jpeg_quality=24,
    ),
    SyntheticOcrCase(
        case_id="ocr_110_slack_dark_q22_14h_kem_15_den_15h30",
        header_title="#design-review",
        messages=[
            ("Linh", "Họp rà soát giao diện đổi sang 14h kém 15 đến 15h30 nhé.", "13:05"),
            ("Tuấn", "Ok chốt 14h kém 15 đến 15h30.", "13:06"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-17T13:45", "end_at": "2026-12-17T15:30"},
        theme="slack_dark",
        jpeg_quality=22,
    ),
    SyntheticOcrCase(
        case_id="ocr_111_telegram_dark_19h_ruoi_21h_ruoi_and_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm dời sang 19h rưỡi - 21h rưỡi và đổi sang Quán Bếp Việt nha.", "17:25"),
            ("Mai", "Ok chốt Quán Bếp Việt.", "17:26"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={
            "start_at": "2026-12-18T19:30",
            "end_at": "2026-12-18T21:30",
            "location": "Bếp Việt",
        },
        theme="telegram_dark",
        rotate_deg=2.9,
    ),
    SyntheticOcrCase(
        case_id="ocr_112_teams_blur_approx_tam_15h_gi_do_ask",
        header_title="Nhóm Giao Diện",
        messages=[
            ("Lan", "Họp rà soát giao diện dời sang tầm 15h gì đó nhé.", "10:40"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
        theme="teams_light",
        blur_px=0.5,
    ),
]


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _render_chat_html(
    case: SyntheticOcrCase,
    messages: list[tuple[str, str, str]] | None = None,
    *,
    show_reply_quote: bool = True,
) -> str:
    msgs = messages if messages is not None else case.messages
    bubbles = []
    if case.date_divider:
        bubbles.append(f'<div class="date-sep"><span>{case.date_divider}</span></div>')
    for idx, (speaker, text, btime) in enumerate(msgs):
        side = "right" if idx % 2 == 1 else "left"
        react = (
            f'<div class="react">{case.reaction_pill}</div>'
            if case.reaction_pill and idx == len(msgs) - 1
            else ""
        )
        quote_html = (
            f'<div class="reply-quote">{case.reply_quote}</div>'
            if show_reply_quote and case.reply_quote and idx == 0
            else ""
        )
        fwd_html = (
            f'<div class="fwd-hdr">{case.forwarded_header}</div>'
            if case.forwarded_header and idx == 0
            else ""
        )
        bubbles.append(
            f"""
            <div class="msg {side}">
              <div class="bubble">
                {fwd_html}
                {quote_html}
                <div class="txt">{speaker}: {text}</div>
                <div class="meta">{btime} · Đã xem</div>
                {react}
              </div>
            </div>
            """
        )
        if case.sticker_after_first and idx == 0:
            bubbles.append(
                '<div class="msg left"><div class="sticker-card">🐱 [Sticker] OK!</div></div>'
            )
        if case.recalled_after_first and idx == 0:
            bubbles.append(
                '<div class="msg left"><div class="recalled-card">Tin nhắn đã được thu hồi</div></div>'
                '<div class="msg right"><div class="recalled-card">[Hình ảnh]</div></div>'
            )

    if case.theme == "dark":
        body_bg, header_bg, header_fg = "#0f172a", "#1e293b", "#f8fafc"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#1f2937", "#1e3a5f", "#f1f5f9", "#94a3b8"
        sep_bg, sep_fg = "#334155", "#cbd5e1"
    elif case.theme == "dark_low_contrast":
        body_bg, header_bg, header_fg = "#18181b", "#27272a", "#a1a1aa"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#27272a", "#263240", "#9ca3af", "#71717a"
        sep_bg, sep_fg = "#27272a", "#71717a"
        txt_r_fg, meta_r_fg = txt_fg, meta_fg
    elif case.theme == "messenger_mixed":
        body_bg, header_bg, header_fg = "#f8fafc", "#4f46e5", "#ffffff"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#e2e8f0", "#4f46e5", "#0f172a", "#475569"
        txt_r_fg, meta_r_fg = "#ffffff", "#e0e7ff"
        sep_bg, sep_fg = "#cbd5e1", "#334155"
    elif case.theme == "light_glare":
        body_bg, header_bg, header_fg = "#f4f6f8", "#cbd5e1", "#64748b"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#eef2f6", "#e6edf5", "#7b8794", "#9aa5b1"
        txt_r_fg, meta_r_fg = "#7b8794", "#9aa5b1"
        sep_bg, sep_fg = "#e2e8f0", "#94a3b8"
    elif case.theme == "night_shift":
        body_bg, header_bg, header_fg = "#f6e7c8", "#c28538", "#fffbeb"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#fdf3dc", "#f7dfb0", "#5a4224", "#8c6d46"
        txt_r_fg, meta_r_fg = "#5a4224", "#8c6d46"
        sep_bg, sep_fg = "#e8d2a6", "#6b4f2d"
    elif case.theme == "slack_dark":
        body_bg, header_bg, header_fg = "#1a1d21", "#3f0e40", "#ffffff"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#222529", "#2b2438", "#e8e8e8", "#ababad"
        txt_r_fg, meta_r_fg = "#e8e8e8", "#ababad"
        sep_bg, sep_fg = "#35373b", "#d1d2d3"
    elif case.theme == "teams_light":
        body_bg, header_bg, header_fg = "#f5f5f5", "#464775", "#ffffff"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#ffffff", "#e8ebfa", "#242424", "#616161"
        txt_r_fg, meta_r_fg = "#242424", "#616161"
        sep_bg, sep_fg = "#e0e0e0", "#464775"
    elif case.theme == "telegram_dark":
        body_bg, header_bg, header_fg = "#0e1621", "#17212b", "#f5f5f5"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#182533", "#2b5278", "#f5f5f5", "#7f91a4"
        txt_r_fg, meta_r_fg = "#f5f5f5", "#a3c0dc"
        sep_bg, sep_fg = "#182533", "#a3c0dc"
    elif case.theme == "whatsapp_green":
        body_bg, header_bg, header_fg = "#efeae2", "#008069", "#ffffff"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#ffffff", "#d9fdd3", "#111b21", "#667781"
        txt_r_fg, meta_r_fg = "#111b21", "#667781"
        sep_bg, sep_fg = "#ffffff", "#54656f"
    elif case.theme == "viber_purple":
        body_bg, header_bg, header_fg = "#f3f1fb", "#7360f2", "#ffffff"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#ffffff", "#7360f2", "#1e1b4b", "#6b7280"
        txt_r_fg, meta_r_fg = "#ffffff", "#e0e7ff"
        sep_bg, sep_fg = "#e4e0fa", "#4338ca"
    else:
        body_bg, header_bg, header_fg = "#e8eef5", "#145da0", "#ffffff"
        bub_l_bg, bub_r_bg, txt_fg, meta_fg = "#ffffff", "#dbeafe", "#111827", "#64748b"
        sep_bg, sep_fg = "#cbd5e1", "#334155"
        txt_r_fg, meta_r_fg = txt_fg, meta_fg

    if case.theme == "dark":
        txt_r_fg, meta_r_fg = txt_fg, meta_fg

    width_px = 320 if case.ultra_compact else (760 if case.wide_desktop else (360 if case.compact else 460))
    font_px = 10 if case.ultra_compact else (12 if case.compact else 18)
    pad_px = "6px 8px" if case.ultra_compact else ("7px 9px" if case.compact else "12px 14px")
    frame_styles = []
    if case.rotate_deg:
        frame_styles.append(f"transform: rotate({case.rotate_deg}deg); transform-origin: center center; margin: 16px;")
    if case.blur_px:
        frame_styles.append(f"filter: blur({case.blur_px}px);")
    wrap_style = " ".join(frame_styles)
    if case.wallpaper:
        bg_css = "linear-gradient(135deg, #0f172a 0%, #1e1b4b 50%, #172554 100%)"
    elif case.watermark:
        bg_css = "repeating-linear-gradient(45deg, #e8eef5, #e8eef5 10px, #dce5f0 10px, #dce5f0 12px)"
    else:
        bg_css = body_bg

    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8" />
<style>
  body {{ margin: 0; background: {bg_css}; font-family: "Segoe UI", Arial, sans-serif; width: {width_px}px; }}
  .frame {{ {wrap_style} }}
  .status-bar {{ background: {header_bg}; color: {header_fg}; font-size: 12px; padding: 6px 14px; display: flex; justify-content: space-between; }}
  .chat-header {{ background: {header_bg}; color: {header_fg}; padding: 8px 14px 12px; font-weight: 700; font-size: 16px; }}
  .body {{ padding: 14px 12px 20px; display: flex; flex-direction: column; gap: 10px; }}
  .date-sep {{ text-align: center; margin: 2px 0; }}
  .date-sep span {{ background: {sep_bg}; color: {sep_fg}; font-size: 11px; padding: 3px 10px; border-radius: 99px; }}
  .msg {{ display: flex; }}
  .msg.left {{ justify-content: flex-start; }}
  .msg.right {{ justify-content: flex-end; }}
  .bubble {{ background: {bub_l_bg}; color: {txt_fg}; padding: {pad_px}; border-radius: 12px; max-width: 92%; box-shadow: 0 1px 2px rgba(0,0,0,0.12); }}
  .msg.right .bubble {{ background: {bub_r_bg}; color: {txt_r_fg}; }}
  .reply-quote {{ font-size: 12px; border-left: 3px solid #38bdf8; padding-left: 8px; margin-bottom: 6px; color: {meta_fg}; }}
  .sticker-card {{ background: #fef3c7; color: #92400e; padding: 10px 14px; border-radius: 14px; font-weight: 700; font-size: 14px; }}
  .recalled-card {{ background: #e2e8f0; color: #64748b; padding: 8px 12px; border-radius: 12px; font-style: italic; font-size: 13px; }}
  .fwd-hdr {{ font-size: 11px; color: #6ab2f2; margin-bottom: 4px; font-style: italic; }}
  .vignette-overlay {{ position: fixed; inset: 0; pointer-events: none; background: linear-gradient(125deg, rgba(15,23,42,0.0) 35%, rgba(15,23,42,0.28) 100%); }}
  .txt {{ font-size: {font_px}px; line-height: 1.45; }}
  .meta {{ font-size: 10px; color: {meta_fg}; margin-top: 4px; text-align: right; }}
  .msg.right .meta {{ color: {meta_r_fg}; }}
  .react {{ font-size: 11px; color: {meta_fg}; margin-top: 3px; }}
  .input-bar {{ background: #ffffff; border-top: 1px solid #cbd5e1; padding: 10px 12px; display: flex; justify-content: space-between; align-items: center; color: #64748b; font-size: 14px; }}
</style></head>
<body>
  <div class="frame">
    <div class="status-bar"><span>09:41</span><span>5G 98%</span></div>
    <div class="chat-header">{case.header_title}</div>
    <div class="body">{"".join(bubbles)}</div>
    {('<div class="input-bar"><span>Nhập tin nhắn...</span><span>Gửi</span></div>' if case.bottom_input_bar else '')}
  </div>
  {('<div class="vignette-overlay"></div>' if case.shadow_vignette else '')}
</body></html>"""


def _launch_browser(pw: Any) -> Browser:
    for kwargs in (
        {"channel": "chrome", "headless": True},
        {"channel": "msedge", "headless": True},
        {"headless": True},
    ):
        try:
            return pw.chromium.launch(**kwargs)  # type: ignore[no-any-return]
        except Exception:
            continue
    raise RuntimeError("No local browser found to render synthetic OCR screenshots")


def run_ocr_benchmark(engine: str = "winrt", use_batch_stitch: bool = True) -> dict[str, Any]:
    events, _ = parse_ics_bytes(load_demo_ics_bytes())
    rows: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        img_paths: dict[str, list[Path]] = {}
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            for case in CASES:
                scale = 1 if (case.compact or case.ultra_compact) else 2
                width = 320 if case.ultra_compact else (760 if case.wide_desktop else (360 if case.compact else 460))
                ctx = browser.new_context(viewport={"width": width, "height": 520}, device_scale_factor=scale)
                page = ctx.new_page()
                slices = case.screenshot_slices or ((0, len(case.messages)),)
                paths: list[Path] = []
                for idx, (s_start, s_end) in enumerate(slices):
                    page.set_content(
                        _render_chat_html(
                            case,
                            case.messages[s_start:s_end],
                            show_reply_quote=(idx == 0),
                        ),
                        wait_until="load",
                    )
                    if case.jpeg_quality is not None:
                        out = tmp_dir / f"{case.case_id}_p{idx}.jpg"
                        page.screenshot(path=str(out), full_page=True, type="jpeg", quality=case.jpeg_quality)
                    else:
                        out = tmp_dir / f"{case.case_id}_p{idx}.png"
                        page.screenshot(path=str(out), full_page=True)
                    paths.append(out)
                img_paths[case.case_id] = paths
                ctx.close()
            browser.close()

        for case in CASES:
            raw_list = [p.read_bytes() for p in img_paths[case.case_id]]
            expected_text = "\n".join(f"{spk}: {txt}" for spk, txt, _ in case.messages)
            t0 = time.perf_counter()
            if len(raw_list) == 1:
                res = extract_chat_from_image(raw_list[0], engine=engine)
            elif use_batch_stitch:
                from slotmend.ocr.vision_ocr import extract_chat_from_images

                res = extract_chat_from_images(raw_list, engine=engine)
            else:
                parts = [extract_chat_from_image(b, engine=engine) for b in raw_list]
                ok_parts = [p.chat_text for p in parts if p.ok and p.chat_text]
                res = parts[0].model_copy(
                    update={"ok": bool(ok_parts), "chat_text": "\n".join(ok_parts)}
                )
            ms = round((time.perf_counter() - t0) * 1000, 1)

            cer = (
                round(_levenshtein(expected_text.lower(), res.chat_text.lower()) / max(1, len(expected_text)), 4)
                if res.ok
                else 1.0
            )
            e2e_ok = False
            got_outcome = "OCR_FAILED"
            if res.ok and case.expected_multi_count is not None:
                batch_res = analyze_multi_event_chat(
                    AnalyzeChatRequest(
                        chat_text=res.chat_text,
                        reference_date=case.reference_date,
                        timezone="Asia/Ho_Chi_Minh",
                    ),
                    events,
                )
                got_outcome = f"MULTI_EVENT_{len(batch_res.proposals)}"
                if case.expected_multi_outcomes is not None:
                    outcomes_ok = sorted(p.outcome.value for p in batch_res.proposals) == sorted(
                        case.expected_multi_outcomes
                    )
                    if outcomes_ok and "NEEDS_CLARIFICATION" in case.expected_multi_outcomes:
                        # Ensure recurring-locked test actually detected the recurring event reason
                        outcomes_ok = any(
                            p.outcome.value == "NEEDS_CLARIFICATION"
                            and "lặp" in (p.clarification_question or "").lower()
                            for p in batch_res.proposals
                        )
                else:
                    outcomes_ok = all(p.outcome.value == "PROPOSE_UPDATE" for p in batch_res.proposals)
                e2e_ok = (
                    batch_res.is_multi_event
                    and len(batch_res.proposals) == case.expected_multi_count
                    and outcomes_ok
                )
            elif res.ok:
                prop = analyze_chat_against_calendar(
                    AnalyzeChatRequest(
                        chat_text=res.chat_text,
                        reference_date=case.reference_date,
                        timezone="Asia/Ho_Chi_Minh",
                    ),
                    events,
                )
                got_outcome = prop.outcome.value
                if got_outcome == case.expected_outcome:
                    e2e_ok = True
                    by_field = {fc.field: str(fc.after or "") for fc in prop.field_changes if fc.kind.value == "CHANGE"}

                    def _fold(s: str) -> str:
                        n = unicodedata.normalize("NFKD", s.replace("đ", "d").replace("Đ", "D"))
                        return "".join(c for c in n if unicodedata.category(c) != "Mn").lower()

                    for field, needle in case.expected_field_contains.items():
                        if _fold(needle) not in _fold(by_field.get(field, "")):
                            e2e_ok = False
                            break

            rows.append(
                {
                    "case_id": case.case_id,
                    "theme": case.theme,
                    "parts": len(raw_list),
                    "ocr_ok": res.ok,
                    "model": res.model,
                    "latency_ms": ms,
                    "cer": cer,
                    "e2e_match": e2e_ok,
                    "expected_outcome": case.expected_outcome,
                    "got_outcome": got_outcome,
                    "extracted_preview": res.chat_text[:140],
                }
            )

    ocr_ok_count = sum(1 for r in rows if r["ocr_ok"])
    e2e_count = sum(1 for r in rows if r["e2e_match"])
    avg_cer = round(sum(r["cer"] for r in rows) / max(1, len(rows)), 4)
    avg_ms = round(sum(r["latency_ms"] for r in rows) / max(1, len(rows)), 1)
    hard_rows = [r for r in rows if int(r["case_id"].split("_")[1]) >= 9]
    hard_cer = round(sum(r["cer"] for r in hard_rows) / max(1, len(hard_rows)), 4)
    hard_e2e = sum(1 for r in hard_rows if r["e2e_match"])
    return {
        "engine": engine,
        "total": len(rows),
        "ocr_extracted": ocr_ok_count,
        "e2e_proposal_matched": e2e_count,
        "avg_cer": avg_cer,
        "hard_subset_e2e": f"{hard_e2e}/{len(hard_rows)}",
        "hard_subset_avg_cer": hard_cer,
        "avg_latency_ms": avg_ms,
        "cases": rows,
    }


if __name__ == "__main__":
    report = run_ocr_benchmark("winrt")
    print(json.dumps(report, indent=2, ensure_ascii=False))
