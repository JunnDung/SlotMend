"""Regression tests for import-time conflict diagnostics, faceted search, and local schedule analytics."""

from __future__ import annotations

from benchmarks.run_analytics_benchmark import run_analytics_benchmark


def test_import_conflicts_search_and_analytics_12_of_12() -> None:
    summary = run_analytics_benchmark()
    assert summary["passed"] == summary["total"] == 12, summary
