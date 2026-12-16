"""Regression tests for 500-event annual scale, SQLite WAL concurrency, and .smbak durability."""

from __future__ import annotations

from benchmarks.run_scale_durability_benchmark import run_scale_durability_benchmark


def test_scale_500_events_and_durability_suite_all_pass() -> None:
    report = run_scale_durability_benchmark()
    failures = [c for c in report["checks"] if not c["passed"]]
    assert report["total"] == 12
    assert not failures, f"Scale/durability failures: {failures}"
    assert report["passed"] == 12


def test_scale_500_events_latency_budgets() -> None:
    report = run_scale_durability_benchmark()
    timings = report["timings_ms"]
    assert timings["import_500_ms"] < 2500.0
    assert timings["reimport_500_ms"] < 2500.0
    assert timings["search_500_ms"] < 250.0
    assert timings["analyze_500_ms"] < 500.0
