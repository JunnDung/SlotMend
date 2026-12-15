"""Synthetic self-authored demo calendar and sample Vietnamese chats (no real user data)."""

from __future__ import annotations

from pathlib import Path

DEMO_ICS_PATH = Path(__file__).parent / "demo_calendar.ics"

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
]


def load_demo_ics_bytes() -> bytes:
    return DEMO_ICS_PATH.read_bytes()
