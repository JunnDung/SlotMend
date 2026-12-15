"""Round-trip, malformed-isolation, and privacy tests for CSV, JSON, and vCard (.vcf) codecs."""

from __future__ import annotations

from benchmarks.run_formats_benchmark import run_formats_benchmark


def test_multi_format_csv_json_vcard_14_of_14() -> None:
    summary = run_formats_benchmark()
    assert summary["passed"] == summary["total"] == 14, summary
