"""Regression tests for localhost CSP, anti-CSRF Origin/Sec-Fetch-Site, DNS-rebinding Host guard & zero-PII logging."""

from __future__ import annotations

from benchmarks.run_security_privacy_audit import run_security_privacy_audit


def test_security_and_privacy_hardening_24_of_24() -> None:
    report = run_security_privacy_audit()
    assert report["passed"] == report["total"] == 24, report["failures"]
    assert report["failed"] == 0
