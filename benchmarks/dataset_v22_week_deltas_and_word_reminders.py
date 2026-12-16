"""24 Vietnamese real-world event-relative week deltas ('lùi lại 1 tuần', 'đẩy sớm lên 1 tuần', 'lùi 2 tuần'),
'hôm trước' (-1 day), Vietnamese-word day deltas ('lùi lại hai ngày', 'đẩy sớm một ngày'),
Vietnamese-word reminders ('nhắc trước một tiếng', 'nhắc trước hai tiếng', 'nhắc trước một ngày'),
midnight clocks ('12h30 đêm') & non-leap 29/02/2027 safety guards (v22_week_deltas_and_word_reminders):
- Family 1: Event-relative week deltas ('lùi lại 1 tuần', 'đẩy sớm lên 1 tuần', 'dời lùi 2 tuần sang 19h', 'lùi một tuần')
- Family 2: 'hôm trước' (-1 day relative to event) & Vietnamese-word day deltas ('lùi lại hai ngày', 'đẩy sớm một ngày', 'sớm hơn ba ngày')
- Family 3: Vietnamese-word reminders ('nhắc trước một tiếng', 'nhắc trước hai tiếng', 'nhắc trước một ngày', 'nhắc trước hai ngày')
- Family 4: Midnight/early-morning clocks ('12h30 đêm', '0h30 đêm', '5h sáng', '11h45 trưa')
- Family 5: Multi-turn compound week-delta + venue + word-reminder chains & unaccented week-delta ('lui 1 tuan luc 15h30')
- Family 6: 4 mandatory ask/safety guards (vague 'lùi lại mấy tuần', non-leap date '29/02/2027',
            ambiguous 12h '6h30' without AM/PM, unresolved 2-speaker delta contradiction 'lùi hay đẩy sớm?').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.dataset import _case, _ev

REF_TUE = "2026-12-15"  # Tuesday, Dec 15, 2026


def build_v22_week_deltas_and_word_reminders_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    e_tech = _ev(
        "v22-tech@slotmend.local",
        "Họp kỹ thuật hệ thống",
        "2026-12-17T14:00:00+07:00",
        "2026-12-17T15:30:00+07:00",
        "Phòng 401",
    )
    e_dinner = _ev(
        "v22-dinner@slotmend.local",
        "Ăn tối nhóm bạn cũ",
        "2026-12-18T19:00:00+07:00",
        "2026-12-18T21:00:00+07:00",
        "Quán Lẩu Nấm",
    )
    e_piano = _ev(
        "v22-piano@slotmend.local",
        "Lớp học piano",
        "2026-12-17T18:00:00+07:00",
        "2026-12-17T19:00:00+07:00",
        "Trung Tâm Âm Nhạc Q3",
    )
    e_deploy = _ev(
        "v22-deploy@slotmend.local",
        "Bảo trì máy chủ đêm",
        "2026-12-19T01:00:00+07:00",
        "2026-12-19T02:00:00+07:00",
        "Google Meet",
    )

    # --- Family 1: Event-relative week deltas ---
    cases.append(
        _case(
            "v22_01",
            "eval",
            "v22_week_delta",
            "lui_lai_1_tuan_multiturn",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật tuần này bận quá, lùi lại 1 tuần nhé\n"
            "Lan: Ok chốt nhé!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-24T14:00:00+07:00",
                "end_at": "2026-12-24T15:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_02",
            "eval",
            "v22_week_delta",
            "day_som_len_1_tuan_multiturn",
            [e_dinner, e_tech],
            "Huy: Ăn tối nhóm bạn cũ đẩy sớm lên 1 tuần nha\n"
            "Minh: Ok chốt luôn!",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-11T19:00:00+07:00",
                "end_at": "2026-12-11T21:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_03",
            "eval",
            "v22_week_delta",
            "doi_lui_2_tuan_with_time",
            [e_piano, e_tech],
            "Mai: Lớp học piano dời lùi 2 tuần sang 19h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "start_at": "2026-12-31T19:00:00+07:00",
                "end_at": "2026-12-31T20:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_04",
            "eval",
            "v22_week_delta",
            "lui_mot_tuan_word",
            [e_tech, e_piano],
            "Linh: Họp kỹ thuật lùi một tuần lúc 15h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-24T15:00:00+07:00",
                "end_at": "2026-12-24T16:30:00+07:00",
            },
        )
    )

    # --- Family 2: 'hôm trước' & Vietnamese-word day deltas ---
    cases.append(
        _case(
            "v22_05",
            "eval",
            "v22_prev_day_words",
            "doi_len_hom_truoc_15h",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật dời lên hôm trước lúc 15h nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-16T15:00:00+07:00",
                "end_at": "2026-12-16T16:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_06",
            "eval",
            "v22_prev_day_words",
            "sang_hom_truoc_9h30",
            [e_tech, e_piano],
            "Tuấn: Họp kỹ thuật chuyển lên sáng hôm trước lúc 9h30 ở Phòng 405 nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-16T09:30:00+07:00",
                "end_at": "2026-12-16T11:00:00+07:00",
                "location": "Phòng 405",
            },
        )
    )
    cases.append(
        _case(
            "v22_07",
            "eval",
            "v22_prev_day_words",
            "lui_lai_hai_ngay_word",
            [e_tech, e_dinner],
            "Minh: Họp kỹ thuật lùi lại hai ngày nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-19T14:00:00+07:00",
                "end_at": "2026-12-19T15:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_08",
            "eval",
            "v22_prev_day_words",
            "day_som_mot_ngay_word",
            [e_dinner, e_tech],
            "Lan: Ăn tối nhóm bạn cũ đẩy sớm lên một ngày nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-17T19:00:00+07:00",
                "end_at": "2026-12-17T21:00:00+07:00",
            },
        )
    )

    # --- Family 3: Vietnamese-word reminders ---
    cases.append(
        _case(
            "v22_09",
            "eval",
            "v22_word_reminders",
            "nhac_truoc_mot_tieng",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật giữ 14h thứ Năm, nhớ nhắc trước một tiếng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "relative_reminder_minutes": 60,
            },
        )
    )
    cases.append(
        _case(
            "v22_10",
            "eval",
            "v22_word_reminders",
            "nhac_truoc_hai_tieng",
            [e_dinner, e_tech],
            "Vy: Ăn tối nhóm bạn cũ vẫn 19h thứ Sáu, nhắc trước hai tiếng nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "relative_reminder_minutes": 120,
            },
        )
    )
    cases.append(
        _case(
            "v22_11",
            "eval",
            "v22_word_reminders",
            "nhac_truoc_mot_ngay",
            [e_piano, e_tech],
            "Mai: Lớp học piano giữ 18h thứ Năm, nhớ nhắc trước một ngày nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_piano["uid"],
            changed_fields={
                "relative_reminder_minutes": 1440,
            },
        )
    )
    cases.append(
        _case(
            "v22_12",
            "eval",
            "v22_word_reminders",
            "nhac_truoc_hai_ngay",
            [e_tech, e_deploy],
            "Linh: Họp kỹ thuật vẫn 14h thứ Năm, nhắc trước hai ngày nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "relative_reminder_minutes": 2880,
            },
        )
    )

    # --- Family 4: Midnight & early-morning clocks ---
    cases.append(
        _case(
            "v22_13",
            "eval",
            "v22_midnight_clocks",
            "midnight_12h30_dem",
            [e_deploy, e_tech],
            "Tuấn: Bảo trì máy chủ đêm đổi sang 12h30 đêm nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_deploy["uid"],
            changed_fields={
                "start_at": "2026-12-19T00:30:00+07:00",
                "end_at": "2026-12-19T01:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_14",
            "eval",
            "v22_midnight_clocks",
            "midnight_0h30_dem",
            [e_deploy, e_dinner],
            "Nam: Bảo trì máy chủ đêm chuyển sang 0h30 đêm nha",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_deploy["uid"],
            changed_fields={
                "start_at": "2026-12-19T00:30:00+07:00",
                "end_at": "2026-12-19T01:30:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_15",
            "eval",
            "v22_midnight_clocks",
            "early_5h_sang",
            [e_deploy, e_piano],
            "Minh: Bảo trì máy chủ đêm dời sang 5h sáng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_deploy["uid"],
            changed_fields={
                "start_at": "2026-12-19T05:00:00+07:00",
                "end_at": "2026-12-19T06:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_16",
            "eval",
            "v22_midnight_clocks",
            "late_morning_11h45_trua",
            [e_tech, e_deploy],
            "Lan: Họp kỹ thuật đổi sang 11h45 trưa thứ Năm nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-17T11:45:00+07:00",
                "end_at": "2026-12-17T13:15:00+07:00",
            },
        )
    )

    # --- Family 5: Compound week/word-day combos & unaccented week-delta ---
    cases.append(
        _case(
            "v22_17",
            "eval",
            "v22_combos",
            "week_delta_venue_and_word_reminder",
            [e_dinner, e_tech],
            "Huy: Ăn tối nhóm bạn cũ lùi lại 1 tuần, đổi sang Quán Tre Việt và nhắc trước hai tiếng nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-25T19:00:00+07:00",
                "end_at": "2026-12-25T21:00:00+07:00",
                "location": "Quán Tre Việt",
                "relative_reminder_minutes": 120,
            },
        )
    )
    cases.append(
        _case(
            "v22_18",
            "eval",
            "v22_combos",
            "unaccented_lui_1_tuan_15h30",
            [e_tech, e_piano],
            "Tuấn: Hop ky thuat lui 1 tuan luc 15h30 nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-24T15:30:00+07:00",
                "end_at": "2026-12-24T17:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_19",
            "eval",
            "v22_combos",
            "som_hon_ba_ngay_word",
            [e_dinner, e_deploy],
            "Lan: Ăn tối nhóm bạn cũ đổi sớm hơn ba ngày nhé",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_dinner["uid"],
            changed_fields={
                "start_at": "2026-12-15T19:00:00+07:00",
                "end_at": "2026-12-15T21:00:00+07:00",
            },
        )
    )
    cases.append(
        _case(
            "v22_20",
            "eval",
            "v22_combos",
            "unaccented_hom_truoc_16h",
            [e_tech, e_dinner],
            "Nam: Hop ky thuat doi len hom truoc luc 16h nhe",
            reference_date=REF_TUE,
            outcome="PROPOSE_UPDATE",
            target_uid=e_tech["uid"],
            changed_fields={
                "start_at": "2026-12-16T16:00:00+07:00",
                "end_at": "2026-12-16T17:30:00+07:00",
            },
        )
    )

    # --- Family 6: 4 Mandatory Ask / Safety Guards ---
    cases.append(
        _case(
            "v22_21",
            "eval",
            "v22_safety_ask",
            "ask_vague_lui_lai_may_tuan",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật lùi lại mấy tuần nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v22_22",
            "eval",
            "v22_safety_ask",
            "ask_non_leap_29_02_2027",
            [e_tech, e_piano],
            "Minh: Họp kỹ thuật dời sang ngày 29/02/2027 lúc 14h nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )
    cases.append(
        _case(
            "v22_23",
            "eval",
            "v22_safety_ask",
            "ask_ambiguous_12h_6h30",
            [e_piano, e_deploy],
            "Mai: Lớp học piano dời sang 6h30 nhé",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_piano["uid"],
        )
    )
    cases.append(
        _case(
            "v22_24",
            "eval",
            "v22_safety_ask",
            "ask_unresolved_delay_or_early_contradiction",
            [e_tech, e_dinner],
            "Nam: Họp kỹ thuật lùi 30 phút nhé\n"
            "Lan: Ủa tưởng đẩy sớm 30 phút chứ, cuối cùng lùi hay đẩy sớm vậy mọi người?",
            reference_date=REF_TUE,
            outcome="NEEDS_CLARIFICATION",
            target_uid=e_tech["uid"],
        )
    )

    assert len(cases) == 24, f"Expected 24 cases, got {len(cases)}"
    return cases


def save_v22_dataset(
    path: Path = Path("benchmarks/dataset_v22_week_deltas_and_word_reminders.json"),
) -> Path:
    cases = build_v22_week_deltas_and_word_reminders_cases()
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    p = save_v22_dataset()
    print(f"Saved {p} with {len(build_v22_week_deltas_and_word_reminders_cases())} cases")
