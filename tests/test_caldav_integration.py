"""End-to-end tests for CalDAV (RFC 4791) integration using a real embedded local HTTP CalDAV server."""

from __future__ import annotations

import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from slotmend.api.app import create_app

INITIAL_EVENT_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Local CalDAV Test//EN
BEGIN:VEVENT
UID:caldav-dinner-01@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000
DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000
SUMMARY:Ăn tối nhóm CalDAV
LOCATION:Quán Cũ
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
END:VCALENDAR
"""

RECURRING_EVENT_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Local CalDAV Test//EN
BEGIN:VEVENT
UID:caldav-recur-01@slotmend.local
DTSTART;TZID=Asia/Ho_Chi_Minh:20261216T090000
DTEND;TZID=Asia/Ho_Chi_Minh:20261216T093000
SUMMARY:Họp lặp CalDAV
RRULE:FREQ=WEEKLY;BYDAY=MO,WE
SEQUENCE:0
STATUS:CONFIRMED
END:VEVENT
END:VCALENDAR
"""


class FakeCalDavState:
    def __init__(self) -> None:
        self.resources: dict[str, dict[str, str]] = {
            "/cal/dinner.ics": {"etag": '"etag-v1"', "ics": INITIAL_EVENT_ICS},
            "/cal/recur.ics": {"etag": '"etag-r1"', "ics": RECURRING_EVENT_ICS},
        }
        self.put_count = 0


def _start_fake_caldav_server(state: FakeCalDavState) -> tuple[HTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_REPORT(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            parts = []
            for href, item in state.resources.items():
                parts.append(
                    f"""<D:response>
  <D:href>{href}</D:href>
  <D:propstat>
    <D:prop>
      <D:getetag>{item['etag']}</D:getetag>
      <C:calendar-data>{item['ics']}</C:calendar-data>
    </D:prop>
    <D:status>HTTP/1.1 200 OK</D:status>
  </D:propstat>
</D:response>"""
                )
            xml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
                + "\n".join(parts)
                + "</D:multistatus>"
            ).encode("utf-8")
            self.send_response(207)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(xml)))
            self.end_headers()
            self.wfile.write(xml)

        def do_PUT(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            item = state.resources.get(self.path)
            if item is None:
                self.send_response(404)
                self.end_headers()
                return
            if_match = self.headers.get("If-Match", "")
            if if_match and if_match != item["etag"]:
                self.send_response(412)
                self.end_headers()
                return
            state.put_count += 1
            new_etag = f'"etag-v{state.put_count + 1}"'
            item["ics"] = body
            item["etag"] = new_etag
            self.send_response(204)
            self.send_header("ETag", new_etag)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}/cal/"


def test_caldav_read_first_then_opt_in_write_with_etag_conflict_protection(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    state = FakeCalDavState()
    server, cal_url = _start_fake_caldav_server(state)
    try:
        client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))

        # 1. Phase 1: Read-First pull
        with caplog.at_level(logging.INFO, logger="slotmend.api"):
            pulled = client.post(
                "/api/integrations/caldav/pull",
                json={
                    "calendar_url": cal_url,
                    "username": "secret_user_123",
                    "password": "super_secret_password_999",
                },
            )
        assert pulled.status_code == 200
        body = pulled.json()
        assert body["linked_count"] == 2
        assert body["import_result"]["imported_count"] == 2
        assert body["import_result"]["unsupported_count"] == 1  # recurring event flagged!

        # Verify credentials NEVER leaked into logs
        logs = "\n".join(r.getMessage() for r in caplog.records)
        assert "secret_user_123" not in logs
        assert "super_secret_password_999" not in logs
        assert "Ăn tối nhóm CalDAV" not in logs

        # 2. Local analyze + approve change via SlotMend
        prop = client.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Ăn tối nhóm CalDAV giữ 19h nhé, đổi sang Quán Mới CalDAV nha.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        assert prop["outcome"] == "PROPOSE_UPDATE"
        applied = client.post(
            "/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}
        ).json()
        assert applied["status"] == "APPLIED"
        event_id = applied["event"]["id"]

        # 3. Push with allow_write=False (default read-only) MUST be REJECTED
        blocked = client.post(
            "/api/integrations/caldav/push",
            json={"event_id": event_id, "allow_write": False},
        ).json()
        assert blocked["status"] == "REJECTED"
        assert state.put_count == 0

        # 4. Explicit push with allow_write=True succeeds with matching ETag
        pushed = client.post(
            "/api/integrations/caldav/push",
            json={"event_id": event_id, "allow_write": True},
        ).json()
        assert pushed["status"] == "APPLIED"
        assert pushed["new_etag"] == '"etag-v2"'
        assert state.put_count == 1
        assert "Quán Mới CalDAV" in state.resources["/cal/dinner.ics"]["ics"]
        assert "SEQUENCE:1" in state.resources["/cal/dinner.ics"]["ics"]

        # 5. Simulate concurrent remote edit changing ETag on remote CalDAV server
        state.resources["/cal/dinner.ics"]["etag"] = '"etag-remote-newer"'
        state.resources["/cal/dinner.ics"]["ics"] = "REMOTE_NEWER_CONTENT"

        # SlotMend push MUST hit HTTP 412 and stop safely (CONFLICT_STOPPED) without overwriting!
        conflict = client.post(
            "/api/integrations/caldav/push",
            json={"event_id": event_id, "allow_write": True},
        ).json()
        assert conflict["status"] == "CONFLICT_STOPPED"
        assert state.resources["/cal/dinner.ics"]["ics"] == "REMOTE_NEWER_CONTENT"

        # 6. Recurring event push MUST be REJECTED
        events = client.get("/api/events").json()
        recur_ev = next(e for e in events if e["is_recurring"])
        recur_push = client.post(
            "/api/integrations/caldav/push",
            json={"event_id": recur_ev["id"], "allow_write": True},
        ).json()
        assert recur_push["status"] == "REJECTED"
    finally:
        server.shutdown()
        server.server_close()
