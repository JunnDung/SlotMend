"""End-to-end tests for pluggable calendar provider adapters (Google Calendar v3 REST mock + pre-push diff preview)."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from slotmend.api.app import create_app


class FakeGoogleCalendarState:
    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {
            "g-evt-1": {
                "id": "g-evt-1",
                "iCalUID": "gcal-dinner-01@slotmend.local",
                "etag": '"g-etag-1"',
                "summary": "Ăn tối nhóm đối tác",
                "location": "Quán Cũ Google",
                "description": "Ghi chú ban đầu",
                "status": "confirmed",
                "sequence": 0,
                "start": {"dateTime": "2026-12-18T19:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                "end": {"dateTime": "2026-12-18T21:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
            },
            "g-recur-1": {
                "id": "g-recur-1",
                "iCalUID": "gcal-recur-01@slotmend.local",
                "etag": '"g-etag-r1"',
                "summary": "Họp định kỳ tuần",
                "location": "Phòng 1",
                "status": "confirmed",
                "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO"],
                "start": {"dateTime": "2026-12-16T09:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                "end": {"dateTime": "2026-12-16T09:30:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
            },
        }
        self.patch_count = 0


def _start_fake_google_server(state: FakeGoogleCalendarState) -> tuple[HTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/calendar/v3/calendars/primary/events":
                payload = json.dumps({"items": list(state.events.values())}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

        def do_PATCH(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            ev_id = self.path.rsplit("/", 1)[-1]
            ev = state.events.get(ev_id)
            if ev is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if_match = self.headers.get("If-Match", "")
            if if_match and if_match != ev["etag"]:
                self.send_response(412)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            patch_body = json.loads(raw_body.decode("utf-8"))
            state.patch_count += 1
            ev.update(patch_body)
            ev["etag"] = f'"g-etag-{state.patch_count + 1}"'
            out = json.dumps(ev).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("ETag", ev["etag"])
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}/calendar/v3/calendars/primary/events"


def test_google_calendar_adapter_read_first_preview_and_etag_guarded_push(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    state = FakeGoogleCalendarState()
    server, endpoint_url = _start_fake_google_server(state)
    try:
        client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))

        # 1. Read-first pull (verify bearer token NEVER logged!)
        with caplog.at_level(logging.INFO, logger="slotmend.api"):
            pull_resp = client.post(
                "/api/integrations/pull",
                json={
                    "provider": "google_calendar",
                    "endpoint_url": endpoint_url,
                    "bearer_token": "ya29.SUPER_SECRET_TOKEN_XYZ",
                },
            )
        assert pull_resp.status_code == 200
        assert pull_resp.json()["linked_count"] == 2
        assert pull_resp.json()["import_result"]["unsupported_count"] == 1

        logs = "\n".join(r.getMessage() for r in caplog.records)
        assert "SUPER_SECRET_TOKEN_XYZ" not in logs
        assert "Ăn tối nhóm đối tác" not in logs

        # 2. Local SlotMend chat update
        prop = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Ăn tối nhóm đối tác giữ 19h nhé, đổi sang Quán Mới Google nha.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        assert prop["outcome"] == "PROPOSE_UPDATE"
        applied = client.post(
            "/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}
        ).json()
        event_id = applied["event"]["id"]

        # 3. Pre-push diff preview shows exact outbound changes without mutating remote!
        preview = client.post(
            "/api/integrations/push/preview", json={"event_id": event_id}
        ).json()
        assert preview["provider"] == "google_calendar"
        assert preview["etag"] == '"g-etag-1"'
        assert preview["can_push"] is True
        assert len(preview["changed_fields"]) == 1
        assert preview["changed_fields"][0]["field"] == "location"
        assert preview["changed_fields"][0]["remote_before"] == "Quán Cũ Google"
        assert preview["changed_fields"][0]["local_after"] == "Quán Mới Google"
        assert state.patch_count == 0

        # 4. Push without BOTH allow_write AND confirm_push MUST be rejected
        rej1 = client.post(
            "/api/integrations/push",
            json={"event_id": event_id, "allow_write": False, "confirm_push": True},
        ).json()
        assert rej1["status"] == "REJECTED"
        rej2 = client.post(
            "/api/integrations/push",
            json={"event_id": event_id, "allow_write": True, "confirm_push": False},
        ).json()
        assert rej2["status"] == "REJECTED"
        assert state.patch_count == 0

        # 5. Explicit approved push succeeds with ETag match
        pushed = client.post(
            "/api/integrations/push",
            json={
                "event_id": event_id,
                "allow_write": True,
                "confirm_push": True,
                "bearer_token": "ya29.SUPER_SECRET_TOKEN_XYZ",
            },
        ).json()
        assert pushed["status"] == "APPLIED"
        assert pushed["new_etag"] == '"g-etag-2"'
        assert state.events["g-evt-1"]["location"] == "Quán Mới Google"

        # 6. Simulate remote edit bumping ETag -> SlotMend push hits HTTP 412 and stops safely!
        state.events["g-evt-1"]["etag"] = '"g-etag-remote-newer"'
        state.events["g-evt-1"]["location"] = "Remote Edited Venue"
        conflict = client.post(
            "/api/integrations/push",
            json={"event_id": event_id, "allow_write": True, "confirm_push": True},
        ).json()
        assert conflict["status"] == "CONFLICT_STOPPED"
        assert state.events["g-evt-1"]["location"] == "Remote Edited Venue"

        # 7. Recurring event push MUST be rejected
        recur_ev = next(e for e in client.get("/api/events").json() if e["is_recurring"])
        recur_push = client.post(
            "/api/integrations/push",
            json={"event_id": recur_ev["id"], "allow_write": True, "confirm_push": True},
        ).json()
        assert recur_push["status"] == "REJECTED"
    finally:
        server.shutdown()
        server.server_close()


def test_microsoft_graph_and_unified_three_provider_benchmark() -> None:
    """Verify CalDAV, Google Calendar, and Microsoft Graph pass all 120/120 safety, 3-provider reminder sync (pull/diff/selective-push/3-way-merge/rollback), legacy CalDAV parity, safe re-pull ETag guard, selective rollback, CalDAV lossless selective patching, dry-run, accept_remote+undo, REMOTE_DELETED 404, write-confirm, token_file zero-leak & double-rollback idempotency invariants."""
    from benchmarks.run_integrations_benchmark import run_benchmark

    summary = run_benchmark()
    assert summary["passed"] == summary["total"] == 120, summary


def test_microsoft_graph_malformed_and_html_edge_cases() -> None:
    from slotmend.integrations.providers import _parse_microsoft_graph_item, _strip_html_text

    assert _strip_html_text("<p>Phòng <b>A2</b> &amp; máy chiếu</p>") == "Phòng A2 & máy chiếu"

    # Missing ID -> malformed
    item, issue = _parse_microsoft_graph_item(
        {"subject": "No ID"}, "http://127.0.0.1:8000/v1.0/me/events", "Asia/Ho_Chi_Minh"
    )
    assert item is None and issue is not None and issue.code == "MSGRAPH_MISSING_ID"

    # Invalid datetime -> malformed
    item2, issue2 = _parse_microsoft_graph_item(
        {
            "id": "bad-dt",
            "subject": "Bad Time",
            "start": {"dateTime": "not-a-date", "timeZone": "SE Asia Standard Time"},
            "end": {"dateTime": "not-a-date", "timeZone": "SE Asia Standard Time"},
        },
        "http://127.0.0.1:8000/v1.0/me/events",
        "Asia/Ho_Chi_Minh",
    )
    assert item2 is None and issue2 is not None and issue2.code == "INVALID_DATETIME"

    # Cancelled event with UTC timezone + 7-digit fractional seconds
    item3, issue3 = _parse_microsoft_graph_item(
        {
            "id": "cancelled-1",
            "iCalUId": "cancelled-1@slotmend.local",
            "@odata.etag": 'W/"etag-c1"',
            "subject": "Buổi đã hủy",
            "isCancelled": True,
            "start": {"dateTime": "2026-12-20T10:00:00.1234567", "timeZone": "UTC"},
            "end": {"dateTime": "2026-12-20T11:00:00.0000000", "timeZone": "UTC"},
        },
        "http://127.0.0.1:8000/v1.0/me/events",
        "Asia/Ho_Chi_Minh",
    )
    assert issue3 is None and item3 is not None
    assert item3.event.status.value == "CANCELLED"
    assert item3.event.timezone == "UTC"
    assert item3.event.start_at.endswith("+00:00")
    assert item3.remote_etag == 'W/"etag-c1"'


def test_patch_ics_vevent_preserves_extra_properties_and_unapproved_fields() -> None:
    from slotmend.calendar_core.ics_codec import patch_ics_vevent
    from slotmend.contracts import CalendarEvent, EventStatus

    raw_ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Test//EN\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:lossless-1@slotmend.local\r\n"
        "SUMMARY:Họp ban đầu\r\n"
        "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
        "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T150000\r\n"
        "LOCATION:Phòng Cũ\r\n"
        "DESCRIPTION:Nội dung riêng trên CalDAV\r\n"
        "ORGANIZER;CN=Lead:mailto:lead@example.test\r\n"
        "ATTENDEE;CN=Minh;PARTSTAT=ACCEPTED:mailto:minh@example.test\r\n"
        "URL:https://meet.example.test/room-1\r\n"
        "X-APPLE-TRAVEL-ADVISORY-BEHAVIOR:AUTOMATIC\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    edited = CalendarEvent(
        id="id-1",
        uid="lossless-1@slotmend.local",
        summary="Tiêu đề nháp không duyệt",
        start_at="2026-12-18T16:00:00+07:00",
        end_at="2026-12-18T17:00:00+07:00",
        timezone="Asia/Ho_Chi_Minh",
        location="Phòng 505 Đã Duyệt",
        notes="Ghi chú nháp không duyệt",
        status=EventStatus.CONFIRMED,
        sequence=2,
    )
    patched = patch_ics_vevent(raw_ics, edited, approved_fields=["location"])
    assert "Phòng 505 Đã Duyệt" in patched
    assert "Họp ban đầu" in patched
    assert "Tiêu đề nháp không duyệt" not in patched
    assert "Nội dung riêng trên CalDAV" in patched
    assert "Ghi chú nháp không duyệt" not in patched
    assert "ORGANIZER" in patched and "lead@example.test" in patched
    assert "ATTENDEE" in patched and "minh@example.test" in patched
    assert "https://meet.example.test/room-1" in patched
    assert "X-APPLE-TRAVEL-ADVISORY-BEHAVIOR:AUTOMATIC" in patched
    assert "SEQUENCE:2" in patched


def test_google_and_outlook_reminder_parsing_and_sync_equality() -> None:
    from slotmend.integrations.providers import (
        _parse_google_item,
        _parse_microsoft_graph_item,
        _same_sync_value,
    )

    g_item, g_issue = _parse_google_item(
        {
            "id": "g-rem-u1",
            "iCalUID": "g-rem-u1@slotmend.local",
            "summary": "Họp Google",
            "start": {"dateTime": "2026-12-18T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
            "end": {"dateTime": "2026-12-18T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "popup", "minutes": 1440},
                    {"method": "email", "minutes": 30},
                    {"method": "popup", "minutes": 99999},  # > 7 days ignored safely
                ],
            },
        },
        "http://127.0.0.1:9999/events",
        "Asia/Ho_Chi_Minh",
    )
    assert g_issue is None and g_item is not None
    assert g_item.event.relative_reminder_minutes == 30
    assert g_item.event.extra_relative_reminders == [1440]

    ms_item, ms_issue = _parse_microsoft_graph_item(
        {
            "id": "ms-rem-u1",
            "iCalUId": "ms-rem-u1@slotmend.local",
            "subject": "Họp Outlook",
            "start": {"dateTime": "2026-12-18T14:00:00", "timeZone": "SE Asia Standard Time"},
            "end": {"dateTime": "2026-12-18T15:00:00", "timeZone": "SE Asia Standard Time"},
            "isReminderOn": True,
            "reminderMinutesBeforeStart": 45,
        },
        "http://127.0.0.1:9999/me/events",
        "Asia/Ho_Chi_Minh",
    )
    assert ms_issue is None and ms_item is not None
    assert ms_item.event.relative_reminder_minutes == 45

    assert _same_sync_value("relative_reminder_minutes", 30, "30") is True
    assert _same_sync_value("relative_reminder_minutes", None, "") is True
    assert _same_sync_value("extra_relative_reminders_csv", "1440,60", "60, 1440") is True
    assert _same_sync_value("extra_relative_reminders_csv", None, "") is True

