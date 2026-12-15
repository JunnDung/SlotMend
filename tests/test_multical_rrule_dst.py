"""Regression tests for multi-calendar source tagging & hard RRULE/multi-hemisphere DST conflicts."""

from __future__ import annotations

from benchmarks.run_multical_dst_benchmark import run_multical_dst_benchmark


def test_multical_rrule_dst_matrix_14_of_14() -> None:
    summary = run_multical_dst_benchmark()
    assert summary["passed"] == summary["total"] == 14, summary
