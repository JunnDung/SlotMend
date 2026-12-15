"""Regression tests for v6_long_threads (6-10 turn dialogues, chained deltas, reminder update/clear & fire-time verification)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from benchmarks.dataset_v6_long_threads import build_v6_long_threads_cases
from benchmarks.run_benchmark import evaluate_engine

from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import (
    AnalyzeChatRequest,
    ApplyStatus,
    CalendarEvent,
    FixedReminder,
    UndoStatus,
)
from slotmend.detection.pipeline import analyze_chat_against_calendar
from slotmend.reminders.scheduler import compute_upcoming_reminders


def test_v6_long_threads_24_cases_100_percent_f1() -> None:
    cases = build_v6_long_threads_cases()
    assert len(cases) == 24

    m = evaluate_engine(cases, "rules_engine", "all")
    d = m.as_dict()
    assert m.wrong_event_num == 0, d["failures"]
    assert m.wrong_field_num == 0, d["failures"]
    assert m.timely_ask_num == m.timely_ask_den == 4, d["failures"]
    assert m.sufficient_resolved_num == m.sufficient_resolved_den == 20, d["failures"]
    assert d["outcome_accuracy"] == 1.0
    assert d["outcome_macro_f1"] == 1.0
    assert d["failure_count"] == 0


def test_v6_chained_time_and_reminder_update_and_clear_end_to_end(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "v6_reminders.db")
    try:
        ev = CalendarEvent(
            id="id-v6-e2e",
            uid="v6-e2e@slotmend.local",
            summary="Ăn tối nhóm sản phẩm",
            start_at="2026-12-18T19:00:00+07:00",
            end_at="2026-12-18T21:00:00+07:00",
            timezone="Asia/Ho_Chi_Minh",
            location="Quán Cơm Nhà",
            relative_reminder_minutes=30,
            fixed_reminders=[FixedReminder(trigger="-PT11H", description="Nhắc sáng cố định")],
        )
        store.import_events([ev], issues=[])
        stored = store.list_events()[0]

        # Step 1: Long thread shifts time 19:00 -> 20:30 AND updates relative reminder 30 -> 45
        prop1 = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text=(
                    "Huy: Tối thứ Sáu mình họp trễ.\n"
                    "Minh: Vậy Ăn tối nhóm sản phẩm dời sang 20h nhé.\n"
                    "Lan: Kẹt xe nên lùi thêm 30 phút nữa đi.\n"
                    "An: Ok chốt lùi thêm 30 phút nữa và nhắc rời nhà trước 45 phút nhé."
                ),
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
            ),
            [stored],
        )
        store.save_proposal(prop1)
        res1 = store.apply_proposal(
            prop1.proposal_id,
            approved_fields=["start_at", "end_at", "relative_reminder_minutes"],
        )
        assert res1.status == ApplyStatus.APPLIED
        assert res1.event is not None
        assert res1.event.start_at.startswith("2026-12-18T20:30")
        assert res1.event.relative_reminder_minutes == 45
        # Fixed reminder untouched
        assert len(res1.event.fixed_reminders) == 1
        assert res1.event.fixed_reminders[0].trigger == "-PT11H"

        # Scheduler fires relative reminder at 19:45 (20:30 - 45m)
        due = compute_upcoming_reminders(
            [res1.event],
            datetime.fromisoformat("2026-12-18T19:45:00+07:00"),
            window_minutes=1,
            lookback_minutes=1,
        )
        rel_due = [r for r in due if r.kind == "RELATIVE"]
        assert len(rel_due) == 1
        assert rel_due[0].fire_at.startswith("2026-12-18T19:45")

        # Step 2: Long thread clears relative reminder -> None, fixed reminder still preserved
        prop2 = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text=(
                    "Minh: Quán ngay cạnh nhà rồi.\n"
                    "Lan: Ok chốt bỏ nhắc rời nhà cho buổi Ăn tối nhóm sản phẩm đi nhé."
                ),
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
            ),
            [res1.event],
        )
        store.save_proposal(prop2)
        res2 = store.apply_proposal(
            prop2.proposal_id,
            approved_fields=["relative_reminder_minutes"],
        )
        assert res2.status == ApplyStatus.APPLIED
        assert res2.event is not None
        assert res2.event.relative_reminder_minutes is None
        assert len(res2.event.fixed_reminders) == 1

        # No relative reminder fires after clear
        due_after_clear = compute_upcoming_reminders(
            [res2.event],
            datetime.fromisoformat("2026-12-18T19:45:00+07:00"),
            window_minutes=60,
            lookback_minutes=60,
        )
        assert [r for r in due_after_clear if r.kind == "RELATIVE"] == []

        # Undo restores relative_reminder_minutes == 45
        assert res2.revision_id is not None
        undo_res = store.undo_revision(res2.revision_id)
        assert undo_res.status == UndoStatus.UNDONE
        assert undo_res.event is not None
        assert undo_res.event.relative_reminder_minutes == 45
    finally:
        store.close()
