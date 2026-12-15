"""SQLite durability, migration rollback, corruption detection & .smbak recovery benchmark (12 fault-injection cases)."""

from __future__ import annotations

import json
import logging
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.calendar_core.backup import BackupAuthError, BackupFormatError, encrypt_backup_payload
from slotmend.calendar_core.durability import (
    CURRENT_SCHEMA_VERSION,
    DEFAULT_MIGRATIONS,
    MigrationStep,
    apply_migrations,
    check_sqlite_file_integrity,
    recover_db_from_encrypted_backup,
)
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import AnalyzeChatRequest
from slotmend.demo_data import load_demo_ics_bytes
from slotmend.detection.pipeline import analyze_chat_against_calendar


@dataclass
class DurabilityCheck:
    name: str
    passed: bool
    latency_ms: float
    detail: str


def _run(name: str, fn: Any) -> DurabilityCheck:
    t0 = time.perf_counter()
    try:
        detail = fn()
        return DurabilityCheck(name, True, round((time.perf_counter() - t0) * 1000, 2), str(detail))
    except Exception as exc:
        return DurabilityCheck(name, False, round((time.perf_counter() - t0) * 1000, 2), f"{type(exc).__name__}: {exc}")


def _seed_store_with_revision(db_path: Path) -> bytes:
    """Populate a DB with demo events + 1 approved chat edit and return an encrypted .smbak snapshot."""
    store = CalendarStore(db_path)
    try:
        evs, issues = parse_ics_bytes(load_demo_ics_bytes())
        store.import_events(evs, issues)
        prop = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Minh: Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Bền Vững nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
            ),
            store.list_events(),
        )
        store.save_proposal(prop)
        res = store.apply_proposal(prop.proposal_id)
        assert res.status.value == "APPLIED"
        snap = store.export_state_snapshot()
        store.checkpoint()
        return encrypt_backup_payload(snap, "DurabilityPass#2026")
    finally:
        store.close()


def run_durability_benchmark() -> dict[str, Any]:
    checks: list[DurabilityCheck] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        def d01_healthy_fresh_db() -> str:
            p = tmp_dir / "d01.db"
            _seed_store_with_revision(p)
            rep = check_sqlite_file_integrity(p)
            assert rep.healthy is True and rep.schema_version == CURRENT_SCHEMA_VERSION
            assert rep.foreign_key_violations == 0 and rep.event_count >= 3 and rep.revision_count == 1
            return f"healthy=True, schema_v={rep.schema_version}, events={rep.event_count}"

        def d02_legacy_v0_migration_upgrade() -> str:
            p = tmp_dir / "d02_legacy.db"
            conn = sqlite3.connect(str(p))
            try:
                # Create an older v0 schema missing exdates_json, parent_uid, provider, fired_reminders
                conn.executescript(
                    """
                    CREATE TABLE events (
                        id TEXT PRIMARY KEY, uid TEXT NOT NULL UNIQUE, summary TEXT NOT NULL,
                        start_at TEXT NOT NULL, end_at TEXT NOT NULL, timezone TEXT NOT NULL,
                        location TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'CONFIRMED', is_recurring INTEGER NOT NULL DEFAULT 0,
                        rrule TEXT, sequence INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
                        relative_reminder_minutes INTEGER, fixed_reminders_json TEXT NOT NULL DEFAULT '[]',
                        has_explicit_timezone INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL
                    );
                    CREATE TABLE caldav_links (
                        event_uid TEXT PRIMARY KEY, calendar_url TEXT NOT NULL,
                        remote_href TEXT NOT NULL, remote_etag TEXT NOT NULL DEFAULT '',
                        read_only INTEGER NOT NULL DEFAULT 1, synced_at TEXT NOT NULL
                    );
                    INSERT INTO events VALUES (
                        'leg-1','leg-uid-1','Lịch cũ v0','2026-12-18T19:00:00+07:00',
                        '2026-12-18T20:00:00+07:00','Asia/Ho_Chi_Minh','Quán Cũ','',
                        'CONFIRMED',0,NULL,0,1,NULL,'[]',1,'2026-12-15T00:00:00+00:00'
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

            store = CalendarStore(p)
            try:
                assert store.schema_version == CURRENT_SCHEMA_VERSION
                evs = store.list_events()
                assert len(evs) == 1 and evs[0].summary == "Lịch cũ v0"
                rep = store.check_integrity()
                assert rep.healthy is True and rep.schema_version == CURRENT_SCHEMA_VERSION
                return "legacy_v0->v3=ok, preserved_events=1"
            finally:
                store.close()

        def d03_failed_migration_rolls_back_atomically() -> str:
            p = tmp_dir / "d03_rollback.db"
            _seed_store_with_revision(p)
            conn = sqlite3.connect(str(p))
            try:
                def _bad_m4(c: sqlite3.Connection) -> None:
                    c.execute("CREATE TABLE temp_partial_table (x TEXT)")
                    c.execute("INSERT INTO temp_partial_table VALUES ('should_be_rolled_back')")
                    raise RuntimeError("Simulated mid-migration power loss")

                failed = False
                try:
                    apply_migrations(
                        conn,
                        (*DEFAULT_MIGRATIONS, MigrationStep(CURRENT_SCHEMA_VERSION + 1, "v_next_bad", _bad_m4)),
                    )
                except RuntimeError:
                    failed = True
                assert failed is True
                # Verify partial table does NOT exist and schema_version stayed at 3!
                partial = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='temp_partial_table'"
                ).fetchone()
                assert partial is None, "Partial DDL leaked after failed migration!"
                ver = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
                assert ver == CURRENT_SCHEMA_VERSION
                return f"atomic_rollback=ok, schema_v={ver}"
            finally:
                conn.close()

        def d04_corrupt_header_detected() -> str:
            p = tmp_dir / "d04_corrupt_hdr.db"
            p.write_bytes(b"NOT_A_VALID_SQLITE_DATABASE_FILE_HEADER_CORRUPTED" * 20)
            rep = check_sqlite_file_integrity(p)
            assert rep.healthy is False and len(rep.integrity_messages) >= 1
            return "header_corruption=detected"

        def d05_truncated_file_detected() -> str:
            p = tmp_dir / "d05_trunc.db"
            _seed_store_with_revision(p)
            raw = p.read_bytes()
            p.write_bytes(raw[: len(raw) // 2])
            rep = check_sqlite_file_integrity(p)
            assert rep.healthy is False
            return f"truncated_bytes={len(raw)//2}, detected=True"

        def d06_mid_page_bitflip_detected() -> str:
            p = tmp_dir / "d06_bitflip.db"
            _seed_store_with_revision(p)
            data = bytearray(p.read_bytes())
            # Corrupt B-tree interior/leaf payload bytes past header
            assert len(data) > 8192
            for pos in range(4096, 4220):
                data[pos] ^= 0xFF
            p.write_bytes(bytes(data))
            rep = check_sqlite_file_integrity(p)
            assert rep.healthy is False
            return "btree_bitflip=detected"

        def d07_foreign_key_orphan_detected() -> str:
            p = tmp_dir / "d07_fk.db"
            _seed_store_with_revision(p)
            conn = sqlite3.connect(str(p))
            try:
                conn.execute("PRAGMA foreign_keys = OFF;")
                conn.execute(
                    "INSERT INTO revisions VALUES ('orphan-r1','missing-event-id',NULL,'APPLY','{}','{}','[]','2026-12-15T00:00:00+00:00',0)"
                )
                conn.commit()
            finally:
                conn.close()
            rep = check_sqlite_file_integrity(p)
            assert rep.healthy is False and rep.foreign_key_violations >= 1
            return f"fk_violations={rep.foreign_key_violations}"

        def d08_recovery_wrong_passphrase_preserves_original() -> str:
            p = tmp_dir / "d08_wrong_pw.db"
            bak = _seed_store_with_revision(p)
            p.write_bytes(b"BROKEN_DB_BYTES")
            raised = False
            try:
                recover_db_from_encrypted_backup(p, bak, "WrongPassphrase#999")
            except BackupAuthError:
                raised = True
            assert raised is True and p.read_bytes() == b"BROKEN_DB_BYTES"
            assert not list(tmp_dir.glob("d08_wrong_pw.db.corrupt.*"))
            return "wrong_passphrase=rejected_before_touch"

        def d09_recovery_tampered_backup_preserves_original() -> str:
            p = tmp_dir / "d09_tamper.db"
            bak = bytearray(_seed_store_with_revision(p))
            bak[-5] ^= 0x55
            p.write_bytes(b"BROKEN_DB_ORIGINAL")
            raised = False
            try:
                recover_db_from_encrypted_backup(p, bytes(bak), "DurabilityPass#2026")
            except (BackupAuthError, BackupFormatError):
                raised = True
            assert raised is True and p.read_bytes() == b"BROKEN_DB_ORIGINAL"
            return "tampered_smbak=rejected_before_touch"

        def d10_full_recovery_from_corrupt_header_and_undo_works() -> str:
            p = tmp_dir / "d10_recover.db"
            bak = _seed_store_with_revision(p)
            p.write_bytes(b"CORRUPT_HEADER_CRASH_SIMULATION" * 30)
            assert check_sqlite_file_integrity(p).healthy is False

            rec = recover_db_from_encrypted_backup(p, bak, "DurabilityPass#2026")
            assert rec.recovered is True and rec.integrity_healthy is True
            assert rec.quarantined_filename.startswith("d10_recover.db.corrupt.")
            assert (tmp_dir / rec.quarantined_filename).exists()

            # Verify recovered DB has updated venue AND Undo still works cleanly!
            store = CalendarStore(p)
            try:
                assert any(e.location == "Quán Bền Vững" for e in store.list_events())
                undo = store.undo_revision()
                assert undo.status.value == "UNDONE"
                assert not any(e.location == "Quán Bền Vững" for e in store.list_events())
                return f"recovered_events={rec.events_restored}, undo_after_recovery=OK"
            finally:
                store.close()

        def d11_api_integrity_and_recovery_zero_pii_log() -> str:
            p = tmp_dir / "d11_api.db"
            bak = _seed_store_with_revision(p)
            logs: list[str] = []

            class _Mem(logging.Handler):
                def emit(self, record: logging.LogRecord) -> None:
                    logs.append(record.getMessage())

            h = _Mem()
            logging.getLogger("slotmend.api").addHandler(h)
            try:
                with TestClient(create_app(db_path=p)) as client:
                    ok_rep = client.get("/api/storage/integrity").json()
                    assert ok_rep["healthy"] is True

                    # Close store, corrupt DB on disk, verify integrity reports unhealthy
                    client.app.state.store.close()  # type: ignore[attr-defined]
                    p.write_bytes(b"TRUNCATED_CORRUPT_DB")
                    bad_rep = client.get("/api/storage/integrity").json()
                    assert bad_rep["healthy"] is False

                    # Recover via API endpoint
                    rec_resp = client.post(
                        "/api/storage/recover-from-backup",
                        files={"file": ("slotmend-backup.smbak", bak, "application/octet-stream")},
                        data={"passphrase": "DurabilityPass#2026"},
                    )
                    assert rec_resp.status_code == 200
                    rec_data = rec_resp.json()
                    assert rec_data["recovered"] is True and rec_data["integrity_healthy"] is True

                    after_rep = client.get("/api/storage/integrity").json()
                    assert after_rep["healthy"] is True and after_rep["event_count"] >= 3

                    joined = "\n".join(logs)
                    assert "DurabilityPass#2026" not in joined
                    assert "Quán Bền Vững" not in joined
                    return "api_integrity+recovery=ok, zero_pii_log=ok"
            finally:
                logging.getLogger("slotmend.api").removeHandler(h)

        def d12_wal_checkpoint_durability() -> str:
            p = tmp_dir / "d12_wal.db"
            store = CalendarStore(p)
            try:
                evs, issues = parse_ics_bytes(load_demo_ics_bytes())
                store.import_events(evs, issues)
                store.checkpoint()
                wal = Path(f"{p}-wal")
                wal_size = wal.stat().st_size if wal.exists() else 0
                assert wal_size == 0, f"expected truncated WAL after checkpoint, got {wal_size}B"
                assert store.check_integrity().healthy is True
                return f"wal_after_checkpoint={wal_size}B"
            finally:
                store.close()

        for name, fn in [
            ("healthy_fresh_db_v3", d01_healthy_fresh_db),
            ("legacy_v0_to_v3_migration", d02_legacy_v0_migration_upgrade),
            ("failed_migration_atomic_rollback", d03_failed_migration_rolls_back_atomically),
            ("corrupt_header_detected", d04_corrupt_header_detected),
            ("truncated_db_detected", d05_truncated_file_detected),
            ("btree_bitflip_detected", d06_mid_page_bitflip_detected),
            ("fk_orphan_detected", d07_foreign_key_orphan_detected),
            ("wrong_passphrase_preserves_db", d08_recovery_wrong_passphrase_preserves_original),
            ("tampered_smbak_preserves_db", d09_recovery_tampered_backup_preserves_original),
            ("full_recovery_and_undo_after_corrupt", d10_full_recovery_from_corrupt_header_and_undo_works),
            ("api_integrity_recovery_zero_pii", d11_api_integrity_and_recovery_zero_pii_log),
            ("wal_checkpoint_durability", d12_wal_checkpoint_durability),
        ]:
            checks.append(_run(name, fn))

    passed = sum(1 for c in checks if c.passed)
    return {
        "passed": passed,
        "total": len(checks),
        "total_latency_ms": round(sum(c.latency_ms for c in checks), 2),
        "checks": [
            {"name": c.name, "passed": c.passed, "latency_ms": c.latency_ms, "detail": c.detail}
            for c in checks
        ],
    }


if __name__ == "__main__":
    summary = run_durability_benchmark()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary["passed"] != summary["total"]:
        raise SystemExit(1)
