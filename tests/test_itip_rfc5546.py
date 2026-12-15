"""Regression tests for bidirectional RFC 5546 iTIP (`export-itip`, `inspect-itip`, CLI, API)."""

from __future__ import annotations

from benchmarks.run_itip_benchmark import run_itip_benchmark


def test_rfc5546_itip_24_scenarios() -> None:
    report = run_itip_benchmark()
    assert report["passed"] == report["total"] == 24, report
