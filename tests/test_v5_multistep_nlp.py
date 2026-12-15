"""Regression tests for v5_multistep Vietnamese NLP (multi-step shifts, scoped negation, conditionals, counter-proposals)."""

from __future__ import annotations

from benchmarks.dataset_v5_multistep import build_v5_multistep_cases
from benchmarks.run_benchmark import evaluate_engine


def test_v5_multistep_24_cases_100_percent_f1() -> None:
    cases = build_v5_multistep_cases()
    assert len(cases) == 24

    m = evaluate_engine(cases, "rules_engine", "all")
    d = m.as_dict()
    assert m.wrong_event_num == 0, d["failures"]
    assert m.wrong_field_num == 0, d["failures"]
    assert m.timely_ask_num == m.timely_ask_den == 7, d["failures"]
    assert m.sufficient_resolved_num == m.sufficient_resolved_den == 17, d["failures"]
    assert d["outcome_accuracy"] == 1.0
    assert d["outcome_macro_f1"] == 1.0
    assert d["failure_count"] == 0


def test_v5_rules_engine_beats_last_message_baseline() -> None:
    cases = build_v5_multistep_cases()
    base = evaluate_engine(cases, "last_message_baseline", "all")
    rules = evaluate_engine(cases, "rules_engine", "all")
    assert rules.sufficient_resolved_num > base.sufficient_resolved_num
    assert rules.wrong_event_num < base.wrong_event_num
