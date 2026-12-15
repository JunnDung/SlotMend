"""Tests for local relative reminder scheduler, API endpoints, and deduplication."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from benchmarks.run_reminder_benchmark import run_reminder_benchmark
from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_reminder_benchmark_14_of_14_and_low_jitter() -> None:
    report = run_reminder_benchmark()
    assert report["passed"] == 14, f"Reminder benchmark failures: {report['failures']}"
    assert report["failed"] == 0
    assert 0.0 <= float(report["live_jitter_ms"]) < 150.0  # type: ignore[arg-type]


def test_reminder_api_upcoming_check_due_dedup_and_reschedule(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(db_path=tmp_path / "rem.db")
    with TestClient(app) as client:
        # Load demo calendar & set a relative reminder ("rời nhà trước 30 phút") via chat
        assert client.post("/api/calendar/load-demo").status_code == 200
        prop = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Ăn tối nhóm sản phẩm giữ 19h nhé, nhớ rời nhà trước 30 phút nha.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        assert prop["outcome"] == "PROPOSE_UPDATE"
        applied = client.post("/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}).json()
        assert applied["status"] == "APPLIED"
        assert applied["event"]["relative_reminder_minutes"] == 30

        # 1. Upcoming reminders at 18:00 on 2026-12-18 should include 18:30 relative reminder
        upcoming = client.get(
            "/api/reminders/upcoming",
            params={"within_minutes": 120, "now_iso": "2026-12-18T18:00:00+07:00"},
        ).json()
        rel = next(r for r in upcoming if r["kind"] == "RELATIVE")
        assert rel["fire_at"] == "2026-12-18T18:30:00+07:00"
        assert rel["seconds_until_fire"] == 1800
        assert rel["already_fired"] is False

        # 2. Check due at 18:30 -> fires ONCE, zero sensitive title logged
        with caplog.at_level(logging.INFO, logger="slotmend.api"):
            c1 = client.post(
                "/api/reminders/check-due",
                json={
                    "now_iso": "2026-12-18T18:30:00+07:00",
                    "lookback_minutes": 5,
                    "dispatch_system_notification": False,
                },
            ).json()
        assert len(c1["due_reminders"]) == 1
        assert c1["dispatched_count"] == 1
        assert c1["suppressed_duplicate_count"] == 0
        logs = "\n".join(r.getMessage() for r in caplog.records)
        assert "Ăn tối nhóm sản phẩm" not in logs

        # 3. Repeat check at 18:31 -> deduplicated (0 newly due, 1 suppressed)
        c2 = client.post(
            "/api/reminders/check-due",
            json={
                "now_iso": "2026-12-18T18:31:00+07:00",
                "lookback_minutes": 5,
                "dispatch_system_notification": False,
            },
        ).json()
        assert c2["due_reminders"] == []
        assert c2["suppressed_duplicate_count"] == 1

        # 4. Reschedule dinner to 20:00 -> NEW reminder fires cleanly at 19:30!
        prop2 = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Chốt dời Ăn tối nhóm sản phẩm sang 20h00 tối thứ Sáu nhé.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        assert client.post("/api/proposals/apply", json={"proposal_id": prop2["proposal_id"]}).json()["status"] == "APPLIED"
        c3 = client.post(
            "/api/reminders/check-due",
            json={
                "now_iso": "2026-12-18T19:30:00+07:00",
                "lookback_minutes": 2,
                "dispatch_system_notification": False,
            },
        ).json()
        assert len(c3["due_reminders"]) == 1
        assert c3["due_reminders"][0]["fire_at"] == "2026-12-18T19:30:00+07:00"
