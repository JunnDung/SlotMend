"""Locked v1.0 data contracts shared across Calendar Core, Detection, API, and UI."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EventStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class ImportIssueKind(StrEnum):
    UNSUPPORTED = "UNSUPPORTED"
    MALFORMED = "MALFORMED"


class FieldKind(StrEnum):
    CHANGE = "CHANGE"
    KEEP = "KEEP"
    ASK = "ASK"


class ProposalOutcome(StrEnum):
    PROPOSE_CREATE = "PROPOSE_CREATE"
    PROPOSE_UPDATE = "PROPOSE_UPDATE"
    PROPOSE_CANCEL = "PROPOSE_CANCEL"
    NO_CHANGE = "NO_CHANGE"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"


class EngineMode(StrEnum):
    RULES = "rules"
    OLLAMA = "ollama"
    RULES_FALLBACK = "rules_fallback"
    ITIP = "itip"


class ApplyStatus(StrEnum):
    APPLIED = "APPLIED"
    ALREADY_APPLIED = "ALREADY_APPLIED"
    MERGE_REQUIRED = "MERGE_REQUIRED"
    CONFLICT_STOPPED = "CONFLICT_STOPPED"
    REJECTED = "REJECTED"
    DRY_RUN = "DRY_RUN"


class UndoStatus(StrEnum):
    UNDONE = "UNDONE"
    CONFLICT_STOPPED = "CONFLICT_STOPPED"
    NOTHING_TO_UNDO = "NOTHING_TO_UNDO"


SnapshotValue = str | int | None


class FixedReminder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trigger: str
    description: str = ""
    action: str = "DISPLAY"


class CalendarEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    uid: str
    summary: str
    start_at: str
    end_at: str
    timezone: str
    location: str = ""
    notes: str = ""
    status: EventStatus = EventStatus.CONFIRMED
    is_recurring: bool = False
    rrule: str | None = None
    exdates: list[str] = Field(default_factory=list)
    parent_uid: str | None = None
    recurrence_id: str | None = None
    sequence: int = 0
    version: int = 1
    relative_reminder_minutes: int | None = None
    extra_relative_reminders: list[int] = Field(default_factory=list)
    fixed_reminders: list[FixedReminder] = Field(default_factory=list)
    has_explicit_timezone: bool = True
    source_calendar: str = "default"

    def all_relative_reminders(self) -> list[int]:
        """Return unique positive relative reminder lead times (minutes), sorted descending."""
        vals: set[int] = set()
        if self.relative_reminder_minutes is not None and self.relative_reminder_minutes > 0:
            vals.add(int(self.relative_reminder_minutes))
        for m in self.extra_relative_reminders:
            if int(m) > 0:
                vals.add(int(m))
        return sorted(vals, reverse=True)

    def mutable_snapshot(self) -> dict[str, SnapshotValue]:
        """Return fields tracked for 3-way merge and safe undo."""
        snap: dict[str, SnapshotValue] = {
            "summary": self.summary,
            "start_at": self.start_at,
            "end_at": self.end_at,
            "location": self.location,
            "notes": self.notes,
            "status": self.status.value,
            "relative_reminder_minutes": self.relative_reminder_minutes,
        }
        if self.extra_relative_reminders:
            extra_csv = ",".join(
                str(m) for m in sorted({int(x) for x in self.extra_relative_reminders if int(x) > 0}, reverse=True)
            )
            if extra_csv:
                snap["extra_relative_reminders_csv"] = extra_csv
        return snap


class ImportIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uid: str | None = None
    summary: str | None = None
    kind: ImportIssueKind
    code: str
    message: str


class CalendarConflictPair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_a_id: str
    event_a_uid: str
    event_a_summary: str
    event_a_calendar: str = "default"
    event_b_id: str
    event_b_uid: str
    event_b_summary: str
    event_b_calendar: str = "default"
    is_cross_calendar: bool = False
    overlap_start: str
    overlap_end: str
    overlap_minutes: int
    message: str


class CalendarStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_events: int = 0
    active_events: int = 0
    cancelled_events: int = 0
    recurring_events: int = 0
    detached_exceptions: int = 0
    events_with_reminders: int = 0
    floating_timezone_events: int = 0
    total_scheduled_hours: float = 0.0
    busiest_weekday: str = ""
    events_by_weekday: dict[str, int] = Field(default_factory=dict)
    timezones_used: list[str] = Field(default_factory=list)
    calendars_count: dict[str, int] = Field(default_factory=dict)
    conflict_count: int = 0
    cross_calendar_conflict_count: int = 0
    conflict_pairs: list[CalendarConflictPair] = Field(default_factory=list)
    active_revisions_count: int = 0
    total_revisions_count: int = 0


class ImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    imported_count: int = 0
    updated_count: int = 0
    unchanged_count: int = 0
    unsupported_count: int = 0
    malformed_count: int = 0
    events: list[CalendarEvent] = Field(default_factory=list)
    issues: list[ImportIssue] = Field(default_factory=list)
    import_conflicts: list[CalendarConflictPair] = Field(default_factory=list)


class ChatEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_index: int
    speaker: str | None = None
    quote: str


class FieldChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    kind: FieldKind
    before: SnapshotValue = None
    after: SnapshotValue = None
    display_before: str = ""
    display_after: str = ""
    evidence: list[ChatEvidence] = Field(default_factory=list)
    reason: str = ""


class ScheduleConflict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conflicting_event_id: str
    conflicting_event_uid: str
    conflicting_summary: str
    conflicting_start_at: str
    conflicting_end_at: str
    message: str


class FreeSlotSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_at: str
    end_at: str
    display_label: str
    delta_minutes: int
    same_day: bool = True
    reason: str = ""


class FreeSlotsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    desired_start_at: str
    duration_minutes: int = Field(default=60, ge=5, le=720)
    timezone: str = "Asia/Ho_Chi_Minh"
    exclude_event_id: str | None = None
    max_suggestions: int = Field(default=3, ge=1, le=8)
    search_days: int = Field(default=3, ge=0, le=14)
    work_start_hour: int = Field(default=7, ge=0, le=23)
    work_end_hour: int = Field(default=22, ge=1, le=24)
    buffer_minutes: int = Field(default=0, ge=0, le=120)


class FreeSlotsResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    desired_start_at: str
    duration_minutes: int
    timezone: str
    suggestions: list[FreeSlotSuggestion] = Field(default_factory=list)
    reply_draft_vi: str = ""


class CandidateEventSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    uid: str
    summary: str
    start_at: str
    location: str = ""
    score: float
    is_recurring: bool = False


class AnalyzeChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_text: str = Field(min_length=1)
    reference_date: str | None = None
    timezone: str | None = None
    engine_mode: Literal["rules", "ollama"] = "rules"
    target_event_id: str | None = None
    detach_recurring_occurrence: bool = False
    allow_create_new: bool = False


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: str
    proposal_fingerprint: str
    outcome: ProposalOutcome
    engine_mode: EngineMode = EngineMode.RULES
    target_event_id: str | None = None
    target_event_uid: str | None = None
    target_summary: str | None = None
    detach_recurring_occurrence: bool = False
    base_version: int | None = None
    base_snapshot: dict[str, SnapshotValue] = Field(default_factory=dict)
    field_changes: list[FieldChange] = Field(default_factory=list)
    clarification_question: str | None = None
    clarification_reasons: list[str] = Field(default_factory=list)
    conflicts: list[ScheduleConflict] = Field(default_factory=list)
    alternative_slots: list[FreeSlotSuggestion] = Field(default_factory=list)
    suggested_reply_vi: str | None = None
    candidates: list[CandidateEventSummary] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MultiEventAnalysisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_multi_event: bool = False
    event_count: int = 0
    proposals: list[Proposal] = Field(default_factory=list)
    message: str = ""


class ApplyProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: str
    approved_fields: list[str] | None = None
    confirm_merge: bool = False


class MergePreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_snapshot: dict[str, SnapshotValue]
    current_snapshot: dict[str, SnapshotValue]
    proposed_snapshot: dict[str, SnapshotValue]
    merged_snapshot: dict[str, SnapshotValue]
    externally_modified_fields: list[str] = Field(default_factory=list)
    proposed_fields: list[str] = Field(default_factory=list)
    conflicting_fields: list[str] = Field(default_factory=list)


class ApplyProposalResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ApplyStatus
    revision_id: str | None = None
    event: CalendarEvent | None = None
    merge_preview: MergePreview | None = None
    message: str = ""


class UndoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision_id: str | None = None


class UndoResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: UndoStatus
    revision_id: str | None = None
    event: CalendarEvent | None = None
    conflicting_fields: list[str] = Field(default_factory=list)
    message: str = ""


class EventManualCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=200)
    start_at: str
    end_at: str
    timezone: str = "Asia/Ho_Chi_Minh"
    location: str = ""
    notes: str = ""
    relative_reminder_minutes: int | None = None


class EventManualUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int | None = None
    summary: str | None = None
    start_at: str | None = None
    end_at: str | None = None
    location: str | None = None
    notes: str | None = None
    status: EventStatus | None = None
    relative_reminder_minutes: int | None = None


class RevisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision_id: str
    event_id: str
    proposal_id: str | None = None
    action: str
    before_snapshot: dict[str, SnapshotValue]
    after_snapshot: dict[str, SnapshotValue]
    changed_fields: list[str]
    created_at: str
    undone: bool = False


class ExportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ics_content: str
    filename: str
    event_count: int
    warning: str


class ItipExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    method: Literal["AUTO", "REQUEST", "CANCEL", "PUBLISH"] = "AUTO"
    organizer_email: str | None = None
    attendee_emails: list[str] = Field(default_factory=list)
    comment: str | None = None


class ItipExportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    method: Literal["REQUEST", "CANCEL", "PUBLISH"]
    uid: str
    sequence: int
    is_detached_exception: bool = False
    ics_content: str
    warning: str


class ItipInspectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ics_content: str = Field(min_length=1)
    default_timezone: str = "Asia/Ho_Chi_Minh"


class MultiFormatExportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["ics", "csv", "json", "vcf"]
    content: str
    filename: str
    media_type: str
    item_count: int
    warning: str


class VCardContact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uid: str = ""
    full_name: str
    organization: str = ""
    phone: str = ""
    email: str = ""
    address: str = ""
    note: str = ""


class VCardParseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contacts: list[VCardContact] = Field(default_factory=list)
    issues: list[ImportIssue] = Field(default_factory=list)
    imported_count: int = 0
    malformed_count: int = 0


class VCardExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contacts: list[VCardContact] = Field(default_factory=list)


class OcrExtractResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    chat_text: str = ""
    model: str = ""
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class CalDavPullRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calendar_url: str = Field(min_length=8)
    username: str | None = None
    password: str | None = None
    default_timezone: str = "Asia/Ho_Chi_Minh"


class CalDavPullResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    import_result: ImportResult
    linked_count: int = 0
    read_only_feed: bool = False
    message: str = ""


class CalDavPushRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    allow_write: bool = False
    username: str | None = None
    password: str | None = None


class CalDavPushResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ApplyStatus
    event_id: str
    new_etag: str | None = None
    push_id: str | None = None
    dry_run: bool = False
    pushed_fields: list[str] = Field(default_factory=list)
    message: str = ""


class RemotePullRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["caldav", "google_calendar", "microsoft_graph"] = "caldav"
    endpoint_url: str = Field(min_length=8)
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False
    default_timezone: str = "Asia/Ho_Chi_Minh"


class RemotePushPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str


class RemoteDiffField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    remote_before: SnapshotValue = None
    local_after: SnapshotValue = None


class RemotePushPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    provider: str
    etag: str
    read_only: bool
    is_recurring: bool
    changed_fields: list[RemoteDiffField] = Field(default_factory=list)
    can_push: bool = False
    message: str = ""


class RemotePushRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    allow_write: bool = False
    confirm_push: bool = False
    dry_run: bool = False
    approved_fields: list[str] | None = None
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False


class RemotePushAuditRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    push_id: str
    batch_id: str | None = None
    event_id: str
    event_uid: str
    provider: str
    remote_href: str
    before_etag: str
    after_etag: str
    before_snapshot: dict[str, SnapshotValue]
    after_snapshot: dict[str, SnapshotValue]
    status: str
    rolled_back: bool = False
    created_at: str


class RemoteRollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    push_id: str
    allow_write: bool = False
    confirm_rollback: bool = False
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False


class RemoteRollbackResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ApplyStatus
    push_id: str
    event_id: str
    new_etag: str | None = None
    message: str = ""


class RemoteQueuePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str | None = None


class RemoteQueuePreviewResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_linked: int = 0
    pending_count: int = 0
    items: list[RemotePushPreview] = Field(default_factory=list)


class RemoteQueuePushItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    approved_fields: list[str] | None = None


class RemoteQueuePushRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RemoteQueuePushItem] = Field(default_factory=list)
    allow_write: bool = False
    confirm_push: bool = False
    dry_run: bool = False
    stop_on_conflict: bool = False
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False


class RemoteQueuePushResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str
    dry_run: bool = False
    applied_count: int = 0
    dry_run_count: int = 0
    conflict_count: int = 0
    rejected_count: int = 0
    results: list[CalDavPushResult] = Field(default_factory=list)


class RemoteQueueRollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str
    allow_write: bool = False
    confirm_rollback: bool = False
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False


class RemoteQueueRollbackResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str
    rolled_back_count: int = 0
    conflict_count: int = 0
    rejected_count: int = 0
    results: list[RemoteRollbackResult] = Field(default_factory=list)


class RemoteReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    resolution: Literal["preview", "merge_and_push", "accept_remote"] = "preview"
    approved_fields: list[str] | None = None
    expected_live_etag: str | None = None
    allow_write: bool = False
    confirm_merge: bool = False
    dry_run: bool = False
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False


class RemoteReconcileResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "UP_TO_DATE",
        "FAST_FORWARD_PUSH",
        "SAFE_MERGE_AVAILABLE",
        "CONFLICT_STOPPED",
        "REMOTE_DELETED",
        "MERGED_AND_PUSHED",
        "DRY_RUN",
        "ACCEPTED_REMOTE_PROPOSAL",
        "REJECTED",
    ]
    provider: str = ""
    event_id: str
    base_etag: str = ""
    live_remote_etag: str = ""
    etag_drifted: bool = False
    remote_changed_fields: list[str] = Field(default_factory=list)
    local_changed_fields: list[str] = Field(default_factory=list)
    conflicting_fields: list[str] = Field(default_factory=list)
    base_snapshot: dict[str, SnapshotValue] = Field(default_factory=dict)
    live_remote_snapshot: dict[str, SnapshotValue] = Field(default_factory=dict)
    local_snapshot: dict[str, SnapshotValue] = Field(default_factory=dict)
    merged_snapshot: dict[str, SnapshotValue] = Field(default_factory=dict)
    proposal_id: str | None = None
    proposal: Proposal | None = None
    push_id: str | None = None
    new_etag: str | None = None
    message: str = ""


class RemoteQueueReconcilePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str | None = None
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False


class RemoteQueueReconcilePreviewResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_linked: int = 0
    checked_count: int = 0
    fast_forward_count: int = 0
    safe_merge_count: int = 0
    conflict_count: int = 0
    remote_deleted_count: int = 0
    up_to_date_count: int = 0
    items: list[RemoteReconcileResult] = Field(default_factory=list)


class RemoteQueueReconcilePushItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    approved_fields: list[str] | None = None
    expected_live_etag: str | None = None
    allow_safe_merge: bool = False


class RemoteQueueReconcilePushRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RemoteQueueReconcilePushItem] = Field(default_factory=list)
    allow_write: bool = False
    confirm_merge: bool = False
    dry_run: bool = False
    stop_on_conflict: bool = False
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    token_file: str | None = None
    allow_insecure_http: bool = False


class RemoteQueueReconcilePushResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str
    dry_run: bool = False
    pushed_count: int = 0
    dry_run_count: int = 0
    conflict_count: int = 0
    remote_deleted_count: int = 0
    rejected_count: int = 0
    results: list[RemoteReconcileResult] = Field(default_factory=list)


class ScheduledReminder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reminder_key: str
    event_id: str
    event_uid: str
    summary: str
    location: str = ""
    event_start_at: str
    fire_at: str
    offset_minutes: int
    kind: Literal["RELATIVE", "FIXED"] = "RELATIVE"
    seconds_until_fire: int
    already_fired: bool = False
    snoozed_until: str | None = None


class ReminderSnoozeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reminder_key: str = Field(min_length=1)
    snooze_minutes: int = Field(default=15, ge=5, le=240)
    now_iso: str | None = None


class ReminderDismissRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reminder_key: str = Field(min_length=1)


class ReminderActionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reminder_key: str
    action: Literal["SNOOZED", "DISMISSED"]
    snoozed_until: str | None = None
    message: str = ""


class CheckRemindersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    now_iso: str | None = None
    lookback_minutes: int = 5
    dispatch_system_notification: bool = False


class CheckRemindersResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_at: str
    due_reminders: list[ScheduledReminder] = Field(default_factory=list)
    dispatched_count: int = 0
    suppressed_duplicate_count: int = 0


class BackupExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passphrase: str


class BackupRestoreResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events_restored: int = 0
    revisions_restored: int = 0
    links_restored: int = 0
    fired_reminders_restored: int = 0
    message: str = ""


class StorageIntegrityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    healthy: bool
    schema_version: int = 0
    integrity_messages: list[str] = Field(default_factory=list)
    foreign_key_violations: int = 0
    journal_mode: str = ""
    event_count: int = 0
    revision_count: int = 0
    db_size_bytes: int = 0


class StorageRecoveryResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovered: bool
    quarantined_filename: str = ""
    events_restored: int = 0
    revisions_restored: int = 0
    links_restored: int = 0
    fired_reminders_restored: int = 0
    integrity_healthy: bool = False
    message: str = ""


class ChatWatcherConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    watch_clipboard: bool = True
    watch_clipboard_images: bool = True
    watch_file_path: str | None = None
    auto_create_new: bool = True
    auto_apply: bool = False
    auto_apply_cancel: bool = False
    notify_on_auto_action: bool = False
    reference_date: str | None = None
    timezone: str = "Asia/Ho_Chi_Minh"
    poll_interval_seconds: float = Field(default=1.5, ge=0.5, le=30.0)


class ChatWatchActivityItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_id: str
    detected_at: str
    source: Literal["clipboard", "clipboard_image", "file", "image", "manual_stream"]
    preview: str
    outcome: str
    action_taken: Literal[
        "AUTO_CREATED",
        "AUTO_UPDATED",
        "AUTO_CANCELLED",
        "NEEDS_REVIEW",
        "SKIPPED_NO_CHANGE",
        "ALREADY_APPLIED",
    ]
    proposal_id: str | None = None
    event_id: str | None = None
    revision_id: str | None = None
    target_summary: str | None = None
    message: str
    undone: bool = False


class ChatWatcherStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    running: bool
    config: ChatWatcherConfig
    items_processed: int = 0
    auto_applied_count: int = 0
    pending_review_count: int = 0
    last_checked_at: str | None = None
    last_error: str | None = None
    activity_seq: int = 0
    recent_activities: list[ChatWatchActivityItem] = Field(default_factory=list)


class ChatIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_text: str = Field(min_length=1)
    source: Literal["clipboard", "clipboard_image", "file", "image", "manual_stream"] = "manual_stream"
    reference_date: str | None = None
    timezone: str | None = None
    engine_mode: Literal["rules", "ollama"] = "rules"
    allow_create_new: bool = True
    auto_apply: bool = False
    auto_apply_cancel: bool = False


class ChatIngestResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_multi_event: bool = False
    auto_applied_count: int = 0
    pending_review_count: int = 0
    proposals: list[Proposal] = Field(default_factory=list)
    activities: list[ChatWatchActivityItem] = Field(default_factory=list)
    message: str = ""


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    version: str
    local_only: bool = True
    ollama_available: bool = False
    ocr_available: bool = False
    default_engine: EngineMode = EngineMode.RULES
