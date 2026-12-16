"""FastAPI application for SlotMend with strict privacy-safe logging."""

from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from slotmend import __version__
from slotmend.calendar_core.analytics import (
    compute_calendar_stats,
    detect_calendar_conflicts,
    filter_events,
)
from slotmend.calendar_core.backup import (
    BackupAuthError,
    BackupError,
    BackupFormatError,
    decrypt_backup_payload,
    encrypt_backup_payload,
)
from slotmend.calendar_core.durability import (
    check_sqlite_file_integrity,
    recover_db_from_encrypted_backup,
)
from slotmend.calendar_core.formats import (
    export_calendar_copy_by_format,
    export_vcard_copy,
    parse_calendar_file_bytes,
    parse_vcard_bytes,
)
from slotmend.calendar_core.free_slots import find_alternative_free_slots
from slotmend.calendar_core.ics_codec import export_ics_copy, parse_ics_bytes
from slotmend.calendar_core.itip import build_itip_message, inspect_itip_to_proposal
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import (
    AnalyzeChatRequest,
    ApplyProposalRequest,
    ApplyProposalResult,
    ApplyStatus,
    BackupExportRequest,
    BackupRestoreResult,
    CalDavPullRequest,
    CalDavPullResult,
    CalDavPushRequest,
    CalDavPushResult,
    CalendarEvent,
    CalendarStats,
    ChatIngestRequest,
    ChatIngestResult,
    ChatWatcherConfig,
    ChatWatcherStatus,
    CheckRemindersRequest,
    CheckRemindersResult,
    EngineMode,
    EventManualCreateRequest,
    EventManualUpdateRequest,
    EventStatus,
    ExportResult,
    FieldKind,
    FreeSlotsRequest,
    FreeSlotsResult,
    HealthResponse,
    ImportResult,
    ItipExportRequest,
    ItipExportResult,
    ItipInspectRequest,
    MultiEventAnalysisResult,
    MultiFormatExportResult,
    OcrExtractResult,
    Proposal,
    ReminderActionResult,
    ReminderDismissRequest,
    ReminderSnoozeRequest,
    RemoteDiffField,
    RemotePullRequest,
    RemotePushAuditRecord,
    RemotePushPreview,
    RemotePushPreviewRequest,
    RemotePushRequest,
    RemoteQueuePreviewRequest,
    RemoteQueuePreviewResult,
    RemoteQueuePushRequest,
    RemoteQueuePushResult,
    RemoteQueueReconcilePreviewRequest,
    RemoteQueueReconcilePreviewResult,
    RemoteQueueReconcilePushRequest,
    RemoteQueueReconcilePushResult,
    RemoteQueueRollbackRequest,
    RemoteQueueRollbackResult,
    RemoteReconcileRequest,
    RemoteReconcileResult,
    RemoteRollbackRequest,
    RemoteRollbackResult,
    RevisionRecord,
    ScheduledReminder,
    SnapshotValue,
    StorageIntegrityReport,
    StorageRecoveryResult,
    UndoRequest,
    UndoResult,
    VCardExportRequest,
    VCardParseResult,
)
from slotmend.demo_data import DEMO_CHAT_PRESETS, load_demo_ics_bytes
from slotmend.detection.llm_provider import is_ollama_available
from slotmend.detection.multi_event import analyze_multi_event_chat
from slotmend.detection.pipeline import analyze_chat_against_calendar
from slotmend.integrations.caldav_client import pull_caldav_calendar, push_event_to_caldav
from slotmend.integrations.providers import (
    REMOTE_SYNC_FIELDS,
    _parse_extra_reminders_csv,
    _parse_reminder_minutes,
    _same_sync_value,
    build_accept_remote_proposal,
    build_selective_outbound_event,
    compute_3way_remote_reconcile,
    compute_outbound_diff,
    fetch_live_remote_event,
    pull_remote_calendar,
    push_remote_event,
    resolve_local_token_file,
)
from slotmend.ocr.vision_ocr import (
    extract_chat_from_image,
    extract_chat_from_images,
    is_vision_ocr_available,
)
from slotmend.reminders.scheduler import (
    LocalReminderWorker,
    compute_upcoming_reminders,
    notify_windows_toast,
)
from slotmend.watcher.chat_watcher import LocalChatWatcher

logger = logging.getLogger("slotmend.api")

def _resolve_web_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(str(meipass)) / "slotmend" / "web"
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parent.parent / "web"


WEB_DIR = _resolve_web_dir()
DEFAULT_DB_PATH = Path("data") / "slotmend.db"


def _default_db_path() -> Path:
    if getattr(sys, "frozen", False):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "SlotMendData" / "slotmend.db"
    return DEFAULT_DB_PATH


_ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})
_MUTATING_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_LOCAL_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)


def _extract_host_only(host_header: str) -> str:
    raw = host_header.strip().lower()
    if not raw:
        return ""
    if raw.startswith("["):
        end_bracket = raw.find("]")
        if end_bracket != -1:
            return raw[1:end_bracket]
        return raw
    return raw.split(":", 1)[0]


def _apply_security_headers(response: Response, path: str) -> Response:
    response.headers.setdefault("Content-Security-Policy", _LOCAL_CSP_POLICY)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def create_app(
    db_path: str | Path | None = None,
    *,
    enable_reminders: bool = False,
    reminder_interval_seconds: float = 30.0,
) -> FastAPI:
    resolved_db = Path(
        db_path
        or os.environ.get("SLOTMEND_DB_PATH")
        or _default_db_path()
    )
    store = CalendarStore(resolved_db)

    reminder_worker: LocalReminderWorker | None = None
    if enable_reminders:

        def _dispatch_reminder(rem: ScheduledReminder) -> None:
            if not store.mark_reminder_fired(rem.reminder_key, rem.event_id):
                return
            body = f"Sắp diễn ra trong {rem.offset_minutes} phút" + (
                f" · {rem.location}" if rem.location else ""
            )
            notify_windows_toast(f"SlotMend: {rem.summary}", body)

        reminder_worker = LocalReminderWorker(
            events_provider=store.list_events,
            notifier=_dispatch_reminder,
            poll_interval_seconds=max(5.0, reminder_interval_seconds),
        )

    chat_watcher = LocalChatWatcher(store)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        chat_watcher.load_persisted_config()
        if reminder_worker is not None:
            reminder_worker.start()
        try:
            yield
        finally:
            chat_watcher.stop()
            if reminder_worker is not None:
                reminder_worker.stop()
            store.close()

    app = FastAPI(
        title="SlotMend",
        version=__version__,
        description="Plans change. Your calendar should keep up.",
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.reminder_worker = reminder_worker
    app.state.chat_watcher = chat_watcher

    @app.middleware("http")
    async def privacy_safe_logging(request: Request, call_next: object) -> Response:
        """Enforce localhost-only Host/Origin/Sec-Fetch-Site guards, security headers & privacy-safe logging."""
        start = time.perf_counter()
        host_hdr = request.headers.get("host", "")
        if host_hdr and _extract_host_only(host_hdr) not in _ALLOWED_LOCAL_HOSTS:
            resp_403 = JSONResponse(
                status_code=403,
                content={
                    "detail": (
                        "Từ chối truy cập: SlotMend chỉ chấp nhận kết nối cục bộ "
                        "(127.0.0.1 / localhost) để chống DNS rebinding."
                    )
                },
            )
            _apply_security_headers(resp_403, request.url.path)
            logger.info("http_blocked reason=non_local_host path=%s status=403", request.url.path)
            return resp_403

        origin_hdr = request.headers.get("origin")
        if origin_hdr is not None:
            parsed_origin = urlparse(origin_hdr.strip())
            orig_host = (parsed_origin.hostname or "").lower()
            if orig_host not in _ALLOWED_LOCAL_HOSTS:
                resp_origin = JSONResponse(
                    status_code=403,
                    content={
                        "detail": (
                            "Từ chối yêu cầu liên nguồn (cross-origin) tới SlotMend localhost "
                            "để bảo vệ dữ liệu lịch cục bộ."
                        )
                    },
                )
                _apply_security_headers(resp_origin, request.url.path)
                logger.info("http_blocked reason=cross_origin path=%s status=403", request.url.path)
                return resp_origin

        if request.method.upper() in _MUTATING_HTTP_METHODS:
            sfs = request.headers.get("sec-fetch-site", "").strip().lower()
            if sfs == "cross-site":
                resp_sfs = JSONResponse(
                    status_code=403,
                    content={
                        "detail": (
                            "Từ chối yêu cầu ghi liên trang (cross-site) tới SlotMend localhost."
                        )
                    },
                )
                _apply_security_headers(resp_sfs, request.url.path)
                logger.info("http_blocked reason=cross_site_fetch path=%s status=403", request.url.path)
                return resp_sfs

        response: Response = await call_next(request)  # type: ignore[operator]
        _apply_security_headers(response, request.url.path)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        logger.info(
            "http_request method=%s path=%s status=%d latency_ms=%.1f",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index() -> Response:
        index_file = WEB_DIR / "index.html"
        if not index_file.exists():
            return HTMLResponse("<h1>SlotMend</h1><p>UI assets missing.</p>", status_code=200)
        return FileResponse(index_file, media_type="text/html; charset=utf-8")

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        ollama_ok = is_ollama_available()
        return HealthResponse(
            status="ok",
            version=__version__,
            local_only=True,
            ollama_available=ollama_ok,
            ocr_available=is_vision_ocr_available(),
            default_engine=EngineMode.RULES,
        )

    @app.post("/api/ocr/extract-chat", response_model=OcrExtractResult)
    async def ocr_extract_chat(
        file: Annotated[UploadFile, File(...)],
        engine: str = "auto",
    ) -> OcrExtractResult:
        raw = await file.read()
        selected = engine if engine in ("auto", "ollama", "tesseract", "winrt") else "auto"
        result = extract_chat_from_image(raw, engine=selected)
        logger.info(
            "ocr_extract ok=%s model=%s bytes=%d chars=%d",
            result.ok,
            result.model,
            len(raw),
            len(result.chat_text),
        )
        return result

    @app.post("/api/ocr/extract-batch", response_model=OcrExtractResult)
    async def ocr_extract_batch(
        files: Annotated[list[UploadFile], File(...)],
        engine: str = "auto",
    ) -> OcrExtractResult:
        raw_images = [await f.read() for f in files]
        selected = engine if engine in ("auto", "ollama", "tesseract", "winrt") else "auto"
        result = extract_chat_from_images(raw_images, engine=selected)
        logger.info(
            "ocr_extract_batch ok=%s model=%s files=%d total_bytes=%d chars=%d",
            result.ok,
            result.model,
            len(raw_images),
            sum(len(b) for b in raw_images),
            len(result.chat_text),
        )
        return result

    @app.get("/api/demo/presets")
    def demo_presets() -> list[dict[str, str]]:
        return DEMO_CHAT_PRESETS

    @app.post("/api/calendar/import", response_model=ImportResult)
    async def import_calendar(
        file: Annotated[UploadFile, File(...)],
        default_timezone: str = "Asia/Ho_Chi_Minh",
        source_calendar: str = "default",
    ) -> ImportResult:
        raw = await file.read()
        events, issues = parse_calendar_file_bytes(
            raw,
            filename=file.filename or "calendar.ics",
            default_timezone=default_timezone,
        )
        cal_tag = source_calendar.strip()[:48] or "default"
        tagged_events = [
            ev.model_copy(update={"source_calendar": cal_tag}) for ev in events
        ]
        result = store.import_events(tagged_events, issues)
        result.import_conflicts = detect_calendar_conflicts(store.list_events())
        logger.info(
            "calendar_import imported=%d updated=%d unchanged=%d unsupported=%d malformed=%d conflicts=%d",
            result.imported_count,
            result.updated_count,
            result.unchanged_count,
            result.unsupported_count,
            result.malformed_count,
            len(result.import_conflicts),
        )
        return result

    @app.post("/api/calendar/load-demo", response_model=ImportResult)
    def load_demo_calendar() -> ImportResult:
        raw = load_demo_ics_bytes()
        events, issues = parse_ics_bytes(raw)
        result = store.import_events(events, issues)
        result.import_conflicts = detect_calendar_conflicts(store.list_events())
        logger.info("calendar_demo_loaded count=%d conflicts=%d", len(result.events), len(result.import_conflicts))
        return result

    @app.get("/api/calendar/export", response_model=ExportResult)
    def export_calendar() -> ExportResult:
        events = store.list_events()
        res = export_ics_copy(events)
        logger.info("calendar_export count=%d", res.event_count)
        return res

    @app.get("/api/calendar/export-copy", response_model=MultiFormatExportResult)
    def export_calendar_copy_fmt(fmt: str = "ics") -> MultiFormatExportResult:
        selected = fmt.lower() if fmt.lower() in ("ics", "csv", "json") else "ics"
        events = store.list_events()
        res = export_calendar_copy_by_format(events, fmt=selected)
        logger.info("calendar_export_copy format=%s count=%d", selected, res.item_count)
        return res

    @app.post("/api/calendar/export-itip", response_model=ItipExportResult)
    def export_itip_update(req: ItipExportRequest) -> ItipExportResult:
        ev = store.get_event(req.event_id)
        if ev is None:
            raise HTTPException(
                status_code=404, detail="Không tìm thấy cuộc hẹn trong bản lịch làm việc."
            )
        try:
            res = build_itip_message(
                ev,
                method=req.method,
                organizer_email=req.organizer_email,
                attendee_emails=req.attendee_emails,
                comment=req.comment,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        logger.info(
            "calendar_export_itip method=%s seq=%d detached=%s",
            res.method,
            res.sequence,
            res.is_detached_exception,
        )
        return res

    @app.post("/api/calendar/inspect-itip", response_model=Proposal)
    def inspect_itip_update(req: ItipInspectRequest) -> Proposal:
        raw = req.ics_content.encode("utf-8")
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Gói iTIP vượt quá giới hạn 5 MB.")
        events = store.list_events()
        prop = inspect_itip_to_proposal(
            raw,
            events,
            default_timezone=req.default_timezone,
        )
        store.save_proposal(prop)
        changes_count = sum(1 for fc in prop.field_changes if fc.kind == FieldKind.CHANGE)
        logger.info(
            "calendar_inspect_itip outcome=%s changes=%d conflicts=%d",
            prop.outcome.value,
            changes_count,
            len(prop.conflicts),
        )
        return prop

    @app.post("/api/calendar/inspect-itip-file", response_model=Proposal)
    async def inspect_itip_file_update(
        file: Annotated[UploadFile, File(...)],
        default_timezone: Annotated[str, Form()] = "Asia/Ho_Chi_Minh",
    ) -> Proposal:
        raw = await file.read()
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Tệp iTIP vượt quá giới hạn 5 MB.")
        events = store.list_events()
        prop = inspect_itip_to_proposal(
            raw,
            events,
            default_timezone=default_timezone,
        )
        store.save_proposal(prop)
        changes_count = sum(1 for fc in prop.field_changes if fc.kind == FieldKind.CHANGE)
        logger.info(
            "calendar_inspect_itip_file outcome=%s changes=%d conflicts=%d",
            prop.outcome.value,
            changes_count,
            len(prop.conflicts),
        )
        return prop

    @app.post("/api/contacts/parse-vcard", response_model=VCardParseResult)
    async def parse_vcard_contacts(
        file: Annotated[UploadFile, File(...)],
    ) -> VCardParseResult:
        raw = await file.read()
        res = parse_vcard_bytes(raw)
        logger.info("vcard_parse imported=%d malformed=%d", res.imported_count, res.malformed_count)
        return res

    @app.post("/api/contacts/export-vcard", response_model=MultiFormatExportResult)
    def export_vcard_contacts(req: VCardExportRequest) -> MultiFormatExportResult:
        res = export_vcard_copy(req.contacts)
        logger.info("vcard_export count=%d", res.item_count)
        return res

    @app.delete("/api/calendar/wipe")
    def wipe_local_data() -> dict[str, str]:
        store.wipe_all()
        chat_watcher.reset_state()
        logger.info("calendar_wipe completed=true")
        return {"status": "wiped", "message": "Đã xóa toàn bộ dữ liệu lịch và lịch sử cục bộ."}

    @app.get("/api/events", response_model=list[CalendarEvent])
    def list_events() -> list[CalendarEvent]:
        return store.list_events()

    @app.get("/api/events/search", response_model=list[CalendarEvent])
    def search_events(
        q: str | None = None,
        status: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        recurring: bool | None = None,
        has_reminder: bool | None = None,
        timezone: str | None = None,
        source_calendar: str | None = None,
    ) -> list[CalendarEvent]:
        try:
            matched = filter_events(
                store.list_events(),
                q=q,
                status=status,
                from_date=from_date,
                to_date=to_date,
                recurring=recurring,
                has_reminder=has_reminder,
                timezone=timezone,
                source_calendar=source_calendar,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="Tham số ngày lọc không đúng định dạng YYYY-MM-DD."
            ) from exc
        logger.info("events_search matched=%d", len(matched))
        return matched

    @app.get("/api/calendar/stats", response_model=CalendarStats)
    def calendar_stats() -> CalendarStats:
        stats = compute_calendar_stats(store.list_events(), store.list_revisions())
        logger.info(
            "calendar_stats total=%d active=%d conflicts=%d",
            stats.total_events,
            stats.active_events,
            stats.conflict_count,
        )
        return stats

    @app.post("/api/calendar/free-slots", response_model=FreeSlotsResult)
    def suggest_free_slots(req: FreeSlotsRequest) -> FreeSlotsResult:
        try:
            res = find_alternative_free_slots(
                store.list_events(),
                req.desired_start_at,
                req.duration_minutes,
                timezone_name=req.timezone,
                exclude_event_id=req.exclude_event_id,
                max_suggestions=req.max_suggestions,
                search_days=req.search_days,
                work_start_hour=req.work_start_hour,
                work_end_hour=req.work_end_hour,
                buffer_minutes=req.buffer_minutes,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail=f"Thời điểm mong muốn không hợp lệ: {exc}"
            ) from exc
        logger.info(
            "free_slots suggestions=%d duration=%d",
            len(res.suggestions),
            req.duration_minutes,
        )
        return res

    @app.post("/api/events", response_model=CalendarEvent)
    def manual_create_event(req: EventManualCreateRequest) -> CalendarEvent:
        status, ev, msg = store.create_event_manual(req)
        if status != ApplyStatus.APPLIED or ev is None:
            raise HTTPException(status_code=400, detail=msg)
        logger.info("event_manual_create ok=true")
        return ev

    @app.patch("/api/events/{event_id}", response_model=CalendarEvent)
    def manual_update_event(event_id: str, req: EventManualUpdateRequest) -> CalendarEvent:
        status, ev, msg = store.manual_update_event(event_id, req)
        if status == ApplyStatus.REJECTED:
            raise HTTPException(status_code=400, detail=msg)
        if status == ApplyStatus.CONFLICT_STOPPED:
            raise HTTPException(status_code=409, detail=msg)
        if ev is None:
            raise HTTPException(status_code=404, detail=msg)
        return ev

    @app.post("/api/proposals/analyze", response_model=Proposal)
    def analyze_chat(req: AnalyzeChatRequest) -> Proposal:
        events = store.list_events()
        proposal = analyze_chat_against_calendar(req, events)
        store.save_proposal(proposal)
        logger.info(
            "proposal_analyzed outcome=%s engine=%s changes=%d conflicts=%d",
            proposal.outcome.value,
            proposal.engine_mode.value,
            len(proposal.field_changes),
            len(proposal.conflicts),
        )
        return proposal

    @app.post("/api/proposals/analyze-batch", response_model=MultiEventAnalysisResult)
    def analyze_chat_batch(req: AnalyzeChatRequest) -> MultiEventAnalysisResult:
        events = store.list_events()
        result = analyze_multi_event_chat(req, events)
        for prop in result.proposals:
            store.save_proposal(prop)
        logger.info(
            "proposal_analyze_batch is_multi=%s count=%d outcomes=%s",
            result.is_multi_event,
            len(result.proposals),
            ",".join(p.outcome.value for p in result.proposals),
        )
        return result

    @app.post("/api/proposals/apply", response_model=ApplyProposalResult)
    def apply_proposal(req: ApplyProposalRequest) -> ApplyProposalResult:
        res = store.apply_proposal(
            proposal_id=req.proposal_id,
            approved_fields=req.approved_fields,
            confirm_merge=req.confirm_merge,
        )
        logger.info("proposal_apply status=%s", res.status.value)
        return res

    @app.get("/api/revisions", response_model=list[RevisionRecord])
    def list_revisions() -> list[RevisionRecord]:
        return store.list_revisions()

    @app.get("/api/proposals/{proposal_id}", response_model=Proposal)
    def get_proposal_by_id(proposal_id: str) -> Proposal:
        prop = store.get_proposal(proposal_id)
        if prop is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy đề xuất yêu cầu.")
        return prop

    @app.post("/api/revisions/undo", response_model=UndoResult)
    def undo_revision(req: UndoRequest | None = None) -> UndoResult:
        rev_id = req.revision_id if req is not None else None
        res = store.undo_revision(rev_id)
        if res.status.value == "UNDONE" and res.revision_id:
            chat_watcher.mark_revision_undone(res.revision_id)
        logger.info("revision_undo status=%s", res.status.value)
        return res

    @app.post("/api/integrations/caldav/pull", response_model=CalDavPullResult)
    def caldav_pull(req: CalDavPullRequest) -> CalDavPullResult:
        try:
            pulled = pull_caldav_calendar(
                calendar_url=req.calendar_url,
                username=req.username,
                password=req.password,
                default_timezone=req.default_timezone,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Không thể đọc lịch từ máy chủ CalDAV ({type(exc).__name__}).",
            ) from exc

        protected_uids: set[str] = set()
        clean_synced_uids: set[str] = set()
        for item in pulled.items:
            existing_link = store.get_caldav_link(item.event.uid)
            local_ev = store.get_event_by_uid(item.event.uid)
            if existing_link is not None and local_ev is not None:
                raw_old = existing_link.get("remote_snapshot")
                old_snap: dict[str, SnapshotValue] = raw_old if isinstance(raw_old, dict) else {}
                if compute_outbound_diff(local_ev, old_snap):
                    protected_uids.add(item.event.uid)
                else:
                    clean_synced_uids.add(item.event.uid)

        import_res = store.import_events(
            [item.event for item in pulled.items],
            pulled.issues,
            force_update_uids=clean_synced_uids,
        )
        for item in pulled.items:
            if item.event.uid in protected_uids:
                continue
            store.save_caldav_link(
                event_uid=item.event.uid,
                calendar_url=req.calendar_url,
                remote_href=item.remote_href,
                remote_etag=item.remote_etag,
                read_only=pulled.is_read_only_feed,
                provider="caldav",
                remote_snapshot=item.event.mutable_snapshot(),
            )
        logger.info(
            "caldav_pull imported=%d updated=%d linked=%d protected=%d read_only=%s",
            import_res.imported_count,
            import_res.updated_count,
            len(pulled.items),
            len(protected_uids),
            pulled.is_read_only_feed,
        )
        msg = f"Đã tải {len(pulled.items)} sự kiện ở chế độ đọc trước (Read-Only mặc định)."
        if protected_uids:
            msg += (
                f" Đã giữ nguyên {len(protected_uids)} sự kiện có thay đổi cục bộ chưa đẩy "
                "để bảo vệ kiểm tra xung đột 412/3 chiều."
            )
        return CalDavPullResult(
            import_result=import_res,
            linked_count=len(pulled.items),
            read_only_feed=pulled.is_read_only_feed,
            message=msg,
        )

    @app.post("/api/integrations/caldav/push", response_model=CalDavPushResult)
    def caldav_push(req: CalDavPushRequest) -> CalDavPushResult:
        ev = store.get_event(req.event_id)
        if ev is None:
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=req.event_id,
                message="Không tìm thấy cuộc hẹn trong bản lịch làm việc.",
            )
        link = store.get_caldav_link(ev.uid)
        if link is None:
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=req.event_id,
                message="Cuộc hẹn này không được tải từ máy chủ CalDAV.",
            )
        if bool(link["read_only"]):
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=req.event_id,
                message="Nguồn lịch là tệp .ics chỉ đọc, không hỗ trợ đẩy ngược CalDAV.",
            )
        before_etag = str(link["remote_etag"])
        raw_before = link.get("remote_snapshot")
        before_snap: dict[str, SnapshotValue] = raw_before if isinstance(raw_before, dict) else {}
        out = push_event_to_caldav(
            event=ev,
            remote_href=str(link["remote_href"]),
            remote_etag=before_etag,
            allow_write=req.allow_write,
            username=req.username,
            password=req.password,
        )
        if out.status == "APPLIED" and out.new_etag is not None:
            after_snap = ev.mutable_snapshot()
            store.save_caldav_link(
                event_uid=ev.uid,
                calendar_url=str(link["calendar_url"]),
                remote_href=str(link["remote_href"]),
                remote_etag=out.new_etag,
                read_only=False,
                provider="caldav",
                remote_snapshot=after_snap,
            )
            store.record_remote_push(
                event_id=ev.id,
                event_uid=ev.uid,
                provider="caldav",
                remote_href=str(link["remote_href"]),
                before_etag=before_etag,
                after_etag=out.new_etag,
                before_snapshot=before_snap,
                after_snapshot=after_snap,
                status="APPLIED",
            )
        logger.info("caldav_push status=%s", out.status)
        return CalDavPushResult(
            status=ApplyStatus(out.status),
            event_id=req.event_id,
            new_etag=out.new_etag,
            message=out.message,
        )

    @app.post("/api/integrations/pull", response_model=CalDavPullResult)
    def remote_pull(req: RemotePullRequest) -> CalDavPullResult:
        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
            pulled = pull_remote_calendar(
                provider=req.provider,
                endpoint_url=req.endpoint_url,
                username=user,
                password=pwd,
                bearer_token=bearer,
                allow_insecure_http=req.allow_insecure_http,
                default_timezone=req.default_timezone,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Không thể đọc lịch từ nhà cung cấp {req.provider} ({type(exc).__name__}).",
            ) from exc

        protected_uids: set[str] = set()
        clean_synced_uids: set[str] = set()
        for item in pulled.items:
            existing_link = store.get_caldav_link(item.event.uid)
            local_ev = store.get_event_by_uid(item.event.uid)
            if existing_link is not None and local_ev is not None:
                raw_old = existing_link.get("remote_snapshot")
                old_snap: dict[str, SnapshotValue] = raw_old if isinstance(raw_old, dict) else {}
                if compute_outbound_diff(local_ev, old_snap):
                    # Preserve unpushed local edits AND original base_etag/base_snapshot so 412
                    # optimistic locking and 3-way reconcile NEVER silently overwrite concurrent server edits.
                    protected_uids.add(item.event.uid)
                else:
                    clean_synced_uids.add(item.event.uid)

        import_res = store.import_events(
            [item.event for item in pulled.items],
            pulled.issues,
            force_update_uids=clean_synced_uids,
        )
        for item in pulled.items:
            if item.event.uid in protected_uids:
                continue
            store.save_caldav_link(
                event_uid=item.event.uid,
                calendar_url=req.endpoint_url,
                remote_href=item.remote_href,
                remote_etag=item.remote_etag,
                read_only=pulled.is_read_only_feed,
                provider=item.provider,
                remote_snapshot=item.event.mutable_snapshot(),
            )
        logger.info(
            "remote_pull provider=%s imported=%d linked=%d protected=%d read_only=%s",
            req.provider,
            import_res.imported_count,
            len(pulled.items),
            len(protected_uids),
            pulled.is_read_only_feed,
        )
        msg = f"Đã tải {len(pulled.items)} sự kiện từ {req.provider} ở chế độ đọc trước."
        if protected_uids:
            msg += (
                f" Đã giữ nguyên {len(protected_uids)} sự kiện có thay đổi cục bộ chưa đẩy "
                "để bảo vệ kiểm tra xung đột 412/3 chiều."
            )
        return CalDavPullResult(
            import_result=import_res,
            linked_count=len(pulled.items),
            read_only_feed=pulled.is_read_only_feed,
            message=msg,
        )

    def _build_remote_preview_for_event(ev: CalendarEvent, link: dict[str, object]) -> RemotePushPreview:
        raw_snap = link.get("remote_snapshot")
        remote_snap: dict[str, SnapshotValue] = raw_snap if isinstance(raw_snap, dict) else {}
        diffs = compute_outbound_diff(ev, remote_snap)
        read_only = bool(link["read_only"])
        can_push = (not read_only) and (not ev.is_recurring) and len(diffs) > 0
        return RemotePushPreview(
            event_id=ev.id,
            provider=str(link["provider"]),
            etag=str(link["remote_etag"]),
            read_only=read_only,
            is_recurring=ev.is_recurring,
            changed_fields=[
                RemoteDiffField(
                    field=str(d["field"]),
                    remote_before=d["remote_before"],
                    local_after=d["local_after"],
                )
                for d in diffs
            ],
            can_push=can_push,
            message=(
                f"Có {len(diffs)} trường thay đổi sẵn sàng xem duyệt trước khi đẩy lên {link['provider']}."
                if can_push
                else "Không có thay đổi hợp lệ để đẩy (hoặc sự kiện ở chế độ chỉ đọc/lặp lại)."
            ),
        )

    @app.post("/api/integrations/push/preview", response_model=RemotePushPreview)
    def remote_push_preview(req: RemotePushPreviewRequest) -> RemotePushPreview:
        ev = store.get_event(req.event_id)
        if ev is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc hẹn trong bản lịch.")
        link = store.get_caldav_link(ev.uid)
        if link is None:
            raise HTTPException(status_code=404, detail="Cuộc hẹn này chưa liên kết với lịch ngoài.")
        return _build_remote_preview_for_event(ev, link)

    def _execute_remote_push_one(
        *,
        event_id: str,
        allow_write: bool,
        confirm_push: bool,
        dry_run: bool,
        approved_fields: list[str] | None,
        username: str | None,
        password: str | None,
        bearer_token: str | None,
        allow_insecure_http: bool,
        batch_id: str | None = None,
    ) -> CalDavPushResult:
        ev = store.get_event(event_id)
        if ev is None:
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=event_id,
                message="Không tìm thấy cuộc hẹn trong bản lịch làm việc.",
            )
        link = store.get_caldav_link(ev.uid)
        if link is None:
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=event_id,
                message="Cuộc hẹn này không liên kết với nguồn lịch ngoài.",
            )
        if bool(link["read_only"]):
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=event_id,
                message="Nguồn lịch chỉ đọc, không hỗ trợ ghi ngược.",
            )
        provider = str(link["provider"])
        before_etag = str(link["remote_etag"])
        raw_before_snap = link.get("remote_snapshot")
        before_snap: dict[str, SnapshotValue] = (
            raw_before_snap if isinstance(raw_before_snap, dict) else {}
        )
        outbound_ev, pushed_fields = build_selective_outbound_event(
            ev, before_snap, approved_fields
        )
        if dry_run:
            if outbound_ev.is_recurring:
                return CalDavPushResult(
                    status=ApplyStatus.REJECTED,
                    event_id=event_id,
                    dry_run=True,
                    message="Dry-Run: Không hỗ trợ đẩy sự kiện lặp lại lên lịch gốc.",
                )
            logger.info(
                "remote_push_dryrun provider=%s fields=%d", provider, len(pushed_fields)
            )
            return CalDavPushResult(
                status=ApplyStatus.DRY_RUN,
                event_id=event_id,
                dry_run=True,
                pushed_fields=pushed_fields,
                message=(
                    f"Dry-Run ({provider}): Sẽ đẩy {len(pushed_fields)} trường đã chọn "
                    f"({', '.join(pushed_fields) if pushed_fields else 'không có thay đổi'}) "
                    "với khóa lạc quan If-Match ETag. Chưa gửi ghi thực nào."
                ),
            )

        if approved_fields is not None and not pushed_fields:
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=event_id,
                message="Chưa chọn trường thay đổi hợp lệ nào để đẩy lên lịch ngoài.",
            )

        out = push_remote_event(
            provider=provider,
            event=outbound_ev,
            remote_href=str(link["remote_href"]),
            remote_etag=before_etag,
            allow_write=allow_write,
            confirm_push=confirm_push,
            username=username,
            password=password,
            bearer_token=bearer_token,
            allow_insecure_http=allow_insecure_http,
            approved_fields=approved_fields,
        )
        push_id: str | None = None
        if out.status == "APPLIED" and out.new_etag is not None:
            after_snap = outbound_ev.mutable_snapshot()
            audit_rec = store.record_remote_push(
                event_id=ev.id,
                event_uid=ev.uid,
                provider=provider,
                remote_href=str(link["remote_href"]),
                before_etag=before_etag,
                after_etag=out.new_etag,
                before_snapshot=before_snap,
                after_snapshot=after_snap,
                status="APPLIED",
                batch_id=batch_id,
            )
            push_id = audit_rec.push_id
            store.save_caldav_link(
                event_uid=ev.uid,
                calendar_url=str(link["calendar_url"]),
                remote_href=str(link["remote_href"]),
                remote_etag=out.new_etag,
                read_only=False,
                provider=provider,
                remote_snapshot=after_snap,
            )
        logger.info("remote_push provider=%s status=%s fields=%d", provider, out.status, len(pushed_fields))
        return CalDavPushResult(
            status=ApplyStatus(out.status),
            event_id=event_id,
            new_etag=out.new_etag,
            push_id=push_id,
            dry_run=False,
            pushed_fields=pushed_fields,
            message=out.message,
        )

    @app.post("/api/integrations/push", response_model=CalDavPushResult)
    def remote_push(req: RemotePushRequest) -> CalDavPushResult:
        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
        except ValueError as exc:
            return CalDavPushResult(
                status=ApplyStatus.REJECTED,
                event_id=req.event_id,
                message=str(exc),
            )
        return _execute_remote_push_one(
            event_id=req.event_id,
            allow_write=req.allow_write,
            confirm_push=req.confirm_push,
            dry_run=req.dry_run,
            approved_fields=req.approved_fields,
            username=user,
            password=pwd,
            bearer_token=bearer,
            allow_insecure_http=req.allow_insecure_http,
        )

    @app.get("/api/integrations/push/audit", response_model=list[RemotePushAuditRecord])
    def list_remote_push_audit(
        provider: str | None = None,
        batch_id: str | None = None,
        limit: int = 50,
    ) -> list[RemotePushAuditRecord]:
        return store.list_remote_push_audit(limit=limit, provider=provider, batch_id=batch_id)

    def _execute_remote_rollback_one(
        *,
        push_id: str,
        allow_write: bool,
        confirm_rollback: bool,
        username: str | None,
        password: str | None,
        bearer_token: str | None,
        allow_insecure_http: bool,
    ) -> RemoteRollbackResult:
        rec = store.get_remote_push_record(push_id)
        if rec is None:
            return RemoteRollbackResult(
                status=ApplyStatus.REJECTED,
                push_id=push_id,
                event_id="",
                message="Không tìm thấy bản ghi đẩy lịch ngoài cần hoàn tác.",
            )
        if rec.rolled_back:
            return RemoteRollbackResult(
                status=ApplyStatus.REJECTED,
                push_id=rec.push_id,
                event_id=rec.event_id,
                message="Lần đẩy này đã được hoàn tác trước đó.",
            )
        if not allow_write or not confirm_rollback:
            return RemoteRollbackResult(
                status=ApplyStatus.REJECTED,
                push_id=rec.push_id,
                event_id=rec.event_id,
                message=(
                    "Hoàn tác lên lịch ngoài bị khóa mặc định. "
                    "Cần bật allow_write=True và confirm_rollback=True."
                ),
            )
        ev = store.get_event(rec.event_id)
        link = store.get_caldav_link(rec.event_uid)
        if ev is None or link is None:
            return RemoteRollbackResult(
                status=ApplyStatus.REJECTED,
                push_id=rec.push_id,
                event_id=rec.event_id,
                message="Sự kiện hoặc liên kết lịch ngoài không còn tồn tại trong bản lịch.",
            )

        reverted_ev = ev.model_copy(
            update={
                "summary": str(rec.before_snapshot.get("summary") or ev.summary),
                "start_at": str(rec.before_snapshot.get("start_at") or ev.start_at),
                "end_at": str(rec.before_snapshot.get("end_at") or ev.end_at),
                "location": str(rec.before_snapshot.get("location") or ""),
                "notes": str(rec.before_snapshot.get("notes") or ""),
                "status": EventStatus(str(rec.before_snapshot.get("status") or ev.status.value)),
                "relative_reminder_minutes": _parse_reminder_minutes(
                    rec.before_snapshot.get("relative_reminder_minutes")
                ),
                "extra_relative_reminders": _parse_extra_reminders_csv(
                    rec.before_snapshot.get("extra_relative_reminders_csv")
                ),
            }
        )
        rollback_fields = [
            k
            for k in REMOTE_SYNC_FIELDS
            if not _same_sync_value(k, rec.before_snapshot.get(k), rec.after_snapshot.get(k))
        ]
        out = push_remote_event(
            provider=rec.provider,
            event=reverted_ev,
            remote_href=rec.remote_href,
            remote_etag=rec.after_etag,
            allow_write=True,
            confirm_push=True,
            username=username,
            password=password,
            bearer_token=bearer_token,
            allow_insecure_http=allow_insecure_http,
            approved_fields=rollback_fields or None,
        )
        if out.status == "APPLIED" and out.new_etag is not None:
            store.mark_remote_push_rolled_back(rec.push_id, rec.event_id, rec.before_snapshot)
            store.save_caldav_link(
                event_uid=rec.event_uid,
                calendar_url=str(link["calendar_url"]),
                remote_href=rec.remote_href,
                remote_etag=out.new_etag,
                read_only=False,
                provider=rec.provider,
                remote_snapshot=rec.before_snapshot,
            )
        logger.info("remote_rollback provider=%s status=%s", rec.provider, out.status)
        return RemoteRollbackResult(
            status=ApplyStatus(out.status),
            push_id=rec.push_id,
            event_id=rec.event_id,
            new_etag=out.new_etag,
            message=(
                f"Đã hoàn tác an toàn lần đẩy lên {rec.provider} (khớp ETag If-Match)."
                if out.status == "APPLIED"
                else out.message
            ),
        )

    @app.post("/api/integrations/push/rollback", response_model=RemoteRollbackResult)
    def rollback_remote_push(req: RemoteRollbackRequest) -> RemoteRollbackResult:
        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
        except ValueError as exc:
            return RemoteRollbackResult(
                status=ApplyStatus.REJECTED,
                push_id=req.push_id,
                event_id="",
                message=str(exc),
            )
        return _execute_remote_rollback_one(
            push_id=req.push_id,
            allow_write=req.allow_write,
            confirm_rollback=req.confirm_rollback,
            username=user,
            password=pwd,
            bearer_token=bearer,
            allow_insecure_http=req.allow_insecure_http,
        )

    @app.post("/api/integrations/push/reconcile", response_model=RemoteReconcileResult)
    def reconcile_remote_drift(req: RemoteReconcileRequest) -> RemoteReconcileResult:
        ev = store.get_event(req.event_id)
        if ev is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc hẹn trong bản lịch.")
        link = store.get_caldav_link(ev.uid)
        if link is None:
            raise HTTPException(status_code=404, detail="Cuộc hẹn này chưa liên kết với lịch ngoài.")

        provider = str(link["provider"])
        base_etag = str(link["remote_etag"])
        raw_base = link.get("remote_snapshot")
        base_snap: dict[str, SnapshotValue] = raw_base if isinstance(raw_base, dict) else {}

        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
            live_ev, live_etag = fetch_live_remote_event(
                provider=provider,
                calendar_url=str(link["calendar_url"]),
                remote_href=str(link["remote_href"]),
                event_uid=ev.uid,
                username=user,
                password=pwd,
                bearer_token=bearer,
                default_timezone=ev.timezone or "Asia/Ho_Chi_Minh",
                allow_insecure_http=req.allow_insecure_http,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Không thể kiểm tra trạng thái hiện tại trên {provider}: {type(exc).__name__}",
            ) from exc

        if live_ev is None:
            logger.info("remote_reconcile provider=%s resolution=%s status=REMOTE_DELETED", provider, req.resolution)
            return RemoteReconcileResult(
                status="REMOTE_DELETED",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag="",
                etag_drifted=True,
                base_snapshot=base_snap,
                local_snapshot=ev.mutable_snapshot(),
                message=(
                    f"Sự kiện không còn tồn tại trên {provider}. "
                    "SlotMend đã dừng an toàn và giữ nguyên bản lịch cục bộ."
                ),
            )

        calc = compute_3way_remote_reconcile(
            base_snap,
            live_ev,
            ev,
            approved_fields=req.approved_fields,
        )
        etag_drifted = bool(base_etag and live_etag and base_etag != live_etag) or bool(
            calc["remote_changed_fields"]
        )

        if req.resolution == "preview":
            st = calc["status"]
            msg_map = {
                "UP_TO_DATE": "Không có thay đổi cục bộ cần đẩy (hoặc đã đồng bộ).",
                "FAST_FORWARD_PUSH": "Lịch ngoài chưa bị sửa khác — có thể đẩy trực tiếp khi bạn duyệt.",
                "SAFE_MERGE_AVAILABLE": (
                    "Lịch ngoài và bản cục bộ sửa ở các trường KHÁC nhau — có thể gộp 3 chiều an toàn "
                    "mà không ghi đè thay đổi của lịch ngoài."
                ),
                "CONFLICT_STOPPED": (
                    "Xung đột cùng trường với lịch ngoài — đã dừng an toàn. "
                    "Hãy chọn chấp nhận bản lịch ngoài hoặc chỉnh tay trước khi đẩy."
                ),
            }
            logger.info(
                "remote_reconcile provider=%s resolution=preview status=%s drifted=%s conflicts=%d",
                provider,
                st,
                etag_drifted,
                len(calc["conflicting_fields"]),
            )
            return RemoteReconcileResult(
                status=st,
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=etag_drifted,
                remote_changed_fields=calc["remote_changed_fields"],
                local_changed_fields=calc["local_changed_fields"],
                conflicting_fields=calc["conflicting_fields"],
                base_snapshot=base_snap,
                live_remote_snapshot=calc["live_remote_snapshot"],
                local_snapshot=calc["local_snapshot"],
                merged_snapshot=calc["merged_snapshot"],
                message=msg_map[st],
            )

        if req.resolution == "accept_remote":
            prop = build_accept_remote_proposal(
                provider=provider,
                local_event=ev,
                live_remote_event=live_ev,
                all_events=store.list_events(),
                live_etag=live_etag,
            )
            store.save_proposal(prop)
            # Refresh base ETag/snapshot to match live remote for future diffs without mutating local event yet
            store.save_caldav_link(
                event_uid=ev.uid,
                calendar_url=str(link["calendar_url"]),
                remote_href=str(link["remote_href"]),
                remote_etag=live_etag or base_etag,
                read_only=bool(link["read_only"]),
                provider=provider,
                remote_snapshot=live_ev.mutable_snapshot(),
            )
            logger.info(
                "remote_reconcile provider=%s resolution=accept_remote status=ACCEPTED_REMOTE_PROPOSAL outcome=%s",
                provider,
                prop.outcome.value,
            )
            return RemoteReconcileResult(
                status="ACCEPTED_REMOTE_PROPOSAL",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=etag_drifted,
                remote_changed_fields=calc["remote_changed_fields"],
                local_changed_fields=calc["local_changed_fields"],
                conflicting_fields=calc["conflicting_fields"],
                base_snapshot=base_snap,
                live_remote_snapshot=calc["live_remote_snapshot"],
                local_snapshot=calc["local_snapshot"],
                merged_snapshot=calc["live_remote_snapshot"],
                proposal_id=prop.proposal_id,
                proposal=prop,
                message=(
                    f"Đã tạo đề xuất xem duyệt từ bản mới nhất trên {provider} "
                    "(chưa tự sửa lịch cục bộ; duyệt để lưu và hỗ trợ Hoàn tác)."
                ),
            )

        # resolution == "merge_and_push"
        if req.expected_live_etag and live_etag and req.expected_live_etag != live_etag:
            logger.info(
                "remote_reconcile provider=%s resolution=merge_and_push status=CONFLICT_STOPPED reason=stale_preview_etag",
                provider,
            )
            return RemoteReconcileResult(
                status="CONFLICT_STOPPED",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=True,
                remote_changed_fields=calc["remote_changed_fields"],
                local_changed_fields=calc["local_changed_fields"],
                conflicting_fields=calc["conflicting_fields"],
                base_snapshot=base_snap,
                live_remote_snapshot=calc["live_remote_snapshot"],
                local_snapshot=calc["local_snapshot"],
                merged_snapshot=calc["merged_snapshot"],
                message=(
                    f"Lịch ngoài ({provider}) tiếp tục thay đổi sau bản xem trước hòa giải "
                    "(ETag không khớp bản đã duyệt) — đã dừng an toàn với 0 ghi HTTP để bạn xem lại."
                ),
            )

        if calc["conflicting_fields"]:
            logger.info(
                "remote_reconcile provider=%s resolution=merge_and_push status=CONFLICT_STOPPED conflicts=%d",
                provider,
                len(calc["conflicting_fields"]),
            )
            return RemoteReconcileResult(
                status="CONFLICT_STOPPED",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=etag_drifted,
                remote_changed_fields=calc["remote_changed_fields"],
                local_changed_fields=calc["local_changed_fields"],
                conflicting_fields=calc["conflicting_fields"],
                base_snapshot=base_snap,
                live_remote_snapshot=calc["live_remote_snapshot"],
                local_snapshot=calc["local_snapshot"],
                merged_snapshot=calc["merged_snapshot"],
                message=(
                    "Từ chối gộp đẩy vì phát hiện xung đột trên cùng trường với lịch ngoài "
                    f"({', '.join(calc['conflicting_fields'])})."
                ),
            )

        if bool(link["read_only"]) or ev.is_recurring:
            return RemoteReconcileResult(
                status="REJECTED",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=etag_drifted,
                message="Nguồn lịch chỉ đọc hoặc là chuỗi lặp — không hỗ trợ ghi ngược.",
            )

        if req.dry_run:
            logger.info("remote_reconcile provider=%s resolution=merge_and_push status=DRY_RUN", provider)
            return RemoteReconcileResult(
                status="DRY_RUN",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=etag_drifted,
                remote_changed_fields=calc["remote_changed_fields"],
                local_changed_fields=calc["local_changed_fields"],
                conflicting_fields=[],
                base_snapshot=base_snap,
                live_remote_snapshot=calc["live_remote_snapshot"],
                local_snapshot=calc["local_snapshot"],
                merged_snapshot=calc["merged_snapshot"],
                message=(
                    f"[Dry-Run · 0 ghi] Đã mô phỏng gộp 3 chiều an toàn trên {provider} "
                    f"(giữ nguyên {len(calc['remote_changed_fields'])} trường lịch ngoài & "
                    f"đẩy {len(calc['local_changed_fields'])} trường cục bộ)."
                ),
            )

        if not req.allow_write or not req.confirm_merge:
            return RemoteReconcileResult(
                status="REJECTED",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=etag_drifted,
                remote_changed_fields=calc["remote_changed_fields"],
                local_changed_fields=calc["local_changed_fields"],
                merged_snapshot=calc["merged_snapshot"],
                message="Gộp & đẩy bị khóa mặc định: cần bật allow_write=True và confirm_merge=True.",
            )

        merged_ev: CalendarEvent = calc["merged_event"]
        out = push_remote_event(
            provider=provider,
            event=merged_ev,
            remote_href=str(link["remote_href"]),
            remote_etag=live_etag or base_etag,
            allow_write=True,
            confirm_push=True,
            username=user,
            password=pwd,
            bearer_token=bearer,
            allow_insecure_http=req.allow_insecure_http,
            approved_fields=req.approved_fields,
        )
        if out.status == "CONFLICT_STOPPED":
            return RemoteReconcileResult(
                status="CONFLICT_STOPPED",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=True,
                message=out.message,
            )
        if out.status != "APPLIED" or not out.new_etag:
            return RemoteReconcileResult(
                status="REJECTED",
                provider=provider,
                event_id=ev.id,
                base_etag=base_etag,
                live_remote_etag=live_etag,
                etag_drifted=etag_drifted,
                message=out.message,
            )

        merged_after_snap = merged_ev.mutable_snapshot()
        audit_rec = store.record_remote_push(
            event_id=ev.id,
            event_uid=ev.uid,
            provider=provider,
            remote_href=str(link["remote_href"]),
            before_etag=live_etag or base_etag,
            after_etag=out.new_etag,
            before_snapshot=live_ev.mutable_snapshot(),
            after_snapshot=merged_after_snap,
            status="APPLIED",
        )
        store.save_caldav_link(
            event_uid=ev.uid,
            calendar_url=str(link["calendar_url"]),
            remote_href=str(link["remote_href"]),
            remote_etag=out.new_etag,
            read_only=False,
            provider=provider,
            remote_snapshot=merged_after_snap,
        )
        # Keep local working calendar in sync with the merged remote fields (preserving revision history)
        if calc["remote_changed_fields"]:
            store.manual_update_event(
                ev.id,
                EventManualUpdateRequest(
                    summary=merged_ev.summary,
                    start_at=merged_ev.start_at,
                    end_at=merged_ev.end_at,
                    location=merged_ev.location,
                    notes=merged_ev.notes,
                    relative_reminder_minutes=merged_ev.relative_reminder_minutes,
                ),
            )
        logger.info(
            "remote_reconcile provider=%s resolution=merge_and_push status=MERGED_AND_PUSHED remote=%d local=%d",
            provider,
            len(calc["remote_changed_fields"]),
            len(calc["local_changed_fields"]),
        )
        return RemoteReconcileResult(
            status="MERGED_AND_PUSHED",
            provider=provider,
            event_id=ev.id,
            base_etag=base_etag,
            live_remote_etag=live_etag,
            etag_drifted=etag_drifted,
            remote_changed_fields=calc["remote_changed_fields"],
            local_changed_fields=calc["local_changed_fields"],
            conflicting_fields=[],
            base_snapshot=base_snap,
            live_remote_snapshot=calc["live_remote_snapshot"],
            local_snapshot=calc["local_snapshot"],
            merged_snapshot=calc["merged_snapshot"],
            push_id=audit_rec.push_id,
            new_etag=out.new_etag,
            message=f"Đã gộp 3 chiều và đẩy an toàn lên {provider} (bảo toàn sửa đổi của lịch ngoài, khớp If-Match ETag).",
        )

    @app.post("/api/integrations/queue/preview", response_model=RemoteQueuePreviewResult)
    def remote_queue_preview(req: RemoteQueuePreviewRequest) -> RemoteQueuePreviewResult:
        links = store.list_caldav_links(provider=req.provider)
        by_uid = {ev.uid: ev for ev in store.list_events()}
        items: list[RemotePushPreview] = []
        for lk in links:
            ev = by_uid.get(str(lk["event_uid"]))
            if ev is None:
                continue
            prev = _build_remote_preview_for_event(ev, lk)
            if prev.changed_fields:
                items.append(prev)
        return RemoteQueuePreviewResult(
            total_linked=len(links),
            pending_count=len(items),
            items=items,
        )

    @app.post("/api/integrations/queue/reconcile-preview", response_model=RemoteQueueReconcilePreviewResult)
    def remote_queue_reconcile_preview(
        req: RemoteQueueReconcilePreviewRequest,
    ) -> RemoteQueueReconcilePreviewResult:
        """Read-only batch 3-way drift audit across all linked events (1 fetch per remote calendar, 0 writes)."""
        links = store.list_caldav_links(provider=req.provider)
        by_uid = {ev.uid: ev for ev in store.list_events()}
        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Cache one read-only pull per (provider, calendar_url) so N events do 1 HTTP fetch, not N+1
        pulled_cache: dict[tuple[str, str], dict[str, tuple[CalendarEvent, str]]] = {}
        items: list[RemoteReconcileResult] = []
        ff_n = sm_n = cf_n = del_n = utd_n = 0

        for lk in links:
            ev = by_uid.get(str(lk["event_uid"]))
            if ev is None or ev.is_recurring:
                continue
            provider = str(lk["provider"])
            cal_url = str(lk["calendar_url"])
            base_etag = str(lk["remote_etag"])
            raw_base = lk.get("remote_snapshot")
            base_snap: dict[str, SnapshotValue] = raw_base if isinstance(raw_base, dict) else {}

            cache_key = (provider, cal_url)
            if cache_key not in pulled_cache:
                try:
                    pulled = pull_remote_calendar(
                        provider=provider,
                        endpoint_url=cal_url,
                        username=user,
                        password=pwd,
                        bearer_token=bearer,
                        default_timezone=ev.timezone or "Asia/Ho_Chi_Minh",
                        allow_insecure_http=req.allow_insecure_http,
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                except Exception as exc:
                    raise HTTPException(
                        status_code=502,
                        detail=f"Không thể quét trôi dạt từ {provider}: {type(exc).__name__}",
                    ) from exc
                pulled_cache[cache_key] = {
                    it.event.uid: (it.event, it.remote_etag) for it in pulled.items
                }

            live_pair = pulled_cache[cache_key].get(ev.uid)
            if live_pair is None:
                del_n += 1
                items.append(
                    RemoteReconcileResult(
                        status="REMOTE_DELETED",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        live_remote_etag="",
                        etag_drifted=True,
                        base_snapshot=base_snap,
                        local_snapshot=ev.mutable_snapshot(),
                        message=f"Sự kiện không còn tồn tại trên {provider} (dừng an toàn).",
                    )
                )
                continue

            live_ev, live_etag = live_pair
            calc = compute_3way_remote_reconcile(base_snap, live_ev, ev)
            etag_drifted = bool(base_etag and live_etag and base_etag != live_etag) or bool(
                calc["remote_changed_fields"]
            )
            st = calc["status"]
            if st == "FAST_FORWARD_PUSH":
                ff_n += 1
            elif st == "SAFE_MERGE_AVAILABLE":
                sm_n += 1
            elif st == "CONFLICT_STOPPED":
                cf_n += 1
            else:
                utd_n += 1
                if not etag_drifted:
                    continue

            items.append(
                RemoteReconcileResult(
                    status=st,
                    provider=provider,
                    event_id=ev.id,
                    base_etag=base_etag,
                    live_remote_etag=live_etag,
                    etag_drifted=etag_drifted,
                    remote_changed_fields=calc["remote_changed_fields"],
                    local_changed_fields=calc["local_changed_fields"],
                    conflicting_fields=calc["conflicting_fields"],
                    base_snapshot=base_snap,
                    live_remote_snapshot=calc["live_remote_snapshot"],
                    local_snapshot=calc["local_snapshot"],
                    merged_snapshot=calc["merged_snapshot"],
                    message=f"{st} ({provider})",
                )
            )

        logger.info(
            "remote_queue_reconcile_preview linked=%d ff=%d safe_merge=%d conflicts=%d deleted=%d",
            len(links),
            ff_n,
            sm_n,
            cf_n,
            del_n,
        )
        return RemoteQueueReconcilePreviewResult(
            total_linked=len(links),
            checked_count=ff_n + sm_n + cf_n + del_n + utd_n,
            fast_forward_count=ff_n,
            safe_merge_count=sm_n,
            conflict_count=cf_n,
            remote_deleted_count=del_n,
            up_to_date_count=utd_n,
            items=items,
        )

    @app.post("/api/integrations/queue/reconcile-push", response_model=RemoteQueueReconcilePushResult)
    def remote_queue_reconcile_push(
        req: RemoteQueueReconcilePushRequest,
    ) -> RemoteQueueReconcilePushResult:
        """Batch 3-way drift-aware push with Dry-Run, expected_live_etag TOCTOU guard, and shared batch_id rollback."""
        import uuid as _uuid

        batch_id = str(_uuid.uuid4())
        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
        except ValueError as exc:
            return RemoteQueueReconcilePushResult(
                batch_id=batch_id,
                dry_run=req.dry_run,
                rejected_count=len(req.items),
                results=[
                    RemoteReconcileResult(
                        status="REJECTED",
                        event_id=it.event_id,
                        message=str(exc),
                    )
                    for it in req.items
                ],
            )

        out_results: list[RemoteReconcileResult] = []
        pushed_n = dry_n = cf_n = del_n = rej_n = 0

        for it in req.items:
            ev = store.get_event(it.event_id)
            if ev is None:
                rej_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="REJECTED",
                        event_id=it.event_id,
                        message="Không tìm thấy cuộc hẹn trong bản lịch.",
                    )
                )
                continue
            lk = store.get_caldav_link(ev.uid)
            if lk is None or bool(lk["read_only"]) or ev.is_recurring:
                rej_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="REJECTED",
                        provider=str(lk["provider"]) if lk else "",
                        event_id=ev.id,
                        message="Nguồn lịch chỉ đọc, chưa liên kết hoặc là lịch lặp lại.",
                    )
                )
                continue

            provider = str(lk["provider"])
            base_etag = str(lk["remote_etag"])
            raw_base = lk.get("remote_snapshot")
            base_snap: dict[str, SnapshotValue] = raw_base if isinstance(raw_base, dict) else {}

            try:
                live_ev, live_etag = fetch_live_remote_event(
                    provider=provider,
                    calendar_url=str(lk["calendar_url"]),
                    remote_href=str(lk["remote_href"]),
                    event_uid=ev.uid,
                    username=user,
                    password=pwd,
                    bearer_token=bearer,
                    default_timezone=ev.timezone or "Asia/Ho_Chi_Minh",
                    allow_insecure_http=req.allow_insecure_http,
                )
            except ValueError as exc:
                rej_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="REJECTED",
                        provider=provider,
                        event_id=ev.id,
                        message=str(exc),
                    )
                )
                continue
            except Exception as exc:
                rej_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="REJECTED",
                        provider=provider,
                        event_id=ev.id,
                        message=f"Lỗi kiểm tra {provider}: {type(exc).__name__}",
                    )
                )
                continue

            if live_ev is None:
                del_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="REMOTE_DELETED",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        etag_drifted=True,
                        message=f"Sự kiện không còn trên {provider} — dừng an toàn.",
                    )
                )
                if req.stop_on_conflict:
                    break
                continue

            calc = compute_3way_remote_reconcile(
                base_snap, live_ev, ev, approved_fields=it.approved_fields
            )
            etag_drifted = bool(base_etag and live_etag and base_etag != live_etag) or bool(
                calc["remote_changed_fields"]
            )

            # TOCTOU guard against stale preview ETag
            if it.expected_live_etag and live_etag and it.expected_live_etag != live_etag:
                cf_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="CONFLICT_STOPPED",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        live_remote_etag=live_etag,
                        etag_drifted=True,
                        remote_changed_fields=calc["remote_changed_fields"],
                        local_changed_fields=calc["local_changed_fields"],
                        conflicting_fields=calc["conflicting_fields"],
                        message="Lịch ngoài tiếp tục thay đổi sau bản xem trước hàng đợi — dừng an toàn (0 ghi).",
                    )
                )
                if req.stop_on_conflict:
                    break
                continue

            # Conflict or unapproved 3-way merge -> stop safely
            if calc["conflicting_fields"] or (
                calc["status"] == "SAFE_MERGE_AVAILABLE" and not it.allow_safe_merge
            ):
                cf_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="CONFLICT_STOPPED",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        live_remote_etag=live_etag,
                        etag_drifted=etag_drifted,
                        remote_changed_fields=calc["remote_changed_fields"],
                        local_changed_fields=calc["local_changed_fields"],
                        conflicting_fields=calc["conflicting_fields"],
                        merged_snapshot=calc["merged_snapshot"],
                        message=(
                            "Xung đột cùng trường — đã dừng an toàn với 0 ghi HTTP."
                            if calc["conflicting_fields"]
                            else "Có trôi dạt khác trường nhưng chưa bật allow_safe_merge — dừng an toàn."
                        ),
                    )
                )
                if req.stop_on_conflict:
                    break
                continue

            if req.dry_run:
                dry_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="DRY_RUN",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        live_remote_etag=live_etag,
                        etag_drifted=etag_drifted,
                        remote_changed_fields=calc["remote_changed_fields"],
                        local_changed_fields=calc["local_changed_fields"],
                        merged_snapshot=calc["merged_snapshot"],
                        message=f"[Dry-Run · 0 ghi] Sẵn sàng đẩy/gộp an toàn lên {provider}.",
                    )
                )
                continue

            if not req.allow_write or not req.confirm_merge:
                rej_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="REJECTED",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        live_remote_etag=live_etag,
                        message="Cần bật allow_write=True và confirm_merge=True trước khi đẩy đợt.",
                    )
                )
                continue

            merged_ev: CalendarEvent = calc["merged_event"]
            out = push_remote_event(
                provider=provider,
                event=merged_ev,
                remote_href=str(lk["remote_href"]),
                remote_etag=live_etag or base_etag,
                allow_write=True,
                confirm_push=True,
                username=user,
                password=pwd,
                bearer_token=bearer,
                allow_insecure_http=req.allow_insecure_http,
                approved_fields=it.approved_fields,
            )
            if out.status == "CONFLICT_STOPPED":
                cf_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="CONFLICT_STOPPED",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        live_remote_etag=live_etag,
                        etag_drifted=True,
                        message=out.message,
                    )
                )
                if req.stop_on_conflict:
                    break
                continue
            if out.status != "APPLIED" or not out.new_etag:
                rej_n += 1
                out_results.append(
                    RemoteReconcileResult(
                        status="REJECTED",
                        provider=provider,
                        event_id=ev.id,
                        base_etag=base_etag,
                        live_remote_etag=live_etag,
                        message=out.message,
                    )
                )
                continue

            merged_after_snap = merged_ev.mutable_snapshot()
            audit_rec = store.record_remote_push(
                event_id=ev.id,
                event_uid=ev.uid,
                provider=provider,
                remote_href=str(lk["remote_href"]),
                before_etag=live_etag or base_etag,
                after_etag=out.new_etag,
                before_snapshot=live_ev.mutable_snapshot(),
                after_snapshot=merged_after_snap,
                status="APPLIED",
                batch_id=batch_id,
            )
            store.save_caldav_link(
                event_uid=ev.uid,
                calendar_url=str(lk["calendar_url"]),
                remote_href=str(lk["remote_href"]),
                remote_etag=out.new_etag,
                read_only=False,
                provider=provider,
                remote_snapshot=merged_after_snap,
            )
            if calc["remote_changed_fields"]:
                store.manual_update_event(
                    ev.id,
                    EventManualUpdateRequest(
                        summary=merged_ev.summary,
                        start_at=merged_ev.start_at,
                        end_at=merged_ev.end_at,
                        location=merged_ev.location,
                        notes=merged_ev.notes,
                        relative_reminder_minutes=merged_ev.relative_reminder_minutes,
                    ),
                )
            pushed_n += 1
            out_results.append(
                RemoteReconcileResult(
                    status="MERGED_AND_PUSHED",
                    provider=provider,
                    event_id=ev.id,
                    base_etag=base_etag,
                    live_remote_etag=live_etag,
                    etag_drifted=etag_drifted,
                    remote_changed_fields=calc["remote_changed_fields"],
                    local_changed_fields=calc["local_changed_fields"],
                    merged_snapshot=calc["merged_snapshot"],
                    push_id=audit_rec.push_id,
                    new_etag=out.new_etag,
                    message=f"Đã đẩy/gộp an toàn lên {provider} (batch={batch_id[:8]}).",
                )
            )

        logger.info(
            "remote_queue_reconcile_push batch=%s dry_run=%s pushed=%d dry=%d conflicts=%d deleted=%d rejected=%d",
            batch_id[:8],
            req.dry_run,
            pushed_n,
            dry_n,
            cf_n,
            del_n,
            rej_n,
        )
        return RemoteQueueReconcilePushResult(
            batch_id=batch_id,
            dry_run=req.dry_run,
            pushed_count=pushed_n,
            dry_run_count=dry_n,
            conflict_count=cf_n,
            remote_deleted_count=del_n,
            rejected_count=rej_n,
            results=out_results,
        )

    @app.post("/api/integrations/queue/push", response_model=RemoteQueuePushResult)
    def remote_queue_push(req: RemoteQueuePushRequest) -> RemoteQueuePushResult:
        import uuid as _uuid

        batch_id = str(_uuid.uuid4())
        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
        except ValueError as exc:
            return RemoteQueuePushResult(
                batch_id=batch_id,
                dry_run=req.dry_run,
                rejected_count=len(req.items),
                results=[
                    CalDavPushResult(
                        status=ApplyStatus.REJECTED,
                        event_id=it.event_id,
                        dry_run=req.dry_run,
                        message=str(exc),
                    )
                    for it in req.items
                ],
            )

        results: list[CalDavPushResult] = []
        applied_count = 0
        dry_run_count = 0
        conflict_count = 0
        rejected_count = 0
        halted_conflict = False

        for item in req.items:
            if halted_conflict:
                rejected_count += 1
                results.append(
                    CalDavPushResult(
                        status=ApplyStatus.REJECTED,
                        event_id=item.event_id,
                        dry_run=req.dry_run,
                        message="Đã dừng hàng đợi sau khi gặp xung đột ETag 412 ở mục trước (stop_on_conflict=True).",
                    )
                )
                continue
            res = _execute_remote_push_one(
                event_id=item.event_id,
                allow_write=req.allow_write,
                confirm_push=req.confirm_push,
                dry_run=req.dry_run,
                approved_fields=item.approved_fields,
                username=user,
                password=pwd,
                bearer_token=bearer,
                allow_insecure_http=req.allow_insecure_http,
                batch_id=batch_id,
            )
            results.append(res)
            if res.status == ApplyStatus.APPLIED:
                applied_count += 1
            elif res.status == ApplyStatus.DRY_RUN:
                dry_run_count += 1
            elif res.status == ApplyStatus.CONFLICT_STOPPED:
                conflict_count += 1
                if req.stop_on_conflict:
                    halted_conflict = True
            else:
                rejected_count += 1

        logger.info(
            "remote_queue_push dry_run=%s applied=%d conflict=%d rejected=%d",
            req.dry_run,
            applied_count,
            conflict_count,
            rejected_count,
        )
        return RemoteQueuePushResult(
            batch_id=batch_id,
            dry_run=req.dry_run,
            applied_count=applied_count,
            dry_run_count=dry_run_count,
            conflict_count=conflict_count,
            rejected_count=rejected_count,
            results=results,
        )

    @app.post("/api/integrations/queue/rollback", response_model=RemoteQueueRollbackResult)
    def remote_queue_rollback(req: RemoteQueueRollbackRequest) -> RemoteQueueRollbackResult:
        try:
            bearer, user, pwd = resolve_local_token_file(
                req.token_file,
                bearer_token=req.bearer_token,
                username=req.username,
                password=req.password,
            )
        except ValueError as exc:
            return RemoteQueueRollbackResult(
                batch_id=req.batch_id,
                rejected_count=1,
                results=[
                    RemoteRollbackResult(
                        status=ApplyStatus.REJECTED,
                        push_id="",
                        event_id="",
                        message=str(exc),
                    )
                ],
            )

        recs = store.list_remote_push_audit_by_batch(req.batch_id)
        if not recs:
            return RemoteQueueRollbackResult(
                batch_id=req.batch_id,
                rejected_count=1,
                results=[
                    RemoteRollbackResult(
                        status=ApplyStatus.REJECTED,
                        push_id="",
                        event_id="",
                        message="Không tìm thấy bản ghi đẩy lịch ngoài nào thuộc đợt (batch_id) này.",
                    )
                ],
            )

        results: list[RemoteRollbackResult] = []
        rolled_back_count = 0
        conflict_count = 0
        rejected_count = 0
        for rec in recs:
            res = _execute_remote_rollback_one(
                push_id=rec.push_id,
                allow_write=req.allow_write,
                confirm_rollback=req.confirm_rollback,
                username=user,
                password=pwd,
                bearer_token=bearer,
                allow_insecure_http=req.allow_insecure_http,
            )
            results.append(res)
            if res.status == ApplyStatus.APPLIED:
                rolled_back_count += 1
            elif res.status == ApplyStatus.CONFLICT_STOPPED:
                conflict_count += 1
            else:
                rejected_count += 1

        return RemoteQueueRollbackResult(
            batch_id=req.batch_id,
            rolled_back_count=rolled_back_count,
            conflict_count=conflict_count,
            rejected_count=rejected_count,
            results=results,
        )

    @app.get("/api/reminders/upcoming", response_model=list[ScheduledReminder])
    def list_upcoming_reminders(
        within_minutes: int = 1440,
        now_iso: str | None = None,
    ) -> list[ScheduledReminder]:
        now = (
            datetime.fromisoformat(now_iso)
            if now_iso
            else datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
        )
        fired = store.get_fired_reminder_keys()
        actions = store.get_reminder_actions()
        return compute_upcoming_reminders(
            store.list_events(),
            now,
            window_minutes=max(0, min(within_minutes, 43200)),
            lookback_minutes=5,
            fired_keys=fired,
            reminder_actions=actions,
        )

    @app.post("/api/reminders/snooze", response_model=ReminderActionResult)
    def snooze_reminder(req: ReminderSnoozeRequest) -> ReminderActionResult:
        try:
            now = (
                datetime.fromisoformat(req.now_iso)
                if req.now_iso
                else datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="now_iso không đúng định dạng ISO-8601."
            ) from exc
        target_dt = now + timedelta(minutes=req.snooze_minutes)
        snooze_iso = target_dt.isoformat()
        store.snooze_reminder(req.reminder_key, snooze_iso)
        logger.info("reminder_snooze minutes=%d", req.snooze_minutes)
        return ReminderActionResult(
            reminder_key=req.reminder_key,
            action="SNOOZED",
            snoozed_until=snooze_iso,
            message=f"Đã tạm hoãn nhắc việc thêm {req.snooze_minutes} phút (không sửa giờ lịch gốc).",
        )

    @app.post("/api/reminders/dismiss", response_model=ReminderActionResult)
    def dismiss_reminder(req: ReminderDismissRequest) -> ReminderActionResult:
        store.dismiss_reminder(req.reminder_key)
        logger.info("reminder_dismiss ok=true")
        return ReminderActionResult(
            reminder_key=req.reminder_key,
            action="DISMISSED",
            snoozed_until=None,
            message="Đã đánh dấu xong nhắc việc này (sẽ tự kích hoạt lại nếu bạn dời giờ cuộc hẹn).",
        )

    @app.post("/api/reminders/check-due", response_model=CheckRemindersResult)
    def check_due_reminders(req: CheckRemindersRequest) -> CheckRemindersResult:
        try:
            now = (
                datetime.fromisoformat(req.now_iso)
                if req.now_iso
                else datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="now_iso không đúng định dạng ISO-8601."
            ) from exc

        fired = store.get_fired_reminder_keys()
        actions = store.get_reminder_actions()
        due_all = compute_upcoming_reminders(
            store.list_events(),
            now,
            window_minutes=0,
            lookback_minutes=max(0, min(req.lookback_minutes, 120)),
            fired_keys=fired,
            reminder_actions=actions,
        )
        newly_due: list[ScheduledReminder] = []
        suppressed = 0
        dispatched = 0
        for rem in due_all:
            if rem.already_fired:
                suppressed += 1
                continue
            inserted = store.mark_reminder_fired(rem.reminder_key, rem.event_id)
            if not inserted:
                suppressed += 1
                continue
            if req.dispatch_system_notification:
                body = f"Sắp diễn ra trong {rem.offset_minutes} phút" + (
                    f" · {rem.location}" if rem.location else ""
                )
                if notify_windows_toast(f"SlotMend: {rem.summary}", body):
                    dispatched += 1
            else:
                dispatched += 1
            newly_due.append(rem.model_copy(update={"already_fired": True}))

        logger.info(
            "reminders_check due=%d suppressed=%d dispatched=%d",
            len(newly_due),
            suppressed,
            dispatched,
        )
        return CheckRemindersResult(
            checked_at=now.isoformat(),
            due_reminders=newly_due,
            dispatched_count=dispatched,
            suppressed_duplicate_count=suppressed,
        )

    @app.post("/api/backup/export")
    def export_encrypted_backup(req: BackupExportRequest) -> Response:
        snapshot = store.export_state_snapshot()
        try:
            blob = encrypt_backup_payload(snapshot, req.passphrase)
        except BackupError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        logger.info(
            "backup_export events=%d revisions=%d bytes=%d",
            len(snapshot["events"]),
            len(snapshot["revisions"]),
            len(blob),
        )
        return Response(
            content=blob,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="slotmend-backup.smbak"',
                "X-SlotMend-Events-Count": str(len(snapshot["events"])),
                "X-SlotMend-Revisions-Count": str(len(snapshot["revisions"])),
            },
        )

    @app.post("/api/backup/restore", response_model=BackupRestoreResult)
    async def restore_encrypted_backup(
        file: Annotated[UploadFile, File(...)],
        passphrase: Annotated[str, Form(...)],
    ) -> BackupRestoreResult:
        raw = await file.read()
        if len(raw) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Tệp sao lưu vượt quá giới hạn 25 MB.")
        try:
            state_data = decrypt_backup_payload(raw, passphrase)
        except BackupAuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except (BackupFormatError, BackupError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            counts = store.restore_state_snapshot(state_data)
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Dữ liệu bản sao lưu không hợp lệ; cơ sở dữ liệu hiện tại được giữ nguyên ({type(exc).__name__}).",
            ) from exc

        logger.info(
            "backup_restore events=%d revisions=%d links=%d",
            counts["events_restored"],
            counts["revisions_restored"],
            counts["links_restored"],
        )
        return BackupRestoreResult(
            events_restored=counts["events_restored"],
            revisions_restored=counts["revisions_restored"],
            links_restored=counts["links_restored"],
            fired_reminders_restored=counts["fired_reminders_restored"],
            message=(
                f"Đã khôi phục an toàn {counts['events_restored']} cuộc hẹn và "
                f"{counts['revisions_restored']} bản ghi lịch sử hoàn tác."
            ),
        )

    @app.get("/api/storage/integrity", response_model=StorageIntegrityReport)
    def storage_integrity() -> StorageIntegrityReport:
        report = check_sqlite_file_integrity(store.db_path)
        logger.info(
            "storage_integrity healthy=%s schema=%d fk_violations=%d",
            report.healthy,
            report.schema_version,
            report.foreign_key_violations,
        )
        return report

    @app.post("/api/storage/recover-from-backup", response_model=StorageRecoveryResult)
    async def storage_recover_from_backup(
        file: Annotated[UploadFile, File(...)],
        passphrase: Annotated[str, Form(...)],
    ) -> StorageRecoveryResult:
        raw = await file.read()
        if len(raw) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Tệp sao lưu vượt quá giới hạn 25 MB.")
        store.close()
        try:
            res = recover_db_from_encrypted_backup(store.db_path, raw, passphrase)
        except BackupAuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except (BackupFormatError, BackupError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Không thể khôi phục cơ sở dữ liệu ({type(exc).__name__}).",
            ) from exc
        logger.info(
            "storage_recovery recovered=%s events=%d revisions=%d",
            res.recovered,
            res.events_restored,
            res.revisions_restored,
        )
        return res

    @app.get("/api/watcher/status", response_model=ChatWatcherStatus)
    def watcher_status() -> ChatWatcherStatus:
        return chat_watcher.get_status()

    @app.post("/api/watcher/config", response_model=ChatWatcherStatus)
    def watcher_configure(cfg: ChatWatcherConfig) -> ChatWatcherStatus:
        try:
            return chat_watcher.configure(cfg)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/watcher/ingest", response_model=ChatIngestResult)
    def watcher_ingest(req: ChatIngestRequest) -> ChatIngestResult:
        return chat_watcher.ingest_chat(req)

    @app.post("/api/watcher/activities/clear", response_model=ChatWatcherStatus)
    def watcher_clear_activities() -> ChatWatcherStatus:
        chat_watcher.reset_state()
        return chat_watcher.get_status()

    return app


app = create_app()
