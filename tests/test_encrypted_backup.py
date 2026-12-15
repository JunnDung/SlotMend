"""Tests for AES-256-GCM local backup export, tamper rejection, and atomic restore with Undo."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from benchmarks.run_backup_benchmark import run_backup_benchmark
from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_backup_benchmark_10_of_10() -> None:
    report = run_backup_benchmark()
    assert report["passed"] == 10, f"Backup benchmark failures: {report['failures']}"
    assert report["failed"] == 0


def test_api_encrypted_backup_restore_preserves_undo_and_protects_privacy(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(db_path=tmp_path / "bak.db")
    passphrase = "MatKhau-SaoLuu-AnToan-2026!"

    with TestClient(app) as client:
        # 1. Load demo and apply a chat edit (creating a revision!)
        assert client.post("/api/calendar/load-demo").status_code == 200
        prop = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Ăn tối nhóm sản phẩm giữ 19h, chốt đổi sang Quán Sao Lưu nhé.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        assert prop["outcome"] == "PROPOSE_UPDATE"
        applied = client.post("/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}).json()
        assert applied["status"] == "APPLIED"

        # 2. Export encrypted backup — passphrase & event title must NEVER appear in logs or plaintext
        with caplog.at_level(logging.INFO, logger="slotmend.api"):
            exp = client.post("/api/backup/export", json={"passphrase": passphrase})
        assert exp.status_code == 200
        blob = exp.content
        assert blob[:4] == b"SMBK"
        assert "Quán Sao Lưu".encode() not in blob
        assert passphrase.encode() not in blob
        logs = "\n".join(r.getMessage() for r in caplog.records)
        assert passphrase not in logs
        assert "Quán Sao Lưu" not in logs

        # 3. Wipe local DB completely
        assert client.delete("/api/calendar/wipe").status_code == 200
        assert client.get("/api/events").json() == []

        # 4. Wrong passphrase MUST fail with HTTP 401
        bad_pw = client.post(
            "/api/backup/restore",
            files={"file": ("slotmend-backup.smbak", blob, "application/octet-stream")},
            data={"passphrase": "Sai-Mat-Khau-999"},
        )
        assert bad_pw.status_code == 401

        # 5. Tampered 1-byte file MUST fail with HTTP 401
        tampered = bytearray(blob)
        tampered[-10] ^= 0xFF
        bad_tamper = client.post(
            "/api/backup/restore",
            files={"file": ("slotmend-backup.smbak", bytes(tampered), "application/octet-stream")},
            data={"passphrase": passphrase},
        )
        assert bad_tamper.status_code == 401

        # 6. Restore with correct passphrase -> brings back all 5 events + revisions!
        restored = client.post(
            "/api/backup/restore",
            files={"file": ("slotmend-backup.smbak", blob, "application/octet-stream")},
            data={"passphrase": passphrase},
        )
        assert restored.status_code == 200
        data = restored.json()
        assert data["events_restored"] == 5
        assert data["revisions_restored"] >= 1

        events_after = client.get("/api/events").json()
        dinner = next(e for e in events_after if "Ăn tối" in e["summary"])
        assert dinner["location"] == "Quán Sao Lưu"

        # 7. Undo STILL works after encrypted restore!
        undone = client.post("/api/revisions/undo", json={}).json()
        assert undone["status"] == "UNDONE"
        assert undone["event"]["location"] != "Quán Sao Lưu"
