"""Regression tests for v8_idioms Vietnamese idiomatic time/date/duration dialogues."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.dataset_v8_idioms import build_v8_idioms_cases
from benchmarks.run_benchmark import evaluate_engine

from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, ProposalOutcome
from slotmend.detection.pipeline import analyze_chat_against_calendar


def test_v8_idioms_24_cases_100_percent_f1() -> None:
    cases = build_v8_idioms_cases()
    assert len(cases) == 24

    m = evaluate_engine(cases, "rules_engine", "all")
    d = m.as_dict()
    assert m.wrong_event_num == 0, d["failures"]
    assert m.wrong_field_num == 0, d["failures"]
    assert m.timely_ask_num == m.timely_ask_den == 5, d["failures"]
    assert m.sufficient_resolved_num == m.sufficient_resolved_den == 19, d["failures"]
    assert d["outcome_accuracy"] == 1.0
    assert d["outcome_macro_f1"] == 1.0
    assert d["failure_count"] == 0


def test_v8_idioms_json_matches_builder_and_beats_baseline() -> None:
    cases = build_v8_idioms_cases()
    dataset_path = Path("benchmarks/dataset_v8_idioms.json")
    assert dataset_path.exists()
    loaded = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert len(loaded) == len(cases) == 24

    base = evaluate_engine(cases, "last_message_baseline", "all")
    rules = evaluate_engine(cases, "rules_engine", "all")
    assert rules.sufficient_resolved_num > base.sufficient_resolved_num
    assert rules.wrong_field_num < base.wrong_field_num


def test_v8_shorten_duration_past_start_asks_clarification() -> None:
    ev = CalendarEvent(
        id="ev-dur-1",
        uid="dur-guard@slotmend.local",
        summary="Họp thiết kế sản phẩm",
        start_at="2026-12-18T14:00:00+07:00",
        end_at="2026-12-18T15:00:00+07:00",
        timezone="Asia/Ho_Chi_Minh",
        location="Phòng Sáng Tạo 2B",
    )
    req = AnalyzeChatRequest(
        chat_text="Minh: Họp thiết kế sản phẩm chốt rút ngắn bớt 90 phút nhé.",
        reference_date="2026-12-15",
        timezone="Asia/Ho_Chi_Minh",
    )
    prop = analyze_chat_against_calendar(req, [ev])
    assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
    assert "INVALID_DURATION_DELTA" in prop.clarification_reasons
