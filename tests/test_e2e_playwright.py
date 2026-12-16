"""Automated real-browser Playwright E2E test suite for SlotMend UI flows."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from slotmend.api.app import create_app

try:
    from playwright.sync_api import Browser, Page, sync_playwright

    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _launch_local_browser(pw: object) -> Browser | None:
    """Launch system Chrome, Edge, or bundled Chromium in headless mode (no downloads)."""
    chromium = pw.chromium  # type: ignore[attr-defined]
    for kwargs in (
        {"channel": "chrome", "headless": True},
        {"channel": "msedge", "headless": True},
        {"headless": True},
    ):
        try:
            return chromium.launch(**kwargs)  # type: ignore[no-any-return]
        except Exception:
            continue
    return None


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    if not HAS_PLAYWRIGHT:
        pytest.skip("playwright not installed (install with: pip install -e '.[e2e]')")
    pw = sync_playwright().start()
    b = _launch_local_browser(pw)
    if b is None:
        pw.stop()
        pytest.skip("No Chromium/Chrome/Edge browser available for Playwright E2E")
    try:
        yield b
    finally:
        b.close()
        pw.stop()


class _ThreadSafeUvicornServer(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        return


@pytest.fixture(scope="module")
def live_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Start an isolated localhost SlotMend server for the E2E module."""
    port = _free_port()
    db_file = tmp_path_factory.mktemp("slotmend_e2e") / "e2e.db"
    app = create_app(db_path=db_file)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = _ThreadSafeUvicornServer(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/", timeout=2.0, trust_env=False)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        raise RuntimeError("Live SlotMend E2E server did not start in time")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


@pytest.fixture()
def page(browser: Browser, live_url: str) -> Iterator[Page]:
    httpx.delete(f"{live_url}/api/calendar/wipe", timeout=3.0, trust_env=False)
    ctx = browser.new_context(viewport={"width": 1280, "height": 860})
    pg = ctx.new_page()
    pg.set_default_timeout(10000)
    errors: list[str] = []
    pg.on("pageerror", lambda err: errors.append(str(err)))
    pg.goto(live_url, wait_until="networkidle")
    try:
        yield pg
        assert errors == [], f"Uncaught JS page errors during E2E: {errors}"
    finally:
        ctx.close()


def _load_demo(page: Page) -> None:
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")


@pytest.mark.e2e
def test_e2e_demo_change_keep_apply_idempotent_and_undo(page: Page) -> None:
    _load_demo(page)
    initial_count = page.locator("#event-list .event-item").count()
    assert initial_count == 5

    # Live search filters events accurately
    page.locator("#event-search-input").fill("Ăn tối")
    assert page.locator("#event-list .event-item").count() == 1
    page.locator("#event-search-input").fill("")
    assert page.locator("#event-list .event-item").count() == initial_count

    # Multi-turn chat: suggests 20h, then confirms keep 19h + change venue to Quán Bếp Xanh
    chat = (
        "Lan: Tối thứ Sáu ăn tối nhóm sản phẩm dời sang 20h nhé?\n"
        "Minh: Thôi vẫn giữ 19h đi, nhưng đổi quán sang Quán Bếp Xanh nha.\n"
        "Lan: Ok chốt 19h, đổi sang Quán Bếp Xanh!"
    )
    page.locator("#chat-textarea").fill(chat)
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()

    page.locator("#proposal-section").wait_for(state="visible")
    assert "Đề xuất cập nhật" in (page.locator("#proposal-outcome-badge").text_content() or "")

    # Distinguishes ĐỔI (location) vs GIỮ GIỜ (start_at) + displays verbatim chat evidence
    loc_row = page.locator('.change-row[data-field="location"]')
    start_row = page.locator('.change-row[data-field="start_at"]')
    assert loc_row.get_attribute("data-kind") == "CHANGE"
    assert start_row.get_attribute("data-kind") == "KEEP"
    assert "GIỮ GIỜ" in (start_row.text_content() or "")
    assert "Quán Bếp Xanh" in (loc_row.text_content() or "")
    assert "Căn cứ chat:" in (loc_row.text_content() or "")

    # Approve & save
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Bếp Xanh')"
    )
    assert page.locator("#event-list .event-item").count() == initial_count

    # Re-pasting the same chat MUST be idempotent (0 duplicate events, NO_CHANGE)
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('proposal-outcome-badge').textContent.includes('Không đổi')"
    )
    assert page.locator("#event-list .event-item").count() == initial_count

    # Undo restores previous location cleanly
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Quán Bếp Xanh')"
    )
    assert page.locator("#event-list .event-item").count() == initial_count


@pytest.mark.e2e
def test_e2e_needs_clarification_blocks_apply_and_candidate_picker(page: Page) -> None:
    _load_demo(page)

    # 1. Ambiguous 12h "7 giờ" without sáng/tối -> Cần hỏi lại, Apply button hidden
    page.locator("#chat-textarea").fill("Minh: Họp rà soát giao diện đổi sang 7 giờ nha.")
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()

    page.locator("#proposal-clarification").wait_for(state="visible")
    assert "Cần hỏi lại" in (page.locator("#proposal-outcome-badge").text_content() or "")
    assert page.locator("#proposal-actions").is_hidden()

    # 2. Ambiguous target on unmentioned title -> candidate picker appears if multiple candidates
    page.locator("#chat-textarea").fill("Chốt đổi sang 16h30 nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    assert "Cần hỏi lại" in (page.locator("#proposal-outcome-badge").text_content() or "")
    assert page.locator("#proposal-actions").is_hidden()


@pytest.mark.e2e
def test_e2e_three_way_merge_and_same_field_conflict_stop(page: Page) -> None:
    _load_demo(page)

    # Analyze proposal that changes location of Ăn tối nhóm sản phẩm
    page.locator("#chat-textarea").fill(
        "Minh: Ăn tối nhóm sản phẩm vẫn giữ 19h, chốt đổi sang Quán Gộp Ba Chiều nhé."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-actions").wait_for(state="visible")

    # During review, user manually edits a DIFFERENT field (notes) via edit modal
    dinner_card = page.locator("#event-list .event-item", has_text="Ăn tối nhóm sản phẩm")
    dinner_card.locator(".btn-edit-ev").click()
    page.locator("#edit-dialog").wait_for(state="visible")
    page.locator("#edit-notes").fill("Mang theo hợp đồng mẫu")
    page.locator("#btn-save-manual-edit").click()
    page.locator("#edit-dialog").wait_for(state="hidden")

    # Apply triggers 3-way merge preview!
    page.locator("#btn-apply").click()
    page.locator("#merge-panel").wait_for(state="visible")
    assert "bản gộp" in (page.locator("#merge-heading").text_content() or "").lower()

    # Confirm merge -> BOTH location change AND user's manual notes preserved!
    page.locator("#btn-confirm-merge").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Gộp Ba Chiều')"
    )
    card_text = dinner_card.text_content() or ""
    assert "Quán Gộp Ba Chiều" in card_text
    assert "Mang theo hợp đồng mẫu" in card_text

    # Now test SAME-field conflict stop: analyze location change, then manually edit location
    page.locator("#chat-textarea").fill(
        "Minh: Ăn tối nhóm sản phẩm chốt đổi sang Quán Bị Đụng nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-actions").wait_for(state="visible")

    dinner_card.locator(".btn-edit-ev").click()
    page.locator("#edit-dialog").wait_for(state="visible")
    page.locator("#edit-location").fill("Quán Người Dùng Tự Đổi")
    page.locator("#btn-save-manual-edit").click()
    page.locator("#edit-dialog").wait_for(state="hidden")

    page.locator("#btn-apply").click()
    page.locator("#status-toast").wait_for(state="visible")
    # Must NOT overwrite user's manual location!
    assert "Quán Người Dùng Tự Đổi" in (dinner_card.text_content() or "")
    assert "Quán Bị Đụng" not in (dinner_card.text_content() or "")


@pytest.mark.e2e
def test_e2e_cancel_with_approval_and_recurring_optin_detach(page: Page) -> None:
    _load_demo(page)
    initial_count = page.locator("#event-list .event-item").count()

    # 1. Confirmed cancellation requires explicit approval, then supports Undo
    page.locator("#chat-textarea").fill(
        "Lan: Chốt hủy buổi Ăn tối nhóm sản phẩm nhé, mọi người bận hết rồi."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-actions").wait_for(state="visible")
    assert "Đề xuất hủy lịch" in (page.locator("#proposal-outcome-badge").text_content() or "")

    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Đã hủy')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Đã hủy')"
    )

    # 2. Recurring event defaults to read-only, allows opt-in single-occurrence detach
    page.locator("#chat-textarea").fill("Minh: Chốt dời Điểm tin đầu ngày sang 10h30 sáng nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#btn-detach-recurring").wait_for(state="visible")
    assert page.locator("#proposal-actions").is_hidden()

    page.locator("#btn-detach-recurring").click()
    page.locator("#proposal-actions").wait_for(state="visible")
    page.locator("#btn-apply").click()
    page.wait_for_function(
        f"() => document.querySelectorAll('#event-list .event-item').length === {initial_count + 1}"
    )


@pytest.mark.e2e
def test_e2e_schedule_conflict_warning_never_moves_other_event(page: Page) -> None:
    _load_demo(page)

    # Move Ăn tối nhóm sản phẩm to 20:30 Friday -> overlaps Gọi điện đối tác kỹ thuật (20:30)!
    page.locator("#chat-textarea").fill(
        "Minh: Chốt dời Ăn tối nhóm sản phẩm sang 20h30 tối thứ Sáu nhé."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()

    page.locator("#proposal-conflicts").wait_for(state="visible")
    conflict_text = page.locator("#proposal-conflicts").text_content() or ""
    assert "Gọi điện đối tác kỹ thuật" in conflict_text
    assert "không tự dời cuộc hẹn khác" in conflict_text.lower()

    # After applying, the conflicting event MUST stay at its original 20:30 time
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('status-toast').textContent.includes('Đã lưu')"
    )
    other_card = page.locator("#event-list .event-item", has_text="Gọi điện đối tác kỹ thuật")
    assert "20:30" in (other_card.text_content() or "")


@pytest.mark.e2e
def test_e2e_keyboard_only_flow_and_mobile_375px_zero_overflow(page: Page) -> None:
    _load_demo(page)

    # '?' opens shortcuts dialog, Escape closes it and restores focus
    page.keyboard.press("Shift+?")
    page.locator("#shortcuts-dialog").wait_for(state="visible")
    page.keyboard.press("Escape")
    page.locator("#shortcuts-dialog").wait_for(state="hidden")
    page.wait_for_function("() => document.activeElement?.id === 'btn-load-demo'")

    # '/' focuses search input
    page.keyboard.press("/")
    page.wait_for_function("() => document.activeElement?.id === 'event-search-input'")
    assert page.evaluate("() => document.activeElement?.id") == "event-search-input"

    # Ctrl+Enter analyzes, Alt+A applies, Alt+Z undoes (all via keyboard!)
    page.locator("#chat-textarea").click()
    page.locator("#chat-textarea").fill(
        "Minh: Ăn tối nhóm sản phẩm giữ 19h, chốt đổi sang Quán Phím Tắt nhé."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#chat-textarea").focus()
    page.keyboard.press("Control+Enter")
    page.locator("#proposal-actions").wait_for(state="visible")

    page.keyboard.press("Alt+a")
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Phím Tắt')"
    )

    page.keyboard.press("Alt+z")
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Quán Phím Tắt')"
    )

    # Mobile 375px narrow-screen check -> zero horizontal overflow
    page.set_viewport_size({"width": 375, "height": 812})
    page.wait_for_timeout(100)
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth - window.innerWidth"
    )
    assert overflow <= 0, f"Horizontal overflow detected at 375px: {overflow}px"


@pytest.mark.e2e
def test_e2e_encrypted_backup_export_wrong_passphrase_and_full_restore(
    page: Page,
    tmp_path: Path,
) -> None:
    _load_demo(page)

    # Apply one real update so we have both updated event AND active Undo revision
    page.locator("#chat-textarea").fill(
        "Minh: Ăn tối nhóm sản phẩm giữ 19h, chốt đổi sang Quán Sao Lưu Mã Hóa nhé."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-actions").wait_for(state="visible")
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Sao Lưu Mã Hóa')"
    )

    # Open encrypted backup drawer and export .smbak
    page.locator("#backup-details summary").click()
    page.locator("#backup-passphrase").fill("MatKhauSieuBaoMat#2026")
    with page.expect_download() as dl_info:
        page.locator("#btn-backup-export").click()
    backup_file = tmp_path / "slotmend-backup.smbak"
    dl_info.value.save_as(str(backup_file))
    assert backup_file.exists() and backup_file.stat().st_size > 100

    # Wipe local database via API/UI (accept confirm dialog)
    page.once("dialog", lambda d: d.accept())
    page.locator("#btn-wipe").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Chưa có lịch')"
    )

    # Attempt restore with WRONG passphrase -> clear error, 0 events restored
    page.locator("#backup-passphrase").fill("SaiMatKhau12345")
    page.locator("#backup-file-input").set_input_files(str(backup_file))
    page.wait_for_function(
        "() => document.getElementById('backup-status').textContent.includes('Khôi phục thất bại')"
    )
    assert page.locator("#event-list .event-item").count() == 0

    # Restore with RIGHT passphrase -> updated event AND Undo history come back intact!
    page.locator("#backup-passphrase").fill("MatKhauSieuBaoMat#2026")
    page.locator("#backup-file-input").set_input_files(str(backup_file))
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Sao Lưu Mã Hóa')"
    )
    assert not page.locator("#btn-undo").is_disabled()

    # Undo STILL works after encrypted restore!
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Quán Sao Lưu Mã Hóa')"
    )


@pytest.mark.e2e
def test_e2e_reminders_panel_and_msgraph_diff_preview_push_ui(page: Page) -> None:
    from benchmarks.run_integrations_benchmark import _MsGraphState, _start_mock_msgraph

    ms_state = _MsGraphState()
    srv, ms_url = _start_mock_msgraph(ms_state)
    try:
        # 1. Pull from local mock Microsoft Graph / Outlook server via UI
        page.locator("#caldav-details summary").click()
        page.locator("#remote-provider-select").select_option("microsoft_graph")
        page.locator("#caldav-url-input").fill(ms_url)
        page.locator("#remote-bearer-input").fill("eyJ.FAKE_UI_TEST_TOKEN")
        page.locator("#btn-caldav-pull").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Ăn tối nhóm Outlook')"
        )

        # 2. Update venue + add relative reminder via chat -> check Reminders drawer updates!
        page.locator("#chat-textarea").fill(
            "Minh: Ăn tối nhóm Outlook giữ 19h đổi sang Quán Outlook Mới nhé, nhắc rời nhà trước 30 phút nha."
        )
        page.locator("#ref-date-input").fill("2026-12-15")
        page.locator("#btn-analyze").click()
        page.locator("#proposal-actions").wait_for(state="visible")
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán Outlook Mới')"
        )

        page.locator("#reminders-details summary").click()
        page.locator("#btn-check-reminders").click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('nhắc việc')"
        )

        # 3. Preview outbound diff -> Dry-Run performs 0 writes -> Push stays disabled until allow_write is checked!
        page.locator("#btn-remote-preview-push").click()
        page.locator("#remote-diff-panel").wait_for(state="visible")
        diff_text = page.locator("#remote-diff-panel").text_content() or ""
        assert "Quán Cũ Outlook" in diff_text
        assert "Quán Outlook Mới" in diff_text
        assert page.locator("#btn-caldav-push-last").is_disabled()

        page.locator("#btn-remote-dryrun").click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('Dry-Run')"
        )
        assert ms_state.patch_count == 0

        # 4. Check explicit write opt-in and confirm ETag-guarded push
        page.locator("#caldav-allow-write").check()
        assert not page.locator("#btn-caldav-push-last").is_disabled()
        page.locator("#btn-caldav-push-last").click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('Outlook/Microsoft Graph')"
        )
        assert ms_state.patch_count == 1
        assert ms_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Outlook Mới"

        # 5. Rollback remote push directly from UI (If-Match ETag) -> remote reverts cleanly!
        assert not page.locator("#btn-remote-rollback-last").is_disabled()
        page.locator("#btn-remote-rollback-last").click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('hoàn tác an toàn')"
        )
        assert ms_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Cũ Outlook"

        # 6. Multi-event batch queue preview & zero-write Dry-Run directly on UI!
        page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm Outlook giữ 19h đổi sang Quán Hàng Đợi nhé.")
        page.locator("#btn-analyze").click()
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán Hàng Đợi')"
        )
        patches_before_q = ms_state.patch_count
        page.locator("#btn-remote-queue-preview").click()
        page.locator("#remote-queue-panel").wait_for(state="visible")
        assert "1/3" in (page.locator("#remote-queue-summary").text_content() or "")
        page.locator("#btn-remote-queue-dryrun").click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('Dry-Run cả đợt')"
        )
        assert ms_state.patch_count == patches_before_q
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.e2e
def test_e2e_conflict_shows_free_slots_and_copy_reply_button(live_url: str, page: Page) -> None:
    """E2E #9: Conflict warning renders nearest free-slot chips and 1-click Vietnamese reply copy."""
    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")

    page.locator("#chat-textarea").fill(
        "Minh: Chốt dời buổi Ăn tối nhóm sản phẩm sang thứ Sáu 20h30 nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-conflicts").wait_for(state="visible")
    page.locator("#proposal-free-slots").wait_for(state="visible")

    chips = page.locator("#proposal-free-slots .free-slot-chip")
    assert chips.count() >= 2
    reply_text = page.locator("#conflict-reply-preview").text_content() or ""
    assert "Gọi điện đối tác kỹ thuật" in reply_text

    page.locator("#btn-copy-conflict-reply").click()
    page.wait_for_function(
        "() => document.getElementById('status-toast').textContent.includes('khung giờ trống')"
    )


@pytest.mark.e2e
def test_e2e_multi_event_batch_chat_review_and_selective_apply(
    page: Page, live_url: str
) -> None:
    """Real browser E2E: paste a 2-event Vietnamese chat -> switch tabs -> approve both -> 0 duplicates."""
    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list li.event-item").first.wait_for(state="visible")
    initial_count = page.locator("#event-list li.event-item").count()

    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện chốt dời sang thứ Sáu 15h30 nhé.\n"
        "Lan: Còn Ăn tối nhóm sản phẩm vẫn giữ 19h nhưng đổi sang Quán Tre Xanh nha."
    )
    page.locator("#btn-analyze").click()
    page.locator("#batch-proposal-wrap").wait_for(state="visible")

    tabs = page.locator("#batch-proposal-tabs button[role='tab']")
    assert tabs.count() == 2

    # Approve proposal 1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.querySelectorAll('#batch-proposal-tabs button.is-applied').length === 1"
    )

    # Switch to proposal 2 and approve it
    tabs.nth(1).click()
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.querySelectorAll('#batch-proposal-tabs button.is-applied').length === 2"
    )

    # Both events updated with ZERO duplicates
    assert page.locator("#event-list li.event-item").count() == initial_count
    all_text = page.locator("#event-list").text_content() or ""
    assert "Quán Tre Xanh" in all_text
    assert "15:30" in all_text


@pytest.mark.e2e
def test_e2e_itip_export_and_inbound_diff_review_undo(
    page: Page, live_url: str, tmp_path: Path
) -> None:
    """Real browser E2E: click event iTIP export + upload inbound iTIP .ics -> review diff -> apply -> undo."""
    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list li.event-item").first.wait_for(state="visible")

    # 1. Click outbound iTIP export button on the first non-recurring event
    first_itip_btn = page.locator(".btn-itip-ev").first
    first_itip_btn.wait_for(state="visible")
    with page.expect_download() as dl_info:
        first_itip_btn.click()
    download = dl_info.value
    assert download.suggested_filename.startswith("slotmend-itip-")

    # 2. Upload an inbound RFC 5546 METHOD:REQUEST update targeting demo-dinner-fri
    inbound_ics = tmp_path / "inbound-update.ics"
    inbound_ics.write_bytes(
        (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//VN\r\nMETHOD:REQUEST\r\n"
            "BEGIN:VEVENT\r\n"
            "UID:demo-dinner-fri@slotmend.local\r\n"
            "SEQUENCE:2\r\n"
            "DTSTAMP:20261215T100000Z\r\n"
            "DTSTART:20261218T120000Z\r\n"
            "DTEND:20261218T140000Z\r\n"
            "SUMMARY:Ăn tối nhóm sản phẩm\r\n"
            "LOCATION:Quán Sông Xanh iTIP\r\n"
            "COMMENT:Chốt đổi sang Quán Sông Xanh nhé\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        ).encode()
    )
    page.locator("#itip-file-input").set_input_files(str(inbound_ics))
    page.locator("#proposal-section").wait_for(state="visible")
    assert "iTIP (RFC 5546)" in (page.locator("#proposal-mode-tag").text_content() or "")
    assert "Quán Sông Xanh iTIP" in (page.locator("#field-changes-list").text_content() or "")

    # Apply and verify calendar updated
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Sông Xanh iTIP')"
    )

    # Undo and verify restored
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Quán Sông Xanh iTIP')"
    )


@pytest.mark.e2e
def test_e2e_remote_3way_drift_reconcile_and_accept_remote_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E: local mock Outlook drift -> 3-way preview -> Dry-Run -> Merge Push -> Conflict -> Accept Remote -> Undo."""
    from benchmarks.run_integrations_benchmark import _MsGraphState, _start_mock_msgraph

    ms_state = _MsGraphState()
    srv, ms_url = _start_mock_msgraph(ms_state)
    try:
        page.goto(live_url, wait_until="networkidle")
        page.locator("#caldav-details summary").click()
        page.locator("#remote-provider-select").select_option("microsoft_graph")
        page.locator("#caldav-url-input").fill(ms_url)
        page.locator("#remote-bearer-input").fill("eyJ.E2E_MOCK_3WAY_TOKEN")
        page.locator("#btn-caldav-pull").click()
        page.locator("#event-list li.event-item").first.wait_for(state="visible")

        # Edit location locally via chat on the pulled Outlook event
        page.locator("#chat-textarea").fill(
            "Minh: Ăn tối nhóm sản phẩm giữ 19h nhưng chốt đổi sang Quán Gộp 3W nhé."
        )
        page.locator("#ref-date-input").fill("2026-12-15")
        page.locator("#btn-analyze").click()
        page.locator("#btn-apply").wait_for(state="visible")
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán Gộp 3W')"
        )

        # Simulate concurrent remote edit to a DISJOINT field (notes) + new ETag
        ms_state.events["ms-evt-1"]["body"] = {
            "contentType": "text",
            "content": "Ghi chú từ lịch ngoài Q3",
        }
        ms_state.events["ms-evt-1"]["@odata.etag"] = 'W/"ms-e2e-drift-v2"'

        # 1. Read-only 3-way reconcile preview -> SAFE_MERGE_AVAILABLE (0 writes)
        page.locator("#btn-remote-reconcile-preview").click()
        page.locator("#remote-reconcile-panel").wait_for(state="visible")
        summary_txt = page.locator("#remote-reconcile-summary").text_content() or ""
        assert "SAFE_MERGE_AVAILABLE" in summary_txt
        assert ms_state.patch_count == 0
        assert page.locator("#btn-remote-reconcile-merge").is_disabled()

        # 2. Dry-Run (0 HTTP writes)
        page.locator("#btn-remote-reconcile-dryrun").click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('Dry-Run')"
        )
        assert ms_state.patch_count == 0

        # 3. Opt-in write & confirm 3-way merge push -> preserves BOTH remote notes AND local venue
        page.locator("#caldav-allow-write").check()
        assert not page.locator("#btn-remote-reconcile-merge").is_disabled()
        page.locator("#btn-remote-reconcile-merge").click()
        page.locator("#remote-reconcile-panel").wait_for(state="hidden")
        assert ms_state.patch_count == 1
        assert ms_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Gộp 3W"
        assert "Q3" in ms_state.events["ms-evt-1"]["body"]["content"]

        # 4. Now simulate a SAME-FIELD conflict (remote edits location) -> Accept Remote into Proposal -> Apply -> Undo
        ms_state.events["ms-evt-1"]["location"] = {"displayName": "Quán Sếp Chọn Remote"}
        ms_state.events["ms-evt-1"]["@odata.etag"] = 'W/"ms-e2e-conflict-v3"'
        page.locator("#chat-textarea").fill(
            "Minh: Ăn tối nhóm sản phẩm chốt đổi sang Quán Local Khác nhé."
        )
        page.locator("#btn-analyze").click()
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán Local Khác')"
        )

        page.locator("#btn-remote-reconcile-preview").click()
        page.locator("#remote-reconcile-panel").wait_for(state="visible")
        assert "CONFLICT_STOPPED" in (page.locator("#remote-reconcile-summary").text_content() or "")
        assert page.locator("#btn-remote-reconcile-merge").is_disabled()

        # Pull remote version into reviewable Proposal (never auto-mutates!)
        page.locator("#btn-remote-reconcile-accept").click()
        page.wait_for_function(
            "() => document.getElementById('field-changes-list').textContent.includes('Quán Sếp Chọn Remote')"
        )
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán Sếp Chọn Remote')"
        )
        page.locator("#btn-undo").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán Local Khác')"
        )
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.e2e
def test_e2e_clipboard_paste_image_ocr_and_reminder_snooze_dismiss(
    page: Page, live_url: str
) -> None:
    """Real browser E2E: Ctrl+V paste PNG into chat textarea -> OCR -> apply relative reminder -> Snooze 15p -> Dismiss."""
    import json as _json

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list li.event-item").first.wait_for(state="visible")

    # Intercept local OCR endpoint deterministically (works identically on Ubuntu + Windows CI)
    # while proving the real browser paste listener sends a valid multipart image upload.
    ocr_uploads: list[str] = []

    def _mock_ocr(route: Any) -> None:
        ocr_uploads.append(route.request.headers.get("content-type", ""))
        route.fulfill(
            status=200,
            content_type="application/json",
            body=_json.dumps(
                {
                    "ok": True,
                    "chat_text": "Minh: Ăn tối nhóm sản phẩm giữ 19h nhé, nhớ rời nhà trước 30 phút nha.",
                    "model": "local_ocr_e2e",
                    "warnings": ["Đã trích xuất hội thoại từ ảnh dán Ctrl+V."],
                    "error": None,
                },
                ensure_ascii=False,
            ),
        )

    page.route("**/api/ocr/extract-chat", _mock_ocr)

    # Dispatch a real ClipboardEvent('paste') containing a synthetic 1x1 PNG file onto #chat-textarea
    page.evaluate(
        """() => {
            const ta = document.getElementById('chat-textarea');
            ta.value = '';
            ta.focus();
            const pngBytes = new Uint8Array([137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,1,0,0,0,1,8,2,0,0,0,144,119,83,222]);
            const file = new File([pngBytes], 'clipboard-chat.png', { type: 'image/png' });
            const dt = new DataTransfer();
            dt.items.add(file);
            const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
            ta.dispatchEvent(ev);
        }"""
    )

    page.wait_for_function(
        "() => document.getElementById('chat-textarea').value.includes('rời nhà trước 30 phút')"
    )
    assert ocr_uploads and "multipart/form-data" in ocr_uploads[0]

    # Analyze & apply the pasted chat to create a relative reminder
    page.locator("#btn-analyze").click()
    page.locator("#btn-apply").wait_for(state="visible")
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Nhắc tương đối: -30p')"
    )

    # Open reminders drawer -> Snooze 15p -> verify 'Đã hoãn' badge -> Dismiss -> verify removed
    page.locator("#reminders-details summary").click()
    snooze_btn = page.locator("#reminder-list .btn-rem-snooze").first
    snooze_btn.wait_for(state="visible")
    initial_rem_count = page.locator("#reminder-list li.reminder-item").count()
    snooze_btn.click()
    page.wait_for_function(
        "() => document.getElementById('reminder-list').textContent.includes('Đã hoãn')"
    )

    dismiss_btn = page.locator("#reminder-list .btn-rem-dismiss").first
    dismiss_btn.click()
    page.wait_for_function(
        f"() => document.querySelectorAll('#reminder-list li.reminder-item').length < {initial_rem_count}"
    )


@pytest.mark.e2e
def test_e2e_remote_reconcile_toctou_stale_etag_and_batch_queue_audit(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #14: Stale expected_live_etag TOCTOU guard (0 PATCH) + batch queue drift audit (0 PATCH)."""
    from benchmarks.run_integrations_benchmark import _GoogleState, _start_mock_google

    g_state = _GoogleState()
    srv, g_url = _start_mock_google(g_state)
    try:
        page.goto(live_url, wait_until="networkidle")
        # Open external calendar drawer -> pull mock Google Calendar (read-only)
        page.locator("#caldav-details summary").click()
        page.locator("#remote-provider-select").select_option("google_calendar")
        page.locator("#caldav-url-input").fill(g_url)
        page.locator("#remote-bearer-input").fill("ya29.E2E_TOCTOU_MOCK")
        page.locator("#btn-caldav-pull").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Ăn tối nhóm Google')"
        )

        # Edit local location via chat & apply
        page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm Google giữ 19h đổi sang Quán TOCTOU nhé.")
        page.locator("#btn-analyze").click()
        page.wait_for_function(
            "() => document.getElementById('field-changes-list').textContent.includes('Quán TOCTOU')"
        )
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán TOCTOU')"
        )

        # Remote edits disjoint field (description) -> Preview sees SAFE_MERGE_AVAILABLE at "g-etag-v2"
        g_state.events["g-1"]["description"] = "Ghi chú từ xa v2"
        g_state.events["g-1"]["etag"] = '"g-etag-v2"'
        page.locator("#btn-remote-reconcile-preview").click()
        page.locator("#remote-reconcile-panel").wait_for(state="visible")
        assert "SAFE_MERGE_AVAILABLE" in (page.locator("#remote-reconcile-summary").text_content() or "")
        assert g_state.patch_count == 0

        # TOCTOU race: remote mutates AGAIN to "g-etag-v3" WHILE user is clicking Merge & Push!
        g_state.events["g-1"]["description"] = "Ghi chú từ xa v3 mới hơn"
        g_state.events["g-1"]["etag"] = '"g-etag-v3"'
        page.locator("#caldav-allow-write").check()
        page.locator("#btn-remote-reconcile-merge").click()
        page.wait_for_function(
            "() => document.getElementById('remote-reconcile-summary').textContent.includes('CONFLICT_STOPPED')"
        )
        # ZERO HTTP PATCH writes occurred and remote state was NOT clobbered!
        assert g_state.patch_count == 0
        assert g_state.events["g-1"]["location"] == "Quán Cũ Google"

        # Now run Batch Queue 3-Way Drift Audit (read-only, 0 HTTP writes!)
        page.locator("#btn-remote-queue-preview").click()
        page.locator("#remote-queue-panel").wait_for(state="visible")
        page.locator("#btn-remote-queue-reconcile-preview").click()
        page.wait_for_function(
            "() => document.getElementById('remote-queue-summary').textContent.includes('Quét 3 chiều')"
            " && document.getElementById('remote-queue-summary').textContent.includes('gộp an toàn 1')"
        )
        assert g_state.patch_count == 0
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.e2e
def test_e2e_remote_audit_history_and_selective_rollback(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #15: Push to mock Google -> Open Audit History -> Verify write-lock -> Selective Rollback (If-Match)."""
    from benchmarks.run_integrations_benchmark import _GoogleState, _start_mock_google

    g_state = _GoogleState()
    srv, g_url = _start_mock_google(g_state)
    try:
        page.goto(live_url, wait_until="networkidle")
        page.locator("#caldav-details summary").click()
        page.locator("#remote-provider-select").select_option("google_calendar")
        page.locator("#caldav-url-input").fill(g_url)
        page.locator("#remote-bearer-input").fill("ya29.E2E_AUDIT_HISTORY")
        page.locator("#btn-caldav-pull").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Ăn tối nhóm Google')"
        )

        # Apply local venue change and push to mock Google Calendar
        page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm Google giữ 19h đổi sang Quán Audit E2E nhé.")
        page.locator("#btn-analyze").click()
        page.wait_for_function(
            "() => document.getElementById('field-changes-list').textContent.includes('Quán Audit E2E')"
        )
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Quán Audit E2E')"
        )

        page.locator("#btn-remote-preview-push").click()
        page.locator("#remote-diff-panel").wait_for(state="visible")
        page.locator("#caldav-allow-write").check()
        page.locator("#btn-caldav-push-last").click()
        page.locator("#remote-diff-panel").wait_for(state="hidden")
        assert g_state.events["g-1"]["location"] == "Quán Audit E2E"

        # Open Audit History panel: rollback button starts disabled while allow_write is unchecked!
        page.locator("#btn-remote-audit-history").click()
        page.locator("#remote-audit-panel").wait_for(state="visible")
        rb_btn = page.locator("#remote-audit-list .btn-remote-audit-rollback").first
        rb_btn.wait_for(state="visible")
        assert rb_btn.is_disabled()

        # Check allow_write -> click per-row selective rollback -> verify badge turns 'Đã hoàn tác' & remote restored!
        page.locator("#caldav-allow-write").check()
        assert not rb_btn.is_disabled()
        rb_btn.click()
        page.wait_for_function(
            "() => document.getElementById('remote-audit-list').textContent.includes('Đã hoàn tác')"
        )
        assert g_state.events["g-1"]["location"] == "Quán Cũ Google"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.e2e
def test_e2e_dark_mode_toggle_persistence_and_alt_d_shortcut(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #16: Dark Mode WCAG toggle, localStorage reload persistence, Alt+D shortcut & full analyze/apply in Dark Mode."""
    page.goto(live_url, wait_until="networkidle")
    btn = page.locator("#btn-theme-toggle")
    assert btn.get_attribute("aria-pressed") == "false"
    assert page.evaluate("() => document.documentElement.dataset.theme") == "light"

    # Toggle Dark Mode via button -> verify computed background & localStorage
    btn.click()
    assert btn.get_attribute("aria-pressed") == "true"
    assert page.evaluate("() => document.documentElement.dataset.theme") == "dark"
    assert page.evaluate("() => window.localStorage.getItem('slotmend_theme')") == "dark"
    assert page.evaluate("() => getComputedStyle(document.body).backgroundColor") == "rgb(15, 23, 42)"

    # Reload page -> Dark Mode persists locally without any backend/network call
    page.reload(wait_until="networkidle")
    assert page.locator("#btn-theme-toggle").get_attribute("aria-pressed") == "true"
    assert page.evaluate("() => document.documentElement.dataset.theme") == "dark"

    # Run a full analyze -> apply workflow cleanly inside Dark Mode
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Bếp Đêm nhé.")
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Quán Bếp Đêm')"
    )
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Bếp Đêm')"
    )

    # Toggle back to Light Mode via Alt+D keyboard shortcut
    page.keyboard.press("Alt+d")
    assert page.evaluate("() => document.documentElement.dataset.theme") == "light"
    assert page.evaluate("() => window.localStorage.getItem('slotmend_theme')") == "light"
    assert page.locator("#btn-theme-toggle").get_attribute("aria-pressed") == "false"


@pytest.mark.e2e
def test_e2e_remote_audit_batch_rollback_in_web_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #17: Batch push 2 events -> Audit History shows 'Hoàn tác cả đợt' (write-locked) -> 1-click batch rollback restores both events."""
    import httpx
    from benchmarks.run_integrations_benchmark import _GoogleState, _start_mock_google

    g_state = _GoogleState()
    g_state.events["g-2"] = {
        "id": "g-2",
        "iCalUID": "g-evt-2@slotmend.local",
        "etag": '"g-etag-2-init"',
        "summary": "Họp dự án Google",
        "location": "Phòng Cũ G2",
        "description": "Agenda G2",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-19T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-19T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    srv, g_url = _start_mock_google(g_state)
    try:
        page.goto(live_url, wait_until="networkidle")
        page.locator("#caldav-details summary").click()
        page.locator("#remote-provider-select").select_option("google_calendar")
        page.locator("#caldav-url-input").fill(g_url)
        page.locator("#remote-bearer-input").fill("ya29.E2E_BATCH_RB")
        page.locator("#btn-caldav-pull").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Họp dự án Google')"
        )

        # Edit both linked events locally and push them as 1 shared batch_id
        with httpx.Client(trust_env=False, timeout=10.0) as hc:
            evs = {e["uid"]: e["id"] for e in hc.get(f"{live_url}/api/events").json()}
            id1, id2 = evs["g-evt-1@slotmend.local"], evs["g-evt-2@slotmend.local"]
            hc.patch(f"{live_url}/api/events/{id1}", json={"location": "Quán Batch E2E 1"})
            hc.patch(f"{live_url}/api/events/{id2}", json={"location": "Phòng Batch E2E 2"})
            qp = hc.post(
                f"{live_url}/api/integrations/queue/push",
                json={
                    "items": [{"event_id": id1}, {"event_id": id2}],
                    "allow_write": True,
                    "confirm_push": True,
                    "bearer_token": "ya29.E2E_BATCH_RB",
                },
            ).json()
            assert qp["applied_count"] == 2
        assert g_state.events["g-1"]["location"] == "Quán Batch E2E 1"
        assert g_state.events["g-2"]["location"] == "Phòng Batch E2E 2"

        # Open Audit History -> batch rollback button appears with (2 mục · If-Match) & starts disabled
        page.locator("#btn-remote-audit-history").click()
        page.locator("#remote-audit-panel").wait_for(state="visible")
        batch_btn = page.locator("#remote-audit-list .btn-remote-audit-rollback-batch").first
        batch_btn.wait_for(state="visible")
        assert "2 mục" in (batch_btn.text_content() or "")
        assert batch_btn.is_disabled()

        # Enable allow_write -> click 1-click batch rollback -> both remote events restored & allow_write resets!
        page.locator("#caldav-allow-write").check()
        assert not batch_btn.is_disabled()
        batch_btn.click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('thành công 2')"
        )
        assert g_state.events["g-1"]["location"] == "Quán Cũ Google"
        assert g_state.events["g-2"]["location"] == "Phòng Cũ G2"
        assert not page.locator("#caldav-allow-write").is_checked()
        assert page.locator("#remote-audit-list .btn-remote-audit-rollback-batch").count() == 0
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.e2e
def test_e2e_multipage_google_pull_and_401_expired_token_guard(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #18: Multi-page Google nextPageToken pull loads page-1 & page-2 events -> HTTP 401 push rejects cleanly with 0 false audit."""
    from benchmarks.run_integrations_benchmark import _GoogleState, _start_mock_google

    g_state = _GoogleState()
    g_state.events["g-p2"] = {
        "id": "g-p2",
        "iCalUID": "g-e2e-page2@slotmend.local",
        "etag": '"g-etag-e2e-p2"',
        "summary": "Họp Trang Hai E2E",
        "location": "Phòng Cũ Trang 2",
        "description": "Ghi chú trang 2",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-21T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-21T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    g_state.page_size = 2  # 3 events split across 2 pages!
    srv, g_url = _start_mock_google(g_state)
    try:
        page.goto(live_url, wait_until="networkidle")
        page.locator("#caldav-details summary").click()
        page.locator("#remote-provider-select").select_option("google_calendar")
        page.locator("#caldav-url-input").fill(g_url)
        page.locator("#remote-bearer-input").fill("ya29.E2E_PAGED_TOKEN")
        page.locator("#btn-caldav-pull").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Ăn tối nhóm Google')"
            " && document.getElementById('event-list').textContent.includes('Họp Trang Hai E2E')"
        )
        assert g_state.get_count == 2

        # Edit page-2 event via chat -> apply locally
        page.locator("#chat-textarea").fill("Minh: Họp Trang Hai E2E giữ 10h đổi qua Hẻm 42 Lê Lợi, Phường Bến Nghé nhé.")
        page.locator("#btn-analyze").click()
        page.wait_for_function(
            "() => document.getElementById('field-changes-list').textContent.includes('Hẻm 42 Lê Lợi')"
        )
        page.locator("#btn-apply").click()
        page.wait_for_function(
            "() => document.getElementById('event-list').textContent.includes('Hẻm 42 Lê Lợi')"
        )

        # Preview push -> simulate expired Bearer token (HTTP 401) -> toast shows 401, local preserved, 0 false audit!
        page.locator("#btn-remote-preview-push").click()
        page.locator("#remote-diff-panel").wait_for(state="visible")
        page.locator("#caldav-allow-write").check()
        g_state.force_next_patch_status = 401
        page.locator("#btn-caldav-push-last").click()
        page.wait_for_function(
            "() => document.getElementById('status-toast').textContent.includes('401')"
        )
        assert g_state.events["g-p2"]["location"] == "Phòng Cũ Trang 2"
        page.locator("#btn-remote-audit-history").click()
        page.locator("#remote-audit-panel").wait_for(state="visible")
        assert "0 lần đẩy" in (page.locator("#remote-audit-summary").text_content() or "")
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.e2e
def test_e2e_weekday_date_mismatch_guard_and_strict_csp_headers(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #19: Strict CSP/security headers with 0 console/page errors + weekday-vs-date mismatch guard blocks wrong-day save until corrected."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    resp = page.goto(live_url, wait_until="networkidle")
    assert resp is not None
    hdrs = {k.lower(): v for k, v in resp.headers.items()}
    assert "default-src 'self'" in hdrs.get("content-security-policy", "")
    assert hdrs.get("x-frame-options", "").upper() == "DENY"
    assert hdrs.get("x-content-type-options", "").lower() == "nosniff"
    assert hdrs.get("referrer-policy", "").lower() == "no-referrer"

    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")

    # 1. Contradictory weekday + date ("thứ Sáu ngày 19/12" — Dec 19, 2026 is Saturday!) MUST ask & hide Apply!
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm chốt dời sang thứ Sáu ngày 19/12 lúc 19h30 nhé.")
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    clar_text = page.locator("#proposal-clarification").text_content() or ""
    assert "Thứ Bảy" in clar_text and "Thứ Sáu" in clar_text
    assert page.locator("#proposal-actions").is_hidden()

    # 2. Correct to matching date ("thứ Sáu ngày 18/12") -> proposes update cleanly and saves!
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm chốt dời sang thứ Sáu ngày 18/12 lúc 19h30 nhé.")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('19:30')"
    )
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('19:30')"
    )
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_batch_tablist_keyboard_nav_and_copy_proposal_summary(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #20: Multi-event tablist ArrowRight/ArrowLeft/End/Home keyboard navigation + Copy Vietnamese summary button & Alt+C shortcut."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")

    # 1. Analyze multi-event chat -> 2 tabs in WAI-ARIA tablist
    page.locator("#chat-textarea").fill(
        "Minh: Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Gió Mới nhé.\n"
        "Lan: Còn Họp rà soát giao diện chốt dời sang thứ Sáu 15h30 nha."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    tabs = page.locator("#batch-proposal-tabs .batch-tab-btn")
    tabs.nth(1).wait_for(state="visible")
    assert tabs.count() == 2
    assert tabs.first.get_attribute("aria-selected") == "true"
    assert tabs.first.get_attribute("tabindex") == "0"
    assert tabs.nth(1).get_attribute("tabindex") == "-1"

    # 2. Copy first proposal summary via button click
    page.locator("#btn-copy-proposal-summary").click()
    page.wait_for_function(
        "() => (document.getElementById('status-toast').textContent || '').includes('Đã sao chép tóm tắt cục bộ')"
    )
    copied_1 = str(page.evaluate("() => window.__slotmendLastCopiedSummary || ''"))
    assert "Quán Gió Mới" in copied_1
    assert "Đã sao chép tóm tắt cục bộ" in (page.locator("#status-toast").text_content() or "")

    # 3. Switch to second proposal via ArrowRight keyboard navigation on tablist
    tabs.first.focus()
    page.keyboard.press("ArrowRight")
    assert tabs.nth(1).get_attribute("aria-selected") == "true"
    assert tabs.nth(1).get_attribute("tabindex") == "0"
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('15:30')"
    )

    # 4. Copy second proposal summary via Alt+C global shortcut
    page.keyboard.press("Alt+c")
    copied_2 = str(page.evaluate("() => window.__slotmendLastCopiedSummary || ''"))
    assert "15:30" in copied_2
    assert copied_2 != copied_1

    # 5. Navigate back with Home key
    page.keyboard.press("Home")
    assert tabs.first.get_attribute("aria-selected") == "true"
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_written_time_self_correction_and_hybrid_meet_workflow(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #21: Vietnamese written-number clock time + instant '*19h30' / 'nhầm quán' self-correction -> Apply -> Undo -> Hybrid Google Meet switch + Copy Summary."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")

    # 1. Written time + instant self-correction ('*19h30, nhầm quán, ý mình là Quán Mây Trắng')
    page.locator("#chat-textarea").fill(
        "An: Ăn tối nhóm sản phẩm dời sang tám giờ tối tại Quán Mây Xanh nhé.\n"
        "An: *19h30, nhầm quán, ý mình là Quán Mây Trắng nha."
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Quán Mây Trắng')"
    )
    fc_text = page.locator("#field-changes-list").text_content() or ""
    assert "19:30" in fc_text and "Quán Mây Trắng" in fc_text
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Mây Trắng')"
    )

    # 2. Undo restores original venue cleanly
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Quán Mây Trắng')"
    )

    # 3. Hybrid switch to Google Meet + multi-tier reminder ('với') + Copy Summary
    page.locator("#chat-textarea").fill(
        "Thảo: Họp rà soát giao diện giữ 14h nhưng chuyển qua họp online Google Meet, nhắc trước 45 phút với 15 phút nha."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Google Meet')"
    )
    page.locator("#btn-copy-proposal-summary").click()
    page.wait_for_function(
        "() => (document.getElementById('status-toast').textContent || '').includes('Google Meet')"
    )
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Google Meet')"
    )
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_numbered_multi_event_and_star_time_correction_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #22: Numbered 2-event list with standalone '*19h30' correction -> batch tabs -> Apply both -> Undo both."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")

    chat = (
        "1) Ăn tối nhóm sản phẩm dời sang 20h tại Quán Hoa Mai\n"
        "*19h30\n"
        "2) Họp rà soát giao diện đổi qua Phòng 602 lúc 15h30 nhé."
    )
    page.locator("#chat-textarea").fill(chat)
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()

    tabs = page.locator("#batch-proposal-tabs [role='tab']")
    tabs.nth(1).wait_for(state="visible")
    assert tabs.count() == 2

    # Tab 1: Ăn tối nhóm sản phẩm corrected by standalone '*19h30' + Quán Hoa Mai
    fc1 = page.locator("#field-changes-list").text_content() or ""
    assert "19:30" in fc1 and "Quán Hoa Mai" in fc1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Quán Hoa Mai')"
    )

    # Switch to Tab 2 via ArrowRight -> Họp rà soát giao diện (Phòng 602 + 15:30)
    tabs.first.focus()
    page.keyboard.press("ArrowRight")
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Phòng 602')"
    )
    fc2 = page.locator("#field-changes-list").text_content() or ""
    assert "15:30" in fc2 and "Phòng 602" in fc2
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Phòng 602')"
    )

    # Undo both in LIFO order
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Phòng 602')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Quán Hoa Mai')"
    )
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_v18_chained_shift_duration_delta_and_old_orthography_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #23: Chained time shift (14h30 + lùi 30p = 15:00) + 'đổi wa Toà nhà Hoà Bình' -> Apply -> Extend duration 30p -> Old orthography 'huỷ kèo' -> Undo."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")

    # 1. Chained time shift + 'đổi wa' + old orthography 'Toà nhà Hoà Bình'
    page.locator("#chat-textarea").fill(
        "Nam: Họp rà soát giao diện chốt dời sang 14h30 và đổi wa Toà nhà Hoà Bình nhé.\n"
        "Linh: Thôi lùi thêm 30 phút nữa đi cho chắc nha.\n"
        "Nam: Ok chốt vậy nhé!"
    )
    page.locator("#ref-date-input").fill("2026-12-15")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('Toà nhà Hoà Bình')"
    )
    fc1 = page.locator("#field-changes-list").text_content() or ""
    assert "15:00" in fc1 and "Toà nhà Hoà Bình" in fc1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Toà nhà Hoà Bình')"
    )

    # 2. Duration extension ('kéo dài thêm 30 phút') + keep start_at on Ăn tối nhóm sản phẩm
    page.locator("#chat-textarea").fill(
        "Vy: Ăn tối nhóm sản phẩm giữ 19h nha, nhưng kéo dài thêm 30 phút nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('field-changes-list').textContent.includes('21:30')"
    )
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('status-toast').textContent || '').includes('Đã lưu')"
    )

    # 3. Old orthography cancellation ('huỷ kèo') -> Apply -> Undo restores active status
    page.locator("#chat-textarea").fill(
        "Mai: Ăn tối nhóm sản phẩm huỷ kèo nha cả nhà, tuần này ai cũng bận."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => document.getElementById('proposal-outcome-badge').textContent.includes('Đề xuất hủy lịch')"
    )
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => document.getElementById('event-list').textContent.includes('Đã hủy')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !document.getElementById('event-list').textContent.includes('Đã hủy')"
    )
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_v19_uncancel_cross_week_and_vague_guard_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #24: Un-cancel reversal ('hủy đi' -> 'khoan, đừng hủy, dời sang 16h') -> Apply -> Undo,
    multi-week cross-year ('thứ Năm tuần sau nữa lúc 15h' -> 31/12/2026) -> Apply -> Undo, and vague 'đầu giờ chiều' safety ask."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#ref-date-input").fill("2026-12-15")

    # 1. Un-cancel + reschedule ('khoan, đừng hủy, dời sang 16h nhé') -> PROPOSE_UPDATE (NOT cancel) -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Nam: Hủy buổi họp rà soát giao diện thứ Năm đi nhé\n"
        "Lan: Khoan, đừng hủy, dời sang 16h nhé"
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('16:00')"
    )
    badge_1 = (page.locator("#proposal-outcome-badge").text_content() or "").lower()
    assert "cập nhật" in badge_1 and "hủy" not in badge_1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('16:00')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('16:00')"
    )

    # 2. Multi-week ('thứ Năm tuần sau nữa lúc 15h') -> 31/12/2026 15:00 -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện đổi sang thứ Năm tuần sau nữa lúc 15h nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('31/12/2026')"
    )
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('31/12/2026')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('31/12/2026')"
    )

    # 3. Vague mid-day window ('đầu giờ chiều thứ Năm') -> NEEDS_CLARIFICATION + Apply disabled
    page.locator("#chat-textarea").fill(
        "Lan: Họp rà soát giao diện dời sang đầu giờ chiều thứ Năm nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    assert not page.locator("#btn-apply").is_visible()
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_v20_mung_date_kem_clock_compound_duration_and_invalid_date_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #25: 'mùng 2/1' cross-year + 'họp 2 tiếng rưỡi' -> Apply -> Undo,
    '20h kém 10' + 'nhắc trước 1h30p' -> Apply -> Undo, and invalid calendar date '31/11' safety ask."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#ref-date-input").fill("2026-12-15")

    # 1. 'mùng 2/1' cross-year + '2 tiếng rưỡi' (14:30 -> 17:00) -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Nam: Họp rà soát giao diện dời sang mùng 2/1 lúc 14h30 và họp 2 tiếng rưỡi nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('02/01/2027')"
    )
    fc1 = page.locator("#field-changes-list").text_content() or ""
    assert "14:30" in fc1 and "17:00" in fc1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('02/01/2027')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('02/01/2027')"
    )

    # 2. '20h kém 10' (19:50) + 'nhắc trước 1h30p' (90 phút) -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Lan: Ăn tối nhóm sản phẩm đổi sang 20h kém 10, nhắc trước 1h30p nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('19:50')"
    )
    fc2 = page.locator("#field-changes-list").text_content() or ""
    assert "90" in fc2
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('19:50')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('19:50')"
    )

    # 3. Invalid calendar date '31/11' -> NEEDS_CLARIFICATION & Apply hidden
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang ngày 31/11 lúc 14h nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    assert not page.locator("#btn-apply").is_visible()
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_v21_day_deltas_workplace_duration_and_invalid_clock_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #26: 'dời sang hôm sau lúc 16h, họp gọn trong 45 phút' -> Apply -> Undo,
    'đẩy sớm lên 1 ngày và đổi sang Quán Bếp Xanh' -> Apply -> Undo, and invalid clock '25h30' safety ask."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#ref-date-input").fill("2026-12-15")

    # 1. 'dời sang hôm sau lúc 16h, họp gọn trong 45 phút' -> 18/12/2026 16:00-16:45 -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang hôm sau lúc 16h, họp gọn trong 45 phút nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('16:45')"
    )
    fc1 = page.locator("#field-changes-list").text_content() or ""
    assert "18/12/2026" in fc1 and "16:00" in fc1 and "16:45" in fc1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('16:00')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('16:00')"
    )

    # 2. 'đẩy sớm lên 1 ngày và đổi sang Quán Bếp Xanh' -> 17/12/2026 + Quán Bếp Xanh -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Huy: Ăn tối nhóm sản phẩm đẩy sớm lên 1 ngày và đổi sang Quán Bếp Xanh nha."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('Quán Bếp Xanh')"
    )
    fc2 = page.locator("#field-changes-list").text_content() or ""
    assert "17/12/2026" in fc2
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('Quán Bếp Xanh')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('Quán Bếp Xanh')"
    )

    # 3. Invalid clock '25h30' -> NEEDS_CLARIFICATION + Apply hidden
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm đổi sang 25h30 nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    assert "25h30" in (page.locator("#proposal-clarification").text_content() or "")
    assert not page.locator("#btn-apply").is_visible()
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_v22_week_delta_hom_truoc_word_reminder_and_non_leap_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #27: 'lùi lại 1 tuần và nhắc trước hai tiếng' -> Apply -> Undo,
    'dời lên hôm trước lúc 15h' -> Apply -> Undo, and non-leap '29/02/2027' safety ask."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#ref-date-input").fill("2026-12-15")

    # 1. 'lùi lại 1 tuần và nhắc trước hai tiếng' -> 25/12/2026 + 120m reminder -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Huy: Ăn tối nhóm sản phẩm lùi lại 1 tuần và nhắc trước hai tiếng nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('25/12/2026')"
    )
    fc1 = page.locator("#field-changes-list").text_content() or ""
    assert "25/12/2026" in fc1 and "120" in fc1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('25/12/2026')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('25/12/2026')"
    )

    # 2. 'dời lên hôm trước lúc 15h' -> 16/12/2026 15:00 -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời lên hôm trước lúc 15h nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('16/12/2026')"
    )
    fc2 = page.locator("#field-changes-list").text_content() or ""
    assert "16/12/2026" in fc2 and "15:00" in fc2
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('15:00')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('15:00')"
    )

    # 3. Non-leap date '29/02/2027' -> NEEDS_CLARIFICATION + Apply hidden
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang ngày 29/02/2027 lúc 14h nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    assert not page.locator("#btn-apply").is_visible()
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_v23_ruoi_kem_range_nhac_som_next_month_and_gi_do_guard_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #28: 'từ 14h30 tới 16h rưỡi và nhắc sớm 45 phút' -> Apply -> Undo,
    'mùng 5 tháng sau lúc 15h' -> Apply -> Undo, and approximate 'tầm 15h gì đó' safety ask."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#ref-date-input").fill("2026-12-15")

    # 1. 'từ 14h30 tới 16h rưỡi và nhắc sớm 45 phút' -> 14:30-16:30 + 45m -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Minh: Họp rà soát giao diện dời sang từ 14h30 tới 16h rưỡi và nhắc sớm 45 phút nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('16:30')"
    )
    fc1 = page.locator("#field-changes-list").text_content() or ""
    assert "14:30" in fc1 and "16:30" in fc1 and "45" in fc1
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('14:30')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('14:30')"
    )

    # 2. 'mùng 5 tháng sau lúc 15h' -> 05/01/2027 15:00 -> Apply -> Undo
    page.locator("#chat-textarea").fill(
        "Lan: Họp rà soát giao diện dời sang mùng 5 tháng sau lúc 15h nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('field-changes-list').textContent || '').includes('05/01/2027')"
    )
    fc2 = page.locator("#field-changes-list").text_content() or ""
    assert "05/01/2027" in fc2 and "15:00" in fc2
    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('05/01/2027')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('05/01/2027')"
    )

    # 3. Approximate 'tầm 15h gì đó' -> NEEDS_CLARIFICATION + Apply hidden
    page.locator("#chat-textarea").fill(
        "An: Họp rà soát giao diện dời sang tầm 15h gì đó nhé."
    )
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    assert not page.locator("#btn-apply").is_visible()
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_auto_pilot_create_update_agenda_view_and_1click_undo(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #29: Agenda view switcher, Auto-Pilot auto-create + follow-up auto-update,
    safety stop on vague message, and 1-click Undo from the Live Activity Feed."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    initial_count = page.locator("#event-list .event-item").count()
    page.locator("#ref-date-input").fill("2026-12-15")

    # 1. Switch to Agenda (grouped by day) view
    page.locator("#btn-view-agenda").click()
    assert page.locator("#event-list .agenda-day-header").count() >= 2

    # 2. Enable Auto-Pilot ("Tự động lưu khi rõ ràng") -> chat creates brand-new event immediately
    page.locator("#toggle-auto-apply").check()
    page.locator("#chat-textarea").fill(
        "Minh: Thứ Bảy này 19h đi ăn lẩu nhóm thiết kế ở Quán Gió Mới và nhắc trước 30 phút nhé."
    )
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('Đi ăn lẩu nhóm thiết kế')"
    )
    assert page.locator("#event-list .event-item").count() == initial_count + 1
    assert "TỰ TẠO LỊCH" in (page.locator("#watcher-activity-list").text_content() or "")

    # 3. Follow-up chat updates the newly created event automatically to 20:00
    page.locator("#chat-textarea").fill("Lan: Ăn lẩu nhóm thiết kế dời sang 20h nha.")
    page.locator("#btn-analyze").click()
    page.wait_for_function(
        "() => (document.getElementById('watcher-activity-list').textContent || '').includes('TỰ CẬP NHẬT')"
    )
    assert "20:00" in (page.locator("#event-list").text_content() or "")

    # 4. Vague message -> Auto-Pilot MUST NOT auto-save; shows clarification card
    page.locator("#chat-textarea").fill("An: Họp rà soát giao diện đổi sang tầm 8h tối gì đó nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification").wait_for(state="visible")
    assert "CHỜ DUYỆT" in (page.locator("#watcher-activity-list").text_content() or "")

    # 5. 1-click Undo from the Live Activity Feed reverts update then removes created event
    page.locator(".btn-watcher-undo").first.click()
    page.wait_for_function(
        "() => (document.getElementById('watcher-activity-list').textContent || '').includes('Đã hoàn tác')"
    )
    page.locator(".btn-watcher-undo").first.click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('Đi ăn lẩu nhóm thiết kế')"
    )
    assert page.locator("#event-list .event-item").count() == initial_count
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_month_calendar_view_and_day_filter_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #30: Month calendar grid view (#btn-view-month), day filtering,
    clearing day filter (#btn-month-clear-day), and Prev/Next month navigation."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    initial_count = page.locator("#event-list .event-item").count()

    # 1. Switch to Month view -> Dec 2026 grid renders with event badges
    page.locator("#btn-view-month").click()
    page.locator("#month-calendar-wrap").wait_for(state="visible")
    assert "12 / 2026" in (page.locator("#month-label").text_content() or "")
    assert page.locator("#month-grid .month-day-btn.has-events").count() >= 2

    # 2. Click day 2026-12-18 -> filters list strictly to Dec 18 events & reveals clear button
    page.locator("#month-grid .month-day-btn[data-day='2026-12-18']").click()
    page.locator("#btn-month-clear-day").wait_for(state="visible")
    filtered_count = page.locator("#event-list .event-item").count()
    assert 1 <= filtered_count < initial_count
    assert "Ăn tối nhóm sản phẩm" in (page.locator("#event-list").text_content() or "")

    # 3. Clear day filter -> restores full event list
    page.locator("#btn-month-clear-day").click()
    page.locator("#btn-month-clear-day").wait_for(state="hidden")
    assert page.locator("#event-list .event-item").count() == initial_count

    # 4. Prev / Next month navigation across year boundary
    page.locator("#btn-month-next").click()
    assert "Tháng 1 / 2027" in (page.locator("#month-label").text_content() or "")
    page.locator("#btn-month-prev").click()
    assert "Tháng 12 / 2026" in (page.locator("#month-label").text_content() or "")
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_manual_create_event_full_edit_and_undo_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #31: Manual '+ Thêm lịch' modal (POST /api/events), full datetime &
    relative-reminder edit (PATCH /api/events/{id}), and 2-step LIFO Undo."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    initial_count = page.locator("#event-list .event-item").count()

    # 1. Create a new event manually via '+ Thêm lịch'
    page.locator("#btn-new-event").click()
    page.locator("#edit-dialog").wait_for(state="visible")
    page.locator("#edit-summary").fill("Khám tổng quát E2E")
    page.locator("#edit-start-at").fill("2026-12-20T08:30")
    page.locator("#edit-end-at").fill("2026-12-20T10:00")
    page.locator("#edit-location").fill("Bệnh viện E2E")
    page.locator("#edit-reminder-minutes").select_option("45")
    page.locator("#btn-save-manual-edit").click()
    page.locator("#edit-dialog").wait_for(state="hidden")

    page.wait_for_function(
        "() => (document.getElementById('event-list').textContent || '').includes('Khám tổng quát E2E')"
    )
    assert page.locator("#event-list .event-item").count() == initial_count + 1
    ev_card = page.locator("#event-list .event-item", has_text="Khám tổng quát E2E")
    card_txt = ev_card.text_content() or ""
    assert "08:30" in card_txt and "Bệnh viện E2E" in card_txt and "45" in card_txt

    # 2. Full Edit: shift time + change reminder to 60m
    ev_card.locator(".btn-edit-ev").click()
    page.locator("#edit-dialog").wait_for(state="visible")
    assert page.locator("#edit-status-wrap").is_visible()
    page.locator("#edit-start-at").fill("2026-12-20T09:00")
    page.locator("#edit-end-at").fill("2026-12-20T10:30")
    page.locator("#edit-reminder-minutes").select_option("60")
    page.locator("#btn-save-manual-edit").click()
    page.locator("#edit-dialog").wait_for(state="hidden")
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('#event-list .event-item')).some("
        "el => (el.textContent || '').includes('Khám tổng quát E2E') && (el.textContent || '').includes('-60p'))"
    )
    updated_txt = ev_card.text_content() or ""
    assert "09:00" in updated_txt and "-60p" in updated_txt

    # 3. LIFO Undo #1 reverts the full edit back to 08:30 / 45m
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('#event-list .event-item')).some("
        "el => (el.textContent || '').includes('Khám tổng quát E2E') && (el.textContent || '').includes('-45p'))"
    )
    reverted_txt = ev_card.text_content() or ""
    assert "08:30" in reverted_txt and "-45p" in reverted_txt

    # 4. LIFO Undo #2 deletes the manually created event cleanly
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => !(document.getElementById('event-list').textContent || '').includes('Khám tổng quát E2E')"
    )
    assert page.locator("#event-list .event-item").count() == initial_count
    assert page_errors == []
    assert console_errors == []


@pytest.mark.e2e
def test_e2e_1click_clarification_and_1click_free_slot_conflict_resolution_ui(
    page: Page, live_url: str
) -> None:
    """Real browser E2E #32: 1-click Clarification replies (AM/PM & Tentative confirmation)
    and 1-click Interactive Free-Slot chip conflict resolution -> Apply -> Undo."""
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    page.goto(live_url, wait_until="networkidle")
    page.locator("#btn-load-demo").click()
    page.locator("#event-list .event-item").first.wait_for(state="visible")
    page.locator("#ref-date-input").fill("2026-12-15")

    # 1. 1-click AM/PM clarification: '7 giờ' -> click 'Chọn 19:00 (Tối)' -> resolves to PROPOSE_UPDATE
    page.locator("#chat-textarea").fill("Minh: Họp rà soát giao diện đổi sang 7 giờ nha.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification .btn-quick-clarify").first.wait_for(state="visible")
    assert page.locator("#proposal-clarification .btn-quick-clarify").count() >= 2
    assert not page.locator("#btn-apply").is_visible()

    page.locator("#proposal-clarification .btn-quick-clarify", has_text="19:00").click()
    page.locator("#btn-apply").wait_for(state="visible")
    assert "19:00" in (page.locator("#field-changes-list").text_content() or "")

    # 2. 1-click Tentative confirmation: 'có khi dời sang 16h nhé?' -> click 'Xác nhận chốt lịch này'
    page.locator("#chat-textarea").fill("Minh: Họp rà soát giao diện có khi dời sang 16h nhé?")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-clarification .btn-quick-clarify", has_text="Xác nhận chốt").wait_for(
        state="visible"
    )
    page.locator("#proposal-clarification .btn-quick-clarify", has_text="Xác nhận chốt").click()
    page.locator("#btn-apply").wait_for(state="visible")
    assert "16:00" in (page.locator("#field-changes-list").text_content() or "")

    # 3. 1-click Conflict Free-Slot chip: 20h30 overlaps partner call -> click first free-slot chip -> 0 conflicts -> Apply -> Undo
    page.locator("#chat-textarea").fill("Minh: Ăn tối nhóm sản phẩm dời sang 20h30 nhé.")
    page.locator("#btn-analyze").click()
    page.locator("#proposal-conflicts").wait_for(state="visible")
    page.locator("#proposal-free-slots .btn-pick-free-slot").first.wait_for(state="visible")
    page.locator("#proposal-free-slots .btn-pick-free-slot").first.click()
    page.locator("#proposal-conflicts").wait_for(state="hidden")
    page.locator("#btn-apply").wait_for(state="visible")

    page.locator("#btn-apply").click()
    page.wait_for_function(
        "() => (document.getElementById('status-toast').textContent || '').includes('Đã lưu')"
    )
    page.locator("#btn-undo").click()
    page.wait_for_function(
        "() => (document.getElementById('status-toast').textContent || '').includes('Đã hoàn tác')"
    )
    assert page_errors == []
    assert console_errors == []
