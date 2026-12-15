"""Fault-injection durability tests: PRAGMA integrity_check, atomic migrations, and .smbak recovery."""

from __future__ import annotations

from benchmarks.run_durability_benchmark import run_durability_benchmark


def test_db_durability_fault_injection_12_of_12() -> None:
    summary = run_durability_benchmark()
    assert summary["passed"] == summary["total"] == 12, summary
