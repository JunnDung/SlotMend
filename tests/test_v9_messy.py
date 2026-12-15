"""Regression tests for v9_messy real-world Vietnamese chats (no-diacritics, emoji/stickers, quoted replies, En-Vi, domino shifts)."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.dataset_v9_messy import build_v9_messy_cases
from benchmarks.run_benchmark import evaluate_engine


def test_v9_messy_24_cases_100_percent_f1() -> None:
    cases = build_v9_messy_cases()
    assert len(cases) == 24

    m = evaluate_engine(cases, "rules_engine", "all")
    d = m.as_dict()
    assert m.wrong_event_num == 0, d["failures"]
    assert m.wrong_field_num == 0, d["failures"]
    assert m.timely_ask_num == m.timely_ask_den == 3, d["failures"]
    assert m.sufficient_resolved_num == m.sufficient_resolved_den == 21, d["failures"]
    assert d["outcome_accuracy"] == 1.0
    assert d["outcome_macro_f1"] == 1.0
    assert d["failure_count"] == 0


def test_v9_messy_json_matches_and_beats_baseline() -> None:
    cases = build_v9_messy_cases()
    p = Path("benchmarks/dataset_v9_messy.json")
    assert p.exists()
    assert len(json.loads(p.read_text(encoding="utf-8"))) == len(cases) == 24

    base = evaluate_engine(cases, "last_message_baseline", "all")
    rules = evaluate_engine(cases, "rules_engine", "all")
    assert rules.sufficient_resolved_num > base.sufficient_resolved_num
    assert rules.wrong_event_num < base.wrong_event_num
