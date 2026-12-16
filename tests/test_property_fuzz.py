"""Seeded 1,500-case property-based fuzzing & same-timestamp revision LIFO regression tests."""

from __future__ import annotations

from pathlib import Path

from benchmarks.run_property_fuzz import run_property_fuzz

from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import AnalyzeChatRequest
from slotmend.demo_data import load_demo_ics_bytes
from slotmend.detection.pipeline import analyze_chat_against_calendar


def test_seeded_7500_case_property_fuzz_zero_failures() -> None:
    summary = run_property_fuzz()
    assert summary["total_cases"] == 7500
    assert summary["total_failures"] == 0, summary["sections"]


def test_undo_lifo_order_with_identical_created_at_timestamps(
    tmp_path: Path,
    monkeypatch: object,
) -> None:
    """Regression: rapid writes sharing identical UTC timestamp MUST still undo in strict LIFO order."""
    from slotmend.calendar_core import store as store_mod

    monkeypatch.setattr(store_mod, "_utc_now_iso", lambda: "2026-12-16T00:00:00.000000+00:00")  # type: ignore[attr-defined]
    st = CalendarStore(tmp_path / "tie.db")
    try:
        evs, issues = parse_ics_bytes(load_demo_ics_bytes())
        st.import_events(evs, issues)

        p1 = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Minh: Ăn tối nhóm sản phẩm giữ 19h chốt đổi sang Quán Một nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
            ),
            st.list_events(),
        )
        st.save_proposal(p1)
        st.apply_proposal(p1.proposal_id)

        p2 = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Minh: Ăn tối nhóm sản phẩm giữ 19h chốt đổi sang Quán Hai nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
            ),
            st.list_events(),
        )
        st.save_proposal(p2)
        st.apply_proposal(p2.proposal_id)

        # Undo MUST pick Quán Hai -> Quán Một (not falsely conflict on Quán Một!)
        u = st.undo_revision()
        assert u.status.value == "UNDONE"
        assert u.event is not None and u.event.location == "Quán Một"
    finally:
        st.close()
