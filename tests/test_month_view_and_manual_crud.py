"""API & store tests for manual event creation (POST /api/events), full field editor PATCH, and atomic Undo."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_manual_create_event_full_patch_and_atomic_undo(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "manual_crud.db")
    with TestClient(app) as client:
        # 1. Invalid inputs rejected cleanly with 400
        bad_end = client.post(
            "/api/events",
            json={
                "summary": "Họp lỗi giờ",
                "start_at": "2026-12-20T15:00:00+07:00",
                "end_at": "2026-12-20T14:00:00+07:00",
            },
        )
        assert bad_end.status_code == 400

        bad_tz = client.post(
            "/api/events",
            json={
                "summary": "Họp lỗi tz",
                "start_at": "2026-12-20T15:00:00+07:00",
                "end_at": "2026-12-20T16:00:00+07:00",
                "timezone": "Mars/Olympus",
            },
        )
        assert bad_tz.status_code == 400

        # 2. Valid manual creation with reminder & notes
        res = client.post(
            "/api/events",
            json={
                "summary": "Khám tổng quát định kỳ",
                "start_at": "2026-12-20T08:30:00+07:00",
                "end_at": "2026-12-20T10:00:00+07:00",
                "timezone": "Asia/Ho_Chi_Minh",
                "location": "Bệnh viện Trung tâm",
                "notes": "Nhịn ăn sáng trước khi lấy máu",
                "relative_reminder_minutes": 45,
            },
        )
        assert res.status_code == 200
        ev = res.json()
        assert ev["summary"] == "Khám tổng quát định kỳ"
        assert ev["relative_reminder_minutes"] == 45
        assert ev["source_calendar"] == "manual"
        assert len(client.get("/api/events").json()) == 1

        # 3. Full PATCH updating time, reminder, and status
        upd = client.patch(
            f"/api/events/{ev['id']}",
            json={
                "expected_version": ev["version"],
                "start_at": "2026-12-20T09:00:00+07:00",
                "end_at": "2026-12-20T10:30:00+07:00",
                "relative_reminder_minutes": 60,
                "status": "CONFIRMED",
            },
        )
        assert upd.status_code == 200
        ev2 = upd.json()
        assert ev2["start_at"].startswith("2026-12-20T09:00")
        assert ev2["relative_reminder_minutes"] == 60

        # 4. Two Undo steps cleanly revert PATCH then remove created event completely
        u1 = client.post("/api/revisions/undo", json={}).json()
        assert u1["status"] == "UNDONE"
        assert u1["event"]["start_at"].startswith("2026-12-20T08:30")

        u2 = client.post("/api/revisions/undo", json={}).json()
        assert u2["status"] == "UNDONE"
        assert len(client.get("/api/events").json()) == 0
