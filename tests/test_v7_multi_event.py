"""Regression tests for v7 multi-event chat decomposition and POST /api/proposals/analyze-batch."""

from __future__ import annotations

from benchmarks.run_multi_event_benchmark import run_multi_event_benchmark


def test_v7_multi_event_decomposition_16_cases() -> None:
    report = run_multi_event_benchmark()
    assert report["multi_event_engine_passed"] == report["total"] == 16, report
    assert report["multi_event_engine_passed"] > report["single_event_baseline_passed"]
