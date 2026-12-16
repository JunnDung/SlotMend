"""SQLite durability layer: versioned atomic migrations, integrity checks, and .smbak corruption recovery.

Privacy & safety invariants:
- Every schema migration executes inside an explicit transaction and rolls back atomically on failure.
- Corruption detection uses real SQLite `PRAGMA integrity_check` + `PRAGMA foreign_key_check`.
- Recovery from `.smbak` decrypts & validates the backup BEFORE touching the live database file,
  quarantines the broken DB (never silently destroys it), and atomically swaps in a verified DB.
- Never logs passphrases, event contents, or personal filesystem paths.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from slotmend.contracts import StorageIntegrityReport, StorageRecoveryResult

CURRENT_SCHEMA_VERSION = 9


@dataclass(frozen=True)
class MigrationStep:
    version: int
    name: str
    apply_fn: Callable[[sqlite3.Connection], None]


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    return column in cols


def _m1_base_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY,
            uid TEXT NOT NULL UNIQUE,
            summary TEXT NOT NULL,
            start_at TEXT NOT NULL,
            end_at TEXT NOT NULL,
            timezone TEXT NOT NULL,
            location TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'CONFIRMED',
            is_recurring INTEGER NOT NULL DEFAULT 0,
            rrule TEXT,
            exdates_json TEXT NOT NULL DEFAULT '[]',
            parent_uid TEXT,
            recurrence_id TEXT,
            sequence INTEGER NOT NULL DEFAULT 0,
            version INTEGER NOT NULL DEFAULT 1,
            relative_reminder_minutes INTEGER,
            fixed_reminders_json TEXT NOT NULL DEFAULT '[]',
            has_explicit_timezone INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS proposals (
            proposal_id TEXT PRIMARY KEY,
            proposal_fingerprint TEXT NOT NULL,
            outcome TEXT NOT NULL,
            target_event_id TEXT,
            base_version INTEGER,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS revisions (
            revision_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            proposal_id TEXT,
            action TEXT NOT NULL,
            before_snapshot_json TEXT NOT NULL,
            after_snapshot_json TEXT NOT NULL,
            changed_fields_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            undone INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS applied_fingerprints (
            fingerprint TEXT NOT NULL,
            event_id TEXT NOT NULL,
            revision_id TEXT NOT NULL,
            applied_at TEXT NOT NULL,
            PRIMARY KEY (fingerprint, event_id),
            FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS caldav_links (
            event_uid TEXT PRIMARY KEY,
            calendar_url TEXT NOT NULL,
            remote_href TEXT NOT NULL,
            remote_etag TEXT NOT NULL DEFAULT '',
            read_only INTEGER NOT NULL DEFAULT 1,
            synced_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_start_at ON events(start_at, summary)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_revisions_created ON revisions(created_at DESC)")


def _m2_recurrence_and_exdates(conn: sqlite3.Connection) -> None:
    if not _has_column(conn, "events", "parent_uid"):
        conn.execute("ALTER TABLE events ADD COLUMN parent_uid TEXT")
    if not _has_column(conn, "events", "recurrence_id"):
        conn.execute("ALTER TABLE events ADD COLUMN recurrence_id TEXT")
    if not _has_column(conn, "events", "exdates_json"):
        conn.execute("ALTER TABLE events ADD COLUMN exdates_json TEXT NOT NULL DEFAULT '[]'")


def _m3_provider_links_and_reminders(conn: sqlite3.Connection) -> None:
    if not _has_column(conn, "caldav_links", "provider"):
        conn.execute("ALTER TABLE caldav_links ADD COLUMN provider TEXT NOT NULL DEFAULT 'caldav'")
    if not _has_column(conn, "caldav_links", "remote_snapshot_json"):
        conn.execute("ALTER TABLE caldav_links ADD COLUMN remote_snapshot_json TEXT NOT NULL DEFAULT '{}'")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fired_reminders (
            reminder_key TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            fired_at TEXT NOT NULL
        )
        """
    )


def _m4_remote_push_audit(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS remote_push_audit (
            push_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            event_uid TEXT NOT NULL,
            provider TEXT NOT NULL,
            remote_href TEXT NOT NULL,
            before_etag TEXT NOT NULL DEFAULT '',
            after_etag TEXT NOT NULL DEFAULT '',
            before_snapshot_json TEXT NOT NULL DEFAULT '{}',
            after_snapshot_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL,
            rolled_back INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_remote_push_audit_created ON remote_push_audit(created_at DESC)"
    )


def _m5_source_calendar(conn: sqlite3.Connection) -> None:
    if not _has_column(conn, "events", "source_calendar"):
        conn.execute("ALTER TABLE events ADD COLUMN source_calendar TEXT NOT NULL DEFAULT 'default'")


def _m6_remote_batch_id(conn: sqlite3.Connection) -> None:
    if not _has_column(conn, "remote_push_audit", "batch_id"):
        conn.execute("ALTER TABLE remote_push_audit ADD COLUMN batch_id TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_remote_push_audit_batch ON remote_push_audit(batch_id)"
    )


def _m7_reminder_actions(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reminder_actions (
            reminder_key TEXT PRIMARY KEY,
            action TEXT NOT NULL,
            snooze_until TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )


def _m8_extra_relative_reminders(conn: sqlite3.Connection) -> None:
    if not _has_column(conn, "events", "extra_relative_reminders_json"):
        conn.execute(
            "ALTER TABLE events ADD COLUMN extra_relative_reminders_json TEXT NOT NULL DEFAULT '[]'"
        )


def _m9_app_settings(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )


DEFAULT_MIGRATIONS: tuple[MigrationStep, ...] = (
    MigrationStep(1, "v1_base_tables", _m1_base_tables),
    MigrationStep(2, "v2_recurrence_and_exdates", _m2_recurrence_and_exdates),
    MigrationStep(3, "v3_provider_links_and_reminders", _m3_provider_links_and_reminders),
    MigrationStep(4, "v4_remote_push_audit", _m4_remote_push_audit),
    MigrationStep(5, "v5_source_calendar", _m5_source_calendar),
    MigrationStep(6, "v6_remote_batch_id", _m6_remote_batch_id),
    MigrationStep(7, "v7_reminder_actions", _m7_reminder_actions),
    MigrationStep(8, "v8_extra_relative_reminders", _m8_extra_relative_reminders),
    MigrationStep(9, "v9_app_settings", _m9_app_settings),
)


def apply_migrations(
    conn: sqlite3.Connection,
    steps: tuple[MigrationStep, ...] = DEFAULT_MIGRATIONS,
) -> int:
    """Apply pending schema migrations atomically (each step rolls back completely on error)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    conn.commit()

    applied = {
        int(r[0])
        for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for step in sorted(steps, key=lambda s: s.version):
        if step.version in applied:
            continue
        # Ensure clean explicit transaction boundary for atomic DDL/DML rollback
        prev_isolation = conn.isolation_level
        conn.isolation_level = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            step.apply_fn(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (step.version, step.name, _utc_now_iso()),
            )
            conn.execute("COMMIT")
            applied.add(step.version)
        except Exception:
            with suppress(Exception):
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.isolation_level = prev_isolation

    return max(applied) if applied else 0


def checkpoint_wal(conn: sqlite3.Connection) -> None:
    """Flush WAL frames cleanly into the main SQLite database file."""
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def check_sqlite_file_integrity(db_path: str | Path) -> StorageIntegrityReport:
    """Run PRAGMA integrity_check, PRAGMA foreign_key_check, and schema version verification."""
    path = Path(db_path)
    if not path.exists():
        return StorageIntegrityReport(
            healthy=False,
            integrity_messages=["Tệp cơ sở dữ liệu chưa tồn tại."],
            db_size_bytes=0,
        )

    size_bytes = path.stat().st_size
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(path), timeout=5.0)
        integrity_rows = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        integrity_ok = integrity_rows == ["ok"]

        fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        fk_violations = len(fk_rows)

        jm_row = conn.execute("PRAGMA journal_mode").fetchone()
        journal_mode = str(jm_row[0]) if jm_row else ""

        schema_version = 0
        has_mig_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if has_mig_table:
            ver_row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            schema_version = int(ver_row[0]) if ver_row and ver_row[0] is not None else 0

        event_count = 0
        rev_count = 0
        has_events = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
        ).fetchone()
        if has_events:
            event_count = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        has_revs = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='revisions'"
        ).fetchone()
        if has_revs:
            rev_count = int(conn.execute("SELECT COUNT(*) FROM revisions").fetchone()[0])

        healthy = integrity_ok and fk_violations == 0 and has_events is not None
        return StorageIntegrityReport(
            healthy=healthy,
            schema_version=schema_version,
            integrity_messages=integrity_rows,
            foreign_key_violations=fk_violations,
            journal_mode=journal_mode,
            event_count=event_count,
            revision_count=rev_count,
            db_size_bytes=size_bytes,
        )
    except sqlite3.DatabaseError as exc:
        return StorageIntegrityReport(
            healthy=False,
            integrity_messages=[f"SQLite DatabaseError: {exc}"],
            db_size_bytes=size_bytes,
        )
    finally:
        if conn is not None:
            with suppress(Exception):
                conn.close()


def recover_db_from_encrypted_backup(
    db_path: str | Path,
    backup_bytes: bytes,
    passphrase: str,
) -> StorageRecoveryResult:
    """Decrypt & validate .smbak first, build a verified replacement DB, quarantine old file, and atomically swap."""
    from slotmend.calendar_core.store import CalendarStore

    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    # Step 1: Decrypt & validate backup BEFORE modifying anything on disk!
    from slotmend.calendar_core.backup import decrypt_backup_payload

    state_data = decrypt_backup_payload(backup_bytes, passphrase)

    # Step 2: Build fresh temporary DB and verify PRAGMA integrity_check == ok
    tmp_db = target.parent / f"{target.stem}.recovering.{uuid.uuid4().hex[:8]}.db"
    tmp_store: CalendarStore | None = None
    try:
        tmp_store = CalendarStore(tmp_db)
        counts = tmp_store.restore_state_snapshot(state_data)
        tmp_store.checkpoint()
        tmp_store.close()
        tmp_store = None

        verify = check_sqlite_file_integrity(tmp_db)
        if not verify.healthy:
            raise RuntimeError(f"Bản khôi phục tạm không vượt qua integrity_check: {verify.integrity_messages}")

        # Step 3: Quarantine old/corrupted DB (preserve forensic copy; never silently delete)
        quarantine_name = ""
        if target.exists():
            ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            q_path = target.parent / f"{target.name}.corrupt.{ts}"
            shutil.move(str(target), str(q_path))
            quarantine_name = q_path.name
        # Remove stale WAL/SHM sidecars for the quarantined file
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{target}{suffix}")
            if sidecar.exists():
                with suppress(Exception):
                    sidecar.unlink()
            tmp_sidecar = Path(f"{tmp_db}{suffix}")
            if tmp_sidecar.exists():
                with suppress(Exception):
                    tmp_sidecar.unlink()

        # Step 4: Atomic replace into live path
        os.replace(str(tmp_db), str(target))
        final_check = check_sqlite_file_integrity(target)
        return StorageRecoveryResult(
            recovered=final_check.healthy,
            quarantined_filename=quarantine_name,
            events_restored=counts["events_restored"],
            revisions_restored=counts["revisions_restored"],
            links_restored=counts["links_restored"],
            fired_reminders_restored=counts["fired_reminders_restored"],
            integrity_healthy=final_check.healthy,
            message=(
                f"Đã khôi phục an toàn cơ sở dữ liệu từ bản sao lưu mã hóa "
                f"({counts['events_restored']} cuộc hẹn, {counts['revisions_restored']} lịch sử hoàn tác)."
            ),
        )
    except Exception:
        if tmp_store is not None:
            with suppress(Exception):
                tmp_store.close()
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{tmp_db}{suffix}")
            if p.exists():
                with suppress(Exception):
                    p.unlink()
        raise
