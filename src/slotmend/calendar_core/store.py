"""SQLite local store with atomic transactions, 3-way merge, idempotency, and safe undo."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path

from slotmend.calendar_core.durability import (
    apply_migrations,
    check_sqlite_file_integrity,
    checkpoint_wal,
)
from slotmend.contracts import (
    ApplyProposalResult,
    ApplyStatus,
    CalendarEvent,
    EventManualCreateRequest,
    EventManualUpdateRequest,
    EventStatus,
    FieldKind,
    FixedReminder,
    ImportIssue,
    ImportIssueKind,
    ImportResult,
    MergePreview,
    Proposal,
    ProposalOutcome,
    RemotePushAuditRecord,
    RevisionRecord,
    SnapshotValue,
    StorageIntegrityReport,
    UndoResult,
    UndoStatus,
)

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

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
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    proposal_fingerprint TEXT NOT NULL,
    outcome TEXT NOT NULL,
    target_event_id TEXT,
    base_version INTEGER,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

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
);

CREATE TABLE IF NOT EXISTS applied_fingerprints (
    fingerprint TEXT NOT NULL,
    event_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    PRIMARY KEY (fingerprint, event_id),
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS caldav_links (
    event_uid TEXT PRIMARY KEY,
    calendar_url TEXT NOT NULL,
    remote_href TEXT NOT NULL,
    remote_etag TEXT NOT NULL DEFAULT '',
    read_only INTEGER NOT NULL DEFAULT 1,
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fired_reminders (
    reminder_key TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    fired_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reminder_actions (
    reminder_key TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    snooze_until TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_start_at ON events(start_at, summary);
CREATE INDEX IF NOT EXISTS idx_revisions_created ON revisions(created_at DESC);
"""


def _same_snap_val(field: str, a: SnapshotValue, b: SnapshotValue) -> bool:
    if field == "extra_relative_reminders_csv":
        return (a or "") == (b or "")
    return a == b


def _csv_to_extra_reminders_json(val: SnapshotValue) -> str:
    if not val or not isinstance(val, str):
        return "[]"
    nums: list[int] = []
    for part in val.split(","):
        p = part.strip()
        if p.isdigit() and int(p) > 0:
            nums.append(int(p))
    return json.dumps(sorted(set(nums), reverse=True))


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class CalendarStore:
    """Thread-safe local SQLite store with thread-local connection reuse, 3-way merge, and safe undo."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._conn_lock = threading.Lock()
        self._write_lock = threading.RLock()
        self._open_conns: list[sqlite3.Connection] = []
        with self._connect() as conn:
            self.schema_version = apply_migrations(conn)

    def checkpoint(self) -> None:
        """Flush SQLite WAL journal into the main database file."""
        with self._connect(write=False) as conn:
            checkpoint_wal(conn)

    def check_integrity(self) -> StorageIntegrityReport:
        """Run PRAGMA integrity_check, foreign_key_check, and schema version verification."""
        return check_sqlite_file_integrity(self.db_path)

    def _get_thread_conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is not None:
            return conn
        # Each thread keeps its own dedicated connection; check_same_thread=False allows clean shutdown via close()
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        self._local.conn = conn
        with self._conn_lock:
            self._open_conns.append(conn)
        return conn

    def close(self) -> None:
        """Close all tracked SQLite connections cleanly (important for Windows file locks)."""
        with self._conn_lock:
            for conn in self._open_conns:
                with suppress(Exception):
                    conn.close()
            self._open_conns.clear()
        if hasattr(self._local, "conn"):
            delattr(self._local, "conn")

    def __del__(self) -> None:
        with suppress(Exception):
            self.close()

    @contextmanager
    def _connect(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        conn = self._get_thread_conn()
        if write:
            with self._write_lock:
                try:
                    yield conn
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
        else:
            try:
                yield conn
            except Exception:
                conn.rollback()
                raise

    def _row_to_event(self, row: sqlite3.Row) -> CalendarEvent:
        fixed_str = row["fixed_reminders_json"]
        exdates_str = row["exdates_json"]
        extra_str = row["extra_relative_reminders_json"]
        fixed_reminders = (
            [FixedReminder.model_validate(x) for x in json.loads(fixed_str)]
            if fixed_str and fixed_str != "[]"
            else []
        )
        exdates = (
            [str(x) for x in json.loads(exdates_str)]
            if exdates_str and exdates_str != "[]"
            else []
        )
        extra_rems = (
            [int(x) for x in json.loads(extra_str) if int(x) > 0]
            if extra_str and extra_str != "[]"
            else []
        )
        return CalendarEvent.model_construct(
            id=row["id"],
            uid=row["uid"],
            summary=row["summary"],
            start_at=row["start_at"],
            end_at=row["end_at"],
            timezone=row["timezone"],
            location=row["location"],
            notes=row["notes"],
            status=EventStatus(row["status"]),
            is_recurring=bool(row["is_recurring"]),
            rrule=row["rrule"],
            exdates=exdates,
            parent_uid=row["parent_uid"],
            recurrence_id=row["recurrence_id"],
            sequence=int(row["sequence"]),
            version=int(row["version"]),
            relative_reminder_minutes=row["relative_reminder_minutes"],
            extra_relative_reminders=extra_rems,
            fixed_reminders=fixed_reminders,
            has_explicit_timezone=bool(row["has_explicit_timezone"]),
            source_calendar=str(row["source_calendar"] or "default"),
        )

    def _get_event_in_tx(self, conn: sqlite3.Connection, event_id: str) -> CalendarEvent | None:
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return self._row_to_event(row) if row is not None else None

    def list_events(self) -> list[CalendarEvent]:
        with self._connect(write=False) as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY start_at ASC, summary ASC"
            ).fetchall()
            return [self._row_to_event(r) for r in rows]

    def get_event(self, event_id: str) -> CalendarEvent | None:
        with self._connect(write=False) as conn:
            return self._get_event_in_tx(conn, event_id)

    def get_event_by_uid(self, uid: str) -> CalendarEvent | None:
        with self._connect(write=False) as conn:
            row = conn.execute("SELECT * FROM events WHERE uid = ?", (uid,)).fetchone()
        return self._row_to_event(row) if row is not None else None

    def import_events(
        self,
        parsed_events: list[CalendarEvent],
        issues: list[ImportIssue],
        *,
        force_update_uids: set[str] | None = None,
    ) -> ImportResult:
        """Idempotently import parsed events by stable UID without clobbering local edits."""
        imported = 0
        updated = 0
        unchanged = 0
        now = _utc_now_iso()

        with self._connect() as conn:
            for ev in parsed_events:
                existing_row = conn.execute(
                    "SELECT * FROM events WHERE uid = ?", (ev.uid,)
                ).fetchone()
                fixed_json = json.dumps([f.model_dump() for f in ev.fixed_reminders])
                exdates_json = json.dumps(ev.exdates)
                extra_rems_json = json.dumps(sorted({int(x) for x in ev.extra_relative_reminders if int(x) > 0}, reverse=True))
                if existing_row is None:
                    event_id = str(uuid.uuid4())
                    conn.execute(
                        """
                        INSERT INTO events (
                            id, uid, summary, start_at, end_at, timezone,
                            location, notes, status, is_recurring, rrule, exdates_json,
                            parent_uid, recurrence_id,
                            sequence, version, relative_reminder_minutes, extra_relative_reminders_json,
                            fixed_reminders_json, has_explicit_timezone, source_calendar, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            event_id,
                            ev.uid,
                            ev.summary,
                            ev.start_at,
                            ev.end_at,
                            ev.timezone,
                            ev.location,
                            ev.notes,
                            ev.status.value,
                            int(ev.is_recurring),
                            ev.rrule,
                            exdates_json,
                            ev.parent_uid,
                            ev.recurrence_id,
                            ev.sequence,
                            ev.relative_reminder_minutes,
                            extra_rems_json,
                            fixed_json,
                            int(ev.has_explicit_timezone),
                            ev.source_calendar or "default",
                            now,
                        ),
                    )
                    imported += 1
                else:
                    existing = self._row_to_event(existing_row)
                    same_data = (
                        existing.summary == ev.summary
                        and existing.start_at == ev.start_at
                        and existing.end_at == ev.end_at
                        and existing.timezone == ev.timezone
                        and existing.location == ev.location
                        and existing.notes == ev.notes
                        and existing.status == ev.status
                        and existing.is_recurring == ev.is_recurring
                        and existing.rrule == ev.rrule
                        and existing.exdates == ev.exdates
                        and existing.parent_uid == ev.parent_uid
                        and existing.recurrence_id == ev.recurrence_id
                        and existing.relative_reminder_minutes == ev.relative_reminder_minutes
                        and existing.extra_relative_reminders == ev.extra_relative_reminders
                    )
                    # Never silently overwrite local edits (version > 1) on re-import of source file,
                    # unless caller explicitly verified zero unpushed local diff (clean synced fast-forward).
                    allow_ff = bool(force_update_uids and ev.uid in force_update_uids)
                    if same_data or (existing.version > 1 and not allow_ff):
                        unchanged += 1
                    else:
                        conn.execute(
                            """
                            UPDATE events SET
                                summary = ?, start_at = ?, end_at = ?, timezone = ?,
                                location = ?, notes = ?, status = ?, is_recurring = ?,
                                rrule = ?, exdates_json = ?, parent_uid = ?, recurrence_id = ?,
                                sequence = ?, relative_reminder_minutes = ?, extra_relative_reminders_json = ?,
                                fixed_reminders_json = ?, has_explicit_timezone = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                ev.summary,
                                ev.start_at,
                                ev.end_at,
                                ev.timezone,
                                ev.location,
                                ev.notes,
                                ev.status.value,
                                int(ev.is_recurring),
                                ev.rrule,
                                exdates_json,
                                ev.parent_uid,
                                ev.recurrence_id,
                                max(existing.sequence, ev.sequence),
                                ev.relative_reminder_minutes,
                                extra_rems_json,
                                fixed_json,
                                int(ev.has_explicit_timezone),
                                now,
                                existing.id,
                            ),
                        )
                        updated += 1

            all_events = [
                self._row_to_event(r)
                for r in conn.execute(
                    "SELECT * FROM events ORDER BY start_at ASC, summary ASC"
                ).fetchall()
            ]

        unsupported_count = sum(1 for i in issues if i.kind == ImportIssueKind.UNSUPPORTED)
        malformed_count = sum(1 for i in issues if i.kind == ImportIssueKind.MALFORMED)
        return ImportResult(
            imported_count=imported,
            updated_count=updated,
            unchanged_count=unchanged,
            unsupported_count=unsupported_count,
            malformed_count=malformed_count,
            events=all_events,
            issues=issues,
        )

    def save_proposal(self, proposal: Proposal) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO proposals (
                    proposal_id, proposal_fingerprint, outcome, target_event_id,
                    base_version, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal.proposal_id,
                    proposal.proposal_fingerprint,
                    proposal.outcome.value,
                    proposal.target_event_id,
                    proposal.base_version,
                    proposal.model_dump_json(),
                    _utc_now_iso(),
                ),
            )

    def get_proposal(self, proposal_id: str) -> Proposal | None:
        with self._connect(write=False) as conn:
            row = conn.execute(
                "SELECT payload_json FROM proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            if row is None:
                return None
            return Proposal.model_validate_json(row["payload_json"])

    def is_fingerprint_applied(self, fingerprint: str, event_id: str) -> bool:
        with self._connect(write=False) as conn:
            row = conn.execute(
                "SELECT 1 FROM applied_fingerprints WHERE fingerprint = ? AND event_id = ?",
                (fingerprint, event_id),
            ).fetchone()
            return row is not None

    def create_event_manual(
        self,
        req: EventManualCreateRequest,
    ) -> tuple[ApplyStatus, CalendarEvent | None, str]:
        """Create a brand-new working calendar event manually with atomic CREATE revision for Undo."""
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        summary = req.summary.strip()
        if not summary:
            return ApplyStatus.REJECTED, None, "Tiêu đề cuộc hẹn không được để trống."
        tz_name = (req.timezone or "Asia/Ho_Chi_Minh").strip() or "Asia/Ho_Chi_Minh"
        try:
            zone = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            return ApplyStatus.REJECTED, None, f"Múi giờ '{tz_name}' không hợp lệ."

        try:
            start_dt = datetime.fromisoformat(req.start_at.strip())
            end_dt = datetime.fromisoformat(req.end_at.strip())
        except ValueError:
            return ApplyStatus.REJECTED, None, "Định dạng ngày giờ bắt đầu hoặc kết thúc không hợp lệ."

        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=zone)
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=zone)
        if end_dt < start_dt:
            return ApplyStatus.REJECTED, None, "Thời gian kết thúc không thể sớm hơn thời gian bắt đầu."

        rem = req.relative_reminder_minutes
        if rem is not None and not (1 <= rem <= 10_080):
            return ApplyStatus.REJECTED, None, "Nhắc việc tương đối phải nằm trong khoảng 1 phút đến 7 ngày."

        new_id = str(uuid.uuid4())
        new_uid = f"slotmend-manual-{new_id[:12]}@slotmend.local"
        now = _utc_now_iso()
        start_iso = start_dt.isoformat()
        end_iso = end_dt.isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO events (
                    id, uid, summary, start_at, end_at, timezone, location, notes,
                    status, is_recurring, rrule, exdates_json, parent_uid, recurrence_id,
                    sequence, version, relative_reminder_minutes, extra_relative_reminders_json,
                    fixed_reminders_json, has_explicit_timezone, source_calendar, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED', 0, NULL, '[]', NULL, NULL,
                          0, 1, ?, '[]', '[]', 1, 'manual', ?)
                """,
                (
                    new_id,
                    new_uid,
                    summary,
                    start_iso,
                    end_iso,
                    tz_name,
                    req.location.strip(),
                    req.notes.strip(),
                    rem,
                    now,
                ),
            )
            created = self._get_event_in_tx(conn, new_id)
            assert created is not None
            after_snap = created.mutable_snapshot()
            changed = ["summary", "start_at", "end_at"]
            if req.location.strip():
                changed.append("location")
            if req.notes.strip():
                changed.append("notes")
            if rem is not None:
                changed.append("relative_reminder_minutes")
            conn.execute(
                """
                INSERT INTO revisions (
                    revision_id, event_id, proposal_id, action,
                    before_snapshot_json, after_snapshot_json, changed_fields_json,
                    created_at, undone
                ) VALUES (?, ?, NULL, 'CREATE', '{}', ?, ?, ?, 0)
                """,
                (
                    str(uuid.uuid4()),
                    new_id,
                    json.dumps(after_snap, ensure_ascii=False),
                    json.dumps(changed),
                    now,
                ),
            )
            return ApplyStatus.APPLIED, created, f"Đã tạo cuộc hẹn mới '{created.summary}'."

    def manual_update_event(
        self,
        event_id: str,
        req: EventManualUpdateRequest,
    ) -> tuple[ApplyStatus, CalendarEvent | None, str]:
        """Update an event directly (used for user edits and M3 concurrent-edit merge workflow)."""
        with self._connect() as conn:
            ev = self._get_event_in_tx(conn, event_id)
            if ev is None:
                return ApplyStatus.REJECTED, None, "Không tìm thấy cuộc hẹn cần sửa."
            if ev.is_recurring:
                return (
                    ApplyStatus.REJECTED,
                    ev,
                    "Bản 1.0 chưa hỗ trợ chỉnh sửa sự kiện lặp lại.",
                )
            if req.expected_version is not None and ev.version != req.expected_version:
                return (
                    ApplyStatus.CONFLICT_STOPPED,
                    ev,
                    "Cuộc hẹn đã thay đổi trước đó. Vui lòng tải lại trước khi lưu.",
                )

            before = ev.mutable_snapshot()
            updates: dict[str, SnapshotValue] = {}
            for field in (
                "summary",
                "start_at",
                "end_at",
                "location",
                "notes",
                "relative_reminder_minutes",
            ):
                val = getattr(req, field)
                if val is not None and val != before[field]:
                    updates[field] = val
            if req.status is not None and req.status.value != before["status"]:
                updates["status"] = req.status.value

            if not updates:
                return ApplyStatus.ALREADY_APPLIED, ev, "Không có trường nào thay đổi."

            after = dict(before)
            after.update(updates)

            # Validate chronological integrity
            if datetime.fromisoformat(str(after["end_at"])) < datetime.fromisoformat(
                str(after["start_at"])
            ):
                return (
                    ApplyStatus.REJECTED,
                    ev,
                    "Thời gian kết thúc không thể sớm hơn thời gian bắt đầu.",
                )

            new_version = ev.version + 1
            new_sequence = ev.sequence + 1
            now = _utc_now_iso()
            conn.execute(
                """
                UPDATE events SET
                    summary = ?, start_at = ?, end_at = ?, location = ?,
                    notes = ?, status = ?, relative_reminder_minutes = ?,
                    sequence = ?, version = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    after["summary"],
                    after["start_at"],
                    after["end_at"],
                    after["location"],
                    after["notes"],
                    after["status"],
                    after["relative_reminder_minutes"],
                    new_sequence,
                    new_version,
                    now,
                    event_id,
                ),
            )
            revision_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO revisions (
                    revision_id, event_id, proposal_id, action,
                    before_snapshot_json, after_snapshot_json, changed_fields_json,
                    created_at, undone
                ) VALUES (?, ?, NULL, 'MANUAL_EDIT', ?, ?, ?, ?, 0)
                """,
                (
                    revision_id,
                    event_id,
                    json.dumps(before, ensure_ascii=False),
                    json.dumps(after, ensure_ascii=False),
                    json.dumps(sorted(updates.keys())),
                    now,
                ),
            )
            updated_ev = self._get_event_in_tx(conn, event_id)
            return ApplyStatus.APPLIED, updated_ev, "Đã lưu chỉnh sửa thủ công."

    def apply_proposal(
        self,
        proposal_id: str,
        approved_fields: list[str] | None = None,
        confirm_merge: bool = False,
    ) -> ApplyProposalResult:
        """Atomically apply an approved proposal with idempotency and 3-way merge safety."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            if row is None:
                return ApplyProposalResult(
                    status=ApplyStatus.REJECTED,
                    message="Không tìm thấy đề xuất để áp dụng.",
                )
            proposal = Proposal.model_validate_json(row["payload_json"])

            if proposal.outcome not in (
                ProposalOutcome.PROPOSE_CREATE,
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
            ):
                return ApplyProposalResult(
                    status=ApplyStatus.REJECTED,
                    message="Đề xuất này không có thay đổi hợp lệ để áp dụng.",
                )

            # Brand-new event creation (idempotent via applied_fingerprints, atomically undoable)
            if proposal.outcome == ProposalOutcome.PROPOSE_CREATE:
                fp_row = conn.execute(
                    "SELECT event_id, revision_id FROM applied_fingerprints WHERE fingerprint = ?",
                    (proposal.proposal_fingerprint,),
                ).fetchone()
                if fp_row is not None:
                    existing_created = self._get_event_in_tx(conn, str(fp_row["event_id"]))
                    return ApplyProposalResult(
                        status=ApplyStatus.ALREADY_APPLIED,
                        event=existing_created,
                        revision_id=str(fp_row["revision_id"]),
                        message="Cuộc hẹn mới từ đoạn chat này đã được tạo trước đó; không tạo bản trùng.",
                    )

                change_map_create: dict[str, SnapshotValue] = {
                    fc.field: fc.after
                    for fc in proposal.field_changes
                    if fc.kind == FieldKind.CHANGE
                }
                if approved_fields is not None:
                    allowed_create = set(approved_fields)
                    # summary/start_at/end_at are mandatory to create a valid event
                    allowed_create.update({"summary", "start_at", "end_at"})
                    change_map_create = {k: v for k, v in change_map_create.items() if k in allowed_create}

                new_summary = str(change_map_create.get("summary") or proposal.target_summary or "Cuộc hẹn mới").strip()
                new_start = str(change_map_create.get("start_at") or "").strip()
                new_end = str(change_map_create.get("end_at") or "").strip()
                if not new_start or not new_end:
                    return ApplyProposalResult(
                        status=ApplyStatus.REJECTED,
                        message="Đề xuất tạo lịch mới thiếu thời gian bắt đầu hoặc kết thúc.",
                    )
                if datetime.fromisoformat(new_end) < datetime.fromisoformat(new_start):
                    return ApplyProposalResult(
                        status=ApplyStatus.REJECTED,
                        message="Thời gian kết thúc không thể sớm hơn thời gian bắt đầu.",
                    )

                new_tz = str(proposal.base_snapshot.get("timezone") or "Asia/Ho_Chi_Minh")
                new_loc = str(change_map_create.get("location") or "").strip()
                new_notes = str(change_map_create.get("notes") or "").strip()
                raw_rem_c = change_map_create.get("relative_reminder_minutes")
                new_rem_c: int | None = int(raw_rem_c) if raw_rem_c is not None and raw_rem_c != "" else None
                extra_json_c = _csv_to_extra_reminders_json(change_map_create.get("extra_relative_reminders_csv"))
                new_event_id = str(uuid.uuid4())
                new_uid = f"slotmend-{new_event_id[:12]}@slotmend.local"
                now = _utc_now_iso()

                conn.execute(
                    """
                    INSERT INTO events (
                        id, uid, summary, start_at, end_at, timezone, location, notes,
                        status, is_recurring, rrule, exdates_json, parent_uid, recurrence_id,
                        sequence, version, relative_reminder_minutes, extra_relative_reminders_json,
                        fixed_reminders_json, has_explicit_timezone, source_calendar, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED', 0, NULL, '[]', NULL, NULL,
                              0, 1, ?, ?, '[]', 1, 'chat-auto', ?)
                    """,
                    (
                        new_event_id,
                        new_uid,
                        new_summary,
                        new_start,
                        new_end,
                        new_tz,
                        new_loc,
                        new_notes,
                        new_rem_c,
                        extra_json_c,
                        now,
                    ),
                )
                created_ev = self._get_event_in_tx(conn, new_event_id)
                assert created_ev is not None
                after_snap_c = created_ev.mutable_snapshot()
                changed_create_fields = list(change_map_create.keys())
                revision_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO revisions (
                        revision_id, event_id, proposal_id, action,
                        before_snapshot_json, after_snapshot_json, changed_fields_json,
                        created_at, undone
                    ) VALUES (?, ?, ?, 'CREATE', '{}', ?, ?, ?, 0)
                    """,
                    (
                        revision_id,
                        new_event_id,
                        proposal.proposal_id,
                        json.dumps(after_snap_c, ensure_ascii=False),
                        json.dumps(changed_create_fields),
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO applied_fingerprints (fingerprint, event_id, revision_id, applied_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (proposal.proposal_fingerprint, new_event_id, revision_id, now),
                )
                return ApplyProposalResult(
                    status=ApplyStatus.APPLIED,
                    event=created_ev,
                    revision_id=revision_id,
                    message=f"Đã tạo cuộc hẹn mới '{created_ev.summary}' vào bản lịch làm việc.",
                )

            if not proposal.target_event_id:
                return ApplyProposalResult(
                    status=ApplyStatus.REJECTED,
                    message="Đề xuất chưa xác định được cuộc hẹn đích.",
                )

            current_ev = self._get_event_in_tx(conn, proposal.target_event_id)
            if current_ev is None:
                return ApplyProposalResult(
                    status=ApplyStatus.REJECTED,
                    message="Cuộc hẹn đích không còn tồn tại trong bản lịch làm việc.",
                )

            if current_ev.is_recurring and not proposal.detach_recurring_occurrence:
                return ApplyProposalResult(
                    status=ApplyStatus.REJECTED,
                    event=current_ev,
                    message="Bản 1.0 chưa hỗ trợ chỉnh sửa sự kiện lặp lại.",
                )

            # Determine approved CHANGE fields
            change_map: dict[str, SnapshotValue] = {
                fc.field: fc.after
                for fc in proposal.field_changes
                if fc.kind == FieldKind.CHANGE
            }
            if approved_fields is not None:
                selected_fields = [f for f in approved_fields if f in change_map]
            else:
                selected_fields = list(change_map.keys())

            if not selected_fields:
                return ApplyProposalResult(
                    status=ApplyStatus.REJECTED,
                    event=current_ev,
                    message="Không có trường thay đổi nào được chọn để duyệt.",
                )

            # Opt-in detached single-occurrence exception (RECURRENCE-ID): master RRULE stays untouched!
            if current_ev.is_recurring and proposal.detach_recurring_occurrence:
                occurrence_iso = current_ev.start_at
                detached_uid = f"{current_ev.uid}#rec={occurrence_iso}"
                existing_exc = conn.execute(
                    "SELECT * FROM events WHERE uid = ?", (detached_uid,)
                ).fetchone()
                if existing_exc is not None:
                    existing_ev = self._row_to_event(existing_exc)
                    return ApplyProposalResult(
                        status=ApplyStatus.ALREADY_APPLIED,
                        event=existing_ev,
                        message="Ngoại lệ đơn lẻ (RECURRENCE-ID) cho buổi này đã tồn tại; chuỗi lặp gốc vẫn giữ nguyên.",
                    )
                exc_snap = current_ev.mutable_snapshot()
                for field in selected_fields:
                    exc_snap[field] = change_map[field]
                exc_id = str(uuid.uuid4())
                now = _utc_now_iso()
                conn.execute(
                    """
                    INSERT INTO events (
                        id, uid, summary, start_at, end_at, timezone,
                        location, notes, status, is_recurring, rrule,
                        parent_uid, recurrence_id, sequence, version,
                        relative_reminder_minutes, fixed_reminders_json,
                        has_explicit_timezone, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?, 1, ?, ?, ?, ?)
                    """,
                    (
                        exc_id,
                        detached_uid,
                        exc_snap["summary"],
                        exc_snap["start_at"],
                        exc_snap["end_at"],
                        current_ev.timezone,
                        exc_snap["location"],
                        exc_snap["notes"],
                        exc_snap["status"],
                        current_ev.uid,
                        occurrence_iso,
                        current_ev.sequence + 1,
                        exc_snap["relative_reminder_minutes"],
                        json.dumps([f.model_dump() for f in current_ev.fixed_reminders]),
                        int(current_ev.has_explicit_timezone),
                        now,
                    ),
                )
                rev_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO revisions (
                        revision_id, event_id, proposal_id, action,
                        before_snapshot_json, after_snapshot_json, changed_fields_json,
                        created_at, undone
                    ) VALUES (?, ?, ?, 'DETACH_EXCEPTION', ?, ?, ?, ?, 0)
                    """,
                    (
                        rev_id,
                        exc_id,
                        proposal.proposal_id,
                        json.dumps(current_ev.mutable_snapshot(), ensure_ascii=False),
                        json.dumps(exc_snap, ensure_ascii=False),
                        json.dumps(selected_fields),
                        now,
                    ),
                )
                created_exc = self._get_event_in_tx(conn, exc_id)
                return ApplyProposalResult(
                    status=ApplyStatus.APPLIED,
                    revision_id=rev_id,
                    event=created_exc,
                    message="Đã tách ngoại lệ đơn lẻ (RECURRENCE-ID) và giữ nguyên hoàn toàn chuỗi sự kiện lặp gốc.",
                )

            # Idempotency check 1: fingerprint already applied to this event
            fp_row = conn.execute(
                "SELECT revision_id FROM applied_fingerprints WHERE fingerprint = ? AND event_id = ?",
                (proposal.proposal_fingerprint, current_ev.id),
            ).fetchone()
            if fp_row is not None and approved_fields is None:
                return ApplyProposalResult(
                    status=ApplyStatus.ALREADY_APPLIED,
                    revision_id=fp_row["revision_id"],
                    event=current_ev,
                    message="Đề xuất này đã được áp dụng trước đó; không tạo bản sửa trùng lặp.",
                )

            base_snap = dict(proposal.base_snapshot) if proposal.base_snapshot else current_ev.mutable_snapshot()
            current_snap = current_ev.mutable_snapshot()
            proposed_snap = dict(base_snap)
            for field in selected_fields:
                proposed_snap[field] = change_map[field]

            # Idempotency check 2: current event already has every requested target value
            if all(_same_snap_val(f, current_snap.get(f), proposed_snap.get(f)) for f in selected_fields):
                return ApplyProposalResult(
                    status=ApplyStatus.ALREADY_APPLIED,
                    event=current_ev,
                    message="Lịch hiện tại đã khớp hoàn toàn với đề xuất; không cần ghi lại.",
                )

            # 3-way merge comparison: base vs current vs proposed
            tracked_fields = list(dict.fromkeys([*current_snap.keys(), *base_snap.keys(), *selected_fields]))
            externally_modified = [
                f for f in tracked_fields if not _same_snap_val(f, current_snap.get(f), base_snap.get(f))
            ]
            conflicting = [
                f
                for f in selected_fields
                if f in externally_modified and not _same_snap_val(f, current_snap.get(f), proposed_snap.get(f))
            ]

            merged_snap = dict(current_snap)
            for f in selected_fields:
                if f not in conflicting:
                    merged_snap[f] = proposed_snap[f]

            merge_preview = MergePreview(
                base_snapshot=base_snap,
                current_snapshot=current_snap,
                proposed_snapshot=proposed_snap,
                merged_snapshot=merged_snap,
                externally_modified_fields=externally_modified,
                proposed_fields=selected_fields,
                conflicting_fields=conflicting,
            )

            if conflicting:
                return ApplyProposalResult(
                    status=ApplyStatus.CONFLICT_STOPPED,
                    event=current_ev,
                    merge_preview=merge_preview,
                    message=(
                        "Phát hiện chỉnh sửa xung đột trên cùng trường ("
                        + ", ".join(conflicting)
                        + "). Đã dừng để tránh ghi đè dữ liệu mới hơn."
                    ),
                )

            if externally_modified and not confirm_merge:
                return ApplyProposalResult(
                    status=ApplyStatus.MERGE_REQUIRED,
                    event=current_ev,
                    merge_preview=merge_preview,
                    message=(
                        "Bản lịch đã có thay đổi ở trường khác ("
                        + ", ".join(externally_modified)
                        + "). Vui lòng xem bản gộp và xác nhận trước khi lưu."
                    ),
                )

            # Atomic apply
            changed_fields = [
                f for f in selected_fields if current_snap.get(f) != merged_snap.get(f)
            ]
            new_version = current_ev.version + 1
            new_sequence = current_ev.sequence + 1
            now = _utc_now_iso()

            conn.execute(
                """
                UPDATE events SET
                    summary = ?, start_at = ?, end_at = ?, location = ?,
                    notes = ?, status = ?, relative_reminder_minutes = ?,
                    extra_relative_reminders_json = ?,
                    sequence = ?, version = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged_snap["summary"],
                    merged_snap["start_at"],
                    merged_snap["end_at"],
                    merged_snap["location"],
                    merged_snap["notes"],
                    merged_snap["status"],
                    merged_snap["relative_reminder_minutes"],
                    _csv_to_extra_reminders_json(merged_snap.get("extra_relative_reminders_csv")),
                    new_sequence,
                    new_version,
                    now,
                    current_ev.id,
                ),
            )

            revision_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO revisions (
                    revision_id, event_id, proposal_id, action,
                    before_snapshot_json, after_snapshot_json, changed_fields_json,
                    created_at, undone
                ) VALUES (?, ?, ?, 'APPLY_PROPOSAL', ?, ?, ?, ?, 0)
                """,
                (
                    revision_id,
                    current_ev.id,
                    proposal.proposal_id,
                    json.dumps(current_snap, ensure_ascii=False),
                    json.dumps(merged_snap, ensure_ascii=False),
                    json.dumps(changed_fields),
                    now,
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO applied_fingerprints (
                    fingerprint, event_id, revision_id, applied_at
                ) VALUES (?, ?, ?, ?)
                """,
                (proposal.proposal_fingerprint, current_ev.id, revision_id, now),
            )

            updated_ev = self._get_event_in_tx(conn, current_ev.id)
            return ApplyProposalResult(
                status=ApplyStatus.APPLIED,
                revision_id=revision_id,
                event=updated_ev,
                merge_preview=merge_preview if externally_modified else None,
                message=(
                    "Đã gộp và lưu thay đổi an toàn, giữ nguyên dữ liệu bạn vừa sửa."
                    if externally_modified
                    else "Đã lưu thay đổi vào bản lịch làm việc."
                ),
            )

    def list_revisions(self) -> list[RevisionRecord]:
        with self._connect(write=False) as conn:
            rows = conn.execute(
                "SELECT * FROM revisions ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
            return [
                RevisionRecord(
                    revision_id=r["revision_id"],
                    event_id=r["event_id"],
                    proposal_id=r["proposal_id"],
                    action=r["action"],
                    before_snapshot=json.loads(r["before_snapshot_json"]),
                    after_snapshot=json.loads(r["after_snapshot_json"]),
                    changed_fields=json.loads(r["changed_fields_json"]),
                    created_at=r["created_at"],
                    undone=bool(r["undone"]),
                )
                for r in rows
            ]

    def undo_revision(self, revision_id: str | None = None) -> UndoResult:
        """Safely undo a revision only if newer edits did not modify the reverted fields."""
        with self._connect() as conn:
            if revision_id is not None:
                row = conn.execute(
                    "SELECT * FROM revisions WHERE revision_id = ? AND undone = 0",
                    (revision_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM revisions WHERE undone = 0 AND action != 'UNDO' "
                    "ORDER BY created_at DESC, rowid DESC LIMIT 1"
                ).fetchone()

            if row is None:
                return UndoResult(
                    status=UndoStatus.NOTHING_TO_UNDO,
                    message="Không có thay đổi nào có thể hoàn tác.",
                )

            rev_id = str(row["revision_id"])
            event_id = str(row["event_id"])
            rev_action = str(row["action"] or "")
            before_snap: dict[str, SnapshotValue] = json.loads(row["before_snapshot_json"])
            after_snap: dict[str, SnapshotValue] = json.loads(row["after_snapshot_json"])
            changed_fields: list[str] = json.loads(row["changed_fields_json"])

            current_ev = self._get_event_in_tx(conn, event_id)
            if current_ev is None:
                return UndoResult(
                    status=UndoStatus.CONFLICT_STOPPED,
                    revision_id=rev_id,
                    message="Cuộc hẹn không còn tồn tại để hoàn tác.",
                )

            current_snap = current_ev.mutable_snapshot()
            conflicting = [
                f for f in changed_fields if not _same_snap_val(f, current_snap.get(f), after_snap.get(f))
            ]
            if conflicting:
                return UndoResult(
                    status=UndoStatus.CONFLICT_STOPPED,
                    revision_id=rev_id,
                    event=current_ev,
                    conflicting_fields=conflicting,
                    message=(
                        "Không thể hoàn tác vì có bản sửa mới hơn trên cùng trường ("
                        + ", ".join(conflicting)
                        + "). Đã dừng để tránh mất dữ liệu."
                    ),
                )

            if rev_action == "CREATE":
                conn.execute("DELETE FROM applied_fingerprints WHERE event_id = ?", (event_id,))
                conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
                return UndoResult(
                    status=UndoStatus.UNDONE,
                    revision_id=rev_id,
                    event=None,
                    message=f"Đã hoàn tác và gỡ cuộc hẹn vừa tạo '{current_ev.summary}'.",
                )

            restored_snap = dict(current_snap)
            for f in changed_fields:
                restored_snap[f] = before_snap.get(f)

            now = _utc_now_iso()
            conn.execute(
                """
                UPDATE events SET
                    summary = ?, start_at = ?, end_at = ?, location = ?,
                    notes = ?, status = ?, relative_reminder_minutes = ?,
                    extra_relative_reminders_json = ?,
                    sequence = ?, version = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    restored_snap["summary"],
                    restored_snap["start_at"],
                    restored_snap["end_at"],
                    restored_snap["location"],
                    restored_snap["notes"],
                    restored_snap["status"],
                    restored_snap["relative_reminder_minutes"],
                    _csv_to_extra_reminders_json(restored_snap.get("extra_relative_reminders_csv")),
                    current_ev.sequence + 1,
                    current_ev.version + 1,
                    now,
                    event_id,
                ),
            )
            conn.execute("UPDATE revisions SET undone = 1 WHERE revision_id = ?", (rev_id,))
            conn.execute("DELETE FROM applied_fingerprints WHERE revision_id = ?", (rev_id,))
            conn.execute(
                """
                INSERT INTO revisions (
                    revision_id, event_id, proposal_id, action,
                    before_snapshot_json, after_snapshot_json, changed_fields_json,
                    created_at, undone
                ) VALUES (?, ?, ?, 'UNDO', ?, ?, ?, ?, 1)
                """,
                (
                    str(uuid.uuid4()),
                    event_id,
                    row["proposal_id"],
                    json.dumps(current_snap, ensure_ascii=False),
                    json.dumps(restored_snap, ensure_ascii=False),
                    json.dumps(changed_fields),
                    now,
                ),
            )
            restored_ev = self._get_event_in_tx(conn, event_id)
            return UndoResult(
                status=UndoStatus.UNDONE,
                revision_id=rev_id,
                event=restored_ev,
                message="Đã hoàn tác thay đổi an toàn.",
            )

    def save_caldav_link(
        self,
        event_uid: str,
        calendar_url: str,
        remote_href: str,
        remote_etag: str,
        read_only: bool = True,
        provider: str = "caldav",
        remote_snapshot: dict[str, SnapshotValue] | None = None,
    ) -> None:
        snap_json = json.dumps(remote_snapshot or {}, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO caldav_links (
                    event_uid, calendar_url, remote_href, remote_etag, read_only,
                    provider, remote_snapshot_json, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_uid,
                    calendar_url,
                    remote_href,
                    remote_etag,
                    int(read_only),
                    provider,
                    snap_json,
                    _utc_now_iso(),
                ),
            )

    def get_caldav_link(self, event_uid: str) -> dict[str, object] | None:
        with self._connect(write=False) as conn:
            row = conn.execute(
                "SELECT * FROM caldav_links WHERE event_uid = ?", (event_uid,)
            ).fetchone()
            if row is None:
                return None
            return {
                "event_uid": str(row["event_uid"]),
                "calendar_url": str(row["calendar_url"]),
                "remote_href": str(row["remote_href"]),
                "remote_etag": str(row["remote_etag"]),
                "read_only": bool(row["read_only"]),
                "provider": str(row["provider"] or "caldav"),
                "remote_snapshot": json.loads(row["remote_snapshot_json"] or "{}"),
            }

    def list_caldav_links(self, provider: str | None = None) -> list[dict[str, object]]:
        with self._connect(write=False) as conn:
            if provider:
                rows = conn.execute(
                    "SELECT * FROM caldav_links WHERE provider = ? ORDER BY synced_at DESC",
                    (provider,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM caldav_links ORDER BY synced_at DESC"
                ).fetchall()
            return [
                {
                    "event_uid": str(row["event_uid"]),
                    "calendar_url": str(row["calendar_url"]),
                    "remote_href": str(row["remote_href"]),
                    "remote_etag": str(row["remote_etag"]),
                    "read_only": bool(row["read_only"]),
                    "provider": str(row["provider"] or "caldav"),
                    "remote_snapshot": json.loads(row["remote_snapshot_json"] or "{}"),
                }
                for row in rows
            ]

    def get_fired_reminder_keys(self) -> set[str]:
        with self._connect(write=False) as conn:
            rows = conn.execute("SELECT reminder_key FROM fired_reminders").fetchall()
            return {str(r["reminder_key"]) for r in rows}

    def mark_reminder_fired(self, reminder_key: str, event_id: str) -> bool:
        """Atomically record a fired reminder key; returns True if newly inserted."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO fired_reminders (reminder_key, event_id, fired_at)
                VALUES (?, ?, ?)
                """,
                (reminder_key, event_id, _utc_now_iso()),
            )
            return cur.rowcount > 0

    def get_reminder_actions(self) -> dict[str, tuple[str, str | None]]:
        with self._connect(write=False) as conn:
            rows = conn.execute(
                "SELECT reminder_key, action, snooze_until FROM reminder_actions"
            ).fetchall()
            return {
                str(r["reminder_key"]): (
                    str(r["action"]),
                    str(r["snooze_until"]) if r["snooze_until"] is not None else None,
                )
                for r in rows
            }

    def snooze_reminder(self, reminder_key: str, snooze_until_iso: str) -> None:
        """Snooze a reminder key until snooze_until_iso and clear prior fired state so it re-fires."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO reminder_actions (reminder_key, action, snooze_until, updated_at)
                VALUES (?, 'SNOOZED', ?, ?)
                """,
                (reminder_key, snooze_until_iso, _utc_now_iso()),
            )
            conn.execute("DELETE FROM fired_reminders WHERE reminder_key = ?", (reminder_key,))

    def dismiss_reminder(self, reminder_key: str) -> None:
        """Dismiss a reminder occurrence permanently (auto-rearms if event is later rescheduled)."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO reminder_actions (reminder_key, action, snooze_until, updated_at)
                VALUES (?, 'DISMISSED', NULL, ?)
                """,
                (reminder_key, _utc_now_iso()),
            )

    def export_state_snapshot(self) -> dict[str, list[dict[str, object]]]:
        """Export a complete, credential-free snapshot of local SQLite state for encrypted backup."""
        with self._connect(write=False) as conn:
            events = [dict(r) for r in conn.execute("SELECT * FROM events ORDER BY start_at ASC, uid ASC").fetchall()]
            revisions = [dict(r) for r in conn.execute("SELECT * FROM revisions ORDER BY created_at ASC, rowid ASC").fetchall()]
            fingerprints = [dict(r) for r in conn.execute("SELECT * FROM applied_fingerprints").fetchall()]
            links = [dict(r) for r in conn.execute("SELECT * FROM caldav_links").fetchall()]
            fired = [dict(r) for r in conn.execute("SELECT * FROM fired_reminders").fetchall()]
            rem_actions = [dict(r) for r in conn.execute("SELECT * FROM reminder_actions").fetchall()]
            push_audit = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM remote_push_audit ORDER BY created_at ASC, rowid ASC"
                ).fetchall()
            ]
            settings = [dict(r) for r in conn.execute("SELECT * FROM app_settings").fetchall()]
        return {
            "events": events,
            "revisions": revisions,
            "applied_fingerprints": fingerprints,
            "caldav_links": links,
            "fired_reminders": fired,
            "reminder_actions": rem_actions,
            "remote_push_audit": push_audit,
            "app_settings": settings,
        }

    def restore_state_snapshot(self, state_data: dict[str, object]) -> dict[str, int]:
        """Atomically validate and restore a full local state snapshot without risking partial corruption."""
        raw_events = state_data.get("events")
        raw_revisions = state_data.get("revisions")
        raw_fps = state_data.get("applied_fingerprints")
        raw_links = state_data.get("caldav_links")
        raw_fired = state_data.get("fired_reminders", [])
        raw_rem_actions = state_data.get("reminder_actions", [])
        raw_push_audit = state_data.get("remote_push_audit", [])
        raw_settings = state_data.get("app_settings", [])

        if (
            not isinstance(raw_events, list)
            or not isinstance(raw_revisions, list)
            or not isinstance(raw_fps, list)
            or not isinstance(raw_links, list)
            or not isinstance(raw_fired, list)
            or not isinstance(raw_rem_actions, list)
            or not isinstance(raw_push_audit, list)
        ):
            raise ValueError("Cấu trúc bảng dữ liệu trong bản sao lưu không hợp lệ.")

        # Pre-validate every event row through Pydantic BEFORE opening write transaction
        for row in raw_events:
            if not isinstance(row, dict):
                raise ValueError("Dòng sự kiện trong bản sao lưu không hợp lệ.")
            CalendarEvent(
                id=str(row["id"]),
                uid=str(row["uid"]),
                summary=str(row["summary"]),
                start_at=str(row["start_at"]),
                end_at=str(row["end_at"]),
                timezone=str(row["timezone"]),
                location=str(row.get("location", "")),
                notes=str(row.get("notes", "")),
                status=EventStatus(str(row.get("status", "CONFIRMED"))),
                is_recurring=bool(row.get("is_recurring", 0)),
                rrule=str(row["rrule"]) if row.get("rrule") is not None else None,
                exdates=[str(x) for x in json.loads(str(row.get("exdates_json", "[]") or "[]"))],
                parent_uid=str(row["parent_uid"]) if row.get("parent_uid") is not None else None,
                recurrence_id=str(row["recurrence_id"]) if row.get("recurrence_id") is not None else None,
                sequence=int(row.get("sequence", 0)),
                version=int(row.get("version", 1)),
                relative_reminder_minutes=(
                    int(row["relative_reminder_minutes"])
                    if row.get("relative_reminder_minutes") is not None
                    else None
                ),
                fixed_reminders=[
                    FixedReminder.model_validate(x)
                    for x in json.loads(str(row.get("fixed_reminders_json", "[]") or "[]"))
                ],
                has_explicit_timezone=bool(row.get("has_explicit_timezone", 1)),
            )

        now = _utc_now_iso()
        with self._connect(write=True) as conn:
            conn.execute("DELETE FROM fired_reminders")
            conn.execute("DELETE FROM reminder_actions")
            conn.execute("DELETE FROM caldav_links")
            conn.execute("DELETE FROM remote_push_audit")
            conn.execute("DELETE FROM app_settings")
            conn.execute("DELETE FROM applied_fingerprints")
            conn.execute("DELETE FROM revisions")
            conn.execute("DELETE FROM proposals")
            conn.execute("DELETE FROM events")

            for ev in raw_events:
                conn.execute(
                    """
                    INSERT INTO events (
                        id, uid, summary, start_at, end_at, timezone,
                        location, notes, status, is_recurring, rrule, exdates_json,
                        parent_uid, recurrence_id, sequence, version,
                        relative_reminder_minutes, extra_relative_reminders_json, fixed_reminders_json,
                        has_explicit_timezone, source_calendar, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(ev["id"]),
                        str(ev["uid"]),
                        str(ev["summary"]),
                        str(ev["start_at"]),
                        str(ev["end_at"]),
                        str(ev["timezone"]),
                        str(ev.get("location", "")),
                        str(ev.get("notes", "")),
                        str(ev.get("status", "CONFIRMED")),
                        int(bool(ev.get("is_recurring", 0))),
                        ev.get("rrule"),
                        str(ev.get("exdates_json", "[]") or "[]"),
                        ev.get("parent_uid"),
                        ev.get("recurrence_id"),
                        int(ev.get("sequence", 0)),
                        int(ev.get("version", 1)),
                        ev.get("relative_reminder_minutes"),
                        str(ev.get("extra_relative_reminders_json", "[]") or "[]"),
                        str(ev.get("fixed_reminders_json", "[]") or "[]"),
                        int(bool(ev.get("has_explicit_timezone", 1))),
                        str(ev.get("source_calendar", "default") or "default"),
                        str(ev.get("updated_at") or now),
                    ),
                )

            for rev in raw_revisions:
                conn.execute(
                    """
                    INSERT INTO revisions (
                        revision_id, event_id, proposal_id, action,
                        before_snapshot_json, after_snapshot_json, changed_fields_json,
                        created_at, undone
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(rev["revision_id"]),
                        str(rev["event_id"]),
                        rev.get("proposal_id"),
                        str(rev["action"]),
                        str(rev["before_snapshot_json"]),
                        str(rev["after_snapshot_json"]),
                        str(rev["changed_fields_json"]),
                        str(rev.get("created_at") or now),
                        int(bool(rev.get("undone", 0))),
                    ),
                )

            for fp in raw_fps:
                conn.execute(
                    """
                    INSERT INTO applied_fingerprints (fingerprint, event_id, revision_id, applied_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        str(fp["fingerprint"]),
                        str(fp["event_id"]),
                        str(fp["revision_id"]),
                        str(fp.get("applied_at") or now),
                    ),
                )

            for lk in raw_links:
                conn.execute(
                    """
                    INSERT INTO caldav_links (
                        event_uid, calendar_url, remote_href, remote_etag,
                        read_only, provider, remote_snapshot_json, synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(lk["event_uid"]),
                        str(lk["calendar_url"]),
                        str(lk["remote_href"]),
                        str(lk.get("remote_etag", "")),
                        int(bool(lk.get("read_only", 1))),
                        str(lk.get("provider", "caldav")),
                        str(lk.get("remote_snapshot_json", "{}") or "{}"),
                        str(lk.get("synced_at") or now),
                    ),
                )

            for fr in raw_fired:
                conn.execute(
                    """
                    INSERT INTO fired_reminders (reminder_key, event_id, fired_at)
                    VALUES (?, ?, ?)
                    """,
                    (
                        str(fr["reminder_key"]),
                        str(fr["event_id"]),
                        str(fr.get("fired_at") or now),
                    ),
                )

            for ra in raw_rem_actions:
                conn.execute(
                    """
                    INSERT INTO reminder_actions (reminder_key, action, snooze_until, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        str(ra["reminder_key"]),
                        str(ra["action"]),
                        str(ra["snooze_until"]) if ra.get("snooze_until") is not None else None,
                        str(ra.get("updated_at") or now),
                    ),
                )

            for pa in raw_push_audit:
                conn.execute(
                    """
                    INSERT INTO remote_push_audit (
                        push_id, batch_id, event_id, event_uid, provider, remote_href,
                        before_etag, after_etag, before_snapshot_json, after_snapshot_json,
                        status, rolled_back, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(pa["push_id"]),
                        str(pa["batch_id"]) if pa.get("batch_id") is not None else None,
                        str(pa["event_id"]),
                        str(pa["event_uid"]),
                        str(pa["provider"]),
                        str(pa["remote_href"]),
                        str(pa.get("before_etag", "")),
                        str(pa.get("after_etag", "")),
                        str(pa.get("before_snapshot_json", "{}") or "{}"),
                        str(pa.get("after_snapshot_json", "{}") or "{}"),
                        str(pa.get("status", "APPLIED")),
                        int(bool(pa.get("rolled_back", 0))),
                        str(pa.get("created_at") or now),
                    ),
                )

            if isinstance(raw_settings, list):
                for st_row in raw_settings:
                    if not isinstance(st_row, dict) or not st_row.get("key"):
                        continue
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO app_settings (key, value_json, updated_at)
                        VALUES (?, ?, ?)
                        """,
                        (
                            str(st_row["key"]),
                            str(st_row.get("value_json") or "{}"),
                            str(st_row.get("updated_at") or now),
                        ),
                    )

        return {
            "events_restored": len(raw_events),
            "revisions_restored": len(raw_revisions),
            "links_restored": len(raw_links),
            "fired_reminders_restored": len(raw_fired),
        }

    def record_remote_push(
        self,
        *,
        event_id: str,
        event_uid: str,
        provider: str,
        remote_href: str,
        before_etag: str,
        after_etag: str,
        before_snapshot: dict[str, SnapshotValue],
        after_snapshot: dict[str, SnapshotValue],
        status: str = "APPLIED",
        batch_id: str | None = None,
    ) -> RemotePushAuditRecord:
        push_id = str(uuid.uuid4())
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO remote_push_audit (
                    push_id, batch_id, event_id, event_uid, provider, remote_href,
                    before_etag, after_etag, before_snapshot_json, after_snapshot_json,
                    status, rolled_back, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    push_id,
                    batch_id,
                    event_id,
                    event_uid,
                    provider,
                    remote_href,
                    before_etag,
                    after_etag,
                    json.dumps(before_snapshot, ensure_ascii=False),
                    json.dumps(after_snapshot, ensure_ascii=False),
                    status,
                    now,
                ),
            )
        return RemotePushAuditRecord(
            push_id=push_id,
            batch_id=batch_id,
            event_id=event_id,
            event_uid=event_uid,
            provider=provider,
            remote_href=remote_href,
            before_etag=before_etag,
            after_etag=after_etag,
            before_snapshot=before_snapshot,
            after_snapshot=after_snapshot,
            status=status,
            rolled_back=False,
            created_at=now,
        )

    def _row_to_push_audit(self, row: sqlite3.Row) -> RemotePushAuditRecord:
        return RemotePushAuditRecord(
            push_id=str(row["push_id"]),
            batch_id=str(row["batch_id"]) if row["batch_id"] is not None else None,
            event_id=str(row["event_id"]),
            event_uid=str(row["event_uid"]),
            provider=str(row["provider"]),
            remote_href=str(row["remote_href"]),
            before_etag=str(row["before_etag"]),
            after_etag=str(row["after_etag"]),
            before_snapshot=json.loads(str(row["before_snapshot_json"]) or "{}"),
            after_snapshot=json.loads(str(row["after_snapshot_json"]) or "{}"),
            status=str(row["status"]),
            rolled_back=bool(row["rolled_back"]),
            created_at=str(row["created_at"]),
        )

    def list_remote_push_audit(
        self,
        limit: int = 50,
        *,
        provider: str | None = None,
        batch_id: str | None = None,
    ) -> list[RemotePushAuditRecord]:
        clauses: list[str] = []
        params: list[object] = []
        if provider:
            clauses.append("provider = ?")
            params.append(provider)
        if batch_id:
            clauses.append("batch_id = ?")
            params.append(batch_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(limit, 200)))
        with self._connect(write=False) as conn:
            rows = conn.execute(
                f"SELECT * FROM remote_push_audit {where_sql} ORDER BY created_at DESC, rowid DESC LIMIT ?",
                tuple(params),
            ).fetchall()
            return [self._row_to_push_audit(r) for r in rows]

    def list_remote_push_audit_by_batch(self, batch_id: str) -> list[RemotePushAuditRecord]:
        with self._connect(write=False) as conn:
            rows = conn.execute(
                "SELECT * FROM remote_push_audit WHERE batch_id = ? ORDER BY created_at DESC, rowid DESC",
                (batch_id,),
            ).fetchall()
            return [self._row_to_push_audit(r) for r in rows]

    def get_remote_push_record(self, push_id: str) -> RemotePushAuditRecord | None:
        with self._connect(write=False) as conn:
            row = conn.execute(
                "SELECT * FROM remote_push_audit WHERE push_id = ?", (push_id,)
            ).fetchone()
            return self._row_to_push_audit(row) if row is not None else None

    def mark_remote_push_rolled_back(
        self,
        push_id: str,
        event_id: str,
        restored_snapshot: dict[str, SnapshotValue],
    ) -> CalendarEvent | None:
        """Mark audit entry rolled back and revert local event fields atomically."""
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE remote_push_audit SET rolled_back = 1 WHERE push_id = ?",
                (push_id,),
            )
            ev = self._get_event_in_tx(conn, event_id)
            if ev is None:
                return None
            raw_rem = restored_snapshot.get("relative_reminder_minutes")
            restored_rem: int | None = None
            if raw_rem is not None and raw_rem != "":
                try:
                    rv = int(raw_rem)
                    if rv > 0:
                        restored_rem = rv
                except (TypeError, ValueError):
                    restored_rem = None
            raw_extra = restored_snapshot.get("extra_relative_reminders_csv")
            restored_extras_json = _csv_to_extra_reminders_json(raw_extra)
            restored_extras = [int(x) for x in json.loads(restored_extras_json)]
            updated = ev.model_copy(
                update={
                    "summary": str(restored_snapshot.get("summary") or ev.summary),
                    "start_at": str(restored_snapshot.get("start_at") or ev.start_at),
                    "end_at": str(restored_snapshot.get("end_at") or ev.end_at),
                    "location": str(restored_snapshot.get("location") or ""),
                    "notes": str(restored_snapshot.get("notes") or ""),
                    "status": EventStatus(str(restored_snapshot.get("status") or ev.status.value)),
                    "relative_reminder_minutes": restored_rem,
                    "extra_relative_reminders": restored_extras,
                    "version": ev.version + 1,
                    "sequence": ev.sequence + 1,
                }
            )
            conn.execute(
                """
                UPDATE events
                SET summary = ?, start_at = ?, end_at = ?, location = ?, notes = ?,
                    status = ?, relative_reminder_minutes = ?, extra_relative_reminders_json = ?,
                    version = ?, sequence = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    updated.summary,
                    updated.start_at,
                    updated.end_at,
                    updated.location,
                    updated.notes,
                    updated.status.value,
                    updated.relative_reminder_minutes,
                    restored_extras_json,
                    updated.version,
                    updated.sequence,
                    now,
                    updated.id,
                ),
            )
            return updated

    def get_setting(self, key: str) -> dict[str, object] | None:
        with self._connect(write=False) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        try:
            val = json.loads(str(row["value_json"]))
            return val if isinstance(val, dict) else None
        except Exception:
            return None

    def set_setting(self, key: str, value: dict[str, object]) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (key, json.dumps(value, ensure_ascii=False), now),
            )

    def wipe_all(self) -> None:
        """Delete all locally stored calendar data, proposals, links, settings, and history."""
        with self._connect() as conn:
            conn.execute("DELETE FROM app_settings")
            conn.execute("DELETE FROM remote_push_audit")
            conn.execute("DELETE FROM fired_reminders")
            conn.execute("DELETE FROM reminder_actions")
            conn.execute("DELETE FROM caldav_links")
            conn.execute("DELETE FROM applied_fingerprints")
            conn.execute("DELETE FROM revisions")
            conn.execute("DELETE FROM proposals")
            conn.execute("DELETE FROM events")
