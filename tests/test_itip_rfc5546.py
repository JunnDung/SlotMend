"""Regression tests for RFC 5546 iTIP delta export (`METHOD:REQUEST` / `METHOD:CANCEL`)."""

from __future__ import annotations

from benchmarks.run_itip_benchmark import run_itip_benchmark


def test_rfc5546_itip_14_scenarios() -> None:
    report = run_itip_benchmark()
    assert report["passed"] == report["total"] == 14, report
