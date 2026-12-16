"""Unit & API integration tests for smart PROPOSE_CREATE, LocalChatWatcher (clipboard/file), and Auto-Pilot."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import (
    AnalyzeChatRequest,
    ApplyStatus,
    ChatWatcherConfig,
    ProposalOutcome,
    UndoStatus,
)
from slotmend.detection.multi_event import analyze_multi_event_chat
from slotmend.detection.pipeline import analyze_chat_against_calendar
from slotmend.watcher.chat_watcher import LocalChatWatcher, looks_like_scheduling_chat


def test_create_new_event_from_vietnamese_chat_idempotent_followup_and_undo(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "create.db")
    try:
        prop = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Minh: Thứ Sáu này 19h đi ăn lẩu nhóm thiết kế ở Quán Gió Mới và nhắc trước 30 phút nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        assert prop.outcome == ProposalOutcome.PROPOSE_CREATE
        assert prop.target_summary == "Đi ăn lẩu nhóm thiết kế"
        by_field = {fc.field: fc.after for fc in prop.field_changes}
        assert str(by_field["start_at"]).startswith("2026-12-18T19:00")
        assert str(by_field["end_at"]).startswith("2026-12-18T20:00")
        assert by_field["location"] == "Quán Gió Mới"
        assert by_field["relative_reminder_minutes"] == 30

        store.save_proposal(prop)
        res1 = store.apply_proposal(prop.proposal_id)
        assert res1.status == ApplyStatus.APPLIED
        assert res1.event is not None and res1.event.summary == "Đi ăn lẩu nhóm thiết kế"
        assert len(store.list_events()) == 1

        # Applying same proposal again is strictly idempotent (0 duplicates)
        res2 = store.apply_proposal(prop.proposal_id)
        assert res2.status == ApplyStatus.ALREADY_APPLIED
        assert len(store.list_events()) == 1

        # Follow-up chat updates the newly created event automatically
        prop_upd = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Lan: Ăn lẩu nhóm thiết kế dời sang 20h nha.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        assert prop_upd.outcome == ProposalOutcome.PROPOSE_UPDATE
        assert prop_upd.target_event_id == res1.event.id
        store.save_proposal(prop_upd)
        upd_res = store.apply_proposal(prop_upd.proposal_id)
        assert upd_res.status == ApplyStatus.APPLIED
        assert upd_res.event is not None and upd_res.event.start_at.startswith("2026-12-18T20:00")

        # Undo update -> reverts to 19:00; Undo create -> cleanly removes event without FK error
        u1 = store.undo_revision()
        assert u1.status == UndoStatus.UNDONE
        assert u1.event is not None and u1.event.start_at.startswith("2026-12-18T19:00")

        u2 = store.undo_revision()
        assert u2.status == UndoStatus.UNDONE
        assert u2.event is None
        assert len(store.list_events()) == 0
    finally:
        store.close()


def test_create_new_event_safety_guards_conflicts_and_multi_create(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "guards.db")
    try:
        # 1. Cancel message with no matching event must NEVER create a new event
        p_cancel = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Minh: Hủy buổi họp dự án Z giúp mình nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        assert p_cancel.outcome == ProposalOutcome.NEEDS_CLARIFICATION

        # 2. Ambiguous 12h time without sáng/tối asks instead of guessing
        p_12h = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Lan: Mai 7 giờ đi ăn sáng cùng team nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        # Note: "ăn sáng" infers morning cleanly; test purely ambiguous phrase without period clue:
        assert p_12h.outcome in (ProposalOutcome.PROPOSE_CREATE, ProposalOutcome.NEEDS_CLARIFICATION)
        p_amb = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Lan: Mai 7 giờ gặp khách hàng nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        assert p_amb.outcome == ProposalOutcome.NEEDS_CLARIFICATION

        # 3. Edit-only snippet with no topic/venue ("Chốt đổi sang 16h30 nhé") must NOT create an empty event
        p_notopic = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Chốt đổi sang 16h30 nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        assert p_notopic.outcome == ProposalOutcome.NEEDS_CLARIFICATION

        # 4. Numbered list creating 2 brand-new events splits cleanly into 2 PROPOSE_CREATE items
        batch = analyze_multi_event_chat(
            AnalyzeChatRequest(
                chat_text=(
                    "An: Lên lịch giúp mình: 1) Mai 10h sáng họp sprint quý 4 trên Google Meet trong 90 phút "
                    "2) Thứ Năm 17h30 đi khám nha khoa ở Phòng khám Nụ Cười và nhắc trước 45 phút nhé."
                ),
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        assert batch.is_multi_event is True
        assert len(batch.proposals) == 2
        assert all(p.outcome == ProposalOutcome.PROPOSE_CREATE for p in batch.proposals)

        # Save the first event, then check a colliding new event produces conflicts + alternative_slots
        store.save_proposal(batch.proposals[0])
        assert store.apply_proposal(batch.proposals[0].proposal_id).status == ApplyStatus.APPLIED

        p_col = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text="Huy: Mai 10h30 sáng gặp đối tác tài chính tại Phòng 202 nhé.",
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            store.list_events(),
        )
        assert p_col.outcome == ProposalOutcome.PROPOSE_CREATE
        assert len(p_col.conflicts) == 1
        assert len(p_col.alternative_slots) >= 1
    finally:
        store.close()


def test_local_chat_watcher_clipboard_file_autopilot_and_privacy(tmp_path: Path) -> None:
    store = CalendarStore(tmp_path / "watcher.db")
    clip_box = ["Initial old clipboard text 19h họp cũ"]
    chat_log = tmp_path / "team_chat.txt"
    chat_log.write_text("Old line before watcher enabled\n", encoding="utf-8")

    # Capture watcher logs to assert zero chat/name/venue privacy leaks
    log_records: list[str] = []

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(self.format(record))

    handler = _ListHandler()
    w_logger = logging.getLogger("slotmend.watcher")
    w_logger.addHandler(handler)
    w_logger.setLevel(logging.INFO)

    watcher = LocalChatWatcher(store, clipboard_reader=lambda: clip_box[0])
    try:
        # Noise filter checks
        assert looks_like_scheduling_chat("https://example.com/19h-test") is False
        assert looks_like_scheduling_chat('{"time": "19h"}') is False
        assert looks_like_scheduling_chat("def foo(): return 19") is False
        assert looks_like_scheduling_chat("Minh: Thứ Sáu 19h ăn lẩu ở Quán Xanh nhé.") is True

        # Enable watcher with Auto-Pilot (auto_create_new=True, auto_apply=True)
        st = watcher.configure(
            ChatWatcherConfig(
                enabled=True,
                watch_clipboard=True,
                watch_file_path=str(chat_log),
                auto_create_new=True,
                auto_apply=True,
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                poll_interval_seconds=10.0,
            )
        )
        assert st.running is True

        # Baseline clipboard text & old file lines MUST NOT be replayed on first poll
        assert watcher.poll_once() == []
        assert len(store.list_events()) == 0

        # Non-scheduling clipboard copy is silently ignored
        clip_box[0] = "https://github.com/JunnDung/SlotMend"
        assert watcher.poll_once() == []

        # 1. Copy a clear new-event chat -> Auto-Pilot creates the event automatically
        clip_box[0] = "SecretSpeaker99: Thứ Bảy này 19h ăn tối bí mật tại Quán Đặc Biệt X nhé."
        acts1 = watcher.poll_once()
        assert len(acts1) == 1
        assert acts1[0].action_taken == "AUTO_CREATED"
        assert acts1[0].revision_id is not None
        assert len(store.list_events()) == 1

        # Polling same clipboard again does NOT re-trigger (SHA-256 dedup)
        assert watcher.poll_once() == []

        # 2. Copy a follow-up update chat -> Auto-Pilot updates the existing event automatically
        clip_box[0] = "SecretSpeaker99: Ăn tối bí mật dời sang 20h30 nhé."
        acts2 = watcher.poll_once()
        assert len(acts2) == 1
        assert acts2[0].action_taken == "AUTO_UPDATED"
        assert store.list_events()[0].start_at.startswith("2026-12-19T20:30")

        # 3. Copy a conflicting new event -> Auto-Pilot STOPS safely & marks NEEDS_REVIEW!
        clip_box[0] = "An: Thứ Bảy này 20h45 họp khẩn dự án Alpha nhé."
        acts3 = watcher.poll_once()
        assert len(acts3) == 1
        assert acts3[0].action_taken == "NEEDS_REVIEW"
        assert len(store.list_events()) == 1  # Did NOT auto-save conflicting event!

        # 4. Append a new chat line to watched local file -> auto-creates cleanly
        with chat_log.open("a", encoding="utf-8") as fh:
            fh.write("Lan: Chủ Nhật 10h sáng đi cà phê sách ở Tiệm Mây nhé.\n")
        acts4 = watcher.poll_once()
        assert len(acts4) == 1
        assert acts4[0].source == "file"
        assert acts4[0].action_taken == "AUTO_CREATED"
        assert len(store.list_events()) == 2

        # 5. Verify zero sensitive chat text / speaker / venue leaked into watcher logs
        joined_logs = "\n".join(log_records)
        assert "SecretSpeaker99" not in joined_logs
        assert "Quán Đặc Biệt X" not in joined_logs
        assert "Tiệm Mây" not in joined_logs
    finally:
        watcher.stop()
        w_logger.removeHandler(handler)
        store.close()


def test_watcher_api_endpoints_and_path_validation(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "api_watcher.db")
    with TestClient(app) as client:
        st0 = client.get("/api/watcher/status").json()
        assert st0["running"] is False

        # Control chars / non-existent path rejected with 400
        assert (
            client.post(
                "/api/watcher/config",
                json={"enabled": True, "watch_file_path": "D:/nonexistent_xyz_999.txt"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/watcher/config",
                json={"enabled": True, "watch_file_path": "bad\x00path.txt"},
            ).status_code
            == 400
        )

        # Auto-Pilot ingest via API: creates new event, returns proposal_id & revision_id
        ing = client.post(
            "/api/watcher/ingest",
            json={
                "chat_text": "Huy: Thứ Năm 15h họp đánh giá giao diện mới trên Zoom nhé.",
                "source": "manual_stream",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
                "allow_create_new": True,
                "auto_apply": True,
            },
        )
        assert ing.status_code == 200
        data = ing.json()
        assert data["auto_applied_count"] == 1
        assert data["activities"][0]["action_taken"] == "AUTO_CREATED"
        prop_id = data["activities"][0]["proposal_id"]
        rev_id = data["activities"][0]["revision_id"]

        # GET /api/proposals/{id} returns saved proposal
        p_get = client.get(f"/api/proposals/{prop_id}")
        assert p_get.status_code == 200
        assert p_get.json()["outcome"] == "PROPOSE_CREATE"

        # Undo via API marks watcher activity undone=True and removes created event
        u = client.post("/api/revisions/undo", json={"revision_id": rev_id}).json()
        assert u["status"] == "UNDONE"
        assert len(client.get("/api/events").json()) == 0
        st1 = client.get("/api/watcher/status").json()
        assert st1["recent_activities"][0]["undone"] is True

        # Wipe clears watcher activity feed too
        assert client.delete("/api/calendar/wipe").status_code == 200
        assert client.get("/api/watcher/status").json()["recent_activities"] == []


def test_watcher_persists_settings_in_sqlite_and_handles_clipboard_image_ocr_and_toast(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "persist_watcher.db"
    img_box: list[bytes | None] = [b"OLD_SCREENSHOT_BYTES"]
    toasts: list[tuple[str, str]] = []

    store1 = CalendarStore(db_path)
    try:
        assert store1.schema_version == 9
        w1 = LocalChatWatcher(
            store1,
            clipboard_reader=lambda: None,
            clipboard_image_reader=lambda: img_box[0],
            ocr_extractor=lambda raw: (
                "Lan: Thứ Sáu này 16h họp thiết kế sản phẩm tại Phòng 402 và nhắc trước 20 phút nhé."
                if raw == b"NEW_ZALO_SCREENSHOT"
                else None
            ),
            notifier=lambda title, body: (toasts.append((title, body)) or True),
        )
        try:
            w1.configure(
                ChatWatcherConfig(
                    enabled=True,
                    watch_clipboard=False,
                    watch_clipboard_images=True,
                    auto_create_new=True,
                    auto_apply=True,
                    notify_on_auto_action=True,
                    reference_date="2026-12-15",
                    timezone="Asia/Ho_Chi_Minh",
                    poll_interval_seconds=10.0,
                )
            )
            # Baseline screenshot must NOT trigger on initial poll
            assert w1.poll_once() == []

            # Simulate Win+Shift+S screenshot of a chat -> local OCR -> Auto-Pilot creates event + fires Toast!
            img_box[0] = b"NEW_ZALO_SCREENSHOT"
            acts = w1.poll_once()
            assert len(acts) == 1
            assert acts[0].source == "clipboard_image"
            assert acts[0].action_taken == "AUTO_CREATED"
            assert len(store1.list_events()) == 1
            assert store1.list_events()[0].location == "Phòng 402"
            assert len(toasts) == 1 and "tạo lịch mới" in toasts[0][0].lower()

            # Same screenshot bytes in clipboard must NOT re-trigger (SHA-256 dedup)
            assert w1.poll_once() == []
        finally:
            w1.stop()
    finally:
        store1.close()

    # Re-open fresh CalendarStore & LocalChatWatcher -> persisted config is restored automatically!
    store2 = CalendarStore(db_path)
    try:
        w2 = LocalChatWatcher(store2, clipboard_reader=lambda: None, clipboard_image_reader=lambda: None)
        try:
            st = w2.load_persisted_config()
            assert st.running is True
            assert st.config.watch_clipboard_images is True
            assert st.config.auto_apply is True
            assert st.config.notify_on_auto_action is True
            assert st.config.reference_date == "2026-12-15"
        finally:
            w2.stop()

        # Verify .smbak backup/restore preserves persisted app_settings cleanly
        snap = store2.export_state_snapshot()
        assert len(snap["app_settings"]) >= 1
        store2.wipe_all()
        assert store2.get_setting("watcher_config") is None
        store2.restore_state_snapshot(snap)
        restored = store2.get_setting("watcher_config")
        assert restored is not None and restored.get("auto_apply") is True
    finally:
        store2.close()

