"""Regression tests for RRULE/EXDATE/DST-aware free-slot recommender and conflict reply draft."""

from __future__ import annotations

from benchmarks.run_free_slots_benchmark import run_free_slots_benchmark


def test_free_slots_recommender_14_scenarios() -> None:
    report = run_free_slots_benchmark()
    assert report["passed"] == report["total"] == 14, report
