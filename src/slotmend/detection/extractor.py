"""Step 1: Vietnamese multi-turn chat parser and rule-based structured extractor."""

from __future__ import annotations

import re
import unicodedata

from slotmend.contracts import ChatEvidence
from slotmend.detection.models import (
    ChatExtraction,
    ChatTurn,
    ExtractedCancel,
    ExtractedDate,
    ExtractedDuration,
    ExtractedLocation,
    ExtractedReminder,
    ExtractedTime,
    ExtractedTimeDelta,
)

SPEAKER_RE = re.compile(
    r"^\s*(?:\[\d{1,2}:\d{2}\]\s*|\d{1,2}:\d{2}\s*[-–—]\s*)?(?:[-*•]\s*)?"
    r"([A-Za-zÀ-ỹ0-9_.\- ]{1,24}?)(?:\s*\(\d{1,2}:\d{2}\))?\s*:\s*(.+?)\s*$"
)

WEEKDAY_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\b(?:thứ\s*(?:2|hai)|thu\s*(?:2|hai)|t2|monday|mon)\b", re.IGNORECASE), 0),
    (re.compile(r"\b(?:thứ\s*(?:3|ba)|thu\s*(?:3|ba)|t3|tuesday|tues|tue)\b", re.IGNORECASE), 1),
    (re.compile(r"\b(?:thứ\s*(?:4|tư|tu)|thu\s*(?:4|tư|tu)|t4|wednesday|wed)\b", re.IGNORECASE), 2),
    (re.compile(r"\b(?:thứ\s*(?:5|năm|nam)|thu\s*(?:5|năm|nam)|t5|thursday|thurs|thu(?=\s*(?:\d{1,2}\s*(?::|h|am\b|pm\b)|at\b|[,.;!?]|$)))\b", re.IGNORECASE), 3),
    (re.compile(r"\b(?:thứ\s*(?:6|sáu|sau)|thu\s*(?:6|sáu|sau)|t6|friday|fri)\b", re.IGNORECASE), 4),
    (re.compile(r"\b(?:thứ\s*(?:7|bảy|bay)|thu\s*(?:7|bảy|bay)|t7|saturday|sat)\b", re.IGNORECASE), 5),
    (re.compile(r"\b(?:chủ\s*nhật|chu\s*nhat|cn|sunday|sun)\b", re.IGNORECASE), 6),
]

EXPLICIT_DATE_RE = re.compile(
    r"\b(?:ngày\s*|ngay\s*|mùng\s*|mung\s*|mồng\s*|mong\s*)?(\d{1,2})\s*(?:/|-|\s+th(?:á|a)ng\s+)(\d{1,2})(?:\s*(?:/|-|\s+n(?:ă|a)m\s+)(\d{4}))?\b",
    re.IGNORECASE,
)

TIME_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?:(?::|giờ|gio|h|g)\s*(?:rưỡi|ruoi|(\d\d|\d[oO](?![a-zA-ZÀ-ỹ0-9])|\d))?|rưỡi|ruoi|r\b|(?=\s*(?:am|pm|o['’]?clock)\b))\s*"
    r"(sáng|trưa|trua|chiều|chieu|tối|đêm|dem|am|pm|o['’]?clock|"
    r"sang(?=\s*(?:nhé|nhe|nha|đi|di|ạ|nhỉ|nhi|với|voi|tại|tai|[,.;!?\n]|$))|"
    r"toi(?=\s*(?:nhé|nhe|nha|đi|di|ạ|nhỉ|nhi|với|voi|tại|tai|[,.;!?\n]|$)))?",
    re.IGNORECASE,
)

TIME_KEM_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?:h|g|giờ|gio)?\s*(?:kém|kem)\s*(\d{1,2})(?:\s*(?:phút|phut|p\b))?\s*"
    r"(sáng|trưa|trua|chiều|chieu|tối|đêm|dem|am|pm|sang|toi)?\b",
    re.IGNORECASE,
)

EXACT_NOON_RE = re.compile(
    r"\b(?:đúng\s*(?:ngọ|trưa)|giữa\s*trưa|dung\s*(?:ngo|trua)|giua\s*trua)\b",
    re.IGNORECASE,
)

EXACT_MIDNIGHT_RE = re.compile(
    r"\b(?:(?:đúng\s*|dung\s*)?(?:nửa\s*đêm|nua\s*dem)(?:\s*(?:lúc\s*|luc\s*)?(?:12|0)\s*(?:giờ|gio|h)(?:00)?)?|"
    r"(?:12|0)\s*(?:giờ|gio|h)(?:00)?\s*(?:nửa\s*đêm|nua\s*dem)|"
    r"0\s*(?:giờ|gio|h)\s*(?:đêm|dem))\b",
    re.IGNORECASE,
)

APPROX_UNCERTAIN_RE = re.compile(
    r"\b(?:khoảng|khoang|tầm|tam)\b[^,.;!?\n]{1,32}\b(?:gì\s*đó|gi\s*do|gì\s*đấy|gi\s*day)\b",
    re.IGNORECASE,
)

VAGUE_TIME_OR_DATE_RE = re.compile(
    r"\b(cuối\s*tuần(?:\s*này|\s*sau)?|cuoi\s*tuan(?:\s*nay|\s*sau)?|"
    r"(?:đầu|giữa|cuối|dau|giua|cuoi)\s*(?:tháng|thang)(?:\s*này|\s*nay|\s*sau|\s*tới|\s*toi)?|"
    r"sau\s*giờ\s*làm|sau\s*gio\s*lam|(?:lúc\s*|luc\s*)?(?:giờ\s*|gio\s*)?tan\s*(?:làm|lam|tầm|tam)|"
    r"chiều\s*muộn|chieu\s*muon|cuối\s*ngày|cuoi\s*ngay|"
    r"xế\s*chiều|xe\s*chieu|tầm\s*(?:sáng|trưa|chiều|tối)|tam\s*(?:sang|trua|chieu|toi)|"
    r"(?:đầu|dau)\s*(?:giờ|gio)\s*(?:sáng|sang|chiều|chieu)|"
    r"(?:cuối|cuoi)\s*(?:giờ|gio)\s*(?:sáng|sang|chiều|chieu)|"
    r"sáng\s*sớm|sang\s*som|"
    r"(?:(?:tuần|tuan)\s*(?:sau|tới|toi)\s*)?(?:rảnh|ranh)\s*(?:hôm|hom|ngày|ngay|lúc|luc|giờ|gio)\s*(?:nào|nao)|"
    r"(?:hôm|hom|ngày|ngay|lúc|luc|giờ|gio)\s*(?:nào|nao)\s*(?:rảnh|ranh)|"
    r"(?:(?:sớm|som|lùi|lui|trễ|tre|dời|doi|đẩy|day)\s*(?:(?:lên|len|hơn|hon|lại|lai|thêm|them)\s*)?)?(?:mấy|may|vài|vai)\s*(?:ngày|ngay|hôm|hom|tuần|tuan)|"
    r"(?:dời|đổi|chuyển|doi|chuyen)\s*(?:sang|qua)\s*(?:tuần\s*(?:sau|tới)\s*nữa|tuan\s*(?:sau|toi)\s*nua|(?:\d|hai|ba)\s*(?:tuần|tuan)\s*(?:nữa|nua)|tuần\s*sau|tuan\s*sau|tuần\s*tới|tuan\s*toi|tháng\s*(?:sau|tới)|thang\s*(?:sau|toi))(?=\s*(?:nhé|nha|đi|[,.;!?]|$)))\b",
    re.IGNORECASE,
)

REMINDER_BILINGUAL_RE = re.compile(
    r"(?:remind(?:\s*me|\s*us)?|nhắc(?:\s*nhở|\s*mình|\s*tui|\s*em|\s*lịch|\s*nhóm)?|nhac(?:\s*nho|\s*minh|\s*tui|\s*em|\s*lich|\s*nhom)?)\s+"
    r"(\d{1,3})\s*(mins?|minutes?|m\b|phút|phut|p\b|hrs?|hours?|tiếng|tieng|giờ|gio|h\b|ngày|ngay|days?)\s*"
    r"(?:before|trước|truoc|trc)\b",
    re.IGNORECASE,
)

REMINDER_RE = re.compile(
    r"(?:(?:rời\s*nhà|roi\s*nha|xuất\s*phát|xuat\s*phat|chuẩn\s*bị|chuan\s*bi|\bđi\b)\s*(?:lại\s*|lai\s*)?(?:trước|truoc|trc)|"
    r"(?:nhắc(?:\s*nhở|\s*mình|\s*tui|\s*tụi\s*mình|\s*em|\s*anh|\s*chị|\s*mọi\s*người|\s*cả\s*nhà|\s*lịch|\s*rời\s*nhà)?|"
    r"nhac(?:\s*nho|\s*minh|\s*tui|\s*tui\s*minh|\s*em|\s*anh|\s*chi|\s*moi\s*nguoi|\s*ca\s*nha|\s*lich|\s*roi\s*nha)?|báo|bao)\s*"
    r"(?:lại\s*|lai\s*)?(?:trước|truoc|trc|sớm(?:\s*(?:hơn|trước))?|som(?:\s*(?:hon|truoc))?))\s*"
    r"(?:(nửa|nua)\s*(tiếng|tieng|giờ|gio)|"
    r"(\d{1,2})\s*(?:tiếng|tieng|giờ|gio)\s*(rưỡi|ruoi)|"
    r"(\d{1,2})\s*(?:h|giờ|gio|tiếng|tieng)\s*(\d{1,2})(?:\s*(?:phút|phut|p\b))?|"
    r"(\d{1,3})\s*(phút|phut|p\b|tiếng|tieng|giờ|gio|h\b|ngày|ngay|days?))",
    re.IGNORECASE,
)

REMINDER_CLEAR_RE = re.compile(
    r"\b(?:bỏ|bo|tắt|tat|xóa|xoa|hủy|huỷ|huy|"
    r"(?:không|ko|khong|khum|đâu)\s*cần)\s*"
    r"(?:lịch\s*)?"
    r"(?:nhắc(?:\s*nhở|\s*rời\s*nhà|\s*trước|\s*tương\s*đối|\s*việc|\s*mình|\s*lịch)?|"
    r"nhac(?:\s*nho|\s*roi\s*nha|\s*truoc|\s*tuong\s*doi|\s*viec|\s*minh|\s*lich)?|"
    r"báo\s*(?:trước|sớm)|bao\s*(?:truoc|som))"
    r"(?:\s*(?:đi|di|nữa|nua))?\b",
    re.IGNORECASE,
)

BACKGROUND_TIME_CONTEXT_RE = re.compile(
    r"(?:đóng\s*(?:bếp|cửa)|dong\s*(?:bep|cua)|mở\s*cửa|mo\s*cua|hết\s*giờ|het\s*gio|"
    r"tới\s*\d{1,2}\s*(?:h|giờ)\s*mới\s*(?:xong|ra|về)|tan\s*làm|tan\s*lam)\s*"
    r"(?:sớm\s*|muộn\s*)?(?:lúc\s*|từ\s*)?\d{1,2}\s*(?:(?::|h|g|giờ|gio)\s*\d{0,2}|rưỡi|ruoi|r\b)",
    re.IGNORECASE,
)

DURATION_RE = re.compile(
    r"(?:kéo\s*dài\s*(?:thành|lên)|keo\s*dai\s*(?:thanh|len)|"
    r"tăng\s*(?:thời\s*lượng\s*)?(?:lên|thành)|tang\s*(?:thoi\s*luong\s*)?(?:len|thanh)|"
    r"rút\s*ngắn\s*(?:còn)|rut\s*ngan\s*(?:con)|"
    r"cắt\s*ngắn\s*(?:xuống|còn)|cat\s*ngan\s*(?:xuong|con)|"
    r"họp\s*(?:gọn|ngắn\s*lại)\s*(?:trong|còn)|hop\s*(?:gon|ngan\s*lai)\s*(?:trong|con)|"
    r"thời\s*lượng|thoi\s*luong|họp\s*(?:trong\s*)?|hop\s*(?:trong\s*)?)\s*"
    r"(?:(n[uử]a)\s*(ti[eếé]ng|gi[oờ])|"
    r"(\d{1,2})\s*(?:ti[eếé]ng|gi[oờ])\s*(r[uư][oỡ]i)|"
    r"(\d{1,2})\s*(?:ti[eếé]ng|gi[oờ]|h|hrs?|hours?)\s*(\d{1,2})\s*(?:ph[uú]t|p\b|mins?|minutes?|m\b)?|"
    r"(\d{1,3})\s*(ph[uú]t|p\b|mins?|minutes?|m\b|ti[eếé]ng|gi[oờ]|h\b|hrs?|hours?))",
    re.IGNORECASE,
)

DURATION_DELTA_EXTEND_RE = re.compile(
    r"(?:k[eé]o\s*d[aà]i\s*th[eêé]m|extend(?:\s*(?:th[eêé]m|by))?)\s*"
    r"(?:(n[uử]a)\s*(ti[eếé]ng|gi[oờ])|"
    r"(\d{1,2})\s*(?:ti[eếé]ng|gi[oờ])\s*(r[uư][oỡ]i)|"
    r"(\d{1,2})\s*(?:ti[eếé]ng|gi[oờ]|h|hrs?|hours?)\s*(\d{1,2})\s*(?:ph[uú]t|p\b|mins?|minutes?|m\b)?|"
    r"(\d{1,3})\s*(ph[uú]t|p\b|mins?|minutes?|m\b|ti[eếé]ng|gi[oờ]|h\b|hrs?|hours?))",
    re.IGNORECASE,
)

DURATION_DELTA_SHORTEN_RE = re.compile(
    r"(?:r[uú]t\s*ng[aắ]n\s*(?:b[oớ]t|đ[i]|di|xu[oố]ng)|shorten(?:\s*by)?)\s*"
    r"(?:(n[uử]a)\s*(ti[eếé]ng|gi[oờ])|"
    r"(\d{1,2})\s*(?:ti[eếé]ng|gi[oờ])\s*(r[uư][oỡ]i)|"
    r"(\d{1,2})\s*(?:ti[eếé]ng|gi[oờ]|h|hrs?|hours?)\s*(\d{1,2})\s*(?:ph[uú]t|p\b|mins?|minutes?|m\b)?|"
    r"(\d{1,3})\s*(ph[uú]t|p\b|mins?|minutes?|m\b|ti[eếé]ng|gi[oờ]|h\b|hrs?|hours?))",
    re.IGNORECASE,
)

_RANGE_TIME_ENDPOINT = (
    r"\d{1,2}\s*(?:(?:giờ|gio|h|g)\s*(?:kém|kem)\s*\d{1,2}(?:\s*(?:phút|phut|p\b))?|"
    r"(?:giờ|gio|:|h|g)\s*(?:rưỡi|ruoi|\d{1,2})?|rưỡi|ruoi|r\b|(?=\s*(?:am|pm)\b))"
    r"(?:\s*(?:sáng|trưa|trua|chiều|chieu|tối|đêm|dem|am|pm))?"
)

TIME_RANGE_RE = re.compile(
    rf"(?:từ\s+|tu\s+|from\s+)?{_RANGE_TIME_ENDPOINT}\s*"
    r"(?:[-–—~]|đến|den|tới|toi|to)\s*"
    rf"{_RANGE_TIME_ENDPOINT}",
    re.IGNORECASE,
)

EXTEND_END_ONLY_RE = re.compile(
    r"(?:kéo\s*dài|keo\s*dai|kết\s*thúc|ket\s*thuc)\s*(?:thêm\s*)?(?:đến|den|tới|toi|lúc|luc)\s*"
    rf"{_RANGE_TIME_ENDPOINT}",
    re.IGNORECASE,
)

SOURCE_TIMEZONE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:giờ\s*nhật|gio\s*nhat|giờ\s*tokyo|gio\s*tokyo|jst)\b", re.IGNORECASE), "Asia/Tokyo"),
    (re.compile(r"\b(?:giờ\s*hàn(?:\s*quốc)?|gio\s*han(?:\s*quoc)?|giờ\s*seoul|kst)\b", re.IGNORECASE), "Asia/Seoul"),
    (re.compile(r"\b(?:giờ\s*singapore|gio\s*singapore|giờ\s*sing|sgt)\b", re.IGNORECASE), "Asia/Singapore"),
    (re.compile(r"\b(?:giờ\s*việt\s*nam|gio\s*viet\s*nam|giờ\s*vn|gio\s*vn|ict)\b", re.IGNORECASE), "Asia/Ho_Chi_Minh"),
    (re.compile(r"\b(?:giờ\s*anh|gio\s*anh|giờ\s*london|bst)\b", re.IGNORECASE), "Europe/London"),
    (re.compile(r"\b(?:giờ\s*pháp|gio\s*phap|giờ\s*đức|gio\s*duc|giờ\s*paris|giờ\s*berlin|cet|cest)\b", re.IGNORECASE), "Europe/Paris"),
    (re.compile(r"\b(?:giờ\s*sydney|gio\s*sydney|giờ\s*melbourne|aest|aedt)\b", re.IGNORECASE), "Australia/Sydney"),
    (re.compile(r"\b(?:gmt|utc)\b", re.IGNORECASE), "UTC"),
]

AMBIGUOUS_TIMEZONE_RE = re.compile(
    r"\b(giờ\s*mỹ|gio\s*my|giờ\s*us|giờ\s*hoa\s*kỳ|giờ\s*úc|gio\s*uc|giờ\s*canada|giờ\s*châu\s*âu|gio\s*chau\s*au)\b",
    re.IGNORECASE,
)

ONLINE_PLATFORM_RE = re.compile(
    r"(?:(?:chuyển|chuyen|đổi|doi|họp|hop|switch|move)\s*(?:sang|qua|to)?\s*(?:họp\s*|hop\s*)?(?:(?:online|trực\s*tuyến|truc\s*tuyen)\s*)?(?:qua\s+|bằng\s+|trên\s+|on\s+)?|"
    r"(?:trên|tren|via|on|qua)\s+)\b(Google\s*Meet|Microsoft\s*Teams|MS\s*Teams|Zoom|Teams)\b",
    re.IGNORECASE,
)

TIME_DELTA_DELAY_RE = re.compile(
    r"(?:(?:lùi|lũi|lui)\s*(?:[^\d,.;!?]{1,40}?\s+)?(?:lại|lai|thêm|them)\s*|"
    r"(?:lùi|lũi|lui|trễ|tre|muộn|muon|dời\s*(?:trễ|muộn|lại|xuống)|doi\s*(?:tre|muon|lai|xuong)|"
    r"chuyển\s*xuống|chuyen\s*xuong|push\s*back|move\s*back|delay(?:\s*by)?)\s*"
    r"(?:(?:lại|lai|thêm|them|hơn|hon|sau|by)\s*)?)"
    r"(?:(nửa|nua)\s*(tiếng|tieng|giờ|gio)|"
    r"(\d{1,2})\s*(?:tiếng|tieng|giờ|gio)\s*(rưỡi|ruoi)|"
    r"(\d{1,2})\s*(?:tiếng|tieng|giờ|gio|h|hrs?|hours?)\s*(\d{1,2})(?!\d)\s*(?:phút|phut|p\b|mins?|minutes?|m\b)?(?!\s*(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|am|pm)\b)|"
    r"(\d{1,3})\s*(phút|phut|p\b|mins?|minutes?|m\b|tiếng|tieng|giờ|gio|h\b|hrs?|hours?)\b(?!\s*(?:\d{1,2}(?!\d)\s*)?(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|am|pm)\b))",
    re.IGNORECASE,
)

TIME_DELTA_EARLY_RE = re.compile(
    r"(?:đẩy\s*(?:lên\s*)?sớm|day\s*(?:len\s*)?som|đẩy\s*lên|day\s*len|dịch\s*lên|dich\s*len|dời\s*sớm|doi\s*som|zời\s*sớm|lên\s*sớm|len\s*sớm|sớm|som|"
    r"bring\s*forward|move\s*up|pull\s*forward|earlier(?:\s*by)?)\s*"
    r"(?:(?:hơn|hon|lại|lai|lên|len|trước|truoc|by)\s*)?"
    r"(?:(nửa|nua)\s*(tiếng|tieng|giờ|gio)|"
    r"(\d{1,2})\s*(?:tiếng|tieng|giờ|gio)\s*(rưỡi|ruoi)|"
    r"(\d{1,2})\s*(?:tiếng|tieng|giờ|gio|h|hrs?|hours?)\s*(\d{1,2})(?!\d)\s*(?:phút|phut|p\b|mins?|minutes?|m\b)?(?!\s*(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|am|pm)\b)|"
    r"(\d{1,3})\s*(phút|phut|p\b|mins?|minutes?|m\b|tiếng|tieng|giờ|gio|h\b|hrs?|hours?)\b(?!\s*(?:\d{1,2}(?!\d)\s*)?(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|am|pm)\b))",
    re.IGNORECASE,
)

LOCATION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?:(?:đổi|doi)\s*(?:quán|quan|địa\s*điểm|dia\s*diem|chỗ|chổ|cho|phòng|phong|venue|location)?\s*(?:sang|qua|wa|thành|thanh|về|ve)\b|"
        r"(?:chuyển|chuyen|switch)\s*(?:quán|quan|địa\s*điểm|dia\s*diem|chỗ|chổ|cho|phòng|phong|venue|location)?\s*(?:sang|qua|wa|về|ve|to)\b|"
        r"(?:dời|zời|doi)\s*(?:quán|quan|địa\s*điểm|dia\s*diem|chỗ|chổ|cho|phòng|phong|venue|location)\s*(?:sang|qua|wa|về|ve)\b|"
        r"(?:quay\s*lại|quay\s*lai|trở\s*lại|tro\s*lai|về\s*lại|ve\s*lai)\s+|"
        r"\b(?:qua|wa|sang|chốt|chot)\s+(?=(?:quán|quan|phòng|phong|tiệm|tiem|nhà\s*hàng|nha\s*hang|cà\s*phê|ca\s*phe|cafe|tòa|toà|toa|tầng|tang|lầu|lau|số\s+\d|so\s+\d|sảnh|sanh|cơ\s*sở|hẻm|hem|ngõ|ngo|sân|san|cổng|cong|xưởng|xuong)\b)|"
        r"(?:(?:đổi|doi|chuyển|chuyen)\s+(?=(?:phòng|phong)\s+\d[A-Za-z0-9]*\b))|"
        r"(?:\d{1,2}\s*(?:(?::|h|g|\/)\d{0,2}|(?:giờ|gio)\s*(?:rưỡi|ruoi|\d{0,2})|rưỡi|ruoi)\s*(?:trưa|trua|sáng|sang|chiều|chieu|tối|toi|am|pm)?\s*(?:ngày\s*\d{1,2}/\d{1,2})?\s+)(?:(?:ở|o|tại|tai)\s+(?=quán|quan|phòng|phong|tiệm|tiem|nhà\s*hàng|nha\s*hang|cà\s*phê|ca\s*phe|cafe|tòa|toà|toa|tầng|tang|lầu|lau|số|so\s+\d|sảnh|sanh|cơ\s*sở|hẻm|hem|ngõ|ngo|sân|san|\d+\s+[A-ZÀ-Ỹ])|(?=(?:phòng|phong)\s+\d[A-Za-z0-9]*\b))|"
        r"(?:\d{1,3}\s*(?:phút|phut|tiếng|tieng|giờ|gio)\s+)(?:ở|o|tại|tai)\s+(?=quán|quan|phòng|phong|tiệm|tiem|nhà\s*hàng|nha\s*hang|cà\s*phê|ca\s*phe|cafe|tòa|toà|toa|tầng|tang|lầu|lau|số|so\s+\d|sảnh|sanh|cơ\s*sở)|"
        r"\b(?:gặp|gap)\s+(?:(?:nhau|trực\s*tiếp|truc\s*tiep)\s+)?(?:ở|o|tại|tai)\b|\b(?:họp|hop)\s+(?:ở|o|tại|tai)\b|\b(?:ăn|an)\s+(?:ở|o|tại|tai)\b|"
        r"(?:ý\s*mình\s*là|y\s*minh\s*la|mới\s*đúng\s*là|moi\s*dung\s*la|chính\s*xác\s*là)\s+|"
        r"(?:địa\s*điểm|dia\s*diem|venue)\s*(?:mới\s*|moi\s*)?(?:là|la|:))\s*"
        r"([^.,;!?\n]+(?:,\s*(?:quận|quan|q\.?\s*\d|phường|phuong|p\.?\s*\d|tòa|toà|toa|tầng|tang|lầu|lau|khu|tp\.?|thành\s*phố|hà\s*nội|hcm)[^.,;!?\n]*)?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:\d{1,2}\s*(?:(?::|h|g)\d{0,2}|(?:giờ|gio)\s*(?:rưỡi|ruoi|\d{0,2})|rưỡi|ruoi)\s*(?:trưa|trua|sáng|sang|chiều|chieu|tối|toi|am|pm)?\s+)"
        r"(?:ở|o|tại|tai)\s+"
        r"((?:quán|quan|phòng|phong|khách\s*sạn|khach\s*san|tiệm|tiem|nhà\s*hàng|nha\s*hang|cà\s*phê|ca\s*phe|cafe|tòa|toà|toa|tầng|tang|lầu|lau|sảnh|sanh|cơ\s*sở|hẻm|hem|ngõ|ngo|sân|san|cổng|cong)\b[^.,;!?\n]+"
        r"(?:,\s*(?:quận|quan|q\.?\s*\d|phường|phuong|p\.?\s*\d|tòa|toà|toa|tầng|tang|lầu|lau|khu|tp\.?|thành\s*phố|hà\s*nội|hcm)[^.,;!?\n]*)?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?i:\d{1,2}\s*(?:(?::|h|g)\d{0,2}|(?:giờ|gio)\s*(?:rưỡi|ruoi|\d{0,2})|rưỡi|ruoi)\s*(?:trưa|trua|sáng|sang|chiều|chieu|tối|toi|am|pm)?\s+(?:ở|o|tại|tai)\s+)"
        r"([A-ZÀ-Ỹ][A-Za-zÀ-ỹ0-9&'\- ]{2,60}(?:,\s*(?i:quận|quan|q\.?\s*\d|phường|phuong|p\.?\s*\d|tòa|toà|toa|tầng|tang|lầu|lau|khu|tp\.?|thành\s*phố|hà\s*nội|hcm)[^.,;!?\n]*)?)",
    ),
]

QUOTE_REPLY_LINE_RE = re.compile(
    r"^(?:>\s*|trả\s*lời\s+[A-Za-zÀ-ỹ0-9_.\- ]{1,24}\s*:|tra\s*loi\s+[A-Za-zÀ-ỹ0-9_.\- ]{1,24}\s*:)",
    re.IGNORECASE,
)

UNRESOLVED_DEFER_RE = re.compile(
    r"\b(?:chưa\s*chốt(?:\s*được)?|chua\s*chot(?:\s*duoc)?|"
    r"chưa\s*thống\s*nhất|chua\s*thong\s*nhat|"
    r"để\s*tính\s*sau|de\s*tinh\s*sau|"
    r"hỏi\s*lại\s*(?:cả\s*nhóm|nhóm|sau)|hoi\s*lai\s*(?:ca\s*nhom|nhom|sau))\b",
    re.IGNORECASE,
)

EMOJI_STRIP_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")

CONDITIONAL_RE = re.compile(
    r"\b(?:(?:nếu|neu|lỡ|lo|nhỡ|nho)\s+[^,.;!?]{1,50}?\s+(?:thì|thi)\b|"
    r"chưa\s*quyết\s*định|chua\s*quyet\s*dinh|để\s*mai\s*báo\s*lại|de\s*mai\s*bao\s*lai)",
    re.IGNORECASE,
)

CONTRADICTION_PREFIX_RE = re.compile(
    r"^\s*(?:[A-Za-zÀ-ỹ0-9_.\- ]{1,24}:\s*)?(?:không|ko|khong|khoan|đâu\s*có|sai\s*rồi|nhầm\s*rồi)\b",
    re.IGNORECASE,
)

TENTATIVE_MARKERS = (
    "?",
    "hay là",
    "hay la",
    "hay đổi",
    "có được không",
    "được không",
    "được ko",
    "đc ko",
    "dc ko",
    "đc k",
    "dc k",
    "thấy sao",
    "nghĩ sao",
    "có nên",
    "để xem",
    "để coi",
    "chưa chắc",
    "chua chac",
    "k chắc",
    "ko chắc",
    "khum chắc",
    "tính sau",
    "có thể",
    "nếu tiện",
    "kịp không",
    "kịp ko",
    "đề xuất",
    "gợi ý",
    "có ai bận",
    "hỏi ý kiến",
    "thăm dò",
    "maybe",
    "not sure",
    "probably",
)

CONFIRM_MARKERS = (
    "chốt",
    "chot",
    "nhất trí",
    "đồng ý",
    "dong y",
    "xác nhận",
    "quyết định",
    "đã đặt",
    "đặt bàn rồi",
    "đặt phòng rồi",
    "cứ vậy",
    "vậy nhé",
    "vậy nha",
    "vậy đi",
    "thế nhé",
    "thế nha",
    "ok ",
    " ok",
    "oke",
    "okay",
    "okla",
    "okie",
    "uki",
    "ukie",
    "ô kê",
    "confirmed",
    "sounds good",
    "works for me",
    "nhé",
    "nha",
    "nhá",
)

STANDALONE_CONFIRM_RE = re.compile(
    r"^(?:\+1[!.\s]*$|"
    r"(?:(?:ok|oke|okay|okla|okie|uki|ukie|ô\s*kê|ừ|uh|vâng|dạ|sounds\s+good|works\s+for\s+me)\s*[,!]?\s*)?"
    r"(?:ok|oke|okay|okla|okie|uki|ukie|ô\s*kê|chốt|chot|đồng\s*ý|dong\s*y|nhất\s*trí|vậy|cứ\s*vậy|duyệt|confirmed|sounds\s+good|works\s+for\s+me|chuẩn\s*rồi|được|đc|dc)"
    r"(?:\s+(?:vậy|chốt|chot|nhé|nha|nhá|đi|luôn|rồi|mọi\s*người|mn|team))*[!.,\s]*$)",
    re.IGNORECASE,
)

REJECTION_TURN_RE = re.compile(
    r"\b(?:mình\s*(?:bận|kẹt)|kẹt\s*rồi|bận\s*rồi|k\s*kịp|ko\s*kịp|không\s*kịp|khum\s*kịp|trễ\s*quá|muộn\s*quá)\b",
    re.IGNORECASE,
)

CANCEL_POS_RE = re.compile(
    r"\b(?:hủy|huỷ|hụy|bỏ\s*kèo|bo\s*keo|bể\s*kèo|be\s*keo|bể\s*sô|be\s*so|"
    r"xù\s*kèo|xu\s*keo|dẹp\s*kèo|dep\s*keo|cancel|"
    r"(?:chot|ok|oke|da|xin|se|muon|se|quyet\s*dinh)\s+huy\b|"
    r"huy\s+(?:lich|keo|buoi|hop|hen|cuoc|luon|nha|nhe|di|giup)\b|"
    r"(?:không|ko|khong|khum|hong|hông)\s*(?:họp|hop)\s*(?:nữa|nua)|(?:nghỉ|nghi)\s*(?:họp|hop)|"
    r"(?:khỏi|khoi)\s*(?:họp|hop)|(?:không|ko|khong|khum|k)\s*(?:đi|di)\s*(?:nữa|nua)|"
    r"(?:tuần\s*này|tuan\s*nay|hôm\s*nay|hom\s*nay|buổi\s*này|buoi\s*nay)\s*(?:nghỉ|nghi)|"
    r"(?:dừng|dung)\s*(?:buổi|buoi)|(?:hủy|huỷ|hụy|huy)\s*(?:lịch|lich))\b",
    re.IGNORECASE,
)

CANCEL_NEG_RE = re.compile(
    r"\b(?:(?:không|ko|khong|khum|hong|hông|k)\s*(?:hủy|huỷ|huy|cancel|bỏ|bo)|"
    r"(?:đừng|dung)\s*(?:hủy|huỷ|huy)|(?:chưa|chua)\s*(?:hủy|huỷ|huy)|"
    r"(?:vẫn|van)\s*(?:họp|hop|đi|di|diễn\s*ra|dien\s*ra|giữ\s*nguyên|giu\s*nguyen|y\s*cũ|y\s*cu))\b",
    re.IGNORECASE,
)

GLOBAL_NO_CHANGE_RE = re.compile(
    r"\b(?:(?:giữ|giu)\s*(?:nguyên|nguyen)\s*(?:lịch|lich|như\s*cũ|nhu\s*cu|tất\s*cả|hết)|"
    r"(?:không|ko|khong|khum|hong|hông)\s*(?:đổi|doi)\s*(?:gì|gi|lịch|lich|nữa|nua)|"
    r"(?:khỏi|khoi)\s*(?:đổi|doi)\s*(?:gì|gi|lịch|lich|hết|het)|"
    r"(?:đừng|dung)\s*(?:đổi|doi)|(?:vẫn|van)\s*(?:như\s*cũ|nhu\s*cu|y\s*cũ|y\s*cu)|"
    r"(?:không|ko|khong|khum)\s*(?:dời|doi|zời)\s*(?:nữa|nua)|no\s*change)\b",
    re.IGNORECASE,
)

KEEP_TIME_RE = re.compile(
    r"(?:(?:giữ|giu|keep)\s*(?:(?:nguyên|nguyen)\s*)?(?:(?:giờ|gio|monday|mon|tuesday|tue|wednesday|wed|thursday|thu|friday|fri|saturday|sat|sunday|sun|thứ\s*(?:hai|ba|tư|tu|năm|nam|sáu|sau|bảy|bay|[2-7])|thu\s*(?:hai|ba|tu|nam|sau|bay|[2-7])|chủ\s*nhật|chu\s*nhat|t[2-7]|cn)\s*)?|"
    r"(?:vẫn|van)\s*(?:(?:là|la|giữ|giu|keep)\s*)?(?:(?:nguyên|nguyen)\s*)?(?:(?:giờ|gio|thứ\s*(?:hai|ba|tư|tu|năm|nam|sáu|sau|bảy|bay|[2-7])|thu\s*(?:hai|ba|tu|nam|sau|bay|[2-7])|chủ\s*nhật|chu\s*nhat|t[2-7]|cn)\s*)?|"
    r"(?:vẫn|van)\s*(?:để|de)\s*|(?:không|ko|khong|khum)\s*(?:đổi|doi)\s*(?:giờ|gio))\s*"
    r"(?:(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|lúc|luc|at)\s*)?(\d{1,2})\s*(?:(?::|h|g|giờ|gio)\s*(\d{1,2})?|rưỡi|ruoi|r\b|am|pm)?",
    re.IGNORECASE,
)

KEEP_LOCATION_RE = re.compile(
    r"\b(?:(?:không|ko|khong|khum|hong|hông)\s*(?:đổi|doi)\s*(?:quán|quan|chỗ|chổ|cho|phòng|phong|địa\s*điểm|dia\s*diem)|"
    r"(?:giữ|giu)\s*(?:(?:nguyên|nguyen)\s*)?(?:quán|quan|chỗ|chổ|cho|phòng|phong|địa\s*điểm|dia\s*diem)|"
    r"(?:vẫn|van|ở|tại|tai)\s*(?:(?:ở|tại|tai)\s*)?(?:quán\s*cũ|quán\s*củ|quan\s*cu|chỗ\s*cũ|chổ\s*củ|cho\s*cu|phòng\s*cũ|phong\s*cu|địa\s*điểm\s*cũ|dia\s*diem\s*cu|nơi\s*cũ|noi\s*cu))\b",
    re.IGNORECASE,
)

TIME_CHANGE_TRIGGER_RE = re.compile(
    r"\b(?:dời|zời|đổi|doi|chuyển|chuyen|lùi|lui|đẩy|day|sang|qua|thành|thanh|lên|len|xuống|xuong|về|ve|chốt|chot|lúc|luc|nhầm|nham|mới\s*đúng|moi\s*dung|mới\s*kịp|moi\s*kip|mới\s*rảnh|moi\s*ranh|sửa\s*lại|move|reschedule|shift|push|switch|to)\b",
    re.IGNORECASE,
)

DATE_SHIFT_TRIGGER_RE = re.compile(
    r"(?:dời|zời|đổi|doi|chuyển|chuyen|lùi|lui|đẩy|day|rời|move|reschedule|shift)\s*(?:lịch|lich|buổi|buoi|cuộc\s*họp|hẹn|kèo)?\s*(?:(?:từ|tu|from)\s+[^,.;]+?\s+)?(?:sang|qua|thành|thanh|về|ve|đến|den|tới|toi|lên|len|to)\s+([^,.;!?]+)",
    re.IGNORECASE,
)

LOCATION_TAIL_CLEAN_RE = re.compile(
    r"\s*(?:\b(?:nhé|nhe|nha|nhá|đi|di|hen|ha|ạ|nhỉ|thôi|thoi|như\s*cũ|nhu\s*cu|như\s*lịch\s*cũ|nha mọi người|mọi người|moi nguoi|mn|team|"
    r"(?:giùm|dùm|gium|dum)\s*(?:tui|mình|minh|em|anh|chị|chi|nhóm|nhom|nha|nhé|nhe)?|"
    r"mới đúng|moi dung|được không|duoc khong|được ko|duoc ko|đc ko|dc ko|đc k|dc k|có được không|thấy sao|nghĩ sao|"
    r"cho tiện|cho gần|cho mát|cho rộng|lúc\s+\d.*|luc\s+\d.*|vào\s+lúc.*|vào\s+thứ.*|"
    r"nhưng.*|nhung.*|còn\s+giờ.*|(?:và|va)\s+nhớ\s+rời.*|nhớ\s+rời.*|(?:và|va)\s+nhắc.*|nhắc\s+(?:trước|trc).*|rời\s+nhà.*|và|va))$",
    re.IGNORECASE,
)

VENUE_PREFIX_RE = re.compile(
    r"^(?:quán|quan|phòng|phong|tiệm|tiem|nhà\s*hàng|nha\s*hang|cà\s*phê|ca\s*phe|cafe|tòa|toa|sảnh|sanh|cơ\s*sở|bếp|bep|sân|san|trung\s*tâm)\b",
    re.IGNORECASE,
)


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


_INVISIBLE_CHARS_RE = re.compile(r"[\x00\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")
_FULLWIDTH_TRANS = str.maketrans(
    "０１２３４５６７８９：／－",
    "0123456789:/-",
)


def _sanitize_chat_text(chat_text: str) -> str:
    """Normalize NFC Vietnamese diacritics, strip zero-width/BiDi chars, and convert fullwidth digits."""
    normalized = unicodedata.normalize("NFC", chat_text)
    normalized = _INVISIBLE_CHARS_RE.sub("", normalized)
    return normalized.translate(_FULLWIDTH_TRANS)


_VN_MIN_WORDS: tuple[tuple[str, str], ...] = (
    (r"năm\s+mươi\s+lăm|nam\s+muoi\s+lam|năm\s+lăm|nam\s+lam", "55"),
    (r"bốn\s+mươi\s+lăm|bon\s+muoi\s+lam|bốn\s+lăm|bon\s+lam", "45"),
    (r"ba\s+mươi\s+lăm|ba\s+muoi\s+lam|ba\s+lăm|ba\s+lam", "35"),
    (r"ba\s+mươi|ba\s+muoi", "30"),
    (r"hai\s+mươi\s+lăm|hai\s+muoi\s+lam|hai\s+lăm|hai\s+lam", "25"),
    (r"hai\s+mươi|hai\s+muoi", "20"),
    (r"mười\s+lăm|muoi\s+lam", "15"),
    (r"mười|muoi", "10"),
    (r"năm|nam", "5"),
)

_VN_HOUR_WORDS: tuple[tuple[str, str], ...] = (
    (r"mười\s+hai|muoi\s+hai", "12"),
    (r"mười\s+một|muoi\s+mot", "11"),
    (r"mười|muoi", "10"),
    (r"chín|chin", "9"),
    (r"tám|tam", "8"),
    (r"bảy|bẩy|bay", "7"),
    (r"sáu|sau", "6"),
    (r"năm|nam", "5"),
    (r"bốn|bon|tư|tu", "4"),
    (r"ba", "3"),
    (r"hai", "2"),
    (r"một|mot", "1"),
)

_VN_MIN_BEFORE_UNIT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"\b(?:{pat})(?=\s+(?:phút|phut)\b)", re.IGNORECASE), digit)
    for pat, digit in _VN_MIN_WORDS
)
_VN_MIN_AFTER_HOUR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"(?<=\b(?:giờ|gio|kém|kem)\s)(?:{pat})\b", re.IGNORECASE), digit)
    for pat, digit in _VN_MIN_WORDS
)
_VN_HOUR_BEFORE_UNIT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (
        re.compile(
            rf"(?<!thứ\s)(?<!thu\s)(?<!phòng\s)(?<!phong\s)(?<!tầng\s)(?<!tang\s)\b(?:{pat})(?=\s+(?:giờ|gio|rưỡi|ruoi|tiếng|tieng)\b)",
            re.IGNORECASE,
        ),
        digit,
    )
    for pat, digit in _VN_HOUR_WORDS
) + tuple(
    (
        re.compile(
            rf"\b(trước|truoc|trc)\s+(?:{pat})(?=\s+(?:ngày|ngay)\b)",
            re.IGNORECASE,
        ),
        rf"\1 {digit}",
    )
    for pat, digit in _VN_HOUR_WORDS
)


def _normalize_vietnamese_time_words(text: str) -> str:
    """Convert Vietnamese written-word numbers in time/duration contexts to digits without altering quotes or weekdays."""
    out = text
    low = text.lower()
    if any(k in low for k in ("giờ", "gio", "rưỡi", "ruoi", "tiếng", "tieng", "ngày", "ngay")):
        for rx, digit in _VN_HOUR_BEFORE_UNIT_PATTERNS:
            out = rx.sub(digit, out)
    if "phút" in low or "phut" in low:
        for rx, digit in _VN_MIN_BEFORE_UNIT_PATTERNS:
            out = rx.sub(digit, out)
    if any(k in low for k in ("giờ", "gio", "kém", "kem")):
        for rx, digit in _VN_MIN_AFTER_HOUR_PATTERNS:
            out = rx.sub(digit, out)
    return out


def parse_chat_turns(chat_text: str) -> list[ChatTurn]:
    turns: list[ChatTurn] = []
    idx = 0
    for raw_line in _sanitize_chat_text(chat_text).splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = SPEAKER_RE.match(line)
        if m:
            speaker = m.group(1).strip()
            # Guard against timestamps like "19:00 ..." being treated as a speaker
            if speaker.isdigit():
                turns.append(ChatTurn(turn_index=idx, speaker=None, text=line, raw_line=line))
            else:
                turns.append(
                    ChatTurn(
                        turn_index=idx,
                        speaker=speaker,
                        text=m.group(2).strip(),
                        raw_line=line,
                    )
                )
        else:
            turns.append(ChatTurn(turn_index=idx, speaker=None, text=line, raw_line=line))
        idx += 1
    return turns


def _is_tentative(text: str) -> bool:
    low = text.lower()
    if "?" in low:
        return True
    if CONDITIONAL_RE.search(text):
        return True
    if APPROX_UNCERTAIN_RE.search(text):
        return True
    # If turn strongly asserts "chốt"/"chot" without question mark/conditional, treat as confirmed
    if re.search(r"\b(?:chốt|chot|xác nhận|đã đặt|quyết định)\b", low):
        return False
    return any(marker in low for marker in TENTATIVE_MARKERS)


def _has_confirm_signal(text: str) -> bool:
    low = f" {text.lower()} "
    if "?" in low:
        return False
    return any(marker in low for marker in CONFIRM_MARKERS)


def _infer_period_from_context(text: str, match_start: int) -> str | None:
    window = text[max(0, match_start - 28) : min(len(text), match_start + 24)].lower()
    if re.search(r"\b(?:tối|buổi\s*tối|buoi\s*toi|đêm|buoi\s*dem|ăn\s*tối|an\s*toi)\b", window):
        return "evening"
    if re.search(r"\b(?:chiều|buổi\s*chiều|buoi\s*chieu)\b", window):
        return "afternoon"
    if re.search(r"\b(?:trưa|buổi\s*trưa|buoi\s*trua|ăn\s*trưa|an\s*trua)\b", window):
        return "noon"
    if re.search(
        r"\b(?:sáng|buổi\s*sáng|buoi\s*sang|ăn\s*sáng|an\s*sang|sang\s+(?:mai|mốt|mot|nay|thứ|thu|t[2-7]|cn))\b",
        window,
    ):
        return "morning"
    # Handle extended weekday-prefixed period (e.g. "sáng thứ Hai tuần sau nữa lúc 9h")
    ext_before = text[max(0, match_start - 42) : match_start].lower()
    m_wd_period = re.search(
        r"\b(sáng|trưa|chiều|tối|sang|trua|chieu|toi)\s+(?:thứ\s*\w+|thu\s*\w+|t[2-7]|chủ\s*nhật|chu\s*nhat|cn)\b",
        ext_before,
    )
    if m_wd_period:
        tok = m_wd_period.group(1)
        if tok in ("tối", "toi"):
            return "evening"
        if tok in ("chiều", "chieu"):
            return "afternoon"
        if tok in ("trưa", "trua"):
            return "noon"
        return "morning"
    return None


def _parse_times_in_text(text: str) -> list[tuple[int, int, bool, str, int]]:
    """Return list of (hour_24, minute, ambiguous_12h, raw_phrase, start_pos)."""
    results: list[tuple[int, int, bool, str, int]] = []
    # Mask explicit DD/MM dates, reminders, durations, relative time-delta phrases, and background context times
    masked = EXPLICIT_DATE_RE.sub(lambda m: " " * len(m.group(0)), text)
    masked = REMINDER_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = REMINDER_BILINGUAL_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = DURATION_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = DURATION_DELTA_EXTEND_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = DURATION_DELTA_SHORTEN_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = TIME_DELTA_DELAY_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = TIME_DELTA_EARLY_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = BACKGROUND_TIME_CONTEXT_RE.sub(lambda m: " " * len(m.group(0)), masked)
    # Mask "thứ 2..7" / "t2..t7"
    for pat, _ in WEEKDAY_PATTERNS:
        masked = pat.sub(lambda m: " " * len(m.group(0)), masked)

    # Parse Vietnamese "kém" expressions first (e.g., "8h kém 15 tối" -> 19:45) and mask them
    for m_kem in TIME_KEM_RE.finditer(masked):
        raw = m_kem.group(0).strip()
        base_h = int(m_kem.group(1))
        sub_m = int(m_kem.group(2))
        if not (1 <= base_h <= 23 and 1 <= sub_m <= 59):
            continue
        period_raw = (m_kem.group(3) or "").lower()
        ambiguous = False
        if period_raw in ("tối", "toi", "đêm", "dem", "pm", "chiều", "chieu"):
            if 1 <= base_h <= 11:
                base_h += 12
        elif period_raw in ("trưa", "trua"):
            if 1 <= base_h <= 5:
                base_h += 12
        elif period_raw in ("sáng", "sang", "am"):
            if base_h == 12:
                base_h = 0
        elif base_h <= 12:
            ctx_period = _infer_period_from_context(text, m_kem.start())
            if ctx_period in ("evening", "afternoon") and 1 <= base_h <= 11:
                base_h += 12
            elif ctx_period == "morning":
                pass
            elif 1 <= base_h <= 11:
                ambiguous = True
        hour = (base_h - 1) % 24
        minute = 60 - sub_m
        results.append((hour, minute, ambiguous, raw, m_kem.start()))
    masked = TIME_KEM_RE.sub(lambda m: " " * len(m.group(0)), masked)

    # Parse exact noon idioms ("giữa trưa", "đúng trưa", "đúng ngọ" -> 12:00)
    for m_noon in EXACT_NOON_RE.finditer(masked):
        results.append((12, 0, False, m_noon.group(0).strip(), m_noon.start()))

    # Parse exact midnight idioms ("nửa đêm", "đúng nửa đêm", "0 giờ đêm" -> 00:00)
    for m_mid in EXACT_MIDNIGHT_RE.finditer(masked):
        results.append((0, 0, False, m_mid.group(0).strip(), m_mid.start()))
    masked = EXACT_MIDNIGHT_RE.sub(lambda m: " " * len(m.group(0)), masked)

    for m in TIME_RE.finditer(masked):
        raw = m.group(0).strip()
        # Require explicit time separator (:, h, g, giờ, rưỡi, r) or explicit English am/pm/o'clock
        if not re.search(r"(?::|h|g|giờ|gio|rưỡi|ruoi|r\b|am\b|pm\b|o['’]?clock\b)", raw, re.IGNORECASE):
            continue
        hour = int(m.group(1))
        min_str = m.group(2)
        if min_str is not None:
            minute = int(min_str.replace("o", "0").replace("O", "0"))
        elif re.search(r"(?:rưỡi|ruoi|r\b)", raw, re.IGNORECASE):
            minute = 30
        else:
            minute = 0

        if hour > 23 or minute > 59:
            continue

        period_raw = (m.group(3) or "").lower()
        explicit_24h = (
            hour >= 13
            or hour == 0
            or bool(re.match(r"^\d{2}:\d{2}$", raw))
        )
        ambiguous = False

        if period_raw in ("tối", "toi", "đêm", "dem", "pm") or period_raw in ("chiều", "chieu"):
            if 1 <= hour <= 11:
                hour += 12
            elif hour == 12 and period_raw in ("đêm", "dem"):
                hour = 0
        elif period_raw in ("trưa", "trua"):
            if 1 <= hour <= 5:
                hour += 12
        elif period_raw in ("sáng", "sang", "am"):
            if hour == 12:
                hour = 0
        elif not explicit_24h:
            ctx_period = _infer_period_from_context(text, m.start())
            if ctx_period == "evening" and 1 <= hour <= 11 or ctx_period == "afternoon" and 1 <= hour <= 11 or ctx_period == "noon" and 1 <= hour <= 5:
                hour += 12
            elif ctx_period == "morning":
                pass
            elif 1 <= hour <= 11:
                ambiguous = True

        results.append((hour, minute, ambiguous, raw, m.start()))
    results.sort(key=lambda item: item[4])
    return results


def _parse_event_day_delta(low_text: str) -> ExtractedDate | None:
    """Detect event-relative day/week deltas like 'lùi lại 1 ngày', 'lùi lại 1 tuần', 'lùi hai ngày', 'đẩy sớm lên 1 tuần'."""
    cleaned = REMINDER_RE.sub(" ", low_text)
    _wmap: dict[str, int] = {
        "một": 1,
        "mot": 1,
        "hai": 2,
        "ba": 3,
        "bốn": 4,
        "bon": 4,
        "tư": 4,
        "năm": 5,
        "nam": 5,
        "sáu": 6,
        "sau": 6,
        "bảy": 7,
        "bay": 7,
    }
    num_pat = r"(\d{1,2}|một|mot|hai|ba|bốn|bon|tư|năm|nam|sáu|sau|bảy|bay)"
    m_ev_early = re.search(
        r"\b(?:đẩy\s*(?:lên\s*)?sớm|day\s*(?:len\s*)?som|dời\s*(?:lên\s*)?sớm|doi\s*(?:len\s*)?som|"
        r"đổi\s*sớm|doi\s*som|dịch\s*sớm|dich\s*som|sớm|som)\s*"
        r"(?:(?:lên|len|hơn|hon|trước|truoc)\s*)?"
        + num_pat
        + r"\s*(ngày|ngay|tuần|tuan)\b",
        cleaned,
    )
    if m_ev_early:
        tok = m_ev_early.group(1)
        val = int(tok) if tok.isdigit() else _wmap.get(tok, 0)
        mult = 7 if m_ev_early.group(2) in ("tuần", "tuan") else 1
        d_shift = val * mult
        if 1 <= d_shift <= 60:
            return ExtractedDate(
                kind="event_offset_days",
                offset_days=-d_shift,
                raw_phrase=m_ev_early.group(0).strip(),
            )
    m_ev_delay = re.search(
        r"\b(?:lùi|lui|dời\s*lùi|doi\s*lui|trễ|tre|muộn|muon)\s*"
        r"(?:(?:lại|lai|thêm|them|sau)\s*)?"
        + num_pat
        + r"\s*(ngày|ngay|tuần|tuan)\b",
        cleaned,
    )
    if m_ev_delay:
        tok = m_ev_delay.group(1)
        val = int(tok) if tok.isdigit() else _wmap.get(tok, 0)
        mult = 7 if m_ev_delay.group(2) in ("tuần", "tuan") else 1
        d_shift = val * mult
        if 1 <= d_shift <= 60:
            return ExtractedDate(
                kind="event_offset_days",
                offset_days=d_shift,
                raw_phrase=m_ev_delay.group(0).strip(),
            )
    return None


def _parse_date_in_segment(text: str) -> ExtractedDate | None:
    stripped = text.strip()
    if VENUE_PREFIX_RE.match(stripped):
        return None
    m_exp = EXPLICIT_DATE_RE.search(stripped)
    if m_exp:
        day = int(m_exp.group(1))
        month = int(m_exp.group(2))
        year = int(m_exp.group(3)) if m_exp.group(3) else None
        if 1 <= day <= 31 and 1 <= month <= 12:
            stated_wd: int | None = None
            stated_wd_phrase = ""
            # Check adjacent window for co-stated weekday (e.g. "thứ Sáu ngày 19/12" or "19/12 (thứ Sáu)")
            # without crossing a transition preposition ("từ thứ Năm sang 19/12").
            before_win = stripped[max(0, m_exp.start() - 28) : m_exp.start()]
            after_win = stripped[m_exp.end() : m_exp.end() + 28]
            for win, is_before in ((before_win, True), (after_win, False)):
                for pat, wd in WEEKDAY_PATTERNS:
                    m_wd_adj = pat.search(win)
                    if not m_wd_adj:
                        continue
                    between = win[m_wd_adj.end() :] if is_before else win[: m_wd_adj.start()]
                    if re.search(
                        r"\b(?:sang|qua|thành|thanh|về|ve|đến|den|tới|toi|to|hay|hoặc|hoac)\b|->|→",
                        between,
                        re.IGNORECASE,
                    ):
                        continue
                    stated_wd = wd
                    stated_wd_phrase = m_wd_adj.group(0).strip()
                    break
                if stated_wd is not None:
                    break
            return ExtractedDate(
                kind="explicit",
                year=year,
                month=month,
                day=day,
                stated_weekday=stated_wd,
                stated_weekday_phrase=stated_wd_phrase,
                raw_phrase=m_exp.group(0).strip(),
            )

    low = stripped.lower()
    # Relative-month explicit day ("mùng 5 tháng sau", "ngày 10 tháng sau", "ngày 26 tháng này", "mồng 8 tháng tới")
    m_rel_month_day = re.search(
        r"\b(?:ngày|ngay|mùng|mung|mồng|mong)\s*(\d{1,2})\s*(?:tháng|thang)\s*(này|nay|sau|tới|toi)\b",
        low,
    )
    if m_rel_month_day:
        day_num = int(m_rel_month_day.group(1))
        rel_tok = m_rel_month_day.group(2)
        if 1 <= day_num <= 31:
            return ExtractedDate(
                kind="relative_month_day",
                day=day_num,
                month_offset=0 if rel_tok in ("này", "nay") else 1,
                raw_phrase=m_rel_month_day.group(0).strip(),
            )

    m_in_days = re.search(r"\b(\d{1,2})\s*(?:ngày|ngay)\s*(?:nữa|nua)\b", low)
    if m_in_days:
        days = int(m_in_days.group(1))
        if 1 <= days <= 60:
            return ExtractedDate(
                kind="relative_days", offset_days=days, raw_phrase=m_in_days.group(0).strip()
            )
    _vn_day_words: dict[str, int] = {
        "một": 1,
        "mot": 1,
        "hai": 2,
        "ba": 3,
        "bốn": 4,
        "bon": 4,
        "tư": 4,
        "năm": 5,
        "nam": 5,
        "sáu": 6,
        "sau": 6,
        "bảy": 7,
        "bay": 7,
        "tám": 8,
        "tam": 8,
        "chín": 9,
        "chin": 9,
        "mười": 10,
        "muoi": 10,
    }
    m_vn_days = re.search(
        r"\b(một|mot|hai|ba|bốn|bon|tư|năm|nam|sáu|sau|bảy|bay|tám|tam|chín|chin|mười|muoi)\s+(?:ngày|ngay)\s*(?:nữa|nua)\b",
        low,
    )
    if m_vn_days:
        w_days = _vn_day_words[m_vn_days.group(1)]
        return ExtractedDate(
            kind="relative_days", offset_days=w_days, raw_phrase=m_vn_days.group(0).strip()
        )
    if re.search(r"\b(?:đầu|dau)\s*(?:tuần\s*sau|tuan\s*sau|tuần\s*tới|tuan\s*toi)\b", low):
        return ExtractedDate(
            kind="weekday", weekday=0, next_week=True, weeks_ahead=1, raw_phrase="đầu tuần sau"
        )
    if re.search(r"\b(?:ngày\s*mốt|ngay\s*mot|ngày\s*kia|ngay\s*kia|\bmốt\b)\b", low):
        return ExtractedDate(kind="relative_days", offset_days=2, raw_phrase="ngày mốt")
    if (
        re.search(r"\b(?:ngày\s*mai|ngay\s*mai|ngmai|tomorrow|(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi)\s*mai)\b", low)
        or re.match(r"^mai\b", stripped)
    ):
        return ExtractedDate(kind="relative_days", offset_days=1, raw_phrase="ngày mai")
    if re.search(r"\b(?:hôm\s*nay|hom\s*nay|hnay|today|(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi)\s*nay)\b", low):
        return ExtractedDate(kind="relative_days", offset_days=0, raw_phrase="hôm nay")

    ev_delta = _parse_event_day_delta(low)
    if ev_delta is not None:
        return ev_delta
    m_next_day_ev = re.search(
        r"\b(?:(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|ngày|ngay)\s+)?(?:hôm\s*sau|hom\s*sau)\b",
        low,
    )
    if m_next_day_ev:
        return ExtractedDate(
            kind="event_offset_days",
            offset_days=1,
            raw_phrase=m_next_day_ev.group(0).strip(),
        )
    m_prev_day_ev = re.search(
        r"\b(?:(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|ngày|ngay)\s+)?h[oô]m\s*tr(?:ước|uoc)\b",
        low,
    )
    if m_prev_day_ev:
        return ExtractedDate(
            kind="event_offset_days",
            offset_days=-1,
            raw_phrase=m_prev_day_ev.group(0).strip(),
        )

    weeks_ahead = 0
    m_multi_wk = re.search(
        r"\b(?:tu[aầ]n\s*(?:sau|t[oớ]i)\s*n[uữ]a|tu[aầ]n\s*kia|"
        r"(?<!thứ\s)(?<!thu\s)([2-8]|hai|ba|bốn|bon)\s*(?:tuần|tuan)\s*(?:nữa|nua))\b",
        low,
    )
    if m_multi_wk:
        wk_tok = m_multi_wk.group(1)
        if wk_tok is None:
            weeks_ahead = 2
        elif wk_tok.isdigit():
            weeks_ahead = max(1, min(8, int(wk_tok)))
        else:
            weeks_ahead = _vn_day_words.get(wk_tok, 2)
    next_week = weeks_ahead >= 1 or bool(
        re.search(
            r"\b(?:tuần\s*sau|tuan\s*sau|tuần\s*tới|tuan\s*toi|next\s+(?:week|monday|mon|tuesday|tues|tue|wednesday|wed|thursday|thurs|thu|friday|fri|saturday|sat|sunday|sun))\b",
            low,
        )
    )
    if next_week and weeks_ahead == 0:
        weeks_ahead = 1
    for pat, wd in WEEKDAY_PATTERNS:
        m_wd = pat.search(stripped)
        if m_wd:
            suffix = (
                f" {weeks_ahead} tuần nữa"
                if weeks_ahead >= 2
                else (" tuần sau" if next_week else "")
            )
            return ExtractedDate(
                kind="weekday",
                weekday=wd,
                next_week=next_week,
                weeks_ahead=weeks_ahead,
                raw_phrase=m_wd.group(0).strip() + suffix,
            )
    return None


def _clean_location(raw_loc: str) -> str:
    loc = EMOJI_STRIP_RE.sub("", raw_loc).strip().strip("\"'“”‘’")
    # Iteratively strip trailing discourse particles or clauses
    for _ in range(3):
        cleaned = LOCATION_TAIL_CLEAN_RE.sub("", loc).strip(" ,;:-")
        if cleaned == loc:
            break
        loc = cleaned
    # Reject time-only or date-only captures (e.g. "đổi sang 20h" or "đổi sang thứ Bảy")
    if not loc or len(loc) < 2:
        return ""
    if re.fullmatch(
        r"(?:\d{1,2}\s*(?::|h|g|giờ|rưỡi|r)\s*\d{0,2}\s*(?:sáng|trưa|chiều|tối|am|pm)?|"
        r"thứ\s*\w+|t[2-7]|chủ\s*nhật|cn|mai|ngày\s*mai|mốt|ngày\s*mốt|tuần\s*sau(?:\s*nữa)?|tuần\s*tới(?:\s*nữa)?|"
        r"(?:(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|ngày|ngay)\s+)?(?:h[oô]m\s*sau|h[oô]m\s*tr(?:ước|uoc))|"
        r"(?:\d|hai|ba|bốn)\s*(?:tuần|tuan)\s*(?:nữa|nua)|"
        r"đầu\s*tuần\s*(?:sau|tới)|cuối\s*tuần(?:\s*này|\s*sau)?|"
        r"(?:đầu|giữa|cuối|dau|giua|cuoi)\s*(?:tháng|thang)(?:\s*này|\s*nay|\s*sau|\s*tới|\s*toi)?|"
        r"sau\s*(?:giờ|gio)\s*(?:làm|lam)(?:\s+(?:thứ|thu)\s*\w+)?|(?:lúc\s*|luc\s*)?(?:giờ\s*|gio\s*)?tan\s*(?:làm|lam|tầm|tam)(?:\s+(?:thứ|thu)\s*\w+)?|"
        r"chiều\s*muộn(?:\s+(?:thứ|thu)\s*\w+)?|sáng\s*sớm(?:\s+(?:thứ|thu)\s*\w+)?|cuối\s*ngày(?:\s+(?:thứ|thu)\s*\w+)?|"
        r"xế\s*chiều(?:\s+(?:thứ|thu)\s*\w+)?|xe\s*chieu(?:\s+(?:thứ|thu)\s*\w+)?|"
        r"tầm\s*(?:sáng|trưa|chiều|tối)(?:\s+(?:thứ|thu)\s*\w+)?|tam\s*(?:sang|trua|chieu|toi)(?:\s+(?:thứ|thu)\s*\w+)?|"
        r"(?:đầu|cuối|dau|cuoi)\s*(?:giờ|gio)\s*(?:sáng|sang|chiều|chieu)(?:\s+(?:thứ|thu)\s*\w+)?|"
        r"giữa\s*trưa(?:\s+thứ\s*\w+)?|đúng\s*(?:trưa|ngọ)(?:\s+thứ\s*\w+)?|"
        r"(?:đúng\s*)?nửa\s*đêm|0\s*(?:h|giờ|gio)\s*(?:đêm|dem)|"
        r"tháng\s*(?:này|nay|sau|tới|toi)|thang\s*(?:nay|sau|toi)|"
        r"(?:\d{1,2}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)\s*ngày\s*nữa|"
        r"(?:quán|chỗ|phòng|địa\s*điểm|nơi)\s*cũ|"
        r"(?:ngày|ngay|mùng|mung|mồng|mong)\s*\d{1,2}\s*(?:th(?:á|a)ng\s*(?:này|nay|sau|tới|toi)|(?:/|-|\s+th(?:á|a)ng\s+)\d{1,2}(?:\s*(?:/|-|\s+n(?:ă|a)m\s+)\d{4})?)|"
        r"\d{1,2}/\d{1,2}(?:/\d{4})?)",
        loc,
        re.IGNORECASE,
    ):
        return ""
    if TIME_RANGE_RE.fullmatch(loc):
        return ""
    if re.match(
        r"^(?:thứ\s*\w+|thu\s*\w+|t[2-7]|chủ\s*nhật|chu\s*nhat|cn|ngày\s*\d|ngay\s*\d|mùng\s*\d|mung\s*\d|mồng\s*\d|mong\s*\d|mai|mốt|mot|hôm\s*nay|hom\s*nay|"
        r"tomorrow|today|next\s+\w+|monday|mon|tuesday|tues?|wednesday|wed|thursday|thurs?|friday|fri|saturday|sat|sunday|sun|"
        r"(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi)\s+(?:nay|mai|mốt|mot|thứ|thu|t[2-7]|chủ\s*nhật|chu\s*nhat|cn)|"
        r"(?:từ\s+|tu\s+|from\s+)?\d{1,2}\s*(?:h|g|:|giờ|gio|rưỡi|ruoi|am\b|pm\b|o['’]?clock\b))",
        loc,
        re.IGNORECASE,
    ):
        m_inner = re.search(
            r"\b(?:ở|o|tại|tai)\s+((?:quán|quan|phòng|phong|tiệm|tiem|nhà\s*hàng|nha\s*hang|"
            r"cà\s*phê|ca\s*phe|cafe|tòa|toa|sảnh|sanh|cơ\s*sở)\b.+)$",
            loc,
            re.IGNORECASE,
        )
        if m_inner:
            return m_inner.group(1).strip(" ,;:-")
        return ""
    return loc


def _extract_location_from_turn(text: str) -> str | None:
    if KEEP_LOCATION_RE.search(text):
        return None
    for m_online in ONLINE_PLATFORM_RE.finditer(text):
        before_ctx = text[max(0, m_online.start() - 24) : m_online.start()]
        if re.search(r"\b(?:không|ko|khong|khum|bỏ|bo|hết|het|ngừng|ngung|đừng|dung)\b", before_ctx, re.IGNORECASE):
            continue
        plat = m_online.group(1).strip()
        low = plat.lower()
        if "meet" in low:
            return "Google Meet"
        if "teams" in low:
            return "Microsoft Teams"
        if "zoom" in low:
            return "Zoom"
        return plat
    last_candidate: str | None = None
    for pat in LOCATION_PATTERNS:
        for m in pat.finditer(text):
            candidate = _clean_location(m.group(1))
            if candidate:
                last_candidate = candidate
    return last_candidate


def _detect_source_timezone(text: str) -> tuple[str | None, str | None]:
    """Return (iana_tz, ambiguous_phrase)."""
    m_amb = AMBIGUOUS_TIMEZONE_RE.search(text)
    if m_amb:
        return None, m_amb.group(1).strip()
    for pat, tz_name in SOURCE_TIMEZONE_PATTERNS:
        if pat.search(text):
            return tz_name, None
    return None, None


def _parse_vn_duration_groups(m: re.Match[str]) -> int:
    if m.group(1):
        return 30
    if m.group(3):
        return int(m.group(3)) * 60 + 30
    if m.group(5) and m.group(6):
        return int(m.group(5)) * 60 + int(m.group(6))
    if m.group(7) and m.group(8):
        val = int(m.group(7))
        unit = m.group(8).lower()
        return val * 60 if unit in ("tiếng", "tieng", "giờ", "gio", "h", "hr", "hrs", "hour", "hours") else val
    return 0


def _extract_duration(
    text: str, evidence: ChatEvidence, confirmed: bool
) -> ExtractedDuration | None:
    cleaned = REMINDER_RE.sub(lambda m: " " * len(m.group(0)), text)
    for regex, sign in ((DURATION_DELTA_EXTEND_RE, 1), (DURATION_DELTA_SHORTEN_RE, -1)):
        m_d = regex.search(cleaned)
        if m_d:
            mins = _parse_vn_duration_groups(m_d)
            if 0 < mins <= 720:
                return ExtractedDuration(
                    minutes=sign * mins,
                    raw_phrase=m_d.group(0).strip(),
                    is_delta=True,
                    confirmed=confirmed,
                    evidence=evidence,
                )
    m = DURATION_RE.search(cleaned)
    if not m:
        return None
    mins = _parse_vn_duration_groups(m)
    if 0 < mins <= 720:
        return ExtractedDuration(
            minutes=mins,
            raw_phrase=m.group(0).strip(),
            is_delta=False,
            confirmed=confirmed,
            evidence=evidence,
        )
    return None


_REMINDER_ADDITIVE_RE = re.compile(
    r"\b(?:thêm\s+(?:lịch\s*)?nhắc|them\s+(?:lich\s*)?nhac|nhắc\s+thêm|nhac\s+them|"
    r"báo\s+thêm|bao\s+them|add\s+(?:a\s+|an\s+)?(?:extra\s+)?remind|extra\s+remind)\b",
    re.IGNORECASE,
)


def _extract_reminder(text: str, evidence: ChatEvidence, confirmed: bool) -> ExtractedReminder | None:
    m_clear = REMINDER_CLEAR_RE.search(text)
    found: list[tuple[int, int, str]] = []  # (start_pos, minutes, raw_phrase)

    for m in REMINDER_RE.finditer(text):
        if m.group(1):  # "nửa tiếng" / "nửa giờ"
            mins = 30
        elif m.group(3):  # "1 tiếng rưỡi"
            mins = int(m.group(3)) * 60 + 30
        elif m.group(5) and m.group(6):  # "1h15" / "1 giờ 15"
            mins = int(m.group(5)) * 60 + int(m.group(6))
        elif m.group(7) and m.group(8):  # standard "30 phút" / "2 tiếng" / "1 ngày"
            val = int(m.group(7))
            unit = m.group(8).lower()
            if unit in ("ngày", "ngay", "day", "days"):
                mins = val * 1440
            elif unit in ("tiếng", "tieng", "giờ", "gio", "h"):
                mins = val * 60
            else:
                mins = val
        else:
            continue
        if 0 < mins <= 10_080:
            found.append((m.start(), mins, m.group(0).strip()))
            # Check for chained secondary tier right after "và/với <N> phút/tiếng/ngày" or "với nửa tiếng"
            tail_seg = text[m.end() : m.end() + 40]
            m_chain = re.match(
                r"^\s*(?:và|va|với|voi|,|\+|&)\s*(?:trước\s*|truoc\s*)?"
                r"(?:(nửa|nua)\s*(tiếng|tieng|giờ|gio)|"
                r"(\d{1,3})\s*(phút|phut|p\b|mins?|tiếng|tieng|giờ|gio|h\b|ngày|ngay|days?))",
                tail_seg,
                re.IGNORECASE,
            )
            if m_chain:
                if m_chain.group(1):
                    c_mins = 30
                else:
                    c_val = int(m_chain.group(3))
                    c_unit = m_chain.group(4).lower()
                    if c_unit in ("ngày", "ngay", "day", "days"):
                        c_mins = c_val * 1440
                    elif c_unit in ("tiếng", "tieng", "giờ", "gio", "h"):
                        c_mins = c_val * 60
                    else:
                        c_mins = c_val
                if 0 < c_mins <= 10_080:
                    found.append((m.end() + m_chain.start(), c_mins, m_chain.group(0).strip()))

    for m_bi in REMINDER_BILINGUAL_RE.finditer(text):
        # Skip spans already covered by REMINDER_RE
        if any(abs(m_bi.start() - sp) < 4 for sp, _, _ in found):
            continue
        val = int(m_bi.group(1))
        unit = m_bi.group(2).lower()
        if unit in ("ngày", "ngay", "day", "days"):
            mins = val * 1440
        elif unit in ("tiếng", "tieng", "giờ", "gio", "h", "hr", "hrs", "hour", "hours"):
            mins = val * 60
        else:
            mins = val
        if 0 < mins <= 10_080:
            found.append((m_bi.start(), mins, m_bi.group(0).strip()))

    found.sort(key=lambda item: item[0])
    if m_clear and (not found or m_clear.start() >= found[-1][0]):
        return ExtractedReminder(
            minutes_before=None,
            extra_minutes_before=[],
            raw_phrase=m_clear.group(0).strip(),
            confirmed=confirmed,
            evidence=evidence,
        )
    if not found:
        return None

    unique_mins = sorted({mins for _, mins, _ in found})
    primary = unique_mins[0]  # nearest lead time stays in primary relative_reminder_minutes
    extras = sorted([x for x in unique_mins if x != primary], reverse=True)
    raw_joined = " + ".join(p for _, _, p in found)
    return ExtractedReminder(
        minutes_before=primary,
        extra_minutes_before=extras,
        is_additive=bool(_REMINDER_ADDITIVE_RE.search(text)),
        raw_phrase=raw_joined,
        confirmed=confirmed,
        evidence=evidence,
    )


def _extract_time_delta(
    text: str, evidence: ChatEvidence, confirmed: bool
) -> ExtractedTimeDelta | None:
    # Mask reminder and duration-delta phrases first so they aren't confused with start-time shift
    cleaned = REMINDER_RE.sub(lambda m: " " * len(m.group(0)), text)
    cleaned = DURATION_DELTA_EXTEND_RE.sub(lambda m: " " * len(m.group(0)), cleaned)
    cleaned = DURATION_DELTA_SHORTEN_RE.sub(lambda m: " " * len(m.group(0)), cleaned)
    for regex, sign in ((TIME_DELTA_EARLY_RE, -1), (TIME_DELTA_DELAY_RE, 1)):
        m = regex.search(cleaned)
        if m:
            mins = _parse_vn_duration_groups(m)
            if 0 < mins <= 720:
                return ExtractedTimeDelta(
                    delta_minutes=sign * mins,
                    raw_phrase=m.group(0).strip(),
                    confirmed=confirmed,
                    evidence=evidence,
                )
    return None


_CONTRAST_NEG_TARGET_RE = re.compile(
    r"\b(?:không\s*phải|khong\s*phai|ko\s*phải|ko\s*phai|k\s*phải|k\s*phai)\b.+?"
    r"(?:,\s*|\s+)(?:mà\s*là|ma\s*la|mà(?=\s+(?:đổi|dời|chuyển|doi|chuyen|hủy|huy)))\s+(.+)",
    re.IGNORECASE,
)
_CONTRAST_CLAUSE_SPLIT_RE = re.compile(
    r"^(.*?)[.;]\s+((?:còn|con|riêng|rieng|nhưng\s*riêng|nhung\s*rieng)\s+.+)$",
    re.IGNORECASE,
)
_PASSIVE_CLAUSE_RE = re.compile(
    r"\b(?:vẫn\s*giữ|van\s*giu|giữ\s*nguyên|giu\s*nguyen|như\s*cũ|nhu\s*cu|"
    r"chưa\s*chốt|chua\s*chot|để\s*chiều|de\s*chieu|để\s*sau|de\s*sau|tính\s*sau|tinh\s*sau)\b",
    re.IGNORECASE,
)
_ACTIVE_UPDATE_CLAUSE_RE = re.compile(
    r"\b(?:chốt|chot|đổi|doi|dời|zời|chuyển|chuyen|hủy|huỷ|huy|lùi|lui|đẩy|day)\b",
    re.IGNORECASE,
)


def _focus_active_clause(text: str) -> str:
    """When one turn contrasts a kept/deferred/negated event with ONE updated event, focus on the active clause."""
    m_neg = _CONTRAST_NEG_TARGET_RE.search(text)
    if m_neg:
        focused = m_neg.group(1).strip()
        if focused and _ACTIVE_UPDATE_CLAUSE_RE.search(focused):
            return focused
    m_sp = _CONTRAST_CLAUSE_SPLIT_RE.match(text.strip())
    if m_sp:
        first_c, second_c = m_sp.group(1).strip(), m_sp.group(2).strip()
        if _PASSIVE_CLAUSE_RE.search(first_c) and _ACTIVE_UPDATE_CLAUSE_RE.search(second_c):
            return second_c
    return text


def extract_chat_intent(chat_text: str) -> ChatExtraction:
    """Step 1: Parse Vietnamese multi-turn chat into structured intents with verbatim evidence."""
    turns = parse_chat_turns(chat_text)
    extraction = ChatExtraction(turns=turns, topic_text=chat_text)

    if not turns:
        return extraction

    focused_topic_parts: list[str] = []
    any_focused = False

    # Track tentative vs confirmed candidates across turns
    tentative_times: list[ExtractedTime] = []
    confirmed_times: list[ExtractedTime] = []
    tentative_end_times: list[ExtractedTime] = []
    confirmed_end_times: list[ExtractedTime] = []
    tentative_durations: list[ExtractedDuration] = []
    confirmed_durations: list[ExtractedDuration] = []
    tentative_deltas: list[ExtractedTimeDelta] = []
    confirmed_deltas: list[ExtractedTimeDelta] = []
    tentative_dates: list[ExtractedDate] = []
    confirmed_dates: list[ExtractedDate] = []
    tentative_locs: list[ExtractedLocation] = []
    confirmed_locs: list[ExtractedLocation] = []
    tentative_cancels: list[ExtractedCancel] = []
    confirmed_cancels: list[ExtractedCancel] = []
    confirmed_reminders: list[ExtractedReminder] = []
    tentative_reminders: list[ExtractedReminder] = []

    last_tentative_fields: list[str] = []

    for turn in turns:
        raw_turn_text = turn.text
        text = _focus_active_clause(raw_turn_text)
        if text != raw_turn_text:
            any_focused = True
        text = _normalize_vietnamese_time_words(text)
        focused_topic_parts.append(text)
        ev = ChatEvidence(turn_index=turn.turn_index, speaker=turn.speaker, quote=turn.raw_line)

        # Skip quoted-reply context lines (`> Minh: ...` or `Trả lời Huy: ...`) from mutating intent
        if QUOTE_REPLY_LINE_RE.match(turn.raw_line.strip()):
            continue

        # Skip pure sticker / emoji-only / reaction banner turns
        stripped_no_emoji = EMOJI_STRIP_RE.sub("", text).strip()
        if (
            not stripped_no_emoji
            or re.fullmatch(r"\[(?:sticker|hình\s*ảnh|ảnh|gif|emoji)\]|đã\s*thả\s*cảm\s*xúc", stripped_no_emoji, re.IGNORECASE)
        ):
            continue

        # Standalone confirmation confirms the immediately preceding tentative turn's proposals
        if STANDALONE_CONFIRM_RE.match(text.strip()):
            if "time" in last_tentative_fields and tentative_times:
                t = tentative_times[-1]
                t.confirmed = True
                confirmed_times.append(t)
            if "end_time" in last_tentative_fields and tentative_end_times:
                et_end = tentative_end_times[-1]
                et_end.confirmed = True
                confirmed_end_times.append(et_end)
            if "duration" in last_tentative_fields and tentative_durations:
                dur = tentative_durations[-1]
                dur.confirmed = True
                confirmed_durations.append(dur)
            if "time_delta" in last_tentative_fields and tentative_deltas:
                td = tentative_deltas[-1]
                td.confirmed = True
                confirmed_deltas.append(td)
            if "date" in last_tentative_fields and tentative_dates:
                d = tentative_dates[-1]
                d.confirmed = True
                confirmed_dates.append(d)
            if "location" in last_tentative_fields and tentative_locs:
                loc = tentative_locs[-1]
                loc.confirmed = True
                confirmed_locs.append(loc)
            if "cancel" in last_tentative_fields and tentative_cancels:
                c = tentative_cancels[-1]
                c.confirmed = True
                confirmed_cancels.append(c)
            if "reminder" in last_tentative_fields and tentative_reminders:
                r = tentative_reminders[-1]
                r.confirmed = True
                confirmed_reminders.append(r)
            last_tentative_fields = []
            continue

        tentative = _is_tentative(text)
        confirmed = not tentative
        turn_added_tentative: list[str] = []

        # Skip pure rejection turns ("20h mình kẹt rồi", "t7 mình bận rồi") that propose no alternative
        if (
            REJECTION_TURN_RE.search(text)
            and "?" not in text
            and len(_parse_times_in_text(text)) < 2
            and not re.search(r"\b(?:đổi|dời|zời|chuyển|giữ|sang|qua|lùi|đẩy|hủy|huỷ|cancel|hay)\b", text, re.IGNORECASE)
        ):
            continue

        # Track referenced original weekday/time (e.g. "lịch thứ Sáu", "buổi 19h")
        for pat, wd in WEEKDAY_PATTERNS:
            if pat.search(text) and extraction.referenced_weekday is None:
                extraction.referenced_weekday = wd
                break

        # 1. Global no-change / negated cancel
        if CANCEL_NEG_RE.search(text):
            c_neg = ExtractedCancel(cancelled=False, confirmed=True, evidence=ev)
            confirmed_cancels.append(c_neg)
            # Only treat negated-cancel as explicit_no_change when the turn isn't ALSO proposing a reschedule/shift
            if not re.search(
                r"\b(?:đổi|doi|dời|zời|chuyển|chuyen|lùi|lui|đẩy|day|kéo\s*dài|rút\s*ngắn|sang|qua)\b",
                text,
                re.IGNORECASE,
            ):
                extraction.explicit_no_change = True
                extraction.no_change_evidence = ev

        if GLOBAL_NO_CHANGE_RE.search(text):
            extraction.explicit_no_change = True
            extraction.no_change_evidence = ev
            # Clear earlier turns' tentative/confirmed proposals superseded by an explicit global no-change retraction
            confirmed_dates = [d for d in confirmed_dates if d.evidence and d.evidence.turn_index >= turn.turn_index]
            confirmed_times = [t for t in confirmed_times if t.evidence and t.evidence.turn_index >= turn.turn_index]
            confirmed_deltas = [d for d in confirmed_deltas if d.evidence and d.evidence.turn_index >= turn.turn_index]
            confirmed_locs = [loc for loc in confirmed_locs if loc.evidence and loc.evidence.turn_index >= turn.turn_index]

        # 2. Cancel intent (only when not negated and not clearing a reminder)
        text_no_rem_clear = REMINDER_CLEAR_RE.sub(" ", text)
        if CANCEL_POS_RE.search(text_no_rem_clear) and not CANCEL_NEG_RE.search(text):
            c_pos = ExtractedCancel(cancelled=True, confirmed=confirmed, evidence=ev)
            if confirmed:
                confirmed_cancels.append(c_pos)
            else:
                tentative_cancels.append(c_pos)
                turn_added_tentative.append("cancel")

        # 3. Reminder intent
        rem = _extract_reminder(text, ev, confirmed)
        if rem is not None:
            if confirmed:
                confirmed_reminders.append(rem)
            else:
                tentative_reminders.append(rem)
                turn_added_tentative.append("reminder")

        # 3b. Relative time-shift delta ("lùi lại 30 phút", "sớm hơn 1 tiếng")
        tdelta = _extract_time_delta(text, ev, confirmed)
        if tdelta is not None:
            if confirmed:
                confirmed_deltas.append(tdelta)
            else:
                tentative_deltas.append(tdelta)
                turn_added_tentative.append("time_delta")

        # 3c. Explicit duration ("kéo dài thành 2 tiếng", "rút ngắn còn 45 phút", "họp 90 phút")
        dur_item = _extract_duration(text, ev, confirmed)
        if dur_item is not None:
            if confirmed:
                confirmed_durations.append(dur_item)
            else:
                tentative_durations.append(dur_item)
                turn_added_tentative.append("duration")

        # Detect source timezone mention in this turn (e.g., "giờ Nhật", "JST", or ambiguous "giờ Mỹ")
        source_tz, amb_tz = _detect_source_timezone(text)
        if amb_tz is not None and confirmed:
            extraction.ambiguous_timezone_phrase = amb_tz
            extraction.ambiguous_timezone_evidence = ev

        # 4. Explicit KEEP time ("giữ 19h", "vẫn 19:00")
        keep_time_match = KEEP_TIME_RE.search(text)
        keep_time_handled = False
        if keep_time_match:
            keep_sub = keep_time_match.group(0)
            parsed_keep = _parse_times_in_text(keep_sub)
            if parsed_keep:
                kh, km, kamb, kraw, _ = parsed_keep[0]
                kt = ExtractedTime(
                    hour=kh,
                    minute=km,
                    ambiguous_12h=kamb,
                    raw_phrase=kraw,
                    is_keep=True,
                    confirmed=confirmed,
                    source_timezone=source_tz,
                    evidence=ev,
                )
                if confirmed:
                    confirmed_times.append(kt)
                else:
                    tentative_times.append(kt)
                    turn_added_tentative.append("time")
                keep_time_handled = True

        # 4b. End-only extension ("kéo dài đến 16:30") or explicit start-end range ("19h–20h30", "từ 15:00 đến 16:30")
        range_handled = False
        m_ext_end = EXTEND_END_ONLY_RE.search(text)
        if m_ext_end:
            end_parsed = _parse_times_in_text(m_ext_end.group(0))
            if end_parsed:
                eh, em, eamb, eraw, _ = end_parsed[-1]
                end_t = ExtractedTime(
                    hour=eh,
                    minute=em,
                    ambiguous_12h=eamb,
                    raw_phrase=eraw,
                    is_keep=False,
                    confirmed=confirmed,
                    source_timezone=source_tz,
                    evidence=ev,
                )
                if confirmed:
                    confirmed_end_times.append(end_t)
                else:
                    tentative_end_times.append(end_t)
                    turn_added_tentative.append("end_time")
                range_handled = True

        m_range = TIME_RANGE_RE.search(text) if not range_handled else None
        if m_range and not keep_time_handled:
            range_times = _parse_times_in_text(m_range.group(0))
            if len(range_times) >= 2:
                sh, sm, samb, sraw, _ = range_times[0]
                eh, em, eamb, eraw, _ = range_times[1]
                # Inherit AM/PM period across range endpoints ("8h rưỡi sáng đến 10h", "7h tối đến 9h", "8h đến 10h sáng")
                if not samb and eamb:
                    if sh >= 12 and 1 <= eh <= 11 and (eh + 12, em) > (sh, sm):
                        eh += 12
                        eamb = False
                    elif sh < 12 and (eh, em) > (sh, sm):
                        eamb = False
                elif samb and not eamb:
                    if eh >= 12 and 1 <= sh <= 11 and (sh + 12, sm) < (eh, em):
                        sh += 12
                        samb = False
                    elif eh < 12 and (sh, sm) < (eh, em):
                        samb = False
                if (eh, em) <= (sh, sm) and not (samb or eamb):
                    extraction.invalid_time_range_reason = (
                        f"Khoảng giờ '{m_range.group(0).strip()}' có giờ kết thúc không muộn hơn giờ bắt đầu. "
                        "Vui lòng xác nhận lại khoảng giờ hợp lệ."
                    )
                    extraction.invalid_time_range_evidence = ev
                else:
                    st_obj = ExtractedTime(
                        hour=sh,
                        minute=sm,
                        ambiguous_12h=samb,
                        raw_phrase=sraw,
                        is_keep=False,
                        confirmed=confirmed,
                        source_timezone=source_tz,
                        evidence=ev,
                    )
                    en_obj = ExtractedTime(
                        hour=eh,
                        minute=em,
                        ambiguous_12h=eamb,
                        raw_phrase=eraw,
                        is_keep=False,
                        confirmed=confirmed,
                        source_timezone=source_tz,
                        evidence=ev,
                    )
                    if confirmed:
                        confirmed_times.append(st_obj)
                        confirmed_end_times.append(en_obj)
                    else:
                        tentative_times.append(st_obj)
                        tentative_end_times.append(en_obj)
                        turn_added_tentative.extend(["time", "end_time"])
                range_handled = True

        # 5. Single time changes
        parsed_times = _parse_times_in_text(text)
        # If turn rejects a single mentioned time ("10h mình bận, lùi thêm 1 tiếng"), keep only the relative shift
        if (
            parsed_times
            and not keep_time_handled
            and not range_handled
            and not (tdelta is not None and REJECTION_TURN_RE.search(text) and len(parsed_times) == 1)
        ):
            if extraction.referenced_time_hour is None:
                extraction.referenced_time_hour = parsed_times[0][0]
            # If two times appear ("từ 19h sang 20h" / "thay vì 19h thì 20h"), take the target (last) one
            if len(parsed_times) >= 2:
                chosen = parsed_times[-1]
                extraction.referenced_time_hour = parsed_times[0][0]
            else:
                chosen = parsed_times[0]

            # Only treat single time as a proposed change if turn has a change/confirm cue, '*19h30' correction, or isn't purely referencing
            h, mi, amb, raw_t, _ = chosen
            has_time_change_cue = (
                bool(TIME_CHANGE_TRIGGER_RE.search(text))
                or text.lstrip().startswith("*")
                or len(parsed_times) >= 2
                or tentative
            )
            if has_time_change_cue:
                et = ExtractedTime(
                    hour=h,
                    minute=mi,
                    ambiguous_12h=amb,
                    raw_phrase=raw_t,
                    is_keep=False,
                    confirmed=confirmed,
                    source_timezone=source_tz,
                    evidence=ev,
                )
                if confirmed:
                    confirmed_times.append(et)
                else:
                    tentative_times.append(et)
                    turn_added_tentative.append("time")

        # 6. Date changes (scan all shifts in turn and prefer the LAST valid target date, e.g. "định dời thứ Bảy, chốt về Chủ Nhật")
        last_date_shift: ExtractedDate | None = _parse_event_day_delta(text.lower())
        if last_date_shift is None:
            for m_ds in DATE_SHIFT_TRIGGER_RE.finditer(text):
                cand_ed = _parse_date_in_segment(m_ds.group(1))
                if cand_ed is not None:
                    last_date_shift = cand_ed
        if last_date_shift is not None:
            last_date_shift.confirmed = confirmed
            last_date_shift.evidence = ev
            if confirmed:
                confirmed_dates.append(last_date_shift)
            else:
                tentative_dates.append(last_date_shift)
                turn_added_tentative.append("date")
        else:
            # Check if turn says "sang thứ Bảy" / "qua chủ nhật" / "về Chủ Nhật" / "dời sang ngày 20/12"
            last_target_ed: ExtractedDate | None = None
            for m_target_date in re.finditer(
                r"(?:sang|qua|về|ve|đến|tới|vào|thành|dời|zời|chốt|chot|mà\s*là|ma\s*la)\s+([^,.;!?]+)", text, re.IGNORECASE
            ):
                cand_ed = _parse_date_in_segment(m_target_date.group(1))
                if cand_ed is not None:
                    last_target_ed = cand_ed
            if last_target_ed is not None:
                ed = last_target_ed
                # Guard: if sentence is "tối thứ Sáu giữ 19h đổi quán...", "thứ Sáu" is context not a shift
                is_explicit_date_shift = bool(
                    re.search(
                        r"\b(?:dời|zời|chuyển|chuyen|"
                        r"(?:đổi|doi)\s*(?:ngày|ngay|sang|qua|lịch|lich|buổi|buoi|cuộc\s*họp|cuoc\s*hop|hẹn|hen|kèo|keo)|"
                        r"(?:chốt|chot)\s+(?:về|ve|sang|qua|t[2-7]|cn|chủ\s*nhật|chu\s*nhat|thứ\s*\w+|thu\s*\w+|hnay|hôm\s*nay|hom\s*nay|ngmai|ngày\s*mai|ngay\s*mai)|"
                        r"mà\s*là|ma\s*la|"
                        r"lùi|lui|đẩy|day)\b",
                        text,
                        re.IGNORECASE,
                    )
                ) or (
                    ed.kind == "weekday"
                    and extraction.referenced_weekday is not None
                    and ed.weekday != extraction.referenced_weekday
                ) or (ed.kind in ("explicit", "relative_days", "relative_month_day"))
                if is_explicit_date_shift:
                    ed.confirmed = confirmed
                    ed.evidence = ev
                    if confirmed:
                        confirmed_dates.append(ed)
                    else:
                        tentative_dates.append(ed)
                        turn_added_tentative.append("date")
            elif re.search(r"\b(?:giữ\s*(?:nguyên\s*)?ngày|vẫn\s*(?:ngày|thứ))\b", text, re.IGNORECASE):
                keep_ed = _parse_date_in_segment(text)
                if keep_ed is not None:
                    keep_ed.is_keep = True
                    keep_ed.confirmed = confirmed
                    keep_ed.evidence = ev
                    if confirmed:
                        confirmed_dates.append(keep_ed)
            elif tentative_dates and not _has_confirm_signal(text):
                # Counter-proposal date from another speaker (e.g. "Chủ Nhật mới rảnh được")
                counter_ed = _parse_date_in_segment(text)
                if counter_ed is not None:
                    counter_ed.confirmed = False
                    counter_ed.evidence = ev
                    tentative_dates.append(counter_ed)
                    turn_added_tentative.append("date")

        # 7. Location changes or explicit KEEP location
        if KEEP_LOCATION_RE.search(text):
            kl = ExtractedLocation(value="", is_keep=True, confirmed=confirmed, evidence=ev)
            if confirmed:
                confirmed_locs.append(kl)
        else:
            loc_val = _extract_location_from_turn(text)
            if loc_val:
                el = ExtractedLocation(
                    value=loc_val, is_keep=False, confirmed=confirmed, evidence=ev
                )
                if confirmed:
                    confirmed_locs.append(el)
                else:
                    tentative_locs.append(el)
                    turn_added_tentative.append("location")

        if turn_added_tentative:
            last_tentative_fields = turn_added_tentative
        elif confirmed and (
            (confirmed_times and confirmed_times[-1].evidence == ev)
            or (confirmed_dates and confirmed_dates[-1].evidence == ev)
            or (confirmed_locs and confirmed_locs[-1].evidence == ev)
            or (confirmed_cancels and confirmed_cancels[-1].evidence == ev)
            or (confirmed_deltas and confirmed_deltas[-1].evidence == ev)
            or (confirmed_reminders and confirmed_reminders[-1].evidence == ev)
        ):
            # A confirmed proposal supersedes earlier tentative turns so a later "ok chốt" won't re-activate stale tentative turns
            last_tentative_fields = []

    # --- Resolve priority: confirmed > tentative; detect unresolved conflicts ---
    def _has_distinct_time_conflict(items: list[ExtractedTime]) -> bool:
        uniq = {(x.hour, x.minute, x.is_keep) for x in items}
        return len(uniq) >= 2

    def _has_distinct_date_conflict(items: list[ExtractedDate]) -> bool:
        uniq = {
            (x.kind, x.year, x.month, x.day, x.weekday, x.offset_days, x.next_week, x.weeks_ahead)
            for x in items
        }
        return len(uniq) >= 2

    def _has_distinct_loc_conflict(items: list[ExtractedLocation]) -> bool:
        uniq = {_strip_accents(x.value) for x in items if x.value}
        return len(uniq) >= 2

    def _has_distinct_reminder_conflict(items: list[ExtractedReminder]) -> bool:
        uniq = {x.minutes_before for x in items}
        return len(uniq) >= 2

    # Check unresolved conflicts between different speakers when NO final confirmation resolves them
    # Case A: multiple conflicting tentative proposals and zero confirmed proposals
    if not confirmed_times and _has_distinct_time_conflict(tentative_times):
        t1, t2 = tentative_times[0], tentative_times[-1]
        extraction.conflict_question = (
            f"Cuộc trò chuyện có hai đề xuất giờ khác nhau ({t1.raw_phrase} và {t2.raw_phrase}) "
            "nhưng chưa có tin chốt. Bạn muốn dùng giờ nào?"
        )
        extraction.conflict_evidence = [e for e in (t1.evidence, t2.evidence) if e is not None]
    elif not confirmed_dates and _has_distinct_date_conflict(tentative_dates):
        d1, d2 = tentative_dates[0], tentative_dates[-1]
        extraction.conflict_question = (
            f"Cuộc trò chuyện có hai đề xuất ngày khác nhau ({d1.raw_phrase} và {d2.raw_phrase}) "
            "nhưng chưa chốt. Bạn muốn dời sang ngày nào?"
        )
        extraction.conflict_evidence = [e for e in (d1.evidence, d2.evidence) if e is not None]
    elif not confirmed_locs and _has_distinct_loc_conflict(tentative_locs):
        l1, l2 = tentative_locs[0], tentative_locs[-1]
        extraction.conflict_question = (
            f"Cuộc trò chuyện đang nêu hai địa điểm khác nhau ({l1.value} và {l2.value}) "
            "nhưng chưa chốt. Bạn muốn chọn địa điểm nào?"
        )
        extraction.conflict_evidence = [e for e in (l1.evidence, l2.evidence) if e is not None]
    elif not confirmed_reminders and _has_distinct_reminder_conflict(tentative_reminders):
        r1, r2 = tentative_reminders[0], tentative_reminders[-1]
        extraction.conflict_question = (
            f"Cuộc trò chuyện có hai đề xuất nhắc việc khác nhau ({r1.raw_phrase} và {r2.raw_phrase}) "
            "nhưng chưa chốt. Bạn muốn đặt nhắc trước bao lâu?"
        )
        extraction.conflict_evidence = [e for e in (r1.evidence, r2.evidence) if e is not None]

    # Case B: two different speakers make conflicting statements without consensus
    if extraction.conflict_question is None and len(confirmed_times) >= 2:
        t_prev, t_last = confirmed_times[-2], confirmed_times[-1]
        is_direct_contradiction = bool(
            t_last.evidence and CONTRADICTION_PREFIX_RE.search(t_last.evidence.quote)
        )
        if (
            (t_prev.hour, t_prev.minute) != (t_last.hour, t_last.minute)
            and t_prev.evidence
            and t_last.evidence
            and t_prev.evidence.speaker
            and t_last.evidence.speaker
            and t_prev.evidence.speaker != t_last.evidence.speaker
            and not t_last.is_keep
            and (is_direct_contradiction or not _has_confirm_signal(t_last.evidence.quote))
        ):
            extraction.conflict_question = (
                f"{t_prev.evidence.speaker} nói {t_prev.raw_phrase} còn {t_last.evidence.speaker} "
                f"nói {t_last.raw_phrase}, chưa thấy xác nhận chung. Bạn muốn chốt giờ nào?"
            )
            extraction.conflict_evidence = [t_prev.evidence, t_last.evidence]

    # Case C: a LATER tentative counter-proposal challenges an earlier confirmed time or venue without resolution
    if extraction.conflict_question is None and confirmed_times and tentative_times:
        t_conf = confirmed_times[-1]
        t_chal = tentative_times[-1]
        if (
            t_conf.evidence
            and t_chal.evidence
            and t_chal.evidence.turn_index > t_conf.evidence.turn_index
            and (t_conf.hour, t_conf.minute) != (t_chal.hour, t_chal.minute)
        ):
            extraction.conflict_question = (
                f"Có đề xuất đổi ý sau tin chốt ({t_conf.raw_phrase} so với {t_chal.raw_phrase}) "
                "nhưng chưa có xác nhận cuối. Bạn muốn chốt giờ nào?"
            )
            extraction.conflict_evidence = [t_conf.evidence, t_chal.evidence]

    if extraction.conflict_question is None and confirmed_locs and tentative_locs:
        l_conf = confirmed_locs[-1]
        l_chal = tentative_locs[-1]
        if (
            l_conf.evidence
            and l_chal.evidence
            and l_chal.evidence.turn_index > l_conf.evidence.turn_index
            and _strip_accents(l_conf.value) != _strip_accents(l_chal.value)
        ):
            extraction.conflict_question = (
                f"Có đề xuất địa điểm khác sau đó ('{l_conf.value}' so với '{l_chal.value}') "
                "nhưng chưa có xác nhận cuối. Bạn muốn chọn địa điểm nào?"
            )
            extraction.conflict_evidence = [l_conf.evidence, l_chal.evidence]

    if extraction.conflict_question is None and len(confirmed_locs) >= 2:
        l_prev, l_last = confirmed_locs[-2], confirmed_locs[-1]
        if (
            l_prev.value
            and l_last.value
            and _strip_accents(l_prev.value) != _strip_accents(l_last.value)
            and l_prev.evidence
            and l_last.evidence
            and l_prev.evidence.speaker
            and l_last.evidence.speaker
            and l_prev.evidence.speaker != l_last.evidence.speaker
            and not _has_confirm_signal(l_last.evidence.quote)
        ):
            extraction.conflict_question = (
                f"{l_prev.evidence.speaker} nêu '{l_prev.value}' còn {l_last.evidence.speaker} "
                f"nêu '{l_last.value}', chưa có tin chốt. Bạn muốn chọn địa điểm nào?"
            )
            extraction.conflict_evidence = [l_prev.evidence, l_last.evidence]

    def _aggregate_deltas(deltas: list[ExtractedTimeDelta]) -> ExtractedTimeDelta:
        """Aggregate multi-step relative deltas while avoiding double-counting confirmation echoes."""
        running = deltas[0].delta_minutes
        phrases = [deltas[0].raw_phrase]
        prev = deltas[0]
        for cur in deltas[1:]:
            cur_quote = cur.evidence.quote if cur.evidence else ""
            has_additive = bool(re.search(r"\b(?:thêm|them|nữa|nua)\b", cur_quote, re.IGNORECASE))
            is_echo = (
                cur.delta_minutes == prev.delta_minutes
                and cur.evidence is not None
                and prev.evidence is not None
                and cur.evidence.speaker != prev.evidence.speaker
                and bool(
                    re.search(
                        r":\s*(?:ok|oke|okay|ừ|uh|chốt|chot|đồng\s*ý|nhất\s*trí)\b",
                        cur_quote,
                        re.IGNORECASE,
                    )
                )
            )
            if is_echo:
                prev = cur
                continue
            if has_additive:
                running += cur.delta_minutes
                phrases.append(cur.raw_phrase)
            else:
                running = cur.delta_minutes
                phrases = [cur.raw_phrase]
            prev = cur
        return ExtractedTimeDelta(
            delta_minutes=running,
            raw_phrase=" + ".join(phrases),
            confirmed=True,
            evidence=deltas[-1].evidence,
        )

    # Pick final confirmed intents
    if confirmed_cancels:
        extraction.cancel_intent = confirmed_cancels[-1]
        if (
            extraction.cancel_intent.cancelled
            and extraction.conflict_question is not None
            and extraction.cancel_intent.evidence is not None
        ):
            cancel_turn = extraction.cancel_intent.evidence.turn_index
            max_conflict_turn = max(
                (e.turn_index for e in extraction.conflict_evidence),
                default=-1,
            )
            if cancel_turn > max_conflict_turn:
                extraction.conflict_question = None
                extraction.conflict_evidence = []
    if confirmed_times:
        extraction.time_intent = confirmed_times[-1]
        if extraction.time_intent.ambiguous_12h and not extraction.time_intent.is_keep:
            # Inherit unambiguous AM/PM from an earlier turn that mentioned the exact same 12h clock time
            # (e.g. Turn 1: "8h30 sáng nhé?" -> Turn 3: "Ai cũng ok 8h30 rồi, chốt luôn nha")
            ti_turn = extraction.time_intent.evidence.turn_index if extraction.time_intent.evidence else 999999
            matching_unamb_hours = {
                prev.hour
                for prev in (tentative_times + confirmed_times[:-1])
                if not prev.ambiguous_12h
                and (prev.hour % 12) == (extraction.time_intent.hour % 12)
                and prev.minute == extraction.time_intent.minute
                and (prev.evidence is None or prev.evidence.turn_index < ti_turn)
            }
            if len(matching_unamb_hours) == 1:
                resolved_hour = next(iter(matching_unamb_hours))
                extraction.time_intent = ExtractedTime(
                    hour=resolved_hour,
                    minute=extraction.time_intent.minute,
                    ambiguous_12h=False,
                    raw_phrase=extraction.time_intent.raw_phrase,
                    is_keep=extraction.time_intent.is_keep,
                    confirmed=extraction.time_intent.confirmed,
                    source_timezone=extraction.time_intent.source_timezone,
                    evidence=extraction.time_intent.evidence,
                )
        if extraction.time_intent.ambiguous_12h and not extraction.time_intent.is_keep:
            extraction.ambiguous_time_phrase = extraction.time_intent.raw_phrase
            extraction.ambiguous_time_evidence = extraction.time_intent.evidence
        if confirmed_deltas:
            last_time_turn = (
                extraction.time_intent.evidence.turn_index
                if extraction.time_intent.evidence is not None
                else -1
            )
            later_deltas = [
                d
                for d in confirmed_deltas
                if d.evidence is not None and d.evidence.turn_index > last_time_turn
            ]
            if later_deltas:
                extraction.time_delta_intent = _aggregate_deltas(later_deltas)
    elif confirmed_deltas:
        extraction.time_delta_intent = _aggregate_deltas(confirmed_deltas)
    if confirmed_end_times:
        extraction.end_time_intent = confirmed_end_times[-1]
    if confirmed_durations:
        last_dur = confirmed_durations[-1]
        if last_dur.is_delta and len(confirmed_durations) >= 2:
            # Sum consecutive trailing duration deltas while avoiding confirmation echo double-counts
            tail_deltas: list[ExtractedDuration] = []
            for dur_delta in reversed(confirmed_durations):
                if not dur_delta.is_delta:
                    break
                tail_deltas.append(dur_delta)
            tail_deltas.reverse()
            total_mins = tail_deltas[0].minutes
            phrases = [tail_deltas[0].raw_phrase]
            prev_d = tail_deltas[0]
            for cur_d in tail_deltas[1:]:
                cur_q = cur_d.evidence.quote if cur_d.evidence else ""
                is_echo_d = (
                    cur_d.minutes == prev_d.minutes
                    and cur_d.evidence is not None
                    and prev_d.evidence is not None
                    and cur_d.evidence.speaker != prev_d.evidence.speaker
                    and bool(
                        re.search(
                            r":\s*(?:ok|oke|okay|ừ|uh|chốt|chot|đồng\s*ý|nhất\s*trí)\b",
                            cur_q,
                            re.IGNORECASE,
                        )
                    )
                )
                if not is_echo_d:
                    total_mins += cur_d.minutes
                    phrases.append(cur_d.raw_phrase)
                prev_d = cur_d
            extraction.duration_intent = ExtractedDuration(
                minutes=total_mins,
                raw_phrase=" + ".join(phrases),
                is_delta=True,
                confirmed=True,
                evidence=tail_deltas[-1].evidence,
            )
        else:
            extraction.duration_intent = last_dur
    if confirmed_dates:
        extraction.date_intent = confirmed_dates[-1]
    if confirmed_locs:
        extraction.location_intent = confirmed_locs[-1]
    if confirmed_reminders:
        extraction.reminder_intent = confirmed_reminders[-1]

    # Check if ONLY tentative proposals exist (nothing confirmed and not global no-change)
    has_any_confirmed = any(
        [
            extraction.cancel_intent is not None,
            extraction.time_intent is not None,
            extraction.end_time_intent is not None,
            extraction.duration_intent is not None,
            extraction.time_delta_intent is not None,
            extraction.date_intent is not None,
            extraction.location_intent is not None,
            extraction.reminder_intent is not None,
            extraction.explicit_no_change,
            extraction.invalid_time_range_reason is not None,
            extraction.ambiguous_timezone_phrase is not None,
        ]
    )
    if not has_any_confirmed:
        tentative_pool: list[ChatEvidence] = []
        for t_item in tentative_times:
            if t_item.evidence is not None:
                tentative_pool.append(t_item.evidence)
        for et_item in tentative_end_times:
            if et_item.evidence is not None:
                tentative_pool.append(et_item.evidence)
        for dur_it in tentative_durations:
            if dur_it.evidence is not None:
                tentative_pool.append(dur_it.evidence)
        for td_item in tentative_deltas:
            if td_item.evidence is not None:
                tentative_pool.append(td_item.evidence)
        for d_item in tentative_dates:
            if d_item.evidence is not None:
                tentative_pool.append(d_item.evidence)
        for l_item in tentative_locs:
            if l_item.evidence is not None:
                tentative_pool.append(l_item.evidence)
        for c_item in tentative_cancels:
            if c_item.evidence is not None:
                tentative_pool.append(c_item.evidence)
        for r_item in tentative_reminders:
            if r_item.evidence is not None:
                tentative_pool.append(r_item.evidence)
        if tentative_pool:
            extraction.tentative_only = True
            extraction.tentative_evidence = tentative_pool[-1]

    # Guard against explicit unresolved/deferred closing turn ("chưa chốt được", "hỏi lại cả nhóm sau")
    if any_focused and focused_topic_parts:
        extraction.topic_text = "\n".join(focused_topic_parts)
    if extraction.conflict_question is None and turns:
        for turn in reversed(turns):
            focused_t = _focus_active_clause(turn.text)
            stripped_t = EMOJI_STRIP_RE.sub("", focused_t).strip()
            if not stripped_t or QUOTE_REPLY_LINE_RE.match(turn.raw_line.strip()):
                continue
            if UNRESOLVED_DEFER_RE.search(focused_t) or (
                "?" in focused_t
                and re.search(
                    r"\b(?:cuối\s*cùng|cuoi\s*cung|rốt\s*cuộc|rot\s*cuoc|ủa\s*tưởng|ua\s*tuong)\b.+\b(?:hay|chứ|chu)\b",
                    focused_t,
                    re.IGNORECASE,
                )
            ):
                extraction.conflict_question = (
                    "Hội thoại ghi nhận lịch vẫn chưa được chốt cuối cùng. "
                    "Bạn muốn xác nhận ngày và giờ cụ thể nào?"
                )
                extraction.conflict_evidence = [
                    ChatEvidence(turn_index=turn.turn_index, speaker=turn.speaker, quote=turn.raw_line)
                ]
            break

    # Guard against vague Vietnamese time/date idioms ("cuối tuần này", "sau giờ làm", "chiều muộn", bare "tuần sau")
    if (
        extraction.conflict_question is None
        and extraction.cancel_intent is None
        and not extraction.explicit_no_change
        and extraction.time_intent is None
        and extraction.time_delta_intent is None
        and extraction.end_time_intent is None
        and extraction.duration_intent is None
        and extraction.location_intent is None
        and extraction.reminder_intent is None
    ):
        for turn in reversed(turns):
            m_vague = VAGUE_TIME_OR_DATE_RE.search(turn.text)
            if m_vague:
                phrase = m_vague.group(1).strip()
                # If a specific date WAS already resolved (e.g. "chiều muộn thứ Sáu"), only ask when phrase is a vague time idiom
                is_vague_time = bool(
                    re.search(
                        r"giờ\s*làm|gio\s*lam|tan\s*(?:làm|lam|tầm|tam)|cuối\s*ngày|cuoi\s*ngay|"
                        r"chiều\s*muộn|chieu\s*muon|sáng\s*sớm|sang\s*som|"
                        r"xế\s*chiều|xe\s*chieu|tầm\s*(?:sáng|trưa|chiều|tối)|tam\s*(?:sang|trua|chieu|toi)|"
                        r"(?:đầu|cuối|dau|cuoi)\s*(?:giờ|gio)\s*(?:sáng|sang|chiều|chieu)",
                        phrase,
                        re.IGNORECASE,
                    )
                )
                if extraction.date_intent is None or is_vague_time:
                    extraction.conflict_question = (
                        f"Cụm từ '{phrase}' chưa xác định rõ ngày hoặc giờ cụ thể. "
                        "Bạn muốn dời sang ngày và khung giờ chính xác nào?"
                    )
                    extraction.conflict_evidence = [
                        ChatEvidence(turn_index=turn.turn_index, speaker=turn.speaker, quote=turn.raw_line)
                    ]
                break

    # Guard against invalid out-of-range clock values ("25h30", "15h80", "24:45") that would otherwise silently fall back to NO_CHANGE
    if (
        extraction.conflict_question is None
        and extraction.cancel_intent is None
        and extraction.time_intent is None
        and not extraction.explicit_no_change
    ):
        for turn in reversed(turns):
            masked_inv = EXPLICIT_DATE_RE.sub(" ", turn.text)
            masked_inv = REMINDER_RE.sub(" ", masked_inv)
            masked_inv = DURATION_RE.sub(" ", masked_inv)
            for m_inv in re.finditer(
                r"(?<!\d)(\d{1,2})\s*(?::|h|giờ|gio)\s*(\d{2})(?!\d)|(?<!\d)(2[4-9]|[3-9]\d)\s*(?:h|giờ|gio)\b",
                masked_inv,
                re.IGNORECASE,
            ):
                before_inv = masked_inv[max(0, m_inv.start() - 14) : m_inv.start()].lower()
                if re.search(r"\b(?:sau|trong|trước|truoc|hơn|hon|mỗi|moi|vòng|vong|suốt|suot)\s*$", before_inv):
                    continue
                h_val = int(m_inv.group(1) or m_inv.group(3))
                m_val = int(m_inv.group(2)) if m_inv.group(2) is not None else 0
                if h_val > 23 or m_val > 59:
                    bad_tok = m_inv.group(0).strip()
                    extraction.conflict_question = (
                        f"Mốc giờ '{bad_tok}' không hợp lệ (giờ phải từ 0–23 và phút từ 0–59). "
                        "Bạn muốn xác nhận khung giờ chính xác nào?"
                    )
                    extraction.conflict_evidence = [
                        ChatEvidence(turn_index=turn.turn_index, speaker=turn.speaker, quote=turn.raw_line)
                    ]
                    break
            if extraction.conflict_question is not None:
                break

    return extraction
