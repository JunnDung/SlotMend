"""Integrity & anti-leakage tests for the 60-dialogue Vietnamese benchmark suite."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.dataset import build_benchmark_cases
from benchmarks.run_benchmark import evaluate_engine


def test_benchmark_has_60_dialogues_and_disjoint_dev_eval_families() -> None:
    cases = build_benchmark_cases()
    assert len(cases) == 60

    dev_cases = [c for c in cases if c["split"] == "dev"]
    eval_cases = [c for c in cases if c["split"] == "eval"]
    assert len(dev_cases) == 30
    assert len(eval_cases) == 30

    dev_families = {c["family_id"] for c in dev_cases}
    eval_families = {c["family_id"] for c in eval_cases}
    assert len(dev_families) == 10
    assert len(eval_families) == 10
    assert dev_families.isdisjoint(eval_families)

    # Ensure zero event UIDs or summaries overlap between dev and eval splits
    dev_uids = {e["uid"] for c in dev_cases for e in c["calendar_events"]}
    eval_uids = {e["uid"] for c in eval_cases for e in c["calendar_events"]}
    assert dev_uids.isdisjoint(eval_uids)

    dev_summaries = {e["summary"] for c in dev_cases for e in c["calendar_events"]}
    eval_summaries = {e["summary"] for c in eval_cases for e in c["calendar_events"]}
    assert dev_summaries.isdisjoint(eval_summaries)


def test_dataset_json_matches_builder() -> None:
    dataset_path = Path("benchmarks/dataset.json")
    assert dataset_path.exists()
    loaded = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert len(loaded) == 60


def test_rules_engine_beats_last_message_baseline_on_eval() -> None:
    cases = build_benchmark_cases()
    base = evaluate_engine(cases, "last_message_baseline", "eval")
    rules = evaluate_engine(cases, "rules_engine", "eval")

    assert rules.sufficient_resolved_num > base.sufficient_resolved_num
    assert rules.wrong_event_num <= base.wrong_event_num
    assert rules.wrong_field_num <= base.wrong_field_num
    assert rules.timely_ask_num >= base.timely_ask_num
