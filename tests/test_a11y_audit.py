"""Automated WCAG 2.1 AA, keyboard focus restoration, and narrow-screen regression test."""

from __future__ import annotations

import pytest

try:
    import playwright  # noqa: F401

    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False


@pytest.mark.e2e
def test_deep_a11y_and_narrow_screen_audit_42_of_42() -> None:
    if not HAS_PLAYWRIGHT:
        pytest.skip("playwright not installed (install with: pip install -e '.[e2e]')")
    from benchmarks.run_a11y_audit import run_a11y_audit

    report = run_a11y_audit()
    assert report["passed"] == 42, f"A11y audit failures: {report['failures']}"
    assert report["failed"] == 0
