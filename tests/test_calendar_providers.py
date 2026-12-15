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
