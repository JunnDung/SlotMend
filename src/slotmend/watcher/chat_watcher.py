"""100% local chat watcher (clipboard + local chat file / screenshot folder) with safe Auto-Pilot.

Privacy & safety guarantees:
- Opt-in only (disabled by default until user enables it explicitly).
- Strictly local: never touches remote accounts, never sends telemetry or chat text over the network.
- Never logs chat text, speaker names, locations, or personal file paths.
- Deduplicates messages with SHA-256 hashes and ignores non-scheduling clipboard noise (URLs, JSON, code).
- In Auto-Pilot mode (`auto_apply=True`), only auto-creates / auto-updates when outcome is unambiguous,
  zero schedule conflicts exist, and target is not a recurring series; every auto action records an
  atomic `revision_id` for 1-click Undo.
"""

from __future__ import annotations

import ctypes
import hashlib
import io
import logging
import re
import sys
import threading
import uuid
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import (
    AnalyzeChatRequest,
    ApplyStatus,
    CalendarEvent,
    ChatIngestRequest,
    ChatIngestResult,
    ChatWatchActivityItem,
    ChatWatcherConfig,
    ChatWatcherStatus,
    Proposal,
    ProposalOutcome,
)
from slotmend.detection.matcher import _normalize, _tokens
from slotmend.detection.multi_event import analyze_multi_event_chat
from slotmend.ocr.vision_ocr import extract_chat_from_image
from slotmend.reminders.scheduler import notify_windows_toast

logger = logging.getLogger("slotmend.watcher")

_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_FILE_CHUNK_BYTES = 64 * 1024

_NOISE_URL_ONLY_RE = re.compile(r"^\s*https?://\S+\s*$", re.IGNORECASE)
_CODE_LIKE_RE = re.compile(
    r"^\s*(?:\{|\[|def\s+\w+|class\s+\w+|import\s+\w+|from\s+\w+\s+import|SELECT\s+|CREATE\s+TABLE|<!DOCTYPE|<html)",
    re.IGNORECASE,
)

_SCHEDULING_SIGNAL_RE = re.compile(
    r"(?:"
    r"\b\d{1,2}\s*(?:h|g|:|giờ|gio|rưỡi|ruoi)\s*(?:\d{1,2}|rưỡi|ruoi|kém|kem)?|"
    r"\b\d{1,2}\s*/\s*\d{1,2}\b|"
    r"\b(?:thứ|thu)\s*(?:hai|ba|tư|tu|năm|nam|sáu|sau|bảy|bay|[2-7])\b|"
    r"\b(?:chủ\s*nhật|chu\s*nhat|cn|t[2-7])\b|"
    r"\b(?:hôm\s*nay|hom\s*nay|ngày\s*mai|ngay\s*mai|ngày\s*mốt|ngay\s*mot|ngày\s*kia|ngay\s*kia|tuần\s*sau|tuan\s*sau|tháng\s*sau|thang\s*sau|mùng\s*\d|mung\s*\d|nửa\s*đêm|nua\s*dem|giữa\s*trưa|giua\s*trua)\b|"
    r"\b(?:dời|doi|đổi|chuyển|chuyen|lùi|lui|sớm\s*hơn|som\s*hon|trễ\s*hơn|tre\s*hon|hủy|huỷ|huy|bể\s*kèo|be\s*keo|hủy\s*kèo|nhắc\s*trước|nhac\s*truoc|nhắc\s*sớm|nhac\s*som|báo\s*sớm|bao\s*som|lên\s*lịch|len\s*lich|đặt\s*lịch|dat\s*lich|tạo\s*lịch|tao\s*lich)\b|"
    r"\b(?:họp|hop|ăn\s*tối|an\s*toi|ăn\s*trưa|an\s*trua|ăn\s*lẩu|an\s*lau|cà\s*phê|ca\s*phe|cafe|hẹn|hen|khám|kham|gặp|gap|đá\s*bóng|da\s*bong|google\s*meet|zoom|teams)\b"
    r")",
    re.IGNORECASE,
)


def looks_like_scheduling_chat(text: str, events: list[CalendarEvent] | None = None) -> bool:
    """Fast heuristic filter so copying ordinary URLs/code/paragraphs never triggers false positives."""
    cleaned = text.strip()
    if len(cleaned) < 8 or len(cleaned) > 4000:
        return False
    if _NOISE_URL_ONLY_RE.match(cleaned) or _CODE_LIKE_RE.match(cleaned):
        return False
    if _SCHEDULING_SIGNAL_RE.search(cleaned):
        return True
    if events:
        norm = _normalize(cleaned)
        toks = _tokens(cleaned)
        for ev in events:
            s_norm = _normalize(ev.summary)
            if s_norm and len(s_norm) >= 4 and s_norm in norm:
                return True
            s_toks = _tokens(ev.summary)
            if len(s_toks) >= 2 and len(s_toks & toks) >= 2:
                return True
    return False


def read_windows_clipboard_text() -> str | None:
    """Read CF_UNICODETEXT from local Windows clipboard safely (0 external deps, 64-bit safe)."""
    if sys.platform != "win32":
        return None
    cf_unicodetext = 13
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
    user32.IsClipboardFormatAvailable.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int

    if not user32.IsClipboardFormatAvailable(cf_unicodetext):
        return None
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(cf_unicodetext)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            text = ctypes.wstring_at(ptr)
            return str(text) if text else None
        finally:
            kernel32.GlobalUnlock(handle)
    except Exception:
        return None
    finally:
        with suppress(Exception):
            user32.CloseClipboard()


def read_windows_clipboard_image_png() -> bytes | None:
    """Read a screenshot image from the local Windows clipboard (e.g. Win+Shift+S) as PNG bytes."""
    if sys.platform != "win32":
        return None
    try:
        from PIL import Image, ImageGrab  # type: ignore[import-not-found]

        grabbed = ImageGrab.grabclipboard()
        if isinstance(grabbed, Image.Image):
            buf = io.BytesIO()
            grabbed.save(buf, format="PNG")
            raw = buf.getvalue()
            return raw if 0 < len(raw) <= _MAX_IMAGE_BYTES else None
    except Exception:
        return None
    return None


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _preview_line(text: str, max_len: int = 120) -> str:
    one_line = " ".join(text.strip().split())
    if len(one_line) <= max_len:
        return one_line
    return one_line[: max_len - 1].rstrip() + "…"


class LocalChatWatcher:
    """Background daemon that monitors local clipboard & optional chat file/screenshot folder."""

    def __init__(
        self,
        store: CalendarStore,
        *,
        clipboard_reader: Callable[[], str | None] | None = None,
        clipboard_image_reader: Callable[[], bytes | None] | None = None,
        ocr_extractor: Callable[[bytes], str | None] | None = None,
        notifier: Callable[[str, str], bool] | None = None,
    ) -> None:
        self._store = store
        self._clipboard_reader = clipboard_reader or read_windows_clipboard_text
        self._clipboard_image_reader = clipboard_image_reader or read_windows_clipboard_image_png
        self._ocr_extractor = ocr_extractor
        self._notifier = notifier or notify_windows_toast
        self._lock = threading.RLock()
        self._config = ChatWatcherConfig()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._seen_hashes: deque[str] = deque(maxlen=256)
        self._seen_hash_set: set[str] = set()
        self._recent_activities: deque[ChatWatchActivityItem] = deque(maxlen=40)
        self._items_processed = 0
        self._auto_applied_count = 0
        self._pending_review_count = 0
        self._last_checked_at: str | None = None
        self._last_error: str | None = None
        self._activity_seq = 0

        # File/folder tracking cursors
        self._watched_path_resolved: Path | None = None
        self._file_offset: int = 0
        self._seen_images: set[str] = set()

    def _remember_hash(self, h: str) -> bool:
        """Return True if hash is brand-new and recorded; False if already seen."""
        if h in self._seen_hash_set:
            return False
        if len(self._seen_hashes) == self._seen_hashes.maxlen:
            oldest = self._seen_hashes.popleft()
            self._seen_hash_set.discard(oldest)
        self._seen_hashes.append(h)
        self._seen_hash_set.add(h)
        return True

    def _validate_watch_path(self, raw_path: str | None) -> Path | None:
        if raw_path is None or not raw_path.strip():
            return None
        cleaned = raw_path.strip()
        if any(ch in cleaned for ch in ("\x00", "\r", "\n")):
            raise ValueError("Đường dẫn theo dõi chứa ký tự điều khiển không hợp lệ.")
        p = Path(cleaned).expanduser()
        if not p.exists():
            raise ValueError("Không tìm thấy tệp hoặc thư mục cần theo dõi trên máy.")
        if not (p.is_file() or p.is_dir()):
            raise ValueError("Đường dẫn theo dõi phải là tệp văn bản (.txt/.log) hoặc thư mục ảnh chụp.")
        return p.resolve()

    def load_persisted_config(self) -> ChatWatcherStatus:
        """Restore saved watcher preferences from SQLite on app startup (defaults to disabled on fresh DB)."""
        raw = self._store.get_setting("watcher_config")
        if not raw:
            return self.get_status()
        try:
            cfg = ChatWatcherConfig.model_validate(raw)
        except Exception:
            return self.get_status()
        # If persisted watch_file_path no longer exists, drop it safely rather than failing startup
        if cfg.watch_file_path:
            try:
                self._validate_watch_path(cfg.watch_file_path)
            except ValueError:
                cfg = cfg.model_copy(update={"watch_file_path": None})
        return self.configure(cfg, persist=False)

    def configure(self, new_config: ChatWatcherConfig, *, persist: bool = True) -> ChatWatcherStatus:
        """Update watcher config atomically, persist to SQLite, and start/stop the background loop."""
        resolved = self._validate_watch_path(new_config.watch_file_path)
        with self._lock:
            was_running = self._thread is not None and self._thread.is_alive()
            self._config = new_config.model_copy(
                update={"watch_file_path": str(resolved) if resolved is not None else None}
            )
            self._last_error = None

            # Initialize baseline cursors when enabling or changing watched path so old data isn't replayed
            if new_config.enabled:
                if new_config.watch_clipboard and not was_running:
                    with suppress(Exception):
                        cur_clip = self._clipboard_reader()
                        if cur_clip and cur_clip.strip():
                            self._remember_hash(_text_hash(cur_clip))
                if new_config.watch_clipboard_images and not was_running:
                    with suppress(Exception):
                        cur_img = self._clipboard_image_reader()
                        if cur_img:
                            self._remember_hash("img:" + hashlib.sha256(cur_img).hexdigest())
                if resolved != self._watched_path_resolved:
                    self._watched_path_resolved = resolved
                    self._file_offset = 0
                    self._seen_images.clear()
                    if resolved is not None:
                        if resolved.is_file():
                            with suppress(OSError):
                                self._file_offset = resolved.stat().st_size
                        elif resolved.is_dir():
                            with suppress(OSError):
                                self._seen_images = {
                                    f.name for f in resolved.iterdir() if f.is_file() and f.suffix.lower() in _IMAGE_EXTS
                                }
                self._start_locked()
            else:
                self._watched_path_resolved = resolved
                self._stop_locked()

            persisted_payload = self._config.model_dump()

        if persist:
            with suppress(Exception):
                self._store.set_setting("watcher_config", persisted_payload)

        logger.info(
            "watcher_config enabled=%s clipboard=%s clip_img=%s has_path=%s auto_create=%s auto_apply=%s",
            new_config.enabled,
            new_config.watch_clipboard,
            new_config.watch_clipboard_images,
            resolved is not None,
            new_config.auto_create_new,
            new_config.auto_apply,
        )
        return self.get_status()

    def _start_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="slotmend-chat-watcher",
            daemon=True,
        )
        self._thread.start()

    def _stop_locked(self) -> None:
        self._stop_event.set()
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)

    def stop(self) -> None:
        with self._lock:
            self._config = self._config.model_copy(update={"enabled": False})
            self._stop_locked()

    def reset_state(self) -> None:
        """Clear in-memory activity history & hash cache (called on local data wipe)."""
        with self._lock:
            self._seen_hashes.clear()
            self._seen_hash_set.clear()
            self._recent_activities.clear()
            self._items_processed = 0
            self._auto_applied_count = 0
            self._pending_review_count = 0
            self._last_error = None
            self._activity_seq += 1

    def mark_revision_undone(self, revision_id: str) -> None:
        with self._lock:
            changed = False
            for idx, item in enumerate(self._recent_activities):
                if item.revision_id == revision_id and not item.undone:
                    self._recent_activities[idx] = item.model_copy(update={"undone": True})
                    changed = True
            if changed:
                self._activity_seq += 1

    def get_status(self) -> ChatWatcherStatus:
        with self._lock:
            running = self._thread is not None and self._thread.is_alive() and self._config.enabled
            return ChatWatcherStatus(
                running=running,
                config=self._config.model_copy(),
                items_processed=self._items_processed,
                auto_applied_count=self._auto_applied_count,
                pending_review_count=self._pending_review_count,
                last_checked_at=self._last_checked_at,
                last_error=self._last_error,
                activity_seq=self._activity_seq,
                recent_activities=list(self._recent_activities),
            )

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            interval = 1.5
            try:
                self.poll_once()
                with self._lock:
                    interval = max(0.5, float(self._config.poll_interval_seconds))
            except Exception as exc:
                with self._lock:
                    self._last_error = f"Lỗi theo dõi cục bộ ({type(exc).__name__})."
            self._stop_event.wait(interval)

    def poll_once(self) -> list[ChatWatchActivityItem]:
        """Execute one deterministic poll cycle across enabled local sources (testable without sleep)."""
        with self._lock:
            cfg = self._config.model_copy()
            watched_path = self._watched_path_resolved
            self._last_checked_at = _utc_now_iso()

        if not cfg.enabled:
            return []

        created_activities: list[ChatWatchActivityItem] = []

        # 1. Clipboard source
        if cfg.watch_clipboard:
            clip_text: str | None = None
            with suppress(Exception):
                clip_text = self._clipboard_reader()
            if clip_text and clip_text.strip():
                h = _text_hash(clip_text)
                is_new = False
                with self._lock:
                    is_new = self._remember_hash(h)
                if is_new:
                    events = self._store.list_events()
                    if looks_like_scheduling_chat(clip_text, events):
                        res = self.ingest_chat(
                            ChatIngestRequest(
                                chat_text=clip_text,
                                source="clipboard",
                                reference_date=cfg.reference_date,
                                timezone=cfg.timezone,
                                allow_create_new=cfg.auto_create_new,
                                auto_apply=cfg.auto_apply,
                                auto_apply_cancel=cfg.auto_apply_cancel,
                            )
                        )
                        created_activities.extend(res.activities)

        # 1b. Clipboard image source (e.g., Win+Shift+S chat screenshot -> 100% offline local OCR)
        if cfg.watch_clipboard_images:
            clip_img: bytes | None = None
            with suppress(Exception):
                clip_img = self._clipboard_image_reader()
            if clip_img and 0 < len(clip_img) <= _MAX_IMAGE_BYTES:
                img_hash = "img:" + hashlib.sha256(clip_img).hexdigest()
                is_new_img = False
                with self._lock:
                    is_new_img = self._remember_hash(img_hash)
                if is_new_img:
                    ocr_text = self._extract_ocr_text(clip_img)
                    if ocr_text:
                        txt_hash = _text_hash(ocr_text)
                        with self._lock:
                            txt_new = self._remember_hash(txt_hash)
                        if txt_new:
                            events = self._store.list_events()
                            if looks_like_scheduling_chat(ocr_text, events):
                                res = self.ingest_chat(
                                    ChatIngestRequest(
                                        chat_text=ocr_text,
                                        source="clipboard_image",
                                        reference_date=cfg.reference_date,
                                        timezone=cfg.timezone,
                                        allow_create_new=cfg.auto_create_new,
                                        auto_apply=cfg.auto_apply,
                                        auto_apply_cancel=cfg.auto_apply_cancel,
                                    )
                                )
                                created_activities.extend(res.activities)

        # 2. Local text file or screenshot folder source
        if watched_path is not None and watched_path.exists():
            if watched_path.is_file():
                created_activities.extend(self._poll_text_file(watched_path, cfg))
            elif watched_path.is_dir():
                created_activities.extend(self._poll_image_folder(watched_path, cfg))

        return created_activities

    def _poll_text_file(self, path: Path, cfg: ChatWatcherConfig) -> list[ChatWatchActivityItem]:
        try:
            size = path.stat().st_size
        except OSError:
            return []

        with self._lock:
            offset = self._file_offset
            if size < offset:
                # File truncated / rotated -> read from start
                offset = 0
            if size == offset:
                return []
            read_len = min(size - offset, _MAX_FILE_CHUNK_BYTES)
            try:
                with path.open("rb") as fh:
                    fh.seek(offset)
                    chunk = fh.read(read_len)
                self._file_offset = offset + len(chunk)
            except OSError:
                return []

        text = chunk.decode("utf-8", errors="ignore").strip()
        if not text:
            return []
        h = _text_hash(text)
        with self._lock:
            if not self._remember_hash(h):
                return []
        events = self._store.list_events()
        if not looks_like_scheduling_chat(text, events):
            return []
        res = self.ingest_chat(
            ChatIngestRequest(
                chat_text=text,
                source="file",
                reference_date=cfg.reference_date,
                timezone=cfg.timezone,
                allow_create_new=cfg.auto_create_new,
                auto_apply=cfg.auto_apply,
                auto_apply_cancel=cfg.auto_apply_cancel,
            )
        )
        return res.activities

    def _extract_ocr_text(self, raw_bytes: bytes) -> str | None:
        if self._ocr_extractor is not None:
            txt = self._ocr_extractor(raw_bytes)
            return txt.strip() if txt and txt.strip() else None
        ocr_res = extract_chat_from_image(raw_bytes, engine="auto")
        if not ocr_res.ok or not ocr_res.chat_text.strip():
            return None
        return ocr_res.chat_text.strip()

    def _poll_image_folder(self, folder: Path, cfg: ChatWatcherConfig) -> list[ChatWatchActivityItem]:
        new_files: list[Path] = []
        try:
            entries = sorted(
                (f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in _IMAGE_EXTS),
                key=lambda p: p.stat().st_mtime,
            )
        except OSError:
            return []

        with self._lock:
            for f in entries:
                if f.name not in self._seen_images:
                    self._seen_images.add(f.name)
                    new_files.append(f)

        out: list[ChatWatchActivityItem] = []
        for img_path in new_files[:4]:
            try:
                raw = img_path.read_bytes()
            except OSError:
                continue
            if not raw or len(raw) > _MAX_IMAGE_BYTES:
                continue
            ocr_text = self._extract_ocr_text(raw)
            if not ocr_text:
                continue
            h = _text_hash(ocr_text)
            with self._lock:
                if not self._remember_hash(h):
                    continue
            events = self._store.list_events()
            if not looks_like_scheduling_chat(ocr_text, events):
                continue
            res = self.ingest_chat(
                ChatIngestRequest(
                    chat_text=ocr_text,
                    source="image",
                    reference_date=cfg.reference_date,
                    timezone=cfg.timezone,
                    allow_create_new=cfg.auto_create_new,
                    auto_apply=cfg.auto_apply,
                    auto_apply_cancel=cfg.auto_apply_cancel,
                )
            )
            out.extend(res.activities)
        return out

    def ingest_chat(self, req: ChatIngestRequest) -> ChatIngestResult:
        """Analyze one incoming chat snippet, optionally auto-applying safe Create/Update proposals."""
        ref_date = (req.reference_date or "").strip() or date.today().isoformat()
        tz_name = (req.timezone or "").strip() or "Asia/Ho_Chi_Minh"
        events = self._store.list_events()

        batch = analyze_multi_event_chat(
            AnalyzeChatRequest(
                chat_text=req.chat_text,
                reference_date=ref_date,
                timezone=tz_name,
                engine_mode=req.engine_mode,
                allow_create_new=req.allow_create_new,
            ),
            events,
        )

        activities: list[ChatWatchActivityItem] = []
        saved_proposals: list[Proposal] = []
        auto_applied = 0
        pending_review = 0
        preview = _preview_line(req.chat_text)

        for prop in batch.proposals:
            self._store.save_proposal(prop)
            saved_proposals.append(prop)

            action_taken: Literal[
                "AUTO_CREATED",
                "AUTO_UPDATED",
                "AUTO_CANCELLED",
                "NEEDS_REVIEW",
                "SKIPPED_NO_CHANGE",
                "ALREADY_APPLIED",
            ] = "NEEDS_REVIEW"
            event_id = prop.target_event_id
            revision_id: str | None = None
            msg = ""

            can_auto = (
                req.auto_apply
                and len(prop.conflicts) == 0
                and not prop.detach_recurring_occurrence
                and (
                    prop.outcome in (ProposalOutcome.PROPOSE_CREATE, ProposalOutcome.PROPOSE_UPDATE)
                    or (req.auto_apply_cancel and prop.outcome == ProposalOutcome.PROPOSE_CANCEL)
                )
            )

            if prop.outcome == ProposalOutcome.NO_CHANGE:
                action_taken = "SKIPPED_NO_CHANGE"
                msg = "Hội thoại xác nhận giữ nguyên lịch hiện tại."
            elif can_auto:
                apply_res = self._store.apply_proposal(prop.proposal_id)
                if apply_res.status == ApplyStatus.APPLIED:
                    event_id = apply_res.event.id if apply_res.event else event_id
                    revision_id = apply_res.revision_id
                    auto_applied += 1
                    if prop.outcome == ProposalOutcome.PROPOSE_CREATE:
                        action_taken = "AUTO_CREATED"
                    elif prop.outcome == ProposalOutcome.PROPOSE_CANCEL:
                        action_taken = "AUTO_CANCELLED"
                    else:
                        action_taken = "AUTO_UPDATED"
                    msg = apply_res.message
                elif apply_res.status == ApplyStatus.ALREADY_APPLIED:
                    event_id = apply_res.event.id if apply_res.event else event_id
                    revision_id = apply_res.revision_id
                    action_taken = "ALREADY_APPLIED"
                    msg = apply_res.message
                else:
                    pending_review += 1
                    action_taken = "NEEDS_REVIEW"
                    msg = apply_res.message
            else:
                pending_review += 1
                action_taken = "NEEDS_REVIEW"
                if prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION:
                    msg = prop.clarification_question or "Cần bạn xác nhận thêm thông tin."
                elif prop.conflicts:
                    msg = f"Phát hiện {len(prop.conflicts)} xung đột giờ — tạm dừng tự lưu để bạn duyệt."
                elif prop.outcome == ProposalOutcome.PROPOSE_CANCEL:
                    msg = "Yêu cầu hủy lịch luôn chờ bạn xác nhận."
                elif prop.outcome == ProposalOutcome.PROPOSE_CREATE:
                    msg = f"Đề xuất tạo lịch mới '{prop.target_summary or 'Cuộc hẹn mới'}' — chờ bạn duyệt."
                else:
                    msg = f"Đề xuất cập nhật '{prop.target_summary or 'cuộc hẹn'}' — chờ bạn duyệt."

            item = ChatWatchActivityItem(
                activity_id=str(uuid.uuid4()),
                detected_at=_utc_now_iso(),
                source=req.source,
                preview=preview,
                outcome=prop.outcome.value,
                action_taken=action_taken,
                proposal_id=prop.proposal_id,
                event_id=event_id,
                revision_id=revision_id,
                target_summary=prop.target_summary,
                message=msg,
                undone=False,
            )
            activities.append(item)

        with self._lock:
            notify_enabled = bool(self._config.notify_on_auto_action)
            for item in activities:
                self._recent_activities.appendleft(item)
                self._items_processed += 1
                if item.action_taken in ("AUTO_CREATED", "AUTO_UPDATED", "AUTO_CANCELLED"):
                    self._auto_applied_count += 1
                elif item.action_taken == "NEEDS_REVIEW":
                    self._pending_review_count += 1
            self._activity_seq += 1

        if notify_enabled and auto_applied > 0:
            for item in activities:
                if item.action_taken in ("AUTO_CREATED", "AUTO_UPDATED", "AUTO_CANCELLED"):
                    title = (
                        "SlotMend: Đã tạo lịch mới"
                        if item.action_taken == "AUTO_CREATED"
                        else "SlotMend: Đã cập nhật lịch"
                    )
                    with suppress(Exception):
                        self._notifier(title, item.message)

        logger.info(
            "watcher_ingest source=%s proposals=%d auto_applied=%d pending_review=%d",
            req.source,
            len(saved_proposals),
            auto_applied,
            pending_review,
        )

        if auto_applied > 0 and pending_review == 0:
            summary_msg = f"Đã tự động cập nhật {auto_applied} cuộc hẹn theo câu chat (có thể Hoàn tác 1 chạm)."
        elif auto_applied > 0 and pending_review > 0:
            summary_msg = f"Đã tự động áp dụng {auto_applied} cuộc hẹn; còn {pending_review} mục cần bạn xem duyệt."
        elif pending_review > 0:
            summary_msg = f"Đã phân tích {pending_review} đề xuất từ đoạn chat — mời bạn xem duyệt."
        else:
            summary_msg = "Không có thay đổi lịch mới từ đoạn chat."

        return ChatIngestResult(
            is_multi_event=batch.is_multi_event,
            auto_applied_count=auto_applied,
            pending_review_count=pending_review,
            proposals=saved_proposals,
            activities=activities,
            message=summary_msg,
        )
