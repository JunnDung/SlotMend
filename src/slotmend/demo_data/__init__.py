"""Synthetic self-authored demo calendar and sample Vietnamese chats (no real user data)."""

from __future__ import annotations

import sys
from pathlib import Path


def _resolve_demo_ics_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(str(meipass)) / "slotmend" / "demo_data" / "demo_calendar.ics"
        if bundled.exists():
            return bundled
    return Path(__file__).parent / "demo_calendar.ics"


DEMO_ICS_PATH = _resolve_demo_ics_path()

DEMO_CHAT_PRESETS: list[dict[str, str]] = [
    {
        "id": "demo-main-keep-time-change-place",
        "title": "Demo chính: Đề xuất 20h, chốt giữ 19h và đổi quán",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm hay là dời sang 20:00 được không?\n"
            "Lan: 20h hơi muộn với mình, thôi giữ 19h đi nhưng đổi sang Quán Bếp Xanh nhé.\n"
            "Minh: Ok chốt giữ 19h, đổi sang Quán Bếp Xanh nha. Nhớ rời nhà trước 30 phút."
        ),
    },
    {
        "id": "demo-reschedule-conflict",
        "title": "Dời giờ gây xung đột lịch khác (chỉ cảnh báo)",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "Hà: Buổi ăn tối nhóm sản phẩm tối thứ Sáu chốt dời sang 20:30 nhé."
        ),
    },
    {
        "id": "demo-cancel-confirmed",
        "title": "Hủy cuộc hẹn có xác nhận",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "Tùng: Cà phê cuối tuần ở Tiệm Góc Nắng tuần này bận đột xuất, hủy nhé mọi người.\n"
            "Lan: Ok chốt hủy nha."
        ),
    },
    {
        "id": "demo-ambiguous-7h",
        "title": "Cần hỏi: Giờ mơ hồ '7 giờ' không rõ sáng/tối",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "Nam: Chốt dời Họp rà soát giao diện sang 7 giờ nhé."
        ),
    },
    {
        "id": "demo-recurring-guard",
        "title": "Sự kiện lặp lại (giữ nguyên, báo chưa hỗ trợ)",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "An: Điểm tin đầu ngày chốt dời sang 09:30 nha."
        ),
    },
    {
        "id": "demo-multi-event-batch",
        "title": "Đa cuộc hẹn: Tách 2 lịch trong cùng 1 đoạn chat để duyệt từng mục",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "Minh: Họp rà soát giao diện chốt dời sang thứ Sáu 15h30 nhé.\n"
            "Lan: Còn Ăn tối nhóm sản phẩm vẫn giữ 19h nhưng đổi sang Quán Tre Xanh nha."
        ),
    },
    {
        "id": "demo-messy-idiom-quote",
        "title": "Chat đời thực: Trích dẫn + giờ 'kém' + emoji/sticker + không dấu",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "> Minh: Ăn tối nhóm sản phẩm tối thứ Sáu 19h tại Quán Phố Nhỏ\n"
            "Lan: Chốt đổi sang 8h kém 15 tối ở Quán Hoa Mai nhé 🎉🍜\n"
            "Huy: [Sticker]\n"
            "An: ok chot"
        ),
    },
    {
        "id": "demo-create-new-event",
        "title": "Tạo lịch mới từ chat: Lên lịch ăn lẩu + nhắc trước 30 phút",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "Minh: Thứ Bảy này 19h đi ăn lẩu nhóm thiết kế ở Quán Gió Mới và nhắc trước 30 phút nhé.\n"
            "Lan: Ok chốt lịch luôn nha!"
        ),
    },
    {
        "id": "demo-create-multi-new",
        "title": "Đa lịch mới: 1) Họp sprint trên Google Meet 2) Khám nha khoa",
        "reference_date": "2026-12-15",
        "timezone": "Asia/Ho_Chi_Minh",
        "chat_text": (
            "An: Lên lịch giúp mình: 1) Mai 10h sáng họp chốt sprint quý 4 trên Google Meet trong 90 phút "
            "2) Thứ Năm 17h30 đi khám nha khoa ở Phòng khám Nụ Cười và nhắc trước 45 phút nhé."
        ),
    },
]


def load_demo_ics_bytes() -> bytes:
    return DEMO_ICS_PATH.read_bytes()
