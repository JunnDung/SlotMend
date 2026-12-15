"""24 Vietnamese-English code-switching workplace dialogues (v12_workplace_bilingual):
- Bilingual verbs & time shifts ('move sang 3pm', 'push back 30 mins', 'bring forward 15 mins', 'extend thêm 45 mins')
- English weekdays & relative days ('Fri 2pm', 'next Monday 9am', 'tomorrow 10:30am', 'keep Friday 7pm')
- Real Vietnamese street addresses & floors ('125 Nguyễn Huệ, Quận 1', 'Tầng 8, Tòa nhà Ánh Dương', 'Phòng 12A - Tòa B')
- Bilingual online venue switches, reminders ('remind 30 mins before', 'nhắc 20m trước'), and cancel/retract ('cancel? no, keep 19h')
- Bilingual tentative & ambiguous safety guards ('maybe move to 3pm?', 'not sure if we should cancel', 'move to 7 o'clock').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v12_workplace_bilingual_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_sprint = _ev(
        "v12-sprint@slotmend.local",
        "Họp Sprint Planning",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:00:00+07:00",
        "Phòng Họp 3B",
    )
    e_dinner = _ev(
        "v12-dinner@slotmend.local",
        "Ăn tối team sản phẩm",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Cũ Quận 3",
    )
    e_demo = _ev(
        "v12-demo@slotmend.local",
        "Demo khách hàng Q4",
        "2026-12-18T10:00:00+07:00",
        "2026-12-18T11:00:00+07:00",
        "Phòng Hội Thảo A",
    )
    e_recur = _ev(
        "v12-standup@slotmend.local",
        "Daily Standup nhóm",
        "2026-12-16T09:00:00+07:00",
        "2026-12-16T09:15:00+07:00",
        "Google Meet",
        is_recurring=True,
        rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
    )

    # Family 1: Bilingual time shifts (move, push back, bring forward, extend)
    cases.append(
        _case(
            "v12_01", "v12_bilingual", "v12_fam_01", "bilingual_move_sang_3pm",
            [e_sprint, e_dinner],
            "Minh: Họp Sprint Planning chốt move sang 3pm nhé team.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v12_02", "v12_bilingual", "v12_fam_01", "bilingual_push_back_30_mins",
            [e_sprint, e_demo],
            "Lan: Họp Sprint Planning push back 30 mins nha mọi người\nMinh: ok chốt",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T14:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v12_03", "v12_bilingual", "v12_fam_01", "bilingual_bring_forward_15_mins",
            [e_demo, e_dinner],
            "Huy: Demo khách hàng Q4 bring forward 15 mins nhé.\nAn: confirmed",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T09:45"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v12_04", "v12_bilingual", "v12_fam_01", "bilingual_extend_45_mins",
            [e_sprint, e_dinner],
            "An: Họp Sprint Planning giữ 14h nhưng extend thêm 45 mins nhé team.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={"end_at_prefix": "2026-12-17T15:45"},
            kept_fields=["start_at", "location"],
        )
    )

    # Family 2: English weekdays & relative days mixed into Vietnamese (ref = Tue 2026-12-15)
    cases.append(
        _case(
            "v12_05", "v12_bilingual", "v12_fam_02", "english_friday_2pm",
            [e_sprint, e_dinner],
            "Minh: Họp Sprint Planning reschedule qua Fri 2pm nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T14:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v12_06", "v12_bilingual", "v12_fam_02", "english_next_monday_9am",
            [e_demo, e_sprint],
            "Lan: Demo khách hàng Q4 chốt move sang next Monday 9am nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"start_at_prefix": "2026-12-21T09:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v12_07", "v12_bilingual", "v12_fam_02", "english_tomorrow_10_30am",
            [e_demo, e_dinner],
            "Huy: Demo khách hàng Q4 dời lên tomorrow 10:30am nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"start_at_prefix": "2026-12-16T10:30"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v12_08", "v12_bilingual", "v12_fam_02", "english_keep_friday_7pm_switch_venue",
            [e_dinner, e_sprint],
            "An: Ăn tối team sản phẩm keep Friday 7pm nhưng switch venue qua Quán Phố Mới nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Phố Mới"},
            kept_fields=["start_at"],
        )
    )

    # Family 3: Vietnamese street addresses, districts, floors & rooms
    cases.append(
        _case(
            "v12_09", "v12_bilingual", "v12_fam_03", "street_address_with_district_comma",
            [e_dinner, e_sprint],
            "Minh: Ăn tối team sản phẩm giữ 19h, đổi địa điểm sang 125 Nguyễn Huệ, Quận 1 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "125 Nguyễn Huệ, Quận 1"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v12_10", "v12_bilingual", "v12_fam_03", "floor_and_building_with_comma",
            [e_demo, e_dinner],
            "Lan: Demo khách hàng Q4 chuyển qua Tầng 8, Tòa nhà Ánh Dương nhé mọi người.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"location": "Tầng 8, Tòa nhà Ánh Dương"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v12_11", "v12_bilingual", "v12_fam_03", "room_with_hyphen_building",
            [e_sprint, e_dinner],
            "Huy: Họp Sprint Planning đổi sang Phòng 12A - Tòa B lúc 15h30 nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T15:30", "location": "Phòng 12A - Tòa B"},
            kept_fields=[],
        )
    )
    cases.append(
        _case(
            "v12_12", "v12_bilingual", "v12_fam_03", "so_street_number_address",
            [e_dinner, e_demo],
            "An: Ăn tối team sản phẩm chốt dời sang 20h tại Số 42 Lê Lợi nha.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"start_at_prefix": "2026-12-18T20:00", "location": "Số 42 Lê Lợi"},
            kept_fields=[],
        )
    )

    # Family 4: Bilingual online meeting switches & relative reminders
    cases.append(
        _case(
            "v12_13", "v12_bilingual", "v12_fam_04", "bilingual_switch_to_zoom",
            [e_demo, e_dinner],
            "Minh: Demo khách hàng Q4 giữ 10h, switch sang Zoom nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"location": "Zoom"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v12_14", "v12_bilingual", "v12_fam_04", "bilingual_remind_30_mins_before",
            [e_sprint, e_dinner],
            "Lan: Họp Sprint Planning giữ 14h, remind 30 mins before nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={"relative_reminder_minutes": 30},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v12_15", "v12_bilingual", "v12_fam_04", "bilingual_nhac_20m_truoc_and_teams",
            [e_demo, e_sprint],
            "Huy: Demo khách hàng Q4 chuyển qua Microsoft Teams và nhắc 20m trước nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_demo["uid"],
            changed_fields={"location": "Microsoft Teams", "relative_reminder_minutes": 20},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v12_16", "v12_bilingual", "v12_fam_04", "bilingual_cancel_confirmed",
            [e_demo, e_dinner],
            "An: Khách hàng bận đột xuất nên cancel buổi Demo khách hàng Q4 nhé team.\nMinh: ok noted, đã hủy.",
            reference_date=REF_TUE,
            outcome="PROPOSE_CANCEL", target_uid=e_demo["uid"],
            changed_fields={"status": "CANCELLED"},
            kept_fields=[],
        )
    )

    # Family 5: Retracted cancel, no-change, and multi-turn English confirm ('sounds good', 'confirmed')
    cases.append(
        _case(
            "v12_17", "v12_bilingual", "v12_fam_05", "retracted_english_cancel_keep_time_change_venue",
            [e_dinner, e_sprint],
            "Huy: Hay cancel Ăn tối team sản phẩm?\n"
            "Minh: Không cancel đâu, vẫn keep 19h nhưng đổi sang Quán Lá Xanh nhé.\n"
            "Lan: sounds good!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_dinner["uid"],
            changed_fields={"location": "Quán Lá Xanh"},
            kept_fields=["start_at"],
        )
    )
    cases.append(
        _case(
            "v12_18", "v12_bilingual", "v12_fam_05", "bilingual_tentative_confirmed_by_sounds_good",
            [e_sprint, e_dinner],
            "Lan: Họp Sprint Planning move sang 16h được không team?\n"
            "Minh: sounds good, confirmed!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={"start_at_prefix": "2026-12-17T16:00"},
            kept_fields=["location"],
        )
    )
    cases.append(
        _case(
            "v12_19", "v12_bilingual", "v12_fam_05", "bilingual_explicit_no_change",
            [e_demo, e_dinner],
            "Minh: Demo khách hàng Q4 no change nhé team, vẫn giữ 10h ở Phòng Hội Thảo A.",
            reference_date=REF_TUE,
            outcome="NO_CHANGE", target_uid=e_demo["uid"],
            changed_fields={},
            kept_fields=["start_at", "location"],
        )
    )
    cases.append(
        _case(
            "v12_20", "v12_bilingual", "v12_fam_05", "bilingual_time_range_2_30pm_to_4pm",
            [e_sprint, e_dinner],
            "An: Họp Sprint Planning chốt dời sang 2:30pm - 4pm nhé.",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE", target_uid=e_sprint["uid"],
            changed_fields={
                "start_at_prefix": "2026-12-17T14:30",
                "end_at_prefix": "2026-12-17T16:00",
            },
            kept_fields=["location"],
        )
    )

    # Family 6: Bilingual safety guards (maybe?, not sure?, ambiguous 7 o'clock, recurring standup)
    cases.append(
        _case(
            "v12_21", "v12_bilingual", "v12_fam_06", "english_maybe_tentative_asks",
            [e_sprint, e_dinner],
            "Huy: Maybe move Họp Sprint Planning sang 4pm nhé?",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_sprint["uid"],
        )
    )
    cases.append(
        _case(
            "v12_22", "v12_bilingual", "v12_fam_06", "english_not_sure_cancel_asks",
            [e_demo, e_sprint],
            "Lan: Not sure if we should cancel Demo khách hàng Q4, để check lại khách đã.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_demo["uid"],
        )
    )
    cases.append(
        _case(
            "v12_23", "v12_bilingual", "v12_fam_06", "ambiguous_7_oclock_asks",
            [e_sprint, e_dinner],
            "Minh: Họp Sprint Planning move to 7 o'clock nhé.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_sprint["uid"],
        )
    )
    cases.append(
        _case(
            "v12_24", "v12_bilingual", "v12_fam_06", "recurring_standup_move_blocked",
            [e_recur, e_sprint],
            "An: Daily Standup nhóm move sang 9:30am nhé team.",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION", target_uid=e_recur["uid"],
        )
    )

    return cases


def save_v12_dataset_json(path: Path | None = None) -> Path:
    out = path or (Path(__file__).parent / "dataset_v12_workplace_bilingual.json")
    cases = build_v12_workplace_bilingual_cases()
    out.write_text(json.dumps(cases, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    p = save_v12_dataset_json()
    print(f"Saved {len(build_v12_workplace_bilingual_cases())} v12_workplace_bilingual cases to {p}")
