"""24 harder v3 Vietnamese dialogues (v3_hard):
- Cross-timezone conversion (JST/Japan/Tokyo, SGT/Singapore, KST/Korea, ambiguous US timezone)
- Explicit start-end time ranges ("19h-20h30", "từ 14:00 đến 16:30", "kéo dài đến 17:30")
- Explicit duration changes ("kéo dài thành 2 tiếng", "rút ngắn còn 45 phút", "họp 90 phút")
- Online platform location switches ("Google Meet", "Zoom", "Microsoft Teams")
- Expanded travel/prep reminders ("xuất phát trước 25 phút", "chuẩn bị trước 1 tiếng", "đi trước 40p")
- Same-speaker self-corrections vs cross-speaker unresolved conflicts
- Cross-midnight timezone rollover & inverted range safety guard
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev


def build_v3_multitz_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    dist = _ev(
        "v3-dist@slotmend.local",
        "Đặt lịch cắt tóc",
        "2026-12-20T11:00:00+07:00",
        "2026-12-20T12:00:00+07:00",
        "Tiệm Tóc Nam",
    )

    # v3_fam_01: Cross-timezone Japan / Tokyo / JST (UTC+9 -> Asia/Ho_Chi_Minh UTC+7)
    e1 = _ev(
        "v3-f01-jp@slotmend.local",
        "Họp đối tác kỹ thuật Nhật",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Zoom",
    )
    cases.append(
        _case(
            "v3_01", "v3_hard", "v3_fam_01", "tz_japan_19h",
            [e1, dist],
            "Khang: Họp đối tác kỹ thuật Nhật chốt dời sang 19h giờ Nhật nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T17:00", "end_at_prefix": "2026-12-18T18:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v3_02", "v3_hard", "v3_fam_01", "tz_jst_10h",
            [e1, dist],
            "Khang: Họp đối tác kỹ thuật Nhật chốt chuyển sang 10:00 JST nha.",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T08:00", "end_at_prefix": "2026-12-18T09:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v3_03", "v3_hard", "v3_fam_01", "tz_tokyo_21h",
            [e1, dist],
            "Khang: Họp đối tác kỹ thuật Nhật chốt đổi sang 21h giờ Tokyo nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e1["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:00", "end_at_prefix": "2026-12-18T20:00"},
            kept_fields=["location"],
        )
    )

    # v3_fam_02: Singapore (UTC+8), Korea (UTC+9), Ambiguous US timezone -> ASK
    e2 = _ev(
        "v3-f02-apac@slotmend.local",
        "Đồng bộ sản phẩm khu vực",
        "2026-12-18T10:00:00+07:00",
        "2026-12-18T11:00:00+07:00",
        "Google Meet",
    )
    cases.append(
        _case(
            "v3_04", "v3_hard", "v3_fam_02", "tz_singapore",
            [e2, dist],
            "Lan: Đồng bộ sản phẩm khu vực chốt dời sang 15:00 giờ Singapore nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e2["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:00", "end_at_prefix": "2026-12-18T15:00"},
        )
    )
    cases.append(
        _case(
            "v3_05", "v3_hard", "v3_fam_02", "tz_korea",
            [e2, dist],
            "Lan: Đồng bộ sản phẩm khu vực chốt đổi sang 11:00 giờ Hàn Quốc nha.",
            outcome="PROPOSE_UPDATE", target_uid=e2["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T09:00", "end_at_prefix": "2026-12-18T10:00"},
        )
    )
    cases.append(
        _case(
            "v3_06", "v3_hard", "v3_fam_02", "tz_ambiguous_us",
            [e2, dist],
            "Lan: Đồng bộ sản phẩm khu vực chốt dời sang 9h sáng giờ Mỹ nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e2["uid"],
        )
    )

    # v3_fam_03: Explicit start-end time ranges
    e3 = _ev(
        "v3-f03-sprint@slotmend.local",
        "Rà soát kế hoạch tuần",
        "2026-12-18T14:00:00+07:00",
        "2026-12-18T15:00:00+07:00",
        "Phòng 302",
    )
    cases.append(
        _case(
            "v3_07", "v3_hard", "v3_fam_03", "range_dash",
            [e3, dist],
            "Minh: Rà soát kế hoạch tuần chốt đổi sang 19h–20h30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e3["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T19:00", "end_at_prefix": "2026-12-18T20:30"},
        )
    )
    cases.append(
        _case(
            "v3_08", "v3_hard", "v3_fam_03", "range_tu_den",
            [e3, dist],
            "Minh: Rà soát kế hoạch tuần chốt đổi từ 15:00 đến 16:30 nha.",
            outcome="PROPOSE_UPDATE", target_uid=e3["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:00", "end_at_prefix": "2026-12-18T16:30"},
        )
    )
    cases.append(
        _case(
            "v3_09", "v3_hard", "v3_fam_03", "extend_end_only",
            [e3, dist],
            "Minh: Rà soát kế hoạch tuần chốt kéo dài đến 16:30 nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e3["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T16:30"},
            kept_fields=["start_at"],
        )
    )

    # v3_fam_04: Explicit duration changes
    e4 = _ev(
        "v3-f04-design@slotmend.local",
        "Thảo luận thiết kế giao diện",
        "2026-12-18T13:30:00+07:00",
        "2026-12-18T14:30:00+07:00",
        "Phòng Sáng Tạo",
    )
    cases.append(
        _case(
            "v3_10", "v3_hard", "v3_fam_04", "duration_2h",
            [e4, dist],
            "Hải: Thảo luận thiết kế giao diện chốt kéo dài thành 2 tiếng nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e4["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T15:30"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v3_11", "v3_hard", "v3_fam_04", "duration_shorten_45m",
            [e4, dist],
            "Hải: Thảo luận thiết kế giao diện chốt rút ngắn còn 45 phút nha.",
            outcome="PROPOSE_UPDATE", target_uid=e4["uid"],
            changed_fields={"end_at_prefix": "2026-12-18T14:15"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v3_12", "v3_hard", "v3_fam_04", "new_start_and_duration_90m",
            [e4, dist],
            "Hải: Thảo luận thiết kế giao diện chốt dời sang 15:00, họp 90 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e4["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T15:00", "end_at_prefix": "2026-12-18T16:30"},
        )
    )

    # v3_fam_05: Online meeting platform location switches
    e5 = _ev(
        "v3-f05-online@slotmend.local",
        "Trao đổi kiến trúc dữ liệu",
        "2026-12-17T10:00:00+07:00",
        "2026-12-17T11:00:00+07:00",
        "Phòng 502",
    )
    cases.append(
        _case(
            "v3_13", "v3_hard", "v3_fam_05", "switch_google_meet",
            [e5, dist],
            "Nga: Trao đổi kiến trúc dữ liệu chốt chuyển sang họp online qua Google Meet nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e5["uid"],
            changed_fields={"location": "Google Meet"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v3_14", "v3_hard", "v3_fam_05", "switch_zoom",
            [e5, dist],
            "Nga: Trao đổi kiến trúc dữ liệu chốt đổi qua họp Zoom nha.",
            outcome="PROPOSE_UPDATE", target_uid=e5["uid"],
            changed_fields={"location": "Zoom"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v3_15", "v3_hard", "v3_fam_05", "switch_teams",
            [e5, dist],
            "Nga: Trao đổi kiến trúc dữ liệu chốt chuyển sang họp Microsoft Teams nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e5["uid"],
            changed_fields={"location": "Microsoft Teams"}, kept_fields=["start_at"],
        )
    )

    # v3_fam_06: Expanded travel/prep reminders
    e6 = _ev(
        "v3-f06-travel@slotmend.local",
        "Gặp khách hàng hội thảo",
        "2026-12-19T09:00:00+07:00",
        "2026-12-19T10:30:00+07:00",
        "Trung tâm Hội nghị Nam",
    )
    cases.append(
        _case(
            "v3_16", "v3_hard", "v3_fam_06", "reminder_xuat_phat",
            [e6, dist],
            "Quân: Gặp khách hàng hội thảo chốt xuất phát trước 25 phút nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"relative_reminder_minutes": 25}, kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v3_17", "v3_hard", "v3_fam_06", "reminder_chuan_bi_1h",
            [e6, dist],
            "Quân: Gặp khách hàng hội thảo nhớ chuẩn bị trước 1 tiếng nha.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"relative_reminder_minutes": 60}, kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v3_18", "v3_hard", "v3_fam_06", "reminder_di_truoc_40p",
            [e6, dist],
            "Quân: Gặp khách hàng hội thảo đi trước 40p để khỏi kẹt xe nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e6["uid"],
            changed_fields={"relative_reminder_minutes": 40}, kept_fields=["start_at", "location"],
        )
    )

    # v3_fam_07: Same-speaker self-corrections vs cross-speaker conflict
    e7 = _ev(
        "v3-f07-corr@slotmend.local",
        "Họp rà soát bảo mật",
        "2026-12-18T15:00:00+07:00",
        "2026-12-18T16:00:00+07:00",
        "Phòng 401",
    )
    cases.append(
        _case(
            "v3_19", "v3_hard", "v3_fam_07", "same_speaker_time_self_correction",
            [e7, dist],
            "Sơn: Họp rà soát bảo mật đổi sang 16:00 nhé.\n"
            "Sơn: À nhầm, 16:30 mới đúng nha.",
            outcome="PROPOSE_UPDATE", target_uid=e7["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T16:30"},
        )
    )
    cases.append(
        _case(
            "v3_20", "v3_hard", "v3_fam_07", "same_speaker_location_self_correction",
            [e7, dist],
            "Sơn: Họp rà soát bảo mật đổi sang Phòng 405 nhé.\n"
            "Sơn: Xin lỗi gõ nhầm, sang Phòng 408 mới đúng.",
            outcome="PROPOSE_UPDATE", target_uid=e7["uid"],
            changed_fields={"location": "Phòng 408"}, kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v3_21", "v3_hard", "v3_fam_07", "cross_speaker_date_conflict",
            [e7, dist],
            "Sơn: Họp rà soát bảo mật hay là dời sang thứ Bảy?\n"
            "Trang: Chủ Nhật mới rảnh được.",
            outcome="NEEDS_CLARIFICATION", target_uid=e7["uid"],
        )
    )

    # v3_fam_08: Edge cases — cross-midnight TZ rollover, inverted range guard, tentative cross-tz
    e8 = _ev(
        "v3-f08-edge@slotmend.local",
        "Trực triển khai ban đêm",
        "2026-12-19T21:00:00+07:00",
        "2026-12-19T22:00:00+07:00",
        "Phòng Trực",
    )
    cases.append(
        _case(
            "v3_22", "v3_hard", "v3_fam_08", "tz_cross_midnight_rollover",
            [e8, dist],
            "Vy: Trực triển khai ban đêm chốt dời sang 00:30 giờ Nhật nhé.",
            outcome="PROPOSE_UPDATE", target_uid=e8["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T22:30", "end_at_prefix": "2026-12-18T23:30"},
        )
    )
    cases.append(
        _case(
            "v3_23", "v3_hard", "v3_fam_08", "invalid_inverted_time_range",
            [e8, dist],
            "Vy: Trực triển khai ban đêm chốt đổi sang 20:00–18:00 nhé.",
            outcome="NEEDS_CLARIFICATION", target_uid=e8["uid"],
        )
    )
    cases.append(
        _case(
            "v3_24", "v3_hard", "v3_fam_08", "tentative_cross_tz",
            [e8, dist],
            "Vy: Trực triển khai ban đêm hay là chuyển sang 23:00 giờ Nhật được không?",
            outcome="NEEDS_CLARIFICATION", target_uid=e8["uid"],
        )
    )

    return cases


def save_v3_json(path: Path | None = None) -> Path:
    out_path = path or (Path(__file__).parent / "dataset_v3_multitz.json")
    cases = build_v3_multitz_cases()
    out_path.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = save_v3_json()
    print(f"Wrote {len(build_v3_multitz_cases())} v3_hard cases to {p}")
