"""M3 daily-use acceptance tests: full main demo, absolute dates, relative vs fixed reminders, UI assets."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_m3_main_demo_end_to_end_merge_repaste_and_export(tmp_path: Path) -> None:
    """Exact M3 main demo:
    - Group proposes 20:00, then confirms keeping 19:00 while changing venue (+ relative reminder)
    - During review, user edits another field (`notes`)
    - Preview 3-way merge -> confirm -> re-paste same chat -> still 1 event, user notes preserved,
      fixed reminder untouched, relative reminder stored separately, export warns about duplicate import.
    """
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    demo = client.post("/api/calendar/load-demo").json()
    assert demo["imported_count"] == 5
    assert demo["unsupported_count"] == 1  # recurring weekly standup

    presets = client.get("/api/demo/presets").json()
    main_preset = presets[0]
    assert main_preset["id"] == "demo-main-keep-time-change-place"

    # 1. Analyze main demo chat
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": main_preset["chat_text"],
            "reference_date": main_preset["reference_date"],
            "timezone": main_preset["timezone"],
        },
    ).json()
    assert prop["outcome"] == "PROPOSE_UPDATE"
    by_field = {fc["field"]: fc for fc in prop["field_changes"]}

    # Absolute date alongside Thứ Sáu, time kept, location & relative reminder changed
    assert by_field["start_at"]["kind"] == "KEEP"
    assert "Thứ Sáu" in by_field["start_at"]["display_before"]
    assert "18/12/2026" in by_field["start_at"]["display_before"]
    assert by_field["location"]["kind"] == "CHANGE"
    assert by_field["location"]["after"] == "Quán Bếp Xanh"
    assert by_field["relative_reminder_minutes"]["kind"] == "CHANGE"
    assert by_field["relative_reminder_minutes"]["after"] == 30

    # 2. During review, user edits another field (`notes`) directly in calendar
    target_id = prop["target_event_id"]
    patched = client.patch(
        f"/api/events/{target_id}",
        json={"notes": "Đặt thêm ghế góc yên tĩnh", "expected_version": 1},
    )
    assert patched.status_code == 200

    # 3. Apply without merge confirm -> MERGE_REQUIRED
    first = client.post(
        "/api/proposals/apply",
        json={"proposal_id": prop["proposal_id"], "confirm_merge": False},
    ).json()
    assert first["status"] == "MERGE_REQUIRED"
    assert first["merge_preview"]["merged_snapshot"]["notes"] == "Đặt thêm ghế góc yên tĩnh"
    assert first["merge_preview"]["merged_snapshot"]["location"] == "Quán Bếp Xanh"
    assert first["merge_preview"]["merged_snapshot"]["relative_reminder_minutes"] == 30

    # 4. Confirm merge -> APPLIED
    applied = client.post(
        "/api/proposals/apply",
        json={"proposal_id": prop["proposal_id"], "confirm_merge": True},
    ).json()
    assert applied["status"] == "APPLIED"
    ev = applied["event"]
    assert ev["location"] == "Quán Bếp Xanh"
    assert ev["notes"] == "Đặt thêm ghế góc yên tĩnh"
    assert ev["start_at"].startswith("2026-12-18T19:00:00")
    assert ev["relative_reminder_minutes"] == 30
    assert len(ev["fixed_reminders"]) == 1  # fixed reminder untouched!

    # 5. Re-paste same chat -> NO_CHANGE, still 1 dinner event, user notes preserved
    again = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": main_preset["chat_text"],
            "reference_date": main_preset["reference_date"],
            "timezone": main_preset["timezone"],
        },
    ).json()
    assert again["outcome"] == "NO_CHANGE"
    events = client.get("/api/events").json()
    dinners = [e for e in events if e["uid"] == "demo-dinner-fri@slotmend.local"]
    assert len(dinners) == 1
    assert dinners[0]["notes"] == "Đặt thêm ghế góc yên tĩnh"

    # 6. Export copy preserves UID, incremented sequence, fixed alarm, relative alarm, and warns
    exported = client.get("/api/calendar/export").json()
    assert exported["event_count"] == 5
    assert "trùng" in exported["warning"].lower()
    assert "Quán Bếp Xanh" in exported["ics_content"]
    assert "20261218T020000Z" in exported["ics_content"]
    assert "-PT30M" in exported["ics_content"]


def test_web_ui_assets_and_accessibility_landmarks(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    html = client.get("/")
    assert html.status_code == 200
    body = html.text
    assert "Plans change. Your calendar should keep up." in body
    assert 'class="skip-link"' in body
    assert 'aria-live="polite"' in body
    assert "Alt+A" in body
    assert "Alt+Z" in body
    assert 'id="event-search-input"' in body
    assert 'id="shortcuts-dialog"' in body
    assert 'id="btn-shortcuts-help"' in body
    assert 'id="btn-theme-toggle"' in body
    assert "Alt+D" in body

    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert ":focus-visible" in css.text
    assert "@media (max-width: 860px)" in css.text
    assert "prefers-reduced-motion" in css.text
    assert '[data-theme="dark"]' in css.text

    js = client.get("/static/app.js")
    assert js.status_code == 200
    assert "ĐỔI GIỜ/NGÀY" in js.text
    assert "GIỮ GIỜ" in js.text
    assert "slotmend_theme" in js.text
