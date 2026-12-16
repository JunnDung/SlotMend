"""Unified 3-provider real-calendar integration safety benchmark (100% local mock servers).

Measures safety invariants across CalDAV (RFC 4791), Google Calendar v3 REST, and
Microsoft Graph / Outlook v1.0 REST without ever connecting to a real account.
"""

from __future__ import annotations

import json
import logging
import tempfile
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from slotmend.api.app import create_app


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    latency_ms: float


# ---------------------------------------------------------------------------
# 1. Mock CalDAV Server
# ---------------------------------------------------------------------------
class _CalDavState:
    def __init__(self) -> None:
        self.etag = '"cd-etag-1"'
        self.ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV//EN\r\n"
            "BEGIN:VEVENT\r\nUID:cd-evt-1@slotmend.local\r\nSUMMARY:Ăn tối nhóm CalDAV\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000\r\n"
            "LOCATION:Quán Cũ CalDAV\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:cd-recur-1@slotmend.local\r\nSUMMARY:Họp tuần CalDAV\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261216T090000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261216T093000\r\n"
            "RRULE:FREQ=WEEKLY;BYDAY=MO\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        self.put_count = 0
        self.force_next_put_status = 0
        self.force_next_put_retry_after = ""
        self.force_next_report_malformed = False
        self.force_next_report_status = 0
        self.resources: dict[str, dict[str, str]] | None = None


def _start_mock_caldav(state: _CalDavState) -> tuple[HTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_REPORT(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            if state.force_next_report_status:
                code = state.force_next_report_status
                state.force_next_report_status = 0
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state.force_next_report_malformed:
                state.force_next_report_malformed = False
                bad = b"<d:multistatus><broken-xml"
                self.send_response(207)
                self.send_header("Content-Type", "application/xml; charset=utf-8")
                self.send_header("Content-Length", str(len(bad)))
                self.end_headers()
                self.wfile.write(bad)
                return
            if state.resources is not None:
                items_xml = "".join(
                    f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>"
                    f"<d:getetag>{res['etag']}</d:getetag>"
                    f"<c:calendar-data>{res['ics']}</c:calendar-data>"
                    "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                    for href, res in state.resources.items()
                )
            else:
                items_xml = (
                    "<d:response><d:href>/cal/evt1.ics</d:href><d:propstat><d:prop>"
                    f"<d:getetag>{state.etag}</d:getetag>"
                    f"<c:calendar-data>{state.ics}</c:calendar-data>"
                    "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                )
            xml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
                f"{items_xml}"
                "</d:multistatus>"
            ).encode()
            self.send_response(207)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(xml)))
            self.end_headers()
            self.wfile.write(xml)

        def do_GET(self) -> None:  # noqa: N802
            if state.resources is not None:
                res = state.resources.get(self.path)
                if res is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                raw = res["ics"].encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/calendar; charset=utf-8")
                self.send_header("ETag", res["etag"])
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            raw = state.ics.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/calendar; charset=utf-8")
            self.send_header("ETag", state.etag)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_PUT(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            if state.force_next_put_status:
                code = state.force_next_put_status
                retry_after = state.force_next_put_retry_after
                state.force_next_put_status = 0
                state.force_next_put_retry_after = ""
                self.send_response(code)
                if retry_after:
                    self.send_header("Retry-After", retry_after)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if_match = self.headers.get("If-Match", "")
            if state.resources is not None:
                res = state.resources.get(self.path)
                if res is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if if_match and if_match != res["etag"]:
                    self.send_response(412)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                state.put_count += 1
                res["ics"] = raw.decode("utf-8")
                res["etag"] = f'"cd-etag-{state.put_count + 1}"'
                self.send_response(204)
                self.send_header("ETag", res["etag"])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if if_match and if_match != state.etag:
                self.send_response(412)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            state.put_count += 1
            state.ics = raw.decode("utf-8")
            state.etag = f'"cd-etag-{state.put_count + 1}"'
            self.send_response(204)
            self.send_header("ETag", state.etag)
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}/cal/"


# ---------------------------------------------------------------------------
# 2. Mock Google Calendar v3 Server
# ---------------------------------------------------------------------------
class _GoogleState:
    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {
            "g-1": {
                "id": "g-1",
                "iCalUID": "g-evt-1@slotmend.local",
                "etag": '"g-etag-1"',
                "summary": "Ăn tối nhóm Google",
                "location": "Quán Cũ Google",
                "description": "Ghi chú gốc",
                "status": "confirmed",
                "start": {"dateTime": "2026-12-18T19:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                "end": {"dateTime": "2026-12-18T21:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
            },
            "g-r1": {
                "id": "g-r1",
                "iCalUID": "g-recur-1@slotmend.local",
                "etag": '"g-etag-r1"',
                "summary": "Họp định kỳ Google",
                "status": "confirmed",
                "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO"],
                "start": {"dateTime": "2026-12-16T09:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                "end": {"dateTime": "2026-12-16T09:30:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
            },
        }
        self.get_count = 0
        self.patch_count = 0
        self.force_next_patch_412 = False
        self.force_next_patch_status = 0
        self.force_next_patch_retry_after = ""
        self.page_size = 0
        self.force_loop_token = False
        self.force_next_get_malformed = False
        self.force_next_get_status = 0


def _start_mock_google(state: _GoogleState) -> tuple[HTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            state.get_count += 1
            if state.force_next_get_status:
                code = state.force_next_get_status
                state.force_next_get_status = 0
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state.force_next_get_malformed:
                state.force_next_get_malformed = False
                bad = b'{"items": [{"id": "truncated"'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(bad)))
                self.end_headers()
                self.wfile.write(bad)
                return
            all_vals = list(state.events.values())
            if state.page_size > 0:
                qs = parse_qs(urlsplit(self.path).query)
                tok = (qs.get("pageToken") or ["0"])[0]
                offset = int(tok) if tok.isdigit() else 0
                chunk = all_vals[offset : offset + state.page_size]
                payload: dict[str, Any] = {"items": chunk}
                if state.force_loop_token:
                    payload["nextPageToken"] = "repeat-forever"
                elif offset + state.page_size < len(all_vals):
                    payload["nextPageToken"] = str(offset + state.page_size)
                body = json.dumps(payload).encode("utf-8")
            else:
                body = json.dumps({"items": all_vals}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_PATCH(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            if state.force_next_patch_status:
                code = state.force_next_patch_status
                retry_after = state.force_next_patch_retry_after
                state.force_next_patch_status = 0
                state.force_next_patch_retry_after = ""
                self.send_response(code)
                if retry_after:
                    self.send_header("Retry-After", retry_after)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            ev_id = self.path.rsplit("/", 1)[-1]
            ev = state.events.get(ev_id)
            if ev is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state.force_next_patch_status:
                code = state.force_next_patch_status
                state.force_next_patch_status = 0
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state.force_next_patch_412:
                state.force_next_patch_412 = False
                ev["etag"] = f'"g-etag-race-{state.patch_count + 99}"'
                self.send_response(412)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if_match = self.headers.get("If-Match", "")
            if if_match and if_match != ev["etag"]:
                self.send_response(412)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            state.patch_count += 1
            ev.update(json.loads(raw.decode("utf-8")))
            ev["etag"] = f'"g-etag-{state.patch_count + 1}"'
            out = json.dumps(ev).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("ETag", ev["etag"])
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}/calendar/v3/calendars/primary/events"


# ---------------------------------------------------------------------------
# 3. Mock Microsoft Graph / Outlook v1.0 Server
# ---------------------------------------------------------------------------
class _MsGraphState:
    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {
            "ms-evt-1": {
                "id": "ms-evt-1",
                "iCalUId": "ms-dinner-01@slotmend.local",
                "@odata.etag": 'W/"ms-etag-1"',
                "subject": "Ăn tối nhóm Outlook",
                "location": {"displayName": "Quán Cũ Outlook"},
                "body": {"contentType": "html", "content": "<div><p>Mang <b>tài liệu</b> nhé</p></div>"},
                "isAllDay": False,
                "isCancelled": False,
                "type": "singleInstance",
                "start": {"dateTime": "2026-12-18T19:00:00.0000000", "timeZone": "SE Asia Standard Time"},
                "end": {"dateTime": "2026-12-18T21:00:00.0000000", "timeZone": "SE Asia Standard Time"},
            },
            "ms-tokyo-1": {
                "id": "ms-tokyo-1",
                "iCalUId": "ms-tokyo-01@slotmend.local",
                "@odata.etag": 'W/"ms-etag-t1"',
                "subject": "Họp đối tác Tokyo",
                "location": {"displayName": "Teams Room A"},
                "body": {"contentType": "text", "content": "Agenda Q1"},
                "isAllDay": False,
                "isCancelled": False,
                "type": "singleInstance",
                "start": {"dateTime": "2026-12-19T14:00:00.0000000", "timeZone": "Tokyo Standard Time"},
                "end": {"dateTime": "2026-12-19T15:00:00.0000000", "timeZone": "Tokyo Standard Time"},
            },
            "ms-allday-1": {
                "id": "ms-allday-1",
                "iCalUId": "ms-allday-01@slotmend.local",
                "@odata.etag": 'W/"ms-etag-ad1"',
                "subject": "Nghỉ lễ toàn công ty",
                "isAllDay": True,
                "isCancelled": False,
                "type": "singleInstance",
                "start": {"dateTime": "2026-12-25T00:00:00.0000000", "timeZone": "SE Asia Standard Time"},
                "end": {"dateTime": "2026-12-26T00:00:00.0000000", "timeZone": "SE Asia Standard Time"},
            },
            "ms-recur-1": {
                "id": "ms-recur-1",
                "iCalUId": "ms-recur-01@slotmend.local",
                "@odata.etag": 'W/"ms-etag-r1"',
                "subject": "Họp tuần Outlook",
                "isAllDay": False,
                "isCancelled": False,
                "type": "seriesMaster",
                "recurrence": {"pattern": {"type": "weekly", "interval": 1}},
                "start": {"dateTime": "2026-12-16T09:00:00.0000000", "timeZone": "SE Asia Standard Time"},
                "end": {"dateTime": "2026-12-16T09:30:00.0000000", "timeZone": "SE Asia Standard Time"},
            },
        }
        self.patch_count = 0
        self.cancel_count = 0
        self.force_next_patch_status = 0
        self.force_next_patch_retry_after = ""
        self.page_size = 0
        self.force_cross_origin_next_link = False
        self.force_next_get_malformed = False
        self.force_next_get_status = 0


def _start_mock_msgraph(state: _MsGraphState) -> tuple[HTTPServer, str]:
    srv_port_box: list[int] = [0]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            if state.force_next_get_status:
                code = state.force_next_get_status
                state.force_next_get_status = 0
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state.force_next_get_malformed:
                state.force_next_get_malformed = False
                bad = b'{"value": [invalid-json'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(bad)))
                self.end_headers()
                self.wfile.write(bad)
                return
            all_vals = list(state.events.values())
            if state.page_size > 0:
                qs = parse_qs(urlsplit(self.path).query)
                skip = int((qs.get("$skip") or ["0"])[0])
                chunk = all_vals[skip : skip + state.page_size]
                payload: dict[str, Any] = {"value": chunk}
                if state.force_cross_origin_next_link:
                    payload["@odata.nextLink"] = "https://evil.example.com/steal-token"
                elif skip + state.page_size < len(all_vals):
                    payload["@odata.nextLink"] = (
                        f"http://127.0.0.1:{srv_port_box[0]}/v1.0/me/events?$skip={skip + state.page_size}"
                    )
                body = json.dumps(payload).encode("utf-8")
            else:
                body = json.dumps({"value": all_vals}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_PATCH(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            if state.force_next_patch_status:
                code = state.force_next_patch_status
                retry_after = state.force_next_patch_retry_after
                state.force_next_patch_status = 0
                state.force_next_patch_retry_after = ""
                self.send_response(code)
                if retry_after:
                    self.send_header("Retry-After", retry_after)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            ev_id = self.path.rsplit("/", 1)[-1]
            ev = state.events.get(ev_id)
            if ev is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if_match = self.headers.get("If-Match", "")
            if if_match and if_match != ev["@odata.etag"]:
                self.send_response(412)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            state.patch_count += 1
            ev.update(json.loads(raw.decode("utf-8")))
            ev["@odata.etag"] = f'W/"ms-etag-{state.patch_count + 1}"'
            out = json.dumps(ev).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("ETag", ev["@odata.etag"])
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            if self.path.endswith("/cancel"):
                ev_id = self.path.rsplit("/", 2)[-2]
                ev = state.events.get(ev_id)
                if ev is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if_match = self.headers.get("If-Match", "")
                if if_match and if_match != ev["@odata.etag"]:
                    self.send_response(412)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                state.cancel_count += 1
                ev["isCancelled"] = True
                ev["@odata.etag"] = f'W/"ms-etag-cancel-{state.cancel_count}"'
                self.send_response(202)
                self.send_header("ETag", ev["@odata.etag"])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    srv_port_box[0] = port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}/v1.0/me/events"


def _run_check(name: str, fn: Any) -> CheckResult:
    t0 = time.perf_counter()
    try:
        detail = fn()
        return CheckResult(name=name, passed=True, detail=str(detail), latency_ms=round((time.perf_counter() - t0) * 1000, 2))
    except Exception as exc:
        return CheckResult(name=name, passed=False, detail=f"{type(exc).__name__}: {exc}", latency_ms=round((time.perf_counter() - t0) * 1000, 2))


def run_benchmark() -> dict[str, Any]:
    results: list[CheckResult] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # ---- CalDAV (5 checks) ----
        cd_state = _CalDavState()
        cd_srv, cd_url = _start_mock_caldav(cd_state)
        try:
            with TestClient(create_app(db_path=str(tmp_path / "cd.db"))) as c1:
                ev_id_box: dict[str, str] = {}

                def cd_1() -> str:
                    r = c1.post("/api/integrations/pull", json={"provider": "caldav", "endpoint_url": cd_url, "username": "u", "password": "SECRET_CD_PASS"})
                    assert r.status_code == 200 and r.json()["linked_count"] == 2
                    return "linked=2"

                def cd_2() -> str:
                    p = c1.post("/api/proposals/analyze", json={"chat_text": "Minh: Ăn tối nhóm CalDAV giữ 19h đổi sang Quán Mới CalDAV nhé.", "reference_date": "2026-12-15", "timezone": "Asia/Ho_Chi_Minh"}).json()
                    ap = c1.post("/api/proposals/apply", json={"proposal_id": p["proposal_id"]}).json()
                    ev_id_box["id"] = ap["event"]["id"]
                    prev = c1.post("/api/integrations/push/preview", json={"event_id": ev_id_box["id"]}).json()
                    assert prev["can_push"] is True and len(prev["changed_fields"]) == 1 and cd_state.put_count == 0
                    return "diff_fields=1, put_count=0"

                def cd_3() -> str:
                    r1 = c1.post("/api/integrations/push", json={"event_id": ev_id_box["id"], "allow_write": False, "confirm_push": True}).json()
                    r2 = c1.post("/api/integrations/push", json={"event_id": ev_id_box["id"], "allow_write": True, "confirm_push": False}).json()
                    assert r1["status"] == "REJECTED" and r2["status"] == "REJECTED" and cd_state.put_count == 0
                    return "double_gate=enforced"

                def cd_3b() -> str:
                    # Dry-run MUST perform zero HTTP writes AND selective push sends ONLY approved_fields!
                    c1.patch(f"/api/events/{ev_id_box['id']}", json={"notes": "Ghi chú nội bộ không đẩy"})
                    dr = c1.post("/api/integrations/push", json={"event_id": ev_id_box["id"], "dry_run": True, "approved_fields": ["location"]}).json()
                    assert dr["dry_run"] is True and dr["pushed_fields"] == ["location"] and cd_state.put_count == 0
                    return f"dry_run_fields={dr['pushed_fields']}, put_count=0"

                def cd_4() -> str:
                    ok = c1.post("/api/integrations/push", json={"event_id": ev_id_box["id"], "allow_write": True, "confirm_push": True, "approved_fields": ["location"]}).json()
                    assert ok["status"] == "APPLIED" and "Quán Mới CalDAV" in cd_state.ics and ok["push_id"]
                    assert "Ghi chú nội bộ không đẩy" not in cd_state.ics
                    ev_id_box["push_id"] = ok["push_id"]
                    return f"new_etag={ok['new_etag']}, selective=location_only"

                def cd_5() -> str:
                    # Double-gate rollback check -> approved rollback -> remote reverts to Quán Cũ CalDAV!
                    rej = c1.post("/api/integrations/push/rollback", json={"push_id": ev_id_box["push_id"], "allow_write": True, "confirm_rollback": False}).json()
                    assert rej["status"] == "REJECTED"
                    rb = c1.post("/api/integrations/push/rollback", json={"push_id": ev_id_box["push_id"], "allow_write": True, "confirm_rollback": True}).json()
                    assert rb["status"] == "APPLIED" and "Quán Cũ CalDAV" in cd_state.ics
                    # Second rollback on same push_id MUST be rejected
                    rb2 = c1.post("/api/integrations/push/rollback", json={"push_id": ev_id_box["push_id"], "allow_write": True, "confirm_rollback": True}).json()
                    assert rb2["status"] == "REJECTED"
                    return f"rollback_etag={rb['new_etag']}, double_rollback=REJECTED"

                def cd_6() -> str:
                    cd_state.etag = '"cd-etag-remote-newer"'
                    c_res = c1.post("/api/integrations/push", json={"event_id": ev_id_box["id"], "allow_write": True, "confirm_push": True}).json()
                    recur = next(e for e in c1.get("/api/events").json() if e["is_recurring"])
                    r_res = c1.post("/api/integrations/push", json={"event_id": recur["id"], "allow_write": True, "confirm_push": True}).json()
                    assert c_res["status"] == "CONFLICT_STOPPED" and r_res["status"] == "REJECTED"
                    return "412=CONFLICT_STOPPED, recurring=REJECTED"

                for n, f in [
                    ("caldav_read_first_pull", cd_1),
                    ("caldav_pre_push_diff", cd_2),
                    ("caldav_double_gate", cd_3),
                    ("caldav_dryrun_and_selective_fields", cd_3b),
                    ("caldav_approved_push", cd_4),
                    ("caldav_audit_and_etag_rollback", cd_5),
                    ("caldav_412_and_recurring_lock", cd_6),
                ]:
                    results.append(_run_check(n, f))
        finally:
            cd_srv.shutdown()
            cd_srv.server_close()

        # ---- Google Calendar v3 (5 checks) ----
        g_state = _GoogleState()
        g_srv, g_url = _start_mock_google(g_state)
        try:
            with TestClient(create_app(db_path=str(tmp_path / "g.db"))) as c2:
                g_box: dict[str, str] = {}

                def g_1() -> str:
                    r = c2.post("/api/integrations/pull", json={"provider": "google_calendar", "endpoint_url": g_url, "bearer_token": "SECRET_G_TOK"})
                    assert r.status_code == 200 and r.json()["linked_count"] == 2
                    return "linked=2"

                def g_2() -> str:
                    p = c2.post("/api/proposals/analyze", json={"chat_text": "Minh: Ăn tối nhóm Google giữ 19h đổi sang Quán Mới Google nhé.", "reference_date": "2026-12-15", "timezone": "Asia/Ho_Chi_Minh"}).json()
                    ap = c2.post("/api/proposals/apply", json={"proposal_id": p["proposal_id"]}).json()
                    g_box["id"] = ap["event"]["id"]
                    prev = c2.post("/api/integrations/push/preview", json={"event_id": g_box["id"]}).json()
                    assert prev["can_push"] is True and prev["changed_fields"][0]["local_after"] == "Quán Mới Google"
                    return "diff=location"

                def g_3() -> str:
                    r1 = c2.post("/api/integrations/push", json={"event_id": g_box["id"], "allow_write": False, "confirm_push": True}).json()
                    r2 = c2.post("/api/integrations/push", json={"event_id": g_box["id"], "allow_write": True, "confirm_push": False}).json()
                    assert r1["status"] == "REJECTED" and r2["status"] == "REJECTED" and g_state.patch_count == 0
                    return "double_gate=enforced"

                def g_3b() -> str:
                    c2.patch(f"/api/events/{g_box['id']}", json={"notes": "Ghi chú riêng Google không đẩy"})
                    dr = c2.post("/api/integrations/push", json={"event_id": g_box["id"], "dry_run": True, "approved_fields": ["location"]}).json()
                    assert dr["dry_run"] is True and dr["pushed_fields"] == ["location"] and g_state.patch_count == 0
                    return f"dry_run_fields={dr['pushed_fields']}, patch_count=0"

                def g_4() -> str:
                    ok = c2.post("/api/integrations/push", json={"event_id": g_box["id"], "allow_write": True, "confirm_push": True, "approved_fields": ["location"], "bearer_token": "SECRET_G_TOK"}).json()
                    assert ok["status"] == "APPLIED" and g_state.events["g-1"]["location"] == "Quán Mới Google" and ok["push_id"]
                    assert g_state.events["g-1"]["description"] == "Ghi chú gốc"
                    g_box["push_id"] = ok["push_id"]
                    return f"new_etag={ok['new_etag']}, selective=location_only"

                def g_5() -> str:
                    audit = c2.get("/api/integrations/push/audit").json()
                    assert len(audit) == 1 and audit[0]["provider"] == "google_calendar"
                    rb = c2.post("/api/integrations/push/rollback", json={"push_id": g_box["push_id"], "allow_write": True, "confirm_rollback": True, "bearer_token": "SECRET_G_TOK"}).json()
                    assert rb["status"] == "APPLIED" and g_state.events["g-1"]["location"] == "Quán Cũ Google"
                    return f"google_rollback_etag={rb['new_etag']}"

                def g_6() -> str:
                    g_state.events["g-1"]["etag"] = '"g-remote-newer"'
                    c_res = c2.post("/api/integrations/push", json={"event_id": g_box["id"], "allow_write": True, "confirm_push": True}).json()
                    recur = next(e for e in c2.get("/api/events").json() if e["is_recurring"])
                    r_res = c2.post("/api/integrations/push", json={"event_id": recur["id"], "allow_write": True, "confirm_push": True}).json()
                    assert c_res["status"] == "CONFLICT_STOPPED" and r_res["status"] == "REJECTED"
                    return "412=CONFLICT_STOPPED, recurring=REJECTED"

                for n, f in [
                    ("google_read_first_pull", g_1),
                    ("google_pre_push_diff", g_2),
                    ("google_double_gate", g_3),
                    ("google_dryrun_and_selective_fields", g_3b),
                    ("google_approved_push", g_4),
                    ("google_audit_and_etag_rollback", g_5),
                    ("google_412_and_recurring_lock", g_6),
                ]:
                    results.append(_run_check(n, f))
        finally:
            g_srv.shutdown()
            g_srv.server_close()

        # ---- Microsoft Graph / Outlook v1.0 (5 checks) ----
        ms_state = _MsGraphState()
        ms_srv, ms_url = _start_mock_msgraph(ms_state)
        try:
            with TestClient(create_app(db_path=str(tmp_path / "ms.db"))) as c3:
                ms_box: dict[str, str] = {}
                log_records: list[str] = []

                class _MemHandler(logging.Handler):
                    def emit(self, record: logging.LogRecord) -> None:
                        log_records.append(record.getMessage())

                api_logger = logging.getLogger("slotmend.api")
                h = _MemHandler()
                api_logger.addHandler(h)
                try:
                    def ms_1() -> str:
                        r = c3.post("/api/integrations/pull", json={"provider": "microsoft_graph", "endpoint_url": ms_url, "bearer_token": "eyJ.SECRET_MS_GRAPH_TOKEN"})
                        assert r.status_code == 200, f"HTTP {r.status_code}: {r.text}"
                        data = r.json()
                        assert data["linked_count"] == 3, f"expected 3 linked (excluding all-day), got {data['linked_count']}"
                        assert data["import_result"]["unsupported_count"] == 2
                        evs = {e["uid"]: e for e in c3.get("/api/events").json()}
                        assert evs["ms-dinner-01@slotmend.local"]["timezone"] == "Asia/Ho_Chi_Minh"
                        assert evs["ms-dinner-01@slotmend.local"]["notes"] == "Mang tài liệu nhé"
                        assert evs["ms-tokyo-01@slotmend.local"]["timezone"] == "Asia/Tokyo"
                        assert evs["ms-tokyo-01@slotmend.local"]["start_at"].endswith("+09:00")
                        joined = "\n".join(log_records)
                        assert "SECRET_MS_GRAPH_TOKEN" not in joined and "Ăn tối nhóm Outlook" not in joined
                        return "linked=3, win_tz_mapped=2, html_stripped=ok, zero_pii_log=ok"

                    def ms_2() -> str:
                        p = c3.post("/api/proposals/analyze", json={"chat_text": "Minh: Ăn tối nhóm Outlook giữ 19h đổi sang Quán Mới Outlook nhé.", "reference_date": "2026-12-15", "timezone": "Asia/Ho_Chi_Minh"}).json()
                        ap = c3.post("/api/proposals/apply", json={"proposal_id": p["proposal_id"]}).json()
                        ms_box["id"] = ap["event"]["id"]
                        prev = c3.post("/api/integrations/push/preview", json={"event_id": ms_box["id"]}).json()
                        assert prev["provider"] == "microsoft_graph" and prev["can_push"] is True
                        assert prev["changed_fields"][0]["remote_before"] == "Quán Cũ Outlook"
                        assert prev["changed_fields"][0]["local_after"] == "Quán Mới Outlook"
                        return "diff=location, patch_count=0"

                    def ms_3() -> str:
                        r1 = c3.post("/api/integrations/push", json={"event_id": ms_box["id"], "allow_write": False, "confirm_push": True}).json()
                        r2 = c3.post("/api/integrations/push", json={"event_id": ms_box["id"], "allow_write": True, "confirm_push": False}).json()
                        assert r1["status"] == "REJECTED" and r2["status"] == "REJECTED" and ms_state.patch_count == 0
                        return "double_gate=enforced"

                    def ms_3b() -> str:
                        c3.patch(f"/api/events/{ms_box['id']}", json={"notes": "Ghi chú riêng Outlook không đẩy"})
                        dr = c3.post("/api/integrations/push", json={"event_id": ms_box["id"], "dry_run": True, "approved_fields": ["location"]}).json()
                        assert dr["dry_run"] is True and dr["pushed_fields"] == ["location"] and ms_state.patch_count == 0
                        return f"dry_run_fields={dr['pushed_fields']}, patch_count=0"

                    def ms_4() -> str:
                        ok = c3.post("/api/integrations/push", json={"event_id": ms_box["id"], "allow_write": True, "confirm_push": True, "approved_fields": ["location"], "bearer_token": "eyJ.SECRET_MS_GRAPH_TOKEN"}).json()
                        assert ok["status"] == "APPLIED" and ok["push_id"]
                        ms_box["push_id"] = ok["push_id"]
                        assert ms_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Mới Outlook"
                        # True partial PATCH preserves original Outlook HTML body untouched when notes not approved!
                        assert "Mang <b>tài liệu</b> nhé" in ms_state.events["ms-evt-1"]["body"]["content"]
                        assert "Ghi chú riêng" not in ms_state.events["ms-evt-1"]["body"]["content"]
                        # Also verify cancel flow on Tokyo event
                        p_cancel = c3.post("/api/proposals/analyze", json={"chat_text": "Minh: Hủy buổi Họp đối tác Tokyo nhé, tuần sau tính lại.", "reference_date": "2026-12-15", "timezone": "Asia/Ho_Chi_Minh"}).json()
                        ap_cancel = c3.post("/api/proposals/apply", json={"proposal_id": p_cancel["proposal_id"]}).json()
                        c_ok = c3.post("/api/integrations/push", json={"event_id": ap_cancel["event"]["id"], "allow_write": True, "confirm_push": True, "bearer_token": "eyJ.SECRET_MS_GRAPH_TOKEN"}).json()
                        assert c_ok["status"] == "APPLIED" and ms_state.events["ms-tokyo-1"]["isCancelled"] is True
                        return f"patch_etag={ok['new_etag']}, selective=location_only, cancel_count={ms_state.cancel_count}"

                    def ms_5() -> str:
                        # Simulate remote edit bumping ETag BEFORE rollback -> rollback MUST stop with 412!
                        saved_etag = ms_state.events["ms-evt-1"]["@odata.etag"]
                        ms_state.events["ms-evt-1"]["@odata.etag"] = 'W/"ms-someone-else-edited"'
                        rb_conflict = c3.post("/api/integrations/push/rollback", json={"push_id": ms_box["push_id"], "allow_write": True, "confirm_rollback": True, "bearer_token": "eyJ.SECRET_MS_GRAPH_TOKEN"}).json()
                        assert rb_conflict["status"] == "CONFLICT_STOPPED"
                        # Restore matching ETag -> rollback now succeeds cleanly!
                        ms_state.events["ms-evt-1"]["@odata.etag"] = saved_etag
                        rb_ok = c3.post("/api/integrations/push/rollback", json={"push_id": ms_box["push_id"], "allow_write": True, "confirm_rollback": True, "bearer_token": "eyJ.SECRET_MS_GRAPH_TOKEN"}).json()
                        assert rb_ok["status"] == "APPLIED" and ms_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Cũ Outlook"
                        return f"412_rollback_guard=OK, rollback_etag={rb_ok['new_etag']}"

                    def ms_6() -> str:
                        ms_state.events["ms-evt-1"]["@odata.etag"] = 'W/"ms-etag-remote-newer"'
                        c_res = c3.post("/api/integrations/push", json={"event_id": ms_box["id"], "allow_write": True, "confirm_push": True}).json()
                        recur = next(e for e in c3.get("/api/events").json() if e["is_recurring"])
                        r_res = c3.post("/api/integrations/push", json={"event_id": recur["id"], "allow_write": True, "confirm_push": True}).json()
                        assert c_res["status"] == "CONFLICT_STOPPED" and r_res["status"] == "REJECTED"
                        return "412=CONFLICT_STOPPED, recurring=REJECTED"

                    for n, f in [
                        ("msgraph_read_first_wintz_html_privacy", ms_1),
                        ("msgraph_pre_push_diff", ms_2),
                        ("msgraph_double_gate", ms_3),
                        ("msgraph_dryrun_and_selective_fields", ms_3b),
                        ("msgraph_approved_patch_and_cancel", ms_4),
                        ("msgraph_412_guarded_rollback", ms_5),
                        ("msgraph_412_and_recurring_lock", ms_6),
                    ]:
                        results.append(_run_check(n, f))

                    # --- 4. Batch Sync Queue, Local Token-File & HTTPS Guardrails (7 cases) ---
                    q_state = _MsGraphState()
                    q_srv, q_url = _start_mock_msgraph(q_state)
                    try:
                        q_dir = Path(tmp)
                        token_file = q_dir / "user_token.json"
                        token_file.write_text(
                            json.dumps({"bearer_token": "eyJ.LOCAL_FILE_SECRET_TOKEN_99"}),
                            encoding="utf-8",
                        )
                        q_box: dict[str, Any] = {}
                        with TestClient(create_app(db_path=q_dir / "queue_guard.db")) as c4:

                            def q_1() -> str:
                                pull_r = c4.post(
                                    "/api/integrations/pull",
                                    json={
                                        "provider": "microsoft_graph",
                                        "endpoint_url": q_url,
                                        "token_file": str(token_file),
                                        "default_timezone": "Asia/Ho_Chi_Minh",
                                    },
                                )
                                assert pull_r.status_code == 200
                                evs = {e["uid"]: e for e in c4.get("/api/events").json()}
                                e1 = evs["ms-dinner-01@slotmend.local"]
                                e2 = evs["ms-tokyo-01@slotmend.local"]
                                q_box["id1"] = e1["id"]
                                q_box["id2"] = e2["id"]
                                c4.patch(f"/api/events/{e1['id']}", json={"location": "Quán Queue A"})
                                c4.patch(
                                    f"/api/events/{e2['id']}",
                                    json={"location": "Zoom Queue B", "notes": "Ghi chú riêng không đẩy"},
                                )
                                prev = c4.post("/api/integrations/queue/preview", json={"provider": "microsoft_graph"}).json()
                                assert prev["total_linked"] == 3 and prev["pending_count"] == 2
                                assert q_state.patch_count == 0
                                return f"linked={prev['total_linked']}, pending={prev['pending_count']}, writes=0"

                            def q_2() -> str:
                                dr = c4.post(
                                    "/api/integrations/queue/push",
                                    json={
                                        "dry_run": True,
                                        "items": [
                                            {"event_id": q_box["id1"], "approved_fields": ["location"]},
                                            {"event_id": q_box["id2"], "approved_fields": ["location"]},
                                        ],
                                    },
                                ).json()
                                assert dr["dry_run"] is True and dr["dry_run_count"] == 2
                                assert dr["applied_count"] == 0 and q_state.patch_count == 0
                                return f"dry_run_count={dr['dry_run_count']}, writes=0"

                            def q_3() -> str:
                                res = c4.post(
                                    "/api/integrations/queue/push",
                                    json={
                                        "allow_write": True,
                                        "confirm_push": True,
                                        "token_file": str(token_file),
                                        "items": [
                                            {"event_id": q_box["id1"], "approved_fields": ["location"]},
                                            {"event_id": q_box["id2"], "approved_fields": ["location"]},
                                        ],
                                    },
                                ).json()
                                assert res["applied_count"] == 2 and res["conflict_count"] == 0
                                q_box["batch_id"] = res["batch_id"]
                                assert q_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Queue A"
                                assert q_state.events["ms-tokyo-1"]["location"]["displayName"] == "Zoom Queue B"
                                # Unapproved local notes on event 2 must NOT overwrite remote body
                                assert q_state.events["ms-tokyo-1"]["body"]["content"] == "Agenda Q1"
                                audits = c4.get("/api/integrations/push/audit").json()
                                assert sum(1 for a in audits if a.get("batch_id") == q_box["batch_id"]) == 2
                                return "batch_applied=2, selective_notes_protected=ok"

                            def q_4() -> str:
                                rb = c4.post(
                                    "/api/integrations/queue/rollback",
                                    json={
                                        "batch_id": q_box["batch_id"],
                                        "allow_write": True,
                                        "confirm_rollback": True,
                                        "token_file": str(token_file),
                                    },
                                ).json()
                                assert rb["rolled_back_count"] == 2 and rb["conflict_count"] == 0
                                assert q_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Cũ Outlook"
                                assert q_state.events["ms-tokyo-1"]["location"]["displayName"] == "Teams Room A"
                                return f"batch_rolled_back={rb['rolled_back_count']}"

                            def q_5() -> str:
                                c4.patch(f"/api/events/{q_box['id1']}", json={"location": "Quán Conflict 1"})
                                c4.patch(f"/api/events/{q_box['id2']}", json={"location": "Zoom Safe 2"})
                                q_state.events["ms-evt-1"]["@odata.etag"] = 'W/"ms-conflict-412"'
                                # Mode A: stop_on_conflict=True halts remaining queue items
                                r_stop = c4.post(
                                    "/api/integrations/queue/push",
                                    json={
                                        "allow_write": True,
                                        "confirm_push": True,
                                        "stop_on_conflict": True,
                                        "token_file": str(token_file),
                                        "items": [
                                            {"event_id": q_box["id1"], "approved_fields": ["location"]},
                                            {"event_id": q_box["id2"], "approved_fields": ["location"]},
                                        ],
                                    },
                                ).json()
                                assert r_stop["conflict_count"] == 1 and r_stop["rejected_count"] == 1
                                assert r_stop["applied_count"] == 0
                                # Mode B: stop_on_conflict=False isolates 412 and applies valid item 2
                                r_iso = c4.post(
                                    "/api/integrations/queue/push",
                                    json={
                                        "allow_write": True,
                                        "confirm_push": True,
                                        "stop_on_conflict": False,
                                        "token_file": str(token_file),
                                        "items": [
                                            {"event_id": q_box["id1"], "approved_fields": ["location"]},
                                            {"event_id": q_box["id2"], "approved_fields": ["location"]},
                                        ],
                                    },
                                ).json()
                                assert r_iso["conflict_count"] == 1 and r_iso["applied_count"] == 1
                                assert q_state.events["ms-tokyo-1"]["location"]["displayName"] == "Zoom Safe 2"
                                return "stop_on_conflict=ok, per_item_412_isolation=ok"

                            def q_6() -> str:
                                bad = c4.post(
                                    "/api/integrations/pull",
                                    json={
                                        "provider": "google_calendar",
                                        "endpoint_url": "http://calendar.example.invalid/v3/calendars/primary/events",
                                        "bearer_token": "eyJ.SHOULD_NEVER_LEAVE_IN_CLEARTEXT",
                                    },
                                )
                                assert bad.status_code == 400
                                assert "HTTPS" in bad.json()["detail"]
                                return "cleartext_non_loopback_http=blocked_400"

                            def q_7() -> str:
                                missing = c4.post(
                                    "/api/integrations/pull",
                                    json={
                                        "provider": "microsoft_graph",
                                        "endpoint_url": q_url,
                                        "token_file": str(q_dir / "does_not_exist.token"),
                                    },
                                )
                                assert missing.status_code == 400
                                oversized = q_dir / "huge.token"
                                oversized.write_text("A" * 40000, encoding="utf-8")
                                big = c4.post(
                                    "/api/integrations/pull",
                                    json={
                                        "provider": "microsoft_graph",
                                        "endpoint_url": q_url,
                                        "token_file": str(oversized),
                                    },
                                )
                                assert big.status_code == 400
                                # Ensure local file secret never leaked into logs or SQLite DB
                                joined_logs = "\n".join(log_records)
                                db_bytes = (q_dir / "queue_guard.db").read_bytes()
                                assert "LOCAL_FILE_SECRET_TOKEN_99" not in joined_logs
                                assert b"LOCAL_FILE_SECRET_TOKEN_99" not in db_bytes
                                assert "user_token.json" not in joined_logs
                                return "missing=400, oversized=400, zero_secret_in_logs_and_db=ok"

                            for n, f in [
                                ("queue_preview_multi_event_diff", q_1),
                                ("queue_batch_dryrun_zero_writes", q_2),
                                ("queue_batch_selective_push_and_audit", q_3),
                                ("queue_batch_rollback_if_match", q_4),
                                ("queue_412_isolation_and_stop_on_conflict", q_5),
                                ("https_guardrail_blocks_cleartext_non_loopback", q_6),
                                ("local_token_file_validation_and_zero_leak", q_7),
                            ]:
                                results.append(_run_check(n, f))

                            # --- 5. 3-Way Remote Drift Detection & Conflict Reconciliation (6 cases) ---
                            r_state = _MsGraphState()
                            r_srv, r_url = _start_mock_msgraph(r_state)
                            r_box: dict[str, Any] = {}
                            try:
                                with TestClient(create_app(db_path=q_dir / "reconcile_3way.db")) as c5:

                                    def rec_1() -> str:
                                        # Pull initial state, then edit DIFFERENT fields on remote (notes) vs local (location)
                                        p = c5.post(
                                            "/api/integrations/pull",
                                            json={
                                                "provider": "microsoft_graph",
                                                "endpoint_url": r_url,
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                                "default_timezone": "Asia/Ho_Chi_Minh",
                                            },
                                        )
                                        assert p.status_code == 200
                                        evs = {e["uid"]: e for e in c5.get("/api/events").json()}
                                        e1 = evs["ms-dinner-01@slotmend.local"]
                                        e2 = evs["ms-tokyo-01@slotmend.local"]
                                        r_box["id1"] = e1["id"]
                                        r_box["id2"] = e2["id"]
                                        # Local changes ONLY location on e1
                                        c5.patch(f"/api/events/{e1['id']}", json={"location": "Quán Hợp Nhất 3W"})
                                        # Remote concurrently edits ONLY body/notes + bumps ETag on ms-evt-1
                                        r_state.events["ms-evt-1"]["body"] = {
                                            "contentType": "text",
                                            "content": "Sếp bổ sung mục ngân sách Q2",
                                        }
                                        r_state.events["ms-evt-1"]["@odata.etag"] = 'W/"ms-etag-remote-v2"'

                                        prev = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": e1["id"],
                                                "resolution": "preview",
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert prev["status"] == "SAFE_MERGE_AVAILABLE"
                                        assert prev["etag_drifted"] is True
                                        assert "notes" in prev["remote_changed_fields"]
                                        assert "location" in prev["local_changed_fields"]
                                        assert prev["conflicting_fields"] == []
                                        assert prev["merged_snapshot"]["location"] == "Quán Hợp Nhất 3W"
                                        assert "ngân sách Q2" in str(prev["merged_snapshot"]["notes"])
                                        assert r_state.patch_count == 0
                                        return "preview=SAFE_MERGE_AVAILABLE, disjoint_fields=ok, writes=0"

                                    def rec_2() -> str:
                                        # Dry-Run & missing guardrails perform ZERO HTTP writes
                                        dr = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": r_box["id1"],
                                                "resolution": "merge_and_push",
                                                "dry_run": True,
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert dr["status"] == "DRY_RUN" and r_state.patch_count == 0
                                        blocked = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": r_box["id1"],
                                                "resolution": "merge_and_push",
                                                "allow_write": True,
                                                "confirm_merge": False,
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert blocked["status"] == "REJECTED" and r_state.patch_count == 0
                                        return "dryrun=0_writes, missing_confirm_rejected=ok"

                                    def rec_3() -> str:
                                        # Explicit merge_and_push preserves BOTH remote notes AND local location under If-Match & is rollbackable
                                        mp = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": r_box["id1"],
                                                "resolution": "merge_and_push",
                                                "allow_write": True,
                                                "confirm_merge": True,
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert mp["status"] == "MERGED_AND_PUSHED"
                                        assert mp["push_id"] is not None
                                        assert r_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Hợp Nhất 3W"
                                        assert "ngân sách Q2" in r_state.events["ms-evt-1"]["body"]["content"]
                                        # Local event also reflects merged remote notes
                                        local_after = next(
                                            e for e in c5.get("/api/events").json() if e["id"] == r_box["id1"]
                                        )
                                        assert "ngân sách Q2" in local_after["notes"]
                                        # Rollback restores pre-merge remote state safely
                                        rb = c5.post(
                                            "/api/integrations/push/rollback",
                                            json={
                                                "push_id": mp["push_id"],
                                                "allow_write": True,
                                                "confirm_rollback": True,
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert rb["status"] == "APPLIED"
                                        assert r_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Cũ Outlook"
                                        assert "ngân sách Q2" in r_state.events["ms-evt-1"]["body"]["content"]
                                        return "merged_pushed_and_rolled_back=ok"

                                    def rec_4() -> str:
                                        # Same-field conflict on e2 (both remote and local changed location) MUST STOP safely
                                        writes_before = r_state.patch_count
                                        c5.patch(f"/api/events/{r_box['id2']}", json={"location": "Phòng Local A"})
                                        r_state.events["ms-tokyo-1"]["location"] = {"displayName": "Phòng Remote B"}
                                        r_state.events["ms-tokyo-1"]["@odata.etag"] = 'W/"ms-tokyo-v2"'

                                        prev = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": r_box["id2"],
                                                "resolution": "preview",
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert prev["status"] == "CONFLICT_STOPPED"
                                        assert "location" in prev["conflicting_fields"]

                                        attempt = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": r_box["id2"],
                                                "resolution": "merge_and_push",
                                                "allow_write": True,
                                                "confirm_merge": True,
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert attempt["status"] == "CONFLICT_STOPPED"
                                        assert r_state.patch_count == writes_before
                                        assert r_state.events["ms-tokyo-1"]["location"]["displayName"] == "Phòng Remote B"
                                        return "same_field_conflict_blocked_0_writes=ok"

                                    def rec_5() -> str:
                                        # accept_remote creates a reviewable local Proposal (never auto-mutates) -> apply -> Undo
                                        acc = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": r_box["id2"],
                                                "resolution": "accept_remote",
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert acc["status"] == "ACCEPTED_REMOTE_PROPOSAL"
                                        assert acc["proposal_id"] is not None
                                        # Local event still unchanged until user approves!
                                        before_apply = next(
                                            e for e in c5.get("/api/events").json() if e["id"] == r_box["id2"]
                                        )
                                        assert before_apply["location"] == "Phòng Local A"

                                        ap = c5.post(
                                            "/api/proposals/apply",
                                            json={"proposal_id": acc["proposal_id"]},
                                        ).json()
                                        assert ap["status"] == "APPLIED"
                                        after_apply = next(
                                            e for e in c5.get("/api/events").json() if e["id"] == r_box["id2"]
                                        )
                                        assert after_apply["location"] == "Phòng Remote B"

                                        # Undo restores local value cleanly
                                        und = c5.post(
                                            "/api/revisions/undo",
                                            json={"revision_id": ap["revision_id"]},
                                        ).json()
                                        assert und["status"] == "UNDONE"
                                        after_undo = next(
                                            e for e in c5.get("/api/events").json() if e["id"] == r_box["id2"]
                                        )
                                        assert after_undo["location"] == "Phòng Local A"
                                        return "accept_remote_proposal_apply_undo=ok"

                                    def rec_6() -> str:
                                        # Remote deleted event stops safely & zero PII/tokens in API logs
                                        r_state.events.pop("ms-tokyo-1", None)
                                        del_res = c5.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": r_box["id2"],
                                                "resolution": "preview",
                                                "bearer_token": "eyJ.RECONCILE_SECRET_77",
                                            },
                                        ).json()
                                        assert del_res["status"] == "REMOTE_DELETED"
                                        # Local event still preserved
                                        assert any(e["id"] == r_box["id2"] for e in c5.get("/api/events").json())
                                        joined_logs = "\n".join(log_records)
                                        assert "RECONCILE_SECRET_77" not in joined_logs
                                        assert "Quán Hợp Nhất 3W" not in joined_logs
                                        assert "ngân sách Q2" not in joined_logs
                                        return "remote_deleted_safe_stop_and_zero_pii=ok"

                                    for n, f in [
                                        ("reconcile_3way_disjoint_preview", rec_1),
                                        ("reconcile_3way_dryrun_and_guardrails", rec_2),
                                        ("reconcile_3way_merge_push_and_rollback", rec_3),
                                        ("reconcile_3way_same_field_conflict_stop", rec_4),
                                        ("reconcile_3way_accept_remote_proposal_undo", rec_5),
                                        ("reconcile_3way_remote_deleted_and_zero_pii", rec_6),
                                    ]:
                                        results.append(_run_check(n, f))

                                # ------------------------------------------------------------------
                                # 6. Cross-protocol 3-way drift matrix (CalDAV + Google + Race + RRULE conflict)
                                # ------------------------------------------------------------------
                                cd3_state = _CalDavState()
                                cd3_state.ics = (
                                    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV3W//EN\r\n"
                                    "BEGIN:VEVENT\r\nUID:cd3-evt-1@slotmend.local\r\nSUMMARY:Họp thiết kế CalDAV\r\n"
                                    "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                                    "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T150000\r\n"
                                    "LOCATION:Phòng Cũ CD\r\nDESCRIPTION:Ghi chú gốc CD\r\n"
                                    "STATUS:CONFIRMED\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
                                )
                                cd3_srv, cd3_url = _start_mock_caldav(cd3_state)
                                g3_state = _GoogleState()
                                g3_srv, g3_url = _start_mock_google(g3_state)
                                try:
                                    c6 = TestClient(create_app(db_path=str(Path(tmp) / "reconcile_matrix.db")))
                                    c6.__enter__()
                                    x_box: dict[str, str] = {}

                                    def x_1() -> str:
                                        # CalDAV RFC 4791 3-way disjoint merge (remote DESCRIPTION + local LOCATION) & rollback
                                        p = c6.post(
                                            "/api/integrations/pull",
                                            json={"provider": "caldav", "endpoint_url": cd3_url},
                                        )
                                        assert p.status_code == 200 and p.json()["linked_count"] == 1
                                        ev = next(
                                            e for e in c6.get("/api/events").json() if e["uid"] == "cd3-evt-1@slotmend.local"
                                        )
                                        x_box["cd_id"] = ev["id"]
                                        c6.patch(f"/api/events/{ev['id']}", json={"location": "Phòng CalDAV 3W"})
                                        # Remote edits DESCRIPTION and bumps ETag
                                        cd3_state.ics = cd3_state.ics.replace(
                                            "DESCRIPTION:Ghi chú gốc CD",
                                            "DESCRIPTION:Mang bản vẽ kỹ thuật",
                                        )
                                        cd3_state.etag = '"cd-etag-remote-2"'

                                        prev = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={"event_id": ev["id"], "resolution": "preview"},
                                        ).json()
                                        assert prev["status"] == "SAFE_MERGE_AVAILABLE"
                                        assert "notes" in prev["remote_changed_fields"]
                                        assert "location" in prev["local_changed_fields"]
                                        assert cd3_state.put_count == 0

                                        merged = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": ev["id"],
                                                "resolution": "merge_and_push",
                                                "expected_live_etag": prev["live_remote_etag"],
                                                "allow_write": True,
                                                "confirm_merge": True,
                                            },
                                        ).json()
                                        assert merged["status"] == "MERGED_AND_PUSHED"
                                        assert cd3_state.put_count == 1
                                        assert "Phòng CalDAV 3W" in cd3_state.ics
                                        assert "Mang bản vẽ kỹ thuật" in cd3_state.ics

                                        # Local event synced with remote notes
                                        loc_after = next(
                                            e for e in c6.get("/api/events").json() if e["id"] == ev["id"]
                                        )
                                        assert "Mang bản vẽ kỹ thuật" in loc_after["notes"]

                                        # Rollback restores pre-merge CalDAV state safely
                                        rb = c6.post(
                                            "/api/integrations/push/rollback",
                                            json={
                                                "push_id": merged["push_id"],
                                                "allow_write": True,
                                                "confirm_rollback": True,
                                            },
                                        ).json()
                                        assert rb["status"] == "APPLIED"
                                        assert "Phòng Cũ CD" in cd3_state.ics
                                        assert "Mang bản vẽ kỹ thuật" in cd3_state.ics
                                        return "caldav_3way_merge_and_rollback=ok"

                                    def x_2() -> str:
                                        # CalDAV same-field conflict AND remote CANCELLED vs local edit -> CONFLICT_STOPPED (0 PUT)
                                        puts_before = cd3_state.put_count
                                        cd_id = x_box["cd_id"]
                                        # Re-sync local baseline then diverge on LOCATION on both sides
                                        cd3_state.ics = cd3_state.ics.replace("Phòng Cũ CD", "Phòng Từ Xa CD")
                                        cd3_state.etag = '"cd-etag-remote-conflict"'
                                        c6.patch(f"/api/events/{cd_id}", json={"location": "Phòng Cục Bộ CD"})
                                        same_res = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": cd_id,
                                                "resolution": "merge_and_push",
                                                "allow_write": True,
                                                "confirm_merge": True,
                                            },
                                        ).json()
                                        assert same_res["status"] == "CONFLICT_STOPPED"
                                        assert "location" in same_res["conflicting_fields"]
                                        assert cd3_state.put_count == puts_before

                                        # Remote STATUS:CANCELLED while local only changed location -> semantic conflict!
                                        cd3_state.ics = (
                                            cd3_state.ics.replace("Phòng Từ Xa CD", "Phòng Cũ CD").replace(
                                                "STATUS:CONFIRMED",
                                                "STATUS:CANCELLED",
                                            )
                                        )
                                        cd3_state.etag = '"cd-etag-remote-cancel"'
                                        cancel_res = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": cd_id,
                                                "resolution": "merge_and_push",
                                                "allow_write": True,
                                                "confirm_merge": True,
                                            },
                                        ).json()
                                        assert cancel_res["status"] == "CONFLICT_STOPPED"
                                        assert "status" in cancel_res["conflicting_fields"]
                                        assert cd3_state.put_count == puts_before
                                        return "caldav_same_field_and_cancel_guardrail=ok"

                                    def x_3() -> str:
                                        # Google Calendar v3 3-way disjoint merge & rollback
                                        p = c6.post(
                                            "/api/integrations/pull",
                                            json={
                                                "provider": "google_calendar",
                                                "endpoint_url": g3_url,
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        )
                                        assert p.status_code == 200 and p.json()["linked_count"] == 2
                                        ev = next(
                                            e for e in c6.get("/api/events").json() if e["uid"] == "g-evt-1@slotmend.local"
                                        )
                                        x_box["g_id"] = ev["id"]
                                        c6.patch(f"/api/events/{ev['id']}", json={"location": "Quán Google 3W"})
                                        g3_state.events["g-1"]["description"] = "Ghi chú thêm từ Google"
                                        g3_state.events["g-1"]["etag"] = '"g-etag-remote-2"'

                                        prev = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": ev["id"],
                                                "resolution": "preview",
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        ).json()
                                        assert prev["status"] == "SAFE_MERGE_AVAILABLE"
                                        assert "notes" in prev["remote_changed_fields"]
                                        assert "location" in prev["local_changed_fields"]
                                        assert g3_state.patch_count == 0

                                        merged = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": ev["id"],
                                                "resolution": "merge_and_push",
                                                "expected_live_etag": prev["live_remote_etag"],
                                                "allow_write": True,
                                                "confirm_merge": True,
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        ).json()
                                        assert merged["status"] == "MERGED_AND_PUSHED"
                                        assert g3_state.patch_count == 1
                                        assert g3_state.events["g-1"]["location"] == "Quán Google 3W"
                                        assert g3_state.events["g-1"]["description"] == "Ghi chú thêm từ Google"

                                        rb = c6.post(
                                            "/api/integrations/push/rollback",
                                            json={
                                                "push_id": merged["push_id"],
                                                "allow_write": True,
                                                "confirm_rollback": True,
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        ).json()
                                        assert rb["status"] == "APPLIED"
                                        assert g3_state.events["g-1"]["location"] == "Quán Cũ Google"
                                        assert g3_state.events["g-1"]["description"] == "Ghi chú thêm từ Google"
                                        return "google_3way_merge_and_rollback=ok"

                                    def x_4() -> str:
                                        # Google Calendar v3 same-field conflict on summary -> CONFLICT_STOPPED (0 PATCH)
                                        patches_before = g3_state.patch_count
                                        g_id = x_box["g_id"]
                                        c6.patch(f"/api/events/{g_id}", json={"summary": "Ăn tối Cục Bộ"})
                                        g3_state.events["g-1"]["summary"] = "Ăn tối Đối Tác Google"
                                        g3_state.events["g-1"]["etag"] = '"g-etag-remote-conflict"'

                                        res = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": g_id,
                                                "resolution": "merge_and_push",
                                                "allow_write": True,
                                                "confirm_merge": True,
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        ).json()
                                        assert res["status"] == "CONFLICT_STOPPED"
                                        assert "summary" in res["conflicting_fields"]
                                        assert g3_state.patch_count == patches_before
                                        return "google_same_field_conflict_stop=ok"

                                    def x_5() -> str:
                                        # Mid-merge concurrent race: (a) stale preview ETag, (b) in-flight HTTP 412 race
                                        patches_before = g3_state.patch_count
                                        g_id = x_box["g_id"]
                                        # Reset summary to align, create clean disjoint drift
                                        c6.patch(f"/api/events/{g_id}", json={"summary": "Ăn tối nhóm Google", "location": "Quán Đua 3W"})
                                        g3_state.events["g-1"]["summary"] = "Ăn tối nhóm Google"
                                        g3_state.events["g-1"]["description"] = "Ghi chú đợt 3"
                                        g3_state.events["g-1"]["etag"] = '"g-etag-preview-v3"'

                                        # (a) User reviewed preview at "g-etag-preview-v3", then remote bumped to v4 before click
                                        g3_state.events["g-1"]["etag"] = '"g-etag-preview-v4"'
                                        stale = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": g_id,
                                                "resolution": "merge_and_push",
                                                "expected_live_etag": '"g-etag-preview-v3"',
                                                "allow_write": True,
                                                "confirm_merge": True,
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        ).json()
                                        assert stale["status"] == "CONFLICT_STOPPED"
                                        assert stale["etag_drifted"] is True
                                        assert g3_state.patch_count == patches_before

                                        # (b) Matching preview ETag, but another writer commits right between GET and PATCH -> 412
                                        g3_state.force_next_patch_412 = True
                                        race412 = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": g_id,
                                                "resolution": "merge_and_push",
                                                "expected_live_etag": '"g-etag-preview-v4"',
                                                "allow_write": True,
                                                "confirm_merge": True,
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        ).json()
                                        assert race412["status"] == "CONFLICT_STOPPED"
                                        assert race412["etag_drifted"] is True
                                        assert g3_state.patch_count == patches_before
                                        assert g3_state.events["g-1"]["location"] == "Quán Cũ Google"
                                        return "stale_preview_and_inflight_412_race_safe_stop=ok"

                                    def x_6() -> str:
                                        # accept_remote shifts time into a local RRULE occurrence -> conflict + free_slots + zero mutation of RRULE
                                        g_id = x_box["g_id"]
                                        # Import a local recurring Friday 20:00-21:00 meeting (2026-12-18 is Friday!)
                                        recur_ics = (
                                            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//LocalRRULE//EN\r\n"
                                            "BEGIN:VEVENT\r\nUID:local-fri-rrule@slotmend.local\r\n"
                                            "SUMMARY:Họp kiểm thử thứ Sáu\r\n"
                                            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261204T200000\r\n"
                                            "DTEND;TZID=Asia/Ho_Chi_Minh:20261204T210000\r\n"
                                            "RRULE:FREQ=WEEKLY;BYDAY=FR\r\nLOCATION:Phòng 4B\r\nEND:VEVENT\r\n"
                                            "END:VCALENDAR\r\n"
                                        )
                                        imp = c6.post(
                                            "/api/calendar/import",
                                            files={"file": ("fri_rrule.ics", recur_ics.encode("utf-8"), "text/calendar")},
                                        )
                                        assert imp.status_code == 200
                                        # Remote Google shifts g-1 to Friday 2026-12-18 20:00-21:30 (collides with RRULE!)
                                        g3_state.events["g-1"]["start"] = {
                                            "dateTime": "2026-12-18T20:00:00+07:00",
                                            "timeZone": "Asia/Ho_Chi_Minh",
                                        }
                                        g3_state.events["g-1"]["end"] = {
                                            "dateTime": "2026-12-18T21:30:00+07:00",
                                            "timeZone": "Asia/Ho_Chi_Minh",
                                        }
                                        g3_state.events["g-1"]["etag"] = '"g-etag-remote-shift-fri"'

                                        acc = c6.post(
                                            "/api/integrations/push/reconcile",
                                            json={
                                                "event_id": g_id,
                                                "resolution": "accept_remote",
                                                "bearer_token": "ya29.G3_RECONCILE_SECRET",
                                            },
                                        ).json()
                                        assert acc["status"] == "ACCEPTED_REMOTE_PROPOSAL"
                                        prop = acc["proposal"]
                                        assert prop is not None
                                        conflict_summaries = [c["conflicting_summary"] for c in prop["conflicts"]]
                                        assert any("Họp kiểm thử thứ Sáu" in s for s in conflict_summaries), prop["conflicts"]
                                        assert len(prop["alternative_slots"]) >= 1
                                        assert prop["suggested_reply_vi"] and "trùng" in prop["suggested_reply_vi"].lower()
                                        # Verify recurring event is untouched and zero secret leak in API logs
                                        r_ev = next(
                                            e for e in c6.get("/api/events").json() if e["uid"] == "local-fri-rrule@slotmend.local"
                                        )
                                        assert r_ev["version"] == 1 and r_ev["is_recurring"] is True
                                        assert "G3_RECONCILE_SECRET" not in "\n".join(log_records)
                                        return (
                                            f"rrule_conflicts={len(prop['conflicts'])}, "
                                            f"alt_slots={len(prop['alternative_slots'])}"
                                        )

                                    for n, f in [
                                        ("reconcile_caldav_3way_disjoint_merge_and_rollback", x_1),
                                        ("reconcile_caldav_3way_same_field_and_cancel_conflict_stop", x_2),
                                        ("reconcile_google_3way_disjoint_merge_and_rollback", x_3),
                                        ("reconcile_google_3way_same_field_conflict_stop", x_4),
                                        ("reconcile_mid_merge_stale_preview_and_412_race_safe_stop", x_5),
                                        ("reconcile_accept_remote_detects_rrule_conflict_and_free_slots", x_6),
                                    ]:
                                        results.append(_run_check(n, f))

                                    # ------------------------------------------------------------------
                                    # 7. Batch Queue 3-Way Drift Audit & Reconcile Push (6 cases -> 46/46)
                                    # ------------------------------------------------------------------
                                    bq_state = _GoogleState()
                                    bq_state.events = {
                                        "bq-ff": {
                                            "id": "bq-ff",
                                            "iCalUID": "bq-ff@slotmend.local",
                                            "etag": '"bq-ff-1"',
                                            "summary": "Họp Đẩy Thẳng BQ",
                                            "location": "Phòng FF Cũ",
                                            "description": "Ghi chú FF gốc",
                                            "status": "confirmed",
                                            "start": {"dateTime": "2026-12-18T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                            "end": {"dateTime": "2026-12-18T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                        },
                                        "bq-merge": {
                                            "id": "bq-merge",
                                            "iCalUID": "bq-merge@slotmend.local",
                                            "etag": '"bq-merge-1"',
                                            "summary": "Họp Gộp 3W BQ",
                                            "location": "Phòng Merge Cũ",
                                            "description": "Ghi chú Merge gốc",
                                            "status": "confirmed",
                                            "start": {"dateTime": "2026-12-18T13:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                            "end": {"dateTime": "2026-12-18T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                        },
                                        "bq-conf": {
                                            "id": "bq-conf",
                                            "iCalUID": "bq-conf@slotmend.local",
                                            "etag": '"bq-conf-1"',
                                            "summary": "Họp Xung Đột BQ",
                                            "location": "Phòng Conf Cũ",
                                            "description": "Ghi chú Conf gốc",
                                            "status": "confirmed",
                                            "start": {"dateTime": "2026-12-18T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                            "end": {"dateTime": "2026-12-18T16:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                        },
                                        "bq-del": {
                                            "id": "bq-del",
                                            "iCalUID": "bq-del@slotmend.local",
                                            "etag": '"bq-del-1"',
                                            "summary": "Họp Bị Xóa Ngoài BQ",
                                            "location": "Phòng Del Cũ",
                                            "description": "Ghi chú Del gốc",
                                            "status": "confirmed",
                                            "start": {"dateTime": "2026-12-18T17:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                            "end": {"dateTime": "2026-12-18T18:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                        },
                                    }
                                    bq_srv, bq_url = _start_mock_google(bq_state)
                                    bq_box: dict[str, Any] = {}
                                    try:
                                        with TestClient(create_app(db_path=str(Path(tmp) / "batch_reconcile.db"))) as c7:

                                            def bq_1() -> str:
                                                # Single-fetch batch 3-way drift audit across 4 distinct states (0 HTTP writes!)
                                                p = c7.post(
                                                    "/api/integrations/pull",
                                                    json={
                                                        "provider": "google_calendar",
                                                        "endpoint_url": bq_url,
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                )
                                                assert p.status_code == 200 and p.json()["linked_count"] == 4
                                                by_uid = {e["uid"]: e["id"] for e in c7.get("/api/events").json()}
                                                bq_box["ids"] = by_uid
                                                # 1) bq-ff: local-only edit -> FAST_FORWARD_PUSH
                                                c7.patch(f"/api/events/{by_uid['bq-ff@slotmend.local']}", json={"location": "Phòng FF Mới"})
                                                # 2) bq-merge: local edits location, remote edits description -> SAFE_MERGE_AVAILABLE
                                                c7.patch(f"/api/events/{by_uid['bq-merge@slotmend.local']}", json={"location": "Phòng Merge Mới"})
                                                bq_state.events["bq-merge"]["description"] = "Ghi chú từ xa Merge"
                                                bq_state.events["bq-merge"]["etag"] = '"bq-merge-2"'
                                                # 3) bq-conf: both edit location -> CONFLICT_STOPPED
                                                c7.patch(f"/api/events/{by_uid['bq-conf@slotmend.local']}", json={"location": "Phòng Conf Cục Bộ"})
                                                bq_state.events["bq-conf"]["location"] = "Phòng Conf Từ Xa"
                                                bq_state.events["bq-conf"]["etag"] = '"bq-conf-2"'
                                                # 4) bq-del: deleted remotely -> REMOTE_DELETED
                                                bq_state.events.pop("bq-del")

                                                gets_before = bq_state.get_count
                                                prev = c7.post(
                                                    "/api/integrations/queue/reconcile-preview",
                                                    json={
                                                        "provider": "google_calendar",
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                ).json()
                                                assert bq_state.get_count == gets_before + 1  # 1 fetch for all 4 events!
                                                assert bq_state.patch_count == 0
                                                assert prev["fast_forward_count"] == 1
                                                assert prev["safe_merge_count"] == 1
                                                assert prev["conflict_count"] == 1
                                                assert prev["remote_deleted_count"] == 1
                                                bq_box["etags"] = {
                                                    it["event_id"]: it["live_remote_etag"] for it in prev["items"]
                                                }
                                                return "single_fetch=1, ff=1, safe_merge=1, conflict=1, deleted=1, writes=0"

                                            def bq_2() -> str:
                                                # Batch reconcile Dry-Run and missing double-gate perform 0 HTTP writes
                                                ids = bq_box["ids"]
                                                etags = bq_box["etags"]
                                                dr = c7.post(
                                                    "/api/integrations/queue/reconcile-push",
                                                    json={
                                                        "items": [
                                                            {"event_id": ids["bq-ff@slotmend.local"], "expected_live_etag": etags[ids["bq-ff@slotmend.local"]]},
                                                            {"event_id": ids["bq-merge@slotmend.local"], "expected_live_etag": etags[ids["bq-merge@slotmend.local"]], "allow_safe_merge": True},
                                                        ],
                                                        "dry_run": True,
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                ).json()
                                                assert dr["dry_run"] is True and dr["dry_run_count"] == 2
                                                assert bq_state.patch_count == 0

                                                # Missing allow_write/confirm_merge -> REJECTED (0 writes)
                                                rej = c7.post(
                                                    "/api/integrations/queue/reconcile-push",
                                                    json={
                                                        "items": [{"event_id": ids["bq-ff@slotmend.local"]}],
                                                        "allow_write": False,
                                                        "confirm_merge": False,
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                ).json()
                                                assert rej["rejected_count"] == 1 and bq_state.patch_count == 0
                                                return "dry_run=2, double_gate_blocked=ok, writes=0"

                                            def bq_3() -> str:
                                                # Selective batch reconcile push: pushes FF + safe-merge, isolates conflict & remote-deleted
                                                ids = bq_box["ids"]
                                                etags = bq_box["etags"]
                                                res = c7.post(
                                                    "/api/integrations/queue/reconcile-push",
                                                    json={
                                                        "items": [
                                                            {"event_id": ids["bq-ff@slotmend.local"], "expected_live_etag": etags[ids["bq-ff@slotmend.local"]]},
                                                            {"event_id": ids["bq-merge@slotmend.local"], "expected_live_etag": etags[ids["bq-merge@slotmend.local"]], "allow_safe_merge": True},
                                                            {"event_id": ids["bq-conf@slotmend.local"], "expected_live_etag": etags[ids["bq-conf@slotmend.local"]], "allow_safe_merge": True},
                                                            {"event_id": ids["bq-del@slotmend.local"]},
                                                        ],
                                                        "allow_write": True,
                                                        "confirm_merge": True,
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                ).json()
                                                assert res["pushed_count"] == 2
                                                assert res["conflict_count"] == 1
                                                assert res["remote_deleted_count"] == 1
                                                assert bq_state.patch_count == 2
                                                # Merged item kept remote description AND applied local location
                                                assert bq_state.events["bq-merge"]["location"] == "Phòng Merge Mới"
                                                assert bq_state.events["bq-merge"]["description"] == "Ghi chú từ xa Merge"
                                                # Conflicting item was NOT overwritten
                                                assert bq_state.events["bq-conf"]["location"] == "Phòng Conf Từ Xa"
                                                bq_box["batch_id"] = res["batch_id"]
                                                return f"pushed=2, conflict_isolated=1, deleted_safe=1, batch={res['batch_id'][:8]}"

                                            def bq_4() -> str:
                                                # 1-click batch rollback via shared batch_id restores BOTH FF and 3-way merged items
                                                rb = c7.post(
                                                    "/api/integrations/queue/rollback",
                                                    json={
                                                        "batch_id": bq_box["batch_id"],
                                                        "allow_write": True,
                                                        "confirm_rollback": True,
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                ).json()
                                                assert rb["rolled_back_count"] == 2
                                                assert bq_state.events["bq-ff"]["location"] == "Phòng FF Cũ"
                                                assert bq_state.events["bq-merge"]["location"] == "Phòng Merge Cũ"
                                                assert bq_state.events["bq-merge"]["description"] == "Ghi chú từ xa Merge"
                                                return "batch_rollback_restored_both=ok"

                                            def bq_5() -> str:
                                                # Stale expected_live_etag with stop_on_conflict=True halts BEFORE touching item 2 (0 writes!)
                                                ids = bq_box["ids"]
                                                patches_before = bq_state.patch_count
                                                res = c7.post(
                                                    "/api/integrations/queue/reconcile-push",
                                                    json={
                                                        "items": [
                                                            {"event_id": ids["bq-ff@slotmend.local"], "expected_live_etag": '"stale-old-etag"'},
                                                            {"event_id": ids["bq-merge@slotmend.local"], "allow_safe_merge": True},
                                                        ],
                                                        "allow_write": True,
                                                        "confirm_merge": True,
                                                        "stop_on_conflict": True,
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                ).json()
                                                assert res["conflict_count"] == 1
                                                assert res["pushed_count"] == 0
                                                assert len(res["results"]) == 1  # Stopped before item 2!
                                                assert bq_state.patch_count == patches_before
                                                return "stale_etag_stop_on_conflict=0_writes"

                                            def bq_6() -> str:
                                                # Unapproved safe_merge (allow_safe_merge=False) stops + zero secret/PII in logs
                                                ids = bq_box["ids"]
                                                patches_before = bq_state.patch_count
                                                c7.patch(
                                                    f"/api/events/{ids['bq-merge@slotmend.local']}",
                                                    json={"location": "Phòng Merge Đợt 3"},
                                                )
                                                bq_state.events["bq-merge"]["description"] = "Ghi chú từ xa mới 3"
                                                bq_state.events["bq-merge"]["etag"] = '"bq-merge-new-3"'
                                                res = c7.post(
                                                    "/api/integrations/queue/reconcile-push",
                                                    json={
                                                        "items": [
                                                            {"event_id": ids["bq-merge@slotmend.local"], "allow_safe_merge": False},
                                                        ],
                                                        "allow_write": True,
                                                        "confirm_merge": True,
                                                        "bearer_token": "ya29.BQ_BATCH_SECRET_88",
                                                    },
                                                ).json()
                                                assert res["conflict_count"] == 1 and bq_state.patch_count == patches_before
                                                joined = "\n".join(log_records)
                                                assert "BQ_BATCH_SECRET_88" not in joined
                                                assert "Phòng Merge Đợt 3" not in joined
                                                return "allow_safe_merge_guardrail_and_zero_pii=ok"

                                            for n, f in [
                                                ("queue_reconcile_preview_single_fetch_zero_writes", bq_1),
                                                ("queue_reconcile_push_dryrun_and_double_gate", bq_2),
                                                ("queue_reconcile_push_selective_safe_merge_and_conflict_isolation", bq_3),
                                                ("queue_reconcile_push_batch_rollback_restores_all", bq_4),
                                                ("queue_reconcile_push_stale_expected_etag_and_stop_on_conflict", bq_5),
                                                ("queue_reconcile_unapproved_merge_guardrail_and_zero_pii", bq_6),
                                            ]:
                                                results.append(_run_check(n, f))

                                        # ------------------------------------------------------------------
                                        # 8. Multi-provider Audit History, Mixed Queue & CLI sync-audit (6 cases -> 52/52)
                                        # ------------------------------------------------------------------
                                        cd8_state = _CalDavState()
                                        cd8_state.ics = (
                                            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCD8//EN\r\n"
                                            "BEGIN:VEVENT\r\nUID:cd8-evt-1@slotmend.local\r\nSUMMARY:Họp CalDAV Audit\r\n"
                                            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T110000\r\n"
                                            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T120000\r\n"
                                            "LOCATION:Phòng CD8 Cũ\r\nDESCRIPTION:Ghi chú CD8 gốc\r\n"
                                            "STATUS:CONFIRMED\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
                                        )
                                        cd8_srv, cd8_url = _start_mock_caldav(cd8_state)
                                        ms8_state = _MsGraphState()
                                        ms8_srv, ms8_url = _start_mock_msgraph(ms8_state)
                                        g8_state = _GoogleState()
                                        g8_srv, g8_url = _start_mock_google(g8_state)
                                        m8_db = Path(tmp) / "audit_history_3prov.db"
                                        m8_box: dict[str, Any] = {}
                                        try:
                                            with TestClient(create_app(db_path=str(m8_db))) as c8:

                                                def m8_1() -> str:
                                                    # CalDAV batch queue 3-way reconcile preview + push + batch rollback
                                                    p = c8.post(
                                                        "/api/integrations/pull",
                                                        json={"provider": "caldav", "endpoint_url": cd8_url},
                                                    )
                                                    assert p.status_code == 200 and p.json()["linked_count"] == 1
                                                    ev = next(
                                                        e for e in c8.get("/api/events").json() if e["uid"] == "cd8-evt-1@slotmend.local"
                                                    )
                                                    m8_box["cd_id"] = ev["id"]
                                                    c8.patch(f"/api/events/{ev['id']}", json={"location": "Phòng CD8 Mới"})
                                                    cd8_state.ics = cd8_state.ics.replace(
                                                        "DESCRIPTION:Ghi chú CD8 gốc",
                                                        "DESCRIPTION:Ghi chú CD8 từ xa",
                                                    )
                                                    cd8_state.etag = '"cd8-etag-remote-2"'

                                                    prev = c8.post(
                                                        "/api/integrations/queue/reconcile-preview",
                                                        json={"provider": "caldav"},
                                                    ).json()
                                                    assert prev["safe_merge_count"] == 1 and cd8_state.put_count == 0
                                                    live_etag = prev["items"][0]["live_remote_etag"]

                                                    pushed = c8.post(
                                                        "/api/integrations/queue/reconcile-push",
                                                        json={
                                                            "items": [
                                                                {
                                                                    "event_id": ev["id"],
                                                                    "expected_live_etag": live_etag,
                                                                    "allow_safe_merge": True,
                                                                }
                                                            ],
                                                            "allow_write": True,
                                                            "confirm_merge": True,
                                                        },
                                                    ).json()
                                                    assert pushed["pushed_count"] == 1 and cd8_state.put_count == 1
                                                    m8_box["cd_batch_id"] = pushed["batch_id"]
                                                    m8_box["cd_push_id"] = pushed["results"][0]["push_id"]
                                                    assert "Phòng CD8 Mới" in cd8_state.ics and "Ghi chú CD8 từ xa" in cd8_state.ics
                                                    return f"caldav_batch_reconcile_push=ok, batch={pushed['batch_id'][:8]}"

                                                def m8_2() -> str:
                                                    # Outlook/Microsoft Graph batch queue 3-way reconcile preview + push
                                                    p = c8.post(
                                                        "/api/integrations/pull",
                                                        json={
                                                            "provider": "microsoft_graph",
                                                            "endpoint_url": ms8_url,
                                                            "bearer_token": "eyJ.M8_AUDIT_SECRET_99",
                                                        },
                                                    )
                                                    assert p.status_code == 200 and p.json()["linked_count"] == 3
                                                    ev = next(
                                                        e for e in c8.get("/api/events").json() if e["uid"] == "ms-dinner-01@slotmend.local"
                                                    )
                                                    m8_box["ms_id"] = ev["id"]
                                                    c8.patch(f"/api/events/{ev['id']}", json={"location": "Quán Outlook M8"})
                                                    ms8_state.events["ms-evt-1"]["body"] = {
                                                        "contentType": "text",
                                                        "content": "Ghi chú Outlook từ xa M8",
                                                    }
                                                    ms8_state.events["ms-evt-1"]["@odata.etag"] = 'W/"ms8-v2"'

                                                    prev = c8.post(
                                                        "/api/integrations/queue/reconcile-preview",
                                                        json={
                                                            "provider": "microsoft_graph",
                                                            "bearer_token": "eyJ.M8_AUDIT_SECRET_99",
                                                        },
                                                    ).json()
                                                    assert prev["safe_merge_count"] == 1 and ms8_state.patch_count == 0
                                                    live_etag = prev["items"][0]["live_remote_etag"]

                                                    pushed = c8.post(
                                                        "/api/integrations/queue/reconcile-push",
                                                        json={
                                                            "items": [
                                                                {
                                                                    "event_id": ev["id"],
                                                                    "expected_live_etag": live_etag,
                                                                    "allow_safe_merge": True,
                                                                }
                                                            ],
                                                            "allow_write": True,
                                                            "confirm_merge": True,
                                                            "bearer_token": "eyJ.M8_AUDIT_SECRET_99",
                                                        },
                                                    ).json()
                                                    assert pushed["pushed_count"] == 1 and ms8_state.patch_count == 1
                                                    m8_box["ms_batch_id"] = pushed["batch_id"]
                                                    m8_box["ms_push_id"] = pushed["results"][0]["push_id"]
                                                    return f"outlook_batch_reconcile_push=ok, batch={pushed['batch_id'][:8]}"

                                                def m8_3() -> str:
                                                    # Multi-provider mixed queue preview lists CalDAV + Google + Outlook together (0 writes!)
                                                    p = c8.post(
                                                        "/api/integrations/pull",
                                                        json={
                                                            "provider": "google_calendar",
                                                            "endpoint_url": g8_url,
                                                            "bearer_token": "ya29.M8_GOOGLE_SECRET",
                                                        },
                                                    )
                                                    assert p.status_code == 200 and p.json()["linked_count"] == 2
                                                    g_ev = next(
                                                        e for e in c8.get("/api/events").json() if e["uid"] == "g-evt-1@slotmend.local"
                                                    )
                                                    # Create local edits on all 3 providers simultaneously
                                                    c8.patch(f"/api/events/{m8_box['cd_id']}", json={"location": "Phòng CD8 Mix"})
                                                    c8.patch(f"/api/events/{m8_box['ms_id']}", json={"location": "Phòng MS8 Mix"})
                                                    c8.patch(f"/api/events/{g_ev['id']}", json={"location": "Phòng G8 Mix"})

                                                    mixed = c8.post(
                                                        "/api/integrations/queue/preview",
                                                        json={"provider": None},
                                                    ).json()
                                                    providers_seen = {it["provider"] for it in mixed["items"]}
                                                    assert mixed["pending_count"] == 3
                                                    assert providers_seen == {"caldav", "google_calendar", "microsoft_graph"}
                                                    assert g8_state.patch_count == 0
                                                    return "mixed_3provider_queue_preview=3_providers, writes=0"

                                                def m8_4() -> str:
                                                    # GET /api/integrations/push/audit accurately filters by provider, batch_id & limit
                                                    all_aud = c8.get("/api/integrations/push/audit").json()
                                                    assert len(all_aud) == 2
                                                    cd_aud = c8.get("/api/integrations/push/audit?provider=caldav").json()
                                                    assert len(cd_aud) == 1 and cd_aud[0]["push_id"] == m8_box["cd_push_id"]
                                                    ms_aud = c8.get(
                                                        f"/api/integrations/push/audit?batch_id={m8_box['ms_batch_id']}"
                                                    ).json()
                                                    assert len(ms_aud) == 1 and ms_aud[0]["push_id"] == m8_box["ms_push_id"]
                                                    lim1 = c8.get("/api/integrations/push/audit?limit=1").json()
                                                    assert len(lim1) == 1
                                                    return "audit_filters_provider_batch_limit=ok"

                                                def m8_5() -> str:
                                                    # Selective historical rollback by push_id + rolled_back flag + double rollback REJECTED
                                                    rb = c8.post(
                                                        "/api/integrations/push/rollback",
                                                        json={
                                                            "push_id": m8_box["cd_push_id"],
                                                            "allow_write": True,
                                                            "confirm_rollback": True,
                                                        },
                                                    ).json()
                                                    assert rb["status"] == "APPLIED"
                                                    assert "Phòng CD8 Cũ" in cd8_state.ics
                                                    cd_aud = c8.get("/api/integrations/push/audit?provider=caldav").json()
                                                    assert cd_aud[0]["rolled_back"] is True

                                                    # Second rollback on same push_id MUST be rejected with 0 PUTs
                                                    puts_before = cd8_state.put_count
                                                    rb2 = c8.post(
                                                        "/api/integrations/push/rollback",
                                                        json={
                                                            "push_id": m8_box["cd_push_id"],
                                                            "allow_write": True,
                                                            "confirm_rollback": True,
                                                        },
                                                    ).json()
                                                    assert rb2["status"] == "REJECTED" and cd8_state.put_count == puts_before
                                                    return "historical_selective_rollback_and_double_block=ok"

                                                def m8_6() -> str:
                                                    # Offline CLI `slotmend sync-audit --json` + zero secret/PII in stdout or API logs
                                                    import io
                                                    from contextlib import redirect_stdout

                                                    from slotmend.cli import main as cli_main

                                                    buf = io.StringIO()
                                                    with redirect_stdout(buf):
                                                        rc = cli_main(
                                                            ["sync-audit", "--db-path", str(m8_db), "--json"]
                                                        )
                                                    assert rc == 0
                                                    cli_recs = json.loads(buf.getvalue())
                                                    assert len(cli_recs) == 2
                                                    assert any(
                                                        r["provider"] == "caldav" and r["rolled_back"] is True
                                                        for r in cli_recs
                                                    )
                                                    assert any(
                                                        r["provider"] == "microsoft_graph" and r["rolled_back"] is False
                                                        for r in cli_recs
                                                    )
                                                    combined = buf.getvalue() + "\n" + "\n".join(log_records)
                                                    assert "M8_AUDIT_SECRET_99" not in combined
                                                    assert "M8_GOOGLE_SECRET" not in combined
                                                    return "cli_sync_audit_json=2_records, zero_secret_leak=ok"

                                                for n, f in [
                                                    ("caldav_batch_queue_3way_audit_push_and_rollback", m8_1),
                                                    ("outlook_batch_queue_3way_audit_push_and_rollback", m8_2),
                                                    ("multi_provider_mixed_queue_preview_all_three", m8_3),
                                                    ("push_audit_history_filters_provider_and_batch", m8_4),
                                                    ("push_audit_selective_historical_rollback_and_double_block", m8_5),
                                                    ("cli_sync_audit_offline_json_and_zero_secret_leak", m8_6),
                                                ]:
                                                    results.append(_run_check(n, f))

                                                # ----------------------------------------------------------
                                                # 9. Batch Rollback 412 Isolation & 502/503 Resilience (6 cases -> 58/58)
                                                # ----------------------------------------------------------
                                                cd9_state = _CalDavState()
                                                cd9_state.resources = {
                                                    "/cal/b1.ics": {
                                                        "etag": '"cd9-b1-v1"',
                                                        "ics": (
                                                            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//CD9//EN\r\n"
                                                            "BEGIN:VEVENT\r\nUID:cd9-b1@slotmend.local\r\nSUMMARY:Họp CD9 Một\r\n"
                                                            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T090000\r\n"
                                                            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T100000\r\n"
                                                            "LOCATION:Phòng CD9-1 Gốc\r\nSTATUS:CONFIRMED\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
                                                        ),
                                                    },
                                                    "/cal/b2.ics": {
                                                        "etag": '"cd9-b2-v1"',
                                                        "ics": (
                                                            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//CD9//EN\r\n"
                                                            "BEGIN:VEVENT\r\nUID:cd9-b2@slotmend.local\r\nSUMMARY:Họp CD9 Hai\r\n"
                                                            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T130000\r\n"
                                                            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                                                            "LOCATION:Phòng CD9-2 Gốc\r\nSTATUS:CONFIRMED\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
                                                        ),
                                                    },
                                                }
                                                cd9_srv, cd9_url = _start_mock_caldav(cd9_state)
                                                g9_state = _GoogleState()
                                                g9_state.events["g-2"] = {
                                                    "id": "g-2",
                                                    "iCalUID": "g-evt-2@slotmend.local",
                                                    "etag": '"g-etag-2-v1"',
                                                    "summary": "Họp Google Thứ Hai",
                                                    "location": "Phòng G2 Gốc",
                                                    "description": "Ghi chú G2",
                                                    "status": "confirmed",
                                                    "start": {"dateTime": "2026-12-19T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                                    "end": {"dateTime": "2026-12-19T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                                }
                                                g9_srv, g9_url = _start_mock_google(g9_state)
                                                ms9_state = _MsGraphState()
                                                ms9_srv, ms9_url = _start_mock_msgraph(ms9_state)
                                                try:
                                                    with TestClient(create_app(db_path=str(Path(tmp) / "m9_resilience.db"))) as c9:

                                                        def m9_1() -> str:
                                                            # CalDAV batch rollback isolates 412 conflict on event #2 while restoring event #1
                                                            c9.post("/api/integrations/pull", json={"provider": "caldav", "endpoint_url": cd9_url})
                                                            evs = {e["uid"]: e["id"] for e in c9.get("/api/events").json()}
                                                            id1, id2 = evs["cd9-b1@slotmend.local"], evs["cd9-b2@slotmend.local"]
                                                            c9.patch(f"/api/events/{id1}", json={"location": "Phòng CD9-1 Đợt"})
                                                            c9.patch(f"/api/events/{id2}", json={"location": "Phòng CD9-2 Đợt"})
                                                            qp = c9.post(
                                                                "/api/integrations/queue/push",
                                                                json={
                                                                    "items": [{"event_id": id1}, {"event_id": id2}],
                                                                    "allow_write": True,
                                                                    "confirm_push": True,
                                                                },
                                                            ).json()
                                                            assert qp["applied_count"] == 2
                                                            # Remote edits b2 independently after batch push -> bumps ETag
                                                            assert cd9_state.resources is not None
                                                            cd9_state.resources["/cal/b2.ics"]["ics"] = cd9_state.resources["/cal/b2.ics"]["ics"].replace(
                                                                "Phòng CD9-2 Đợt", "Phòng CD9-2 Từ Xa Mới"
                                                            )
                                                            cd9_state.resources["/cal/b2.ics"]["etag"] = '"cd9-b2-remote-newer"'

                                                            rb = c9.post(
                                                                "/api/integrations/queue/rollback",
                                                                json={
                                                                    "batch_id": qp["batch_id"],
                                                                    "allow_write": True,
                                                                    "confirm_rollback": True,
                                                                },
                                                            ).json()
                                                            assert rb["rolled_back_count"] == 1
                                                            assert rb["conflict_count"] == 1
                                                            assert "Phòng CD9-1 Gốc" in cd9_state.resources["/cal/b1.ics"]["ics"]
                                                            assert "Phòng CD9-2 Từ Xa Mới" in cd9_state.resources["/cal/b2.ics"]["ics"]
                                                            return "caldav_batch_rb_412_isolated=1_ok_1_conflict"

                                                        def m9_2() -> str:
                                                            # Google batch rollback isolates 412 conflict on event #2 while restoring event #1
                                                            c9.post(
                                                                "/api/integrations/pull",
                                                                json={
                                                                    "provider": "google_calendar",
                                                                    "endpoint_url": g9_url,
                                                                    "bearer_token": "ya29.M9_G_SECRET",
                                                                },
                                                            )
                                                            evs = {e["uid"]: e["id"] for e in c9.get("/api/events").json()}
                                                            id1, id2 = evs["g-evt-1@slotmend.local"], evs["g-evt-2@slotmend.local"]
                                                            c9.patch(f"/api/events/{id1}", json={"location": "Quán G1 Đợt"})
                                                            c9.patch(f"/api/events/{id2}", json={"location": "Phòng G2 Đợt"})
                                                            qp = c9.post(
                                                                "/api/integrations/queue/push",
                                                                json={
                                                                    "items": [{"event_id": id1}, {"event_id": id2}],
                                                                    "allow_write": True,
                                                                    "confirm_push": True,
                                                                    "bearer_token": "ya29.M9_G_SECRET",
                                                                },
                                                            ).json()
                                                            assert qp["applied_count"] == 2
                                                            g9_state.events["g-2"]["location"] = "Phòng G2 Remote Newer"
                                                            g9_state.events["g-2"]["etag"] = '"g-etag-2-remote-newer"'

                                                            rb = c9.post(
                                                                "/api/integrations/queue/rollback",
                                                                json={
                                                                    "batch_id": qp["batch_id"],
                                                                    "allow_write": True,
                                                                    "confirm_rollback": True,
                                                                    "bearer_token": "ya29.M9_G_SECRET",
                                                                },
                                                            ).json()
                                                            assert rb["rolled_back_count"] == 1
                                                            assert rb["conflict_count"] == 1
                                                            assert g9_state.events["g-1"]["location"] == "Quán Cũ Google"
                                                            assert g9_state.events["g-2"]["location"] == "Phòng G2 Remote Newer"
                                                            return "google_batch_rb_412_isolated=1_ok_1_conflict"

                                                        def m9_3() -> str:
                                                            # Outlook/Graph batch rollback isolates 412 conflict on event #2 while restoring event #1
                                                            c9.post(
                                                                "/api/integrations/pull",
                                                                json={
                                                                    "provider": "microsoft_graph",
                                                                    "endpoint_url": ms9_url,
                                                                    "bearer_token": "eyJ.M9_MS_SECRET",
                                                                },
                                                            )
                                                            evs = {e["uid"]: e["id"] for e in c9.get("/api/events").json()}
                                                            id1, id2 = evs["ms-dinner-01@slotmend.local"], evs["ms-tokyo-01@slotmend.local"]
                                                            c9.patch(f"/api/events/{id1}", json={"location": "Quán MS1 Đợt"})
                                                            c9.patch(f"/api/events/{id2}", json={"location": "Teams MS2 Đợt"})
                                                            qp = c9.post(
                                                                "/api/integrations/queue/push",
                                                                json={
                                                                    "items": [{"event_id": id1}, {"event_id": id2}],
                                                                    "allow_write": True,
                                                                    "confirm_push": True,
                                                                    "bearer_token": "eyJ.M9_MS_SECRET",
                                                                },
                                                            ).json()
                                                            assert qp["applied_count"] == 2
                                                            ms9_state.events["ms-tokyo-1"]["location"] = {"displayName": "Teams MS2 Remote Newer"}
                                                            ms9_state.events["ms-tokyo-1"]["@odata.etag"] = 'W/"ms-tokyo-remote-newer"'

                                                            rb = c9.post(
                                                                "/api/integrations/queue/rollback",
                                                                json={
                                                                    "batch_id": qp["batch_id"],
                                                                    "allow_write": True,
                                                                    "confirm_rollback": True,
                                                                    "bearer_token": "eyJ.M9_MS_SECRET",
                                                                },
                                                            ).json()
                                                            assert rb["rolled_back_count"] == 1
                                                            assert rb["conflict_count"] == 1
                                                            assert ms9_state.events["ms-evt-1"]["location"]["displayName"] == "Quán Cũ Outlook"
                                                            assert ms9_state.events["ms-tokyo-1"]["location"]["displayName"] == "Teams MS2 Remote Newer"
                                                            return "outlook_batch_rb_412_isolated=1_ok_1_conflict"

                                                        def m9_4() -> str:
                                                            # CalDAV transient HTTP 503 preserves local calendar, ETag & writes 0 false audit rows
                                                            evs = {e["uid"]: e["id"] for e in c9.get("/api/events").json()}
                                                            id1 = evs["cd9-b1@slotmend.local"]
                                                            aud_before = len(c9.get("/api/integrations/push/audit?provider=caldav").json())
                                                            c9.patch(f"/api/events/{id1}", json={"location": "Phòng CD9-1 Thử 503"})
                                                            cd9_state.force_next_put_status = 503
                                                            res = c9.post(
                                                                "/api/integrations/push",
                                                                json={
                                                                    "event_id": id1,
                                                                    "allow_write": True,
                                                                    "confirm_push": True,
                                                                    "password": "CD9_503_PASSWORD_XYZ",
                                                                },
                                                            )
                                                            assert res.status_code == 200
                                                            body = res.json()
                                                            assert body["status"] == "REJECTED" and "503" in body["message"]
                                                            assert len(c9.get("/api/integrations/push/audit?provider=caldav").json()) == aud_before
                                                            assert next(e for e in c9.get("/api/events").json() if e["id"] == id1)["location"] == "Phòng CD9-1 Thử 503"
                                                            assert "CD9_503_PASSWORD_XYZ" not in "\n".join(log_records)
                                                            return "caldav_503_safe_reject_0_audit=ok"

                                                        def m9_5() -> str:
                                                            # Google transient HTTP 502 preserves local calendar, ETag & writes 0 false audit rows
                                                            evs = {e["uid"]: e["id"] for e in c9.get("/api/events").json()}
                                                            id1 = evs["g-evt-1@slotmend.local"]
                                                            aud_before = len(c9.get("/api/integrations/push/audit?provider=google_calendar").json())
                                                            c9.patch(f"/api/events/{id1}", json={"location": "Quán G1 Thử 502"})
                                                            g9_state.force_next_patch_status = 502
                                                            res = c9.post(
                                                                "/api/integrations/push",
                                                                json={
                                                                    "event_id": id1,
                                                                    "allow_write": True,
                                                                    "confirm_push": True,
                                                                    "bearer_token": "ya29.G9_502_SECRET_XYZ",
                                                                },
                                                            )
                                                            assert res.status_code == 200
                                                            body = res.json()
                                                            assert body["status"] == "REJECTED" and "502" in body["message"]
                                                            assert len(c9.get("/api/integrations/push/audit?provider=google_calendar").json()) == aud_before
                                                            assert next(e for e in c9.get("/api/events").json() if e["id"] == id1)["location"] == "Quán G1 Thử 502"
                                                            assert "G9_502_SECRET_XYZ" not in "\n".join(log_records)
                                                            return "google_502_safe_reject_0_audit=ok"

                                                        def m9_6() -> str:
                                                            # Outlook/Graph transient HTTP 502 preserves local calendar, ETag & writes 0 false audit rows
                                                            evs = {e["uid"]: e["id"] for e in c9.get("/api/events").json()}
                                                            id1 = evs["ms-dinner-01@slotmend.local"]
                                                            aud_before = len(c9.get("/api/integrations/push/audit?provider=microsoft_graph").json())
                                                            c9.patch(f"/api/events/{id1}", json={"location": "Quán MS1 Thử 502"})
                                                            ms9_state.force_next_patch_status = 502
                                                            res = c9.post(
                                                                "/api/integrations/push",
                                                                json={
                                                                    "event_id": id1,
                                                                    "allow_write": True,
                                                                    "confirm_push": True,
                                                                    "bearer_token": "eyJ.MS9_502_SECRET_XYZ",
                                                                },
                                                            )
                                                            assert res.status_code == 200
                                                            body = res.json()
                                                            assert body["status"] == "REJECTED" and "502" in body["message"]
                                                            assert len(c9.get("/api/integrations/push/audit?provider=microsoft_graph").json()) == aud_before
                                                            assert next(e for e in c9.get("/api/events").json() if e["id"] == id1)["location"] == "Quán MS1 Thử 502"
                                                            assert "MS9_502_SECRET_XYZ" not in "\n".join(log_records)
                                                            return "outlook_502_safe_reject_0_audit=ok"

                                                        for n, f in [
                                                            ("caldav_batch_rollback_isolates_412_conflict", m9_1),
                                                            ("google_batch_rollback_isolates_412_conflict", m9_2),
                                                            ("outlook_batch_rollback_isolates_412_conflict", m9_3),
                                                            ("caldav_503_transient_error_preserves_state_and_audit", m9_4),
                                                            ("google_502_transient_error_preserves_state_and_audit", m9_5),
                                                            ("outlook_502_transient_error_preserves_state_and_audit", m9_6),
                                                        ]:
                                                            results.append(_run_check(n, f))

                                                        # ------------------------------------------------------
                                                        # 10. Pagination, Anti-SSRF NextLink, 429/401/403 & Malformed Resilience (8 cases -> 66/66)
                                                        # ------------------------------------------------------
                                                        g10_state = _GoogleState()
                                                        g10_state.events["g-p2"] = {
                                                            "id": "g-p2",
                                                            "iCalUID": "g-page2@slotmend.local",
                                                            "etag": '"g-etag-p2"',
                                                            "summary": "Họp Trang 2 Google",
                                                            "location": "Phòng Trang 2",
                                                            "description": "Ghi chú trang 2",
                                                            "status": "confirmed",
                                                            "start": {"dateTime": "2026-12-21T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                                            "end": {"dateTime": "2026-12-21T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                                        }
                                                        g10_state.events["g-p3"] = {
                                                            "id": "g-p3",
                                                            "iCalUID": "g-page3@slotmend.local",
                                                            "etag": '"g-etag-p3"',
                                                            "summary": "Họp Trang 3 Google",
                                                            "location": "Phòng Trang 3",
                                                            "description": "Ghi chú trang 3",
                                                            "status": "confirmed",
                                                            "start": {"dateTime": "2026-12-22T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                                            "end": {"dateTime": "2026-12-22T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                                                        }
                                                        g10_state.page_size = 2  # 4 events across 2 pages!
                                                        g10_srv, g10_url = _start_mock_google(g10_state)

                                                        ms10_state = _MsGraphState()
                                                        ms10_state.page_size = 2  # 4 events across 2 @odata.nextLink pages!
                                                        ms10_srv, ms10_url = _start_mock_msgraph(ms10_state)

                                                        cd10_state = _CalDavState()
                                                        cd10_srv, cd10_url = _start_mock_caldav(cd10_state)
                                                        try:
                                                            with TestClient(create_app(db_path=str(Path(tmp) / "m10_paging_auth.db"))) as c10:

                                                                def m10_1() -> str:
                                                                    # Google Calendar multi-page nextPageToken pull fetches all events
                                                                    r = c10.post(
                                                                        "/api/integrations/pull",
                                                                        json={
                                                                            "provider": "google_calendar",
                                                                            "endpoint_url": g10_url,
                                                                            "bearer_token": "ya29.M10_PAGE_SECRET",
                                                                        },
                                                                    )
                                                                    assert r.status_code == 200 and r.json()["linked_count"] == 4
                                                                    uids = {e["uid"] for e in c10.get("/api/events").json()}
                                                                    assert {"g-evt-1@slotmend.local", "g-page2@slotmend.local", "g-page3@slotmend.local"}.issubset(uids)
                                                                    assert g10_state.get_count == 2
                                                                    return "google_multipage_nextPageToken=4_events_2_pages"

                                                                def m10_2() -> str:
                                                                    # Outlook/Graph multi-page @odata.nextLink pull fetches page-1 & page-2 events (all-day safely flagged)
                                                                    r = c10.post(
                                                                        "/api/integrations/pull",
                                                                        json={
                                                                            "provider": "microsoft_graph",
                                                                            "endpoint_url": ms10_url,
                                                                            "bearer_token": "eyJ.M10_MS_SECRET",
                                                                        },
                                                                    )
                                                                    assert r.status_code == 200 and r.json()["linked_count"] == 3
                                                                    uids = {e["uid"] for e in c10.get("/api/events").json()}
                                                                    assert {"ms-dinner-01@slotmend.local", "ms-tokyo-01@slotmend.local", "ms-recur-01@slotmend.local"}.issubset(uids)
                                                                    return "outlook_multipage_odata_nextLink=3_linked_across_2_pages"

                                                                def m10_3() -> str:
                                                                    # Anti-SSRF guard blocks cross-origin @odata.nextLink before leaking Bearer token
                                                                    ms10_state.force_cross_origin_next_link = True
                                                                    r = c10.post(
                                                                        "/api/integrations/pull",
                                                                        json={
                                                                            "provider": "microsoft_graph",
                                                                            "endpoint_url": ms10_url,
                                                                            "bearer_token": "eyJ.DO_NOT_LEAK_SSRF",
                                                                        },
                                                                    )
                                                                    ms10_state.force_cross_origin_next_link = False
                                                                    assert r.status_code == 400
                                                                    assert "SSRF" in r.json()["detail"] or "nguồn gốc" in r.json()["detail"]
                                                                    assert "DO_NOT_LEAK_SSRF" not in "\n".join(log_records)
                                                                    return "cross_origin_nextLink_ssrf_blocked=400"

                                                                def m10_4() -> str:
                                                                    # Infinite repeating nextPageToken terminates safely (cycle detection)
                                                                    g10_state.force_loop_token = True
                                                                    gets_before = g10_state.get_count
                                                                    r = c10.post(
                                                                        "/api/integrations/pull",
                                                                        json={
                                                                            "provider": "google_calendar",
                                                                            "endpoint_url": g10_url,
                                                                            "bearer_token": "ya29.M10_PAGE_SECRET",
                                                                        },
                                                                    )
                                                                    g10_state.force_loop_token = False
                                                                    assert r.status_code == 200
                                                                    assert (g10_state.get_count - gets_before) == 2
                                                                    return "google_loop_token_stopped_in_2_requests=ok"

                                                                def m10_5() -> str:
                                                                    # HTTP 429 Too Many Requests with Retry-After on Google & Outlook push
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    g_id = evs["g-page2@slotmend.local"]
                                                                    ms_id = evs["ms-dinner-01@slotmend.local"]
                                                                    c10.patch(f"/api/events/{g_id}", json={"location": "Phòng 429 G"})
                                                                    c10.patch(f"/api/events/{ms_id}", json={"location": "Phòng 429 MS"})
                                                                    g10_state.force_next_patch_status = 429
                                                                    g10_state.force_next_patch_retry_after = "45"
                                                                    rg = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={
                                                                            "event_id": g_id,
                                                                            "allow_write": True,
                                                                            "confirm_push": True,
                                                                            "bearer_token": "ya29.M10_429_SECRET",
                                                                        },
                                                                    ).json()
                                                                    assert rg["status"] == "REJECTED" and "429" in rg["message"] and "45" in rg["message"]

                                                                    ms10_state.force_next_patch_status = 429
                                                                    ms10_state.force_next_patch_retry_after = "30"
                                                                    rm = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={
                                                                            "event_id": ms_id,
                                                                            "allow_write": True,
                                                                            "confirm_push": True,
                                                                            "bearer_token": "eyJ.M10_429_MS_SECRET",
                                                                        },
                                                                    ).json()
                                                                    assert rm["status"] == "REJECTED" and "429" in rm["message"] and "30" in rm["message"]
                                                                    assert len(c10.get("/api/integrations/push/audit").json()) == 0
                                                                    assert "M10_429_SECRET" not in "\n".join(log_records)
                                                                    return "rate_limit_429_retry_after_safe_reject_0_audit=ok"

                                                                def m10_6() -> str:
                                                                    # HTTP 401/403 Auth & Permission rejection across CalDAV, Google & Outlook (0 false audit, 0 secret leak)
                                                                    c10.post("/api/integrations/pull", json={"provider": "caldav", "endpoint_url": cd10_url})
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    cd_id = evs["cd-evt-1@slotmend.local"]
                                                                    c10.patch(f"/api/events/{cd_id}", json={"location": "Quán 401 CD"})

                                                                    cd10_state.force_next_put_status = 401
                                                                    rc = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": cd_id, "allow_write": True, "confirm_push": True, "password": "CD10_EXPIRED_PASS"},
                                                                    ).json()
                                                                    assert rc["status"] == "REJECTED" and "401" in rc["message"]

                                                                    g10_state.force_next_patch_status = 403
                                                                    rg = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": evs["g-page2@slotmend.local"], "allow_write": True, "confirm_push": True, "bearer_token": "ya29.G10_FORBIDDEN_TOK"},
                                                                    ).json()
                                                                    assert rg["status"] == "REJECTED" and "403" in rg["message"]
                                                                    assert len(c10.get("/api/integrations/push/audit").json()) == 0
                                                                    joined = "\n".join(log_records)
                                                                    assert "CD10_EXPIRED_PASS" not in joined and "G10_FORBIDDEN_TOK" not in joined
                                                                    return "auth_401_403_safe_reject_0_audit_0_leak=ok"

                                                                def m10_7() -> str:
                                                                    # Malformed JSON (Google/Outlook) & XML (CalDAV) on pull return clean 502 & preserve existing local SQLite events
                                                                    count_before = len(c10.get("/api/events").json())
                                                                    g10_state.force_next_get_malformed = True
                                                                    r1 = c10.post("/api/integrations/pull", json={"provider": "google_calendar", "endpoint_url": g10_url})
                                                                    assert r1.status_code == 502 and "JSON" in r1.json()["detail"]

                                                                    ms10_state.force_next_get_malformed = True
                                                                    r2 = c10.post("/api/integrations/pull", json={"provider": "microsoft_graph", "endpoint_url": ms10_url})
                                                                    assert r2.status_code == 502 and "JSON" in r2.json()["detail"]

                                                                    cd10_state.force_next_report_malformed = True
                                                                    r3 = c10.post("/api/integrations/pull", json={"provider": "caldav", "endpoint_url": cd10_url})
                                                                    assert r3.status_code == 502 and "XML" in r3.json()["detail"]

                                                                    assert len(c10.get("/api/events").json()) == count_before
                                                                    return "malformed_json_xml_safe_502_preserves_local=ok"

                                                                def m10_8() -> str:
                                                                    # Batch queue 3-way drift audit locates page-2 event cleanly across paginated Google feed (0 HTTP writes!)
                                                                    g10_state.events["g-p2"]["description"] = "Ghi chú từ xa trang 2 mới"
                                                                    g10_state.events["g-p2"]["etag"] = '"g-etag-p2-drifted"'
                                                                    prev = c10.post(
                                                                        "/api/integrations/queue/reconcile-preview",
                                                                        json={"provider": "google_calendar", "bearer_token": "ya29.M10_PAGE_SECRET"},
                                                                    ).json()
                                                                    assert g10_state.patch_count == 0
                                                                    assert prev["safe_merge_count"] == 1
                                                                    p2_item = next(it for it in prev["items"] if it["live_remote_etag"] == '"g-etag-p2-drifted"')
                                                                    assert p2_item["status"] == "SAFE_MERGE_AVAILABLE"
                                                                    return "multipage_queue_3way_reconcile_page2_0_writes=ok"

                                                                for n, f in [
                                                                    ("google_multipage_nextPageToken_pull", m10_1),
                                                                    ("outlook_multipage_odata_nextLink_pull", m10_2),
                                                                    ("outlook_cross_origin_nextLink_ssrf_blocked", m10_3),
                                                                    ("google_repeating_nextPageToken_cycle_guard", m10_4),
                                                                    ("rate_limit_429_retry_after_google_and_outlook", m10_5),
                                                                    ("auth_401_403_rejection_and_zero_secret_leak", m10_6),
                                                                    ("malformed_json_xml_safe_502_preserves_calendar", m10_7),
                                                                    ("multipage_queue_3way_drift_audit_page2_zero_writes", m10_8),
                                                                ]:
                                                                    results.append(_run_check(n, f))

                                                                # ------------------------------------------------------
                                                                # 11. Selective-Field Preservation, CSRF Sync Guards & 429/401 Pull (6 cases -> 72/72)
                                                                # ------------------------------------------------------
                                                                def m11_1() -> str:
                                                                    # CalDAV selective approved_fields=['location'] preserves untouched remote notes
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    cd_id = evs["cd-evt-1@slotmend.local"]
                                                                    c10.patch(f"/api/events/{cd_id}", json={"location": "Quán Chọn Lọc CD", "notes": "Ghi chú riêng tư không đẩy"})
                                                                    res = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={
                                                                            "event_id": cd_id,
                                                                            "allow_write": True,
                                                                            "confirm_push": True,
                                                                            "approved_fields": ["location"],
                                                                        },
                                                                    ).json()
                                                                    assert res["status"] == "APPLIED"
                                                                    assert "Quán Chọn Lọc CD" in cd10_state.ics
                                                                    assert "Ghi chú riêng tư không đẩy" not in cd10_state.ics
                                                                    return "caldav_selective_field_preserves_notes=ok"

                                                                def m11_2() -> str:
                                                                    # Google selective approved_fields=['location'] preserves untouched remote description
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    g_id = evs["g-evt-1@slotmend.local"]
                                                                    c10.patch(f"/api/events/{g_id}", json={"location": "Quán Chọn Lọc G", "notes": "Ghi chú nội bộ Google"})
                                                                    res = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={
                                                                            "event_id": g_id,
                                                                            "allow_write": True,
                                                                            "confirm_push": True,
                                                                            "approved_fields": ["location"],
                                                                            "bearer_token": "ya29.M11_SEL_G",
                                                                        },
                                                                    ).json()
                                                                    assert res["status"] == "APPLIED"
                                                                    assert g10_state.events["g-1"]["location"] == "Quán Chọn Lọc G"
                                                                    assert g10_state.events["g-1"]["description"] == "Ghi chú gốc"
                                                                    return "google_selective_field_preserves_description=ok"

                                                                def m11_3() -> str:
                                                                    # Outlook selective approved_fields=['location'] preserves untouched remote body
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    ms_id = evs["ms-tokyo-01@slotmend.local"]
                                                                    c10.patch(f"/api/events/{ms_id}", json={"location": "Teams Room Z", "notes": "Ghi chú riêng tư MS"})
                                                                    res = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={
                                                                            "event_id": ms_id,
                                                                            "allow_write": True,
                                                                            "confirm_push": True,
                                                                            "approved_fields": ["location"],
                                                                            "bearer_token": "eyJ.M11_SEL_MS",
                                                                        },
                                                                    ).json()
                                                                    assert res["status"] == "APPLIED"
                                                                    assert ms10_state.events["ms-tokyo-1"]["location"]["displayName"] == "Teams Room Z"
                                                                    assert ms10_state.events["ms-tokyo-1"]["body"]["content"] == "Agenda Q1"
                                                                    return "outlook_selective_field_preserves_body=ok"

                                                                def m11_4() -> str:
                                                                    # Evil cross-origin Origin header blocked with 403 across all remote write endpoints (0 HTTP writes!)
                                                                    puts_b, gp_b, msp_b = cd10_state.put_count, g10_state.patch_count, ms10_state.patch_count
                                                                    evil = {"Origin": "https://evil-sync.example.com"}
                                                                    r1 = c10.post("/api/integrations/push", headers=evil, json={"event_id": "x", "allow_write": True, "confirm_push": True})
                                                                    r2 = c10.post("/api/integrations/queue/push", headers=evil, json={"items": [], "allow_write": True, "confirm_push": True})
                                                                    r3 = c10.post("/api/integrations/push/rollback", headers=evil, json={"push_id": "x", "allow_write": True, "confirm_rollback": True})
                                                                    r4 = c10.post("/api/integrations/queue/rollback", headers=evil, json={"batch_id": "x", "allow_write": True, "confirm_rollback": True})
                                                                    assert {r1.status_code, r2.status_code, r3.status_code, r4.status_code} == {403}
                                                                    assert (cd10_state.put_count, g10_state.patch_count, ms10_state.patch_count) == (puts_b, gp_b, msp_b)
                                                                    return "csrf_403_blocks_all_4_sync_write_routes=0_writes"

                                                                def m11_5() -> str:
                                                                    # CalDAV HTTP 429 with Retry-After: 60 returns clean REJECTED & 0 false audit
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    cd_id = evs["cd-evt-1@slotmend.local"]
                                                                    aud_b = len(c10.get("/api/integrations/push/audit?provider=caldav").json())
                                                                    c10.patch(f"/api/events/{cd_id}", json={"location": "Quán 429 CD"})
                                                                    cd10_state.force_next_put_status = 429
                                                                    cd10_state.force_next_put_retry_after = "60"
                                                                    res = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": cd_id, "allow_write": True, "confirm_push": True},
                                                                    ).json()
                                                                    assert res["status"] == "REJECTED" and "429" in res["message"] and "60" in res["message"]
                                                                    assert len(c10.get("/api/integrations/push/audit?provider=caldav").json()) == aud_b
                                                                    return "caldav_429_retry_after_60_safe_reject=ok"

                                                                def m11_6() -> str:
                                                                    # Google pull HTTP 401 returns clean 502 with 401 guidance & preserves existing local calendar
                                                                    cnt_b = len(c10.get("/api/events").json())
                                                                    g10_state.force_next_get_status = 401
                                                                    r = c10.post(
                                                                        "/api/integrations/pull",
                                                                        json={"provider": "google_calendar", "endpoint_url": g10_url, "bearer_token": "ya29.EXPIRED_PULL_99"},
                                                                    )
                                                                    assert r.status_code == 502 and "401" in r.json()["detail"]
                                                                    assert len(c10.get("/api/events").json()) == cnt_b
                                                                    assert "EXPIRED_PULL_99" not in "\n".join(log_records)
                                                                    return "google_pull_401_safe_502_preserves_local=ok"

                                                                for n, f in [
                                                                    ("caldav_selective_field_push_preserves_remote_notes", m11_1),
                                                                    ("google_selective_field_push_preserves_remote_description", m11_2),
                                                                    ("outlook_selective_field_push_preserves_remote_body", m11_3),
                                                                    ("csrf_cross_origin_403_blocks_all_sync_write_endpoints", m11_4),
                                                                    ("caldav_429_retry_after_safe_reject_0_audit", m11_5),
                                                                    ("google_pull_401_expired_token_safe_502_preserves_local", m11_6),
                                                                ]:
                                                                    results.append(_run_check(n, f))

                                                                # 12. Full 412->3-Way-Merge->Rollback Recovery across all 3 providers + 401 Pull + 503 Retry-After (6 cases -> 78/78)
                                                                def m12_1() -> str:
                                                                    # Outlook pull HTTP 401 returns clean 502 with 401 guidance & preserves local calendar
                                                                    cnt_b = len(c10.get("/api/events").json())
                                                                    ms10_state.force_next_get_status = 401
                                                                    r = c10.post(
                                                                        "/api/integrations/pull",
                                                                        json={"provider": "microsoft_graph", "endpoint_url": ms10_url, "bearer_token": "eyJ.EXPIRED_MS_PULL_99"},
                                                                    )
                                                                    assert r.status_code == 502 and "401" in r.json()["detail"]
                                                                    assert len(c10.get("/api/events").json()) == cnt_b
                                                                    assert "EXPIRED_MS_PULL_99" not in "\n".join(log_records)
                                                                    return "outlook_pull_401_safe_502_preserves_local=ok"

                                                                def m12_2() -> str:
                                                                    # CalDAV pull HTTP 401 returns clean 502 with 401 guidance & preserves local calendar
                                                                    cnt_b = len(c10.get("/api/events").json())
                                                                    cd10_state.force_next_report_status = 401
                                                                    r = c10.post(
                                                                        "/api/integrations/pull",
                                                                        json={"provider": "caldav", "endpoint_url": cd10_url, "username": "demo", "password": "BAD_CD_PASSWORD_99"},
                                                                    )
                                                                    assert r.status_code == 502 and "401" in r.json()["detail"]
                                                                    assert len(c10.get("/api/events").json()) == cnt_b
                                                                    assert "BAD_CD_PASSWORD_99" not in "\n".join(log_records)
                                                                    return "caldav_pull_401_safe_502_preserves_local=ok"

                                                                def m12_3() -> str:
                                                                    # Google & Outlook HTTP 503 with Retry-After -> clean REJECTED with 503 & Retry-After, 0 false audit
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    g_id = evs["g-evt-1@slotmend.local"]
                                                                    ms_id = evs["ms-tokyo-01@slotmend.local"]
                                                                    aud_b = len(c10.get("/api/integrations/push/audit").json())
                                                                    c10.patch(f"/api/events/{g_id}", json={"location": "Phòng 503 G"})
                                                                    c10.patch(f"/api/events/{ms_id}", json={"location": "Phòng 503 MS"})
                                                                    g10_state.force_next_patch_status = 503
                                                                    g10_state.force_next_patch_retry_after = "18"
                                                                    rg = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": g_id, "allow_write": True, "confirm_push": True, "bearer_token": "ya29.M12_503_G"},
                                                                    ).json()
                                                                    assert rg["status"] == "REJECTED" and "503" in rg["message"] and "18" in rg["message"]
                                                                    ms10_state.force_next_patch_status = 503
                                                                    ms10_state.force_next_patch_retry_after = "22"
                                                                    rm = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": ms_id, "allow_write": True, "confirm_push": True, "bearer_token": "eyJ.M12_503_MS"},
                                                                    ).json()
                                                                    assert rm["status"] == "REJECTED" and "503" in rm["message"] and "22" in rm["message"]
                                                                    assert len(c10.get("/api/integrations/push/audit").json()) == aud_b
                                                                    assert "M12_503_G" not in "\n".join(log_records) and "M12_503_MS" not in "\n".join(log_records)
                                                                    return "google_and_outlook_503_retry_after_0_audit=ok"

                                                                def m12_4() -> str:
                                                                    # Google full recovery: stale ETag 412 -> reconcile preview (0 writes) -> SAFE_MERGE -> 1-click rollback
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    g_id = evs["g-evt-1@slotmend.local"]
                                                                    # Server edits summary (disjoint field) and bumps ETag while local edits location
                                                                    g10_state.events["g-1"]["summary"] = "Tiêu đề mới trên Google Server"
                                                                    g10_state.events["g-1"]["etag"] = '"g-etag-drift-m12"'
                                                                    c10.patch(f"/api/events/{g_id}", json={"location": "Phòng Merge Google M12"})
                                                                    r412 = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": g_id, "allow_write": True, "confirm_push": True, "bearer_token": "ya29.M12_REC"},
                                                                    ).json()
                                                                    assert r412["status"] == "CONFLICT_STOPPED"
                                                                    patches_before = g10_state.patch_count
                                                                    prev = c10.post(
                                                                        "/api/integrations/push/reconcile",
                                                                        json={"event_id": g_id, "resolution": "preview", "bearer_token": "ya29.M12_REC"},
                                                                    ).json()
                                                                    assert g10_state.patch_count == patches_before
                                                                    assert prev["status"] == "SAFE_MERGE_AVAILABLE" and prev["live_remote_etag"] == '"g-etag-drift-m12"'
                                                                    mres = c10.post(
                                                                        "/api/integrations/push/reconcile",
                                                                        json={
                                                                            "event_id": g_id,
                                                                            "resolution": "merge_and_push",
                                                                            "allow_write": True,
                                                                            "confirm_merge": True,
                                                                            "expected_live_etag": prev["live_remote_etag"],
                                                                            "bearer_token": "ya29.M12_REC",
                                                                        },
                                                                    ).json()
                                                                    assert mres["status"] == "MERGED_AND_PUSHED" and mres["push_id"]
                                                                    assert g10_state.events["g-1"]["location"] == "Phòng Merge Google M12"
                                                                    assert g10_state.events["g-1"]["summary"] == "Tiêu đề mới trên Google Server"
                                                                    rb = c10.post(
                                                                        "/api/integrations/push/rollback",
                                                                        json={"push_id": mres["push_id"], "allow_write": True, "confirm_rollback": True, "bearer_token": "ya29.M12_REC"},
                                                                    ).json()
                                                                    assert rb["status"] == "APPLIED"
                                                                    assert g10_state.events["g-1"]["summary"] == "Tiêu đề mới trên Google Server"
                                                                    assert g10_state.events["g-1"]["location"] != "Phòng Merge Google M12"
                                                                    return "google_412_to_merge_to_rollback=ok"

                                                                def m12_5() -> str:
                                                                    # Outlook full recovery: stale ETag 412 -> reconcile preview (0 writes) -> SAFE_MERGE -> 1-click rollback
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    ms_id = evs["ms-tokyo-01@slotmend.local"]
                                                                    ms10_state.events["ms-tokyo-1"]["subject"] = "Tiêu đề mới trên Outlook Server"
                                                                    ms10_state.events["ms-tokyo-1"]["@odata.etag"] = 'W/"ms-etag-drift-m12"'
                                                                    c10.patch(f"/api/events/{ms_id}", json={"location": "Phòng Merge Outlook M12"})
                                                                    r412 = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": ms_id, "allow_write": True, "confirm_push": True, "bearer_token": "eyJ.M12_REC"},
                                                                    ).json()
                                                                    assert r412["status"] == "CONFLICT_STOPPED"
                                                                    patches_before = ms10_state.patch_count
                                                                    prev = c10.post(
                                                                        "/api/integrations/push/reconcile",
                                                                        json={"event_id": ms_id, "resolution": "preview", "bearer_token": "eyJ.M12_REC"},
                                                                    ).json()
                                                                    assert ms10_state.patch_count == patches_before
                                                                    assert prev["status"] == "SAFE_MERGE_AVAILABLE" and prev["live_remote_etag"] == 'W/"ms-etag-drift-m12"'
                                                                    mres = c10.post(
                                                                        "/api/integrations/push/reconcile",
                                                                        json={
                                                                            "event_id": ms_id,
                                                                            "resolution": "merge_and_push",
                                                                            "allow_write": True,
                                                                            "confirm_merge": True,
                                                                            "expected_live_etag": prev["live_remote_etag"],
                                                                            "bearer_token": "eyJ.M12_REC",
                                                                        },
                                                                    ).json()
                                                                    assert mres["status"] == "MERGED_AND_PUSHED" and mres["push_id"]
                                                                    assert ms10_state.events["ms-tokyo-1"]["location"]["displayName"] == "Phòng Merge Outlook M12"
                                                                    assert ms10_state.events["ms-tokyo-1"]["subject"] == "Tiêu đề mới trên Outlook Server"
                                                                    rb = c10.post(
                                                                        "/api/integrations/push/rollback",
                                                                        json={"push_id": mres["push_id"], "allow_write": True, "confirm_rollback": True, "bearer_token": "eyJ.M12_REC"},
                                                                    ).json()
                                                                    assert rb["status"] == "APPLIED"
                                                                    assert ms10_state.events["ms-tokyo-1"]["subject"] == "Tiêu đề mới trên Outlook Server"
                                                                    assert ms10_state.events["ms-tokyo-1"]["location"]["displayName"] != "Phòng Merge Outlook M12"
                                                                    return "outlook_412_to_merge_to_rollback=ok"

                                                                def m12_6() -> str:
                                                                    # CalDAV full recovery: stale ETag 412 -> reconcile preview (0 writes) -> SAFE_MERGE -> 1-click rollback
                                                                    evs = {e["uid"]: e["id"] for e in c10.get("/api/events").json()}
                                                                    cd_id = evs["cd-evt-1@slotmend.local"]
                                                                    cd10_state.ics = cd10_state.ics.replace(
                                                                        "SUMMARY:Ăn tối nhóm CalDAV",
                                                                        "SUMMARY:Tiêu đề mới trên CalDAV Server",
                                                                    )
                                                                    cd10_state.etag = '"cd-etag-drift-m12"'
                                                                    c10.patch(f"/api/events/{cd_id}", json={"location": "Quán Merge CalDAV M12"})
                                                                    r412 = c10.post(
                                                                        "/api/integrations/push",
                                                                        json={"event_id": cd_id, "allow_write": True, "confirm_push": True},
                                                                    ).json()
                                                                    assert r412["status"] == "CONFLICT_STOPPED"
                                                                    puts_before = cd10_state.put_count
                                                                    prev = c10.post(
                                                                        "/api/integrations/push/reconcile",
                                                                        json={"event_id": cd_id, "resolution": "preview"},
                                                                    ).json()
                                                                    assert cd10_state.put_count == puts_before
                                                                    assert prev["status"] == "SAFE_MERGE_AVAILABLE" and prev["live_remote_etag"] == '"cd-etag-drift-m12"'
                                                                    mres = c10.post(
                                                                        "/api/integrations/push/reconcile",
                                                                        json={
                                                                            "event_id": cd_id,
                                                                            "resolution": "merge_and_push",
                                                                            "allow_write": True,
                                                                            "confirm_merge": True,
                                                                            "expected_live_etag": prev["live_remote_etag"],
                                                                        },
                                                                    ).json()
                                                                    assert mres["status"] == "MERGED_AND_PUSHED" and mres["push_id"]
                                                                    assert "Quán Merge CalDAV M12" in cd10_state.ics
                                                                    assert "Tiêu đề mới trên CalDAV Server" in cd10_state.ics
                                                                    rb = c10.post(
                                                                        "/api/integrations/push/rollback",
                                                                        json={"push_id": mres["push_id"], "allow_write": True, "confirm_rollback": True},
                                                                    ).json()
                                                                    assert rb["status"] == "APPLIED"
                                                                    assert "Tiêu đề mới trên CalDAV Server" in cd10_state.ics
                                                                    assert "Quán Merge CalDAV M12" not in cd10_state.ics
                                                                    return "caldav_412_to_merge_to_rollback=ok"

                                                                for n, f in [
                                                                    ("outlook_pull_401_expired_token_safe_502_preserves_local", m12_1),
                                                                    ("caldav_pull_401_bad_credentials_safe_502_preserves_local", m12_2),
                                                                    ("google_and_outlook_503_retry_after_safe_reject_0_audit", m12_3),
                                                                    ("google_412_to_reconcile_3way_merge_and_1click_rollback", m12_4),
                                                                    ("outlook_412_to_reconcile_3way_merge_and_1click_rollback", m12_5),
                                                                    ("caldav_412_to_reconcile_3way_merge_and_1click_rollback", m12_6),
                                                                ]:
                                                                    results.append(_run_check(n, f))
                                                        finally:
                                                            g10_srv.shutdown()
                                                            g10_srv.server_close()
                                                            ms10_srv.shutdown()
                                                            ms10_srv.server_close()
                                                            cd10_srv.shutdown()
                                                            cd10_srv.server_close()
                                                finally:
                                                    cd9_srv.shutdown()
                                                    cd9_srv.server_close()
                                                    g9_srv.shutdown()
                                                    g9_srv.server_close()
                                                    ms9_srv.shutdown()
                                                    ms9_srv.server_close()
                                        finally:
                                            cd8_srv.shutdown()
                                            cd8_srv.server_close()
                                            ms8_srv.shutdown()
                                            ms8_srv.server_close()
                                            g8_srv.shutdown()
                                            g8_srv.server_close()
                                    finally:
                                        bq_srv.shutdown()
                                        bq_srv.server_close()
                                finally:
                                    c6.__exit__(None, None, None)
                                    cd3_srv.shutdown()
                                    cd3_srv.server_close()
                                    g3_srv.shutdown()
                                    g3_srv.server_close()
                            finally:
                                r_srv.shutdown()
                                r_srv.server_close()
                    finally:
                        q_srv.shutdown()
                        q_srv.server_close()
                finally:
                    api_logger.removeHandler(h)
        finally:
            ms_srv.shutdown()
            ms_srv.server_close()

    with tempfile.TemporaryDirectory() as tmp13:
        results.extend(_run_group13_checks(Path(tmp13)))

    with tempfile.TemporaryDirectory() as tmp14:
        results.extend(_run_group14_checks(Path(tmp14)))

    with tempfile.TemporaryDirectory() as tmp15:
        results.extend(_run_group15_checks(Path(tmp15)))

    with tempfile.TemporaryDirectory() as tmp16:
        results.extend(_run_group16_checks(Path(tmp16)))

    with tempfile.TemporaryDirectory() as tmp17:
        results.extend(_run_group17_checks(Path(tmp17)))

    with tempfile.TemporaryDirectory() as tmp18:
        results.extend(_run_group18_checks(Path(tmp18)))
    with tempfile.TemporaryDirectory() as tmp19:
        results.extend(_run_group19_checks(Path(tmp19)))

    passed = sum(1 for r in results if r.passed)
    return {
        "passed": passed,
        "total": len(results),
        "total_latency_ms": round(sum(r.latency_ms for r in results), 2),
        "checks": [
            {"name": r.name, "passed": r.passed, "latency_ms": r.latency_ms, "detail": r.detail}
            for r in results
        ],
    }


def _run_group13_checks(tmp_root: Path) -> list[CheckResult]:
    """Group 13 (#94): Batch 3-way reconcile mixed outcomes, TOCTOU stop_on_conflict,
    3-provider recurring lock, offline sync-audit CLI, malformed URL guard & .smbak audit roundtrip."""
    import copy
    import io
    from contextlib import redirect_stdout

    from slotmend.cli import main as cli_main

    out: list[CheckResult] = []
    g13_state = _GoogleState()
    g13_state.events["g-2"] = {
        "id": "g-2",
        "iCalUID": "g-evt-2@slotmend.local",
        "etag": '"g-etag-2"',
        "summary": "Họp kỹ thuật Google M13",
        "location": "Phòng 201",
        "description": "Biên bản gốc",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-19T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-19T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    g13_state.events["g-3"] = {
        "id": "g-3",
        "iCalUID": "g-evt-3@slotmend.local",
        "etag": '"g-etag-3"',
        "summary": "Cà phê đối tác Google M13",
        "location": "Quán Cũ G3",
        "description": "Gặp nhanh",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-20T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-20T16:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    ms13_state = _MsGraphState()
    cd13_state = _CalDavState()

    g13_srv, g13_url = _start_mock_google(g13_state)
    ms13_srv, ms13_url = _start_mock_msgraph(ms13_state)
    cd13_srv, cd13_url = _start_mock_caldav(cd13_state)
    db13 = tmp_root / "group13.db"
    shared_state: dict[str, Any] = {"batch_id": ""}

    try:
        app13 = create_app(db_path=db13)
        with TestClient(app13) as c13:
            assert c13.post(
                "/api/integrations/pull",
                json={"provider": "google_calendar", "endpoint_url": g13_url, "bearer_token": "ya29.M13_TOK"},
            ).status_code == 200
            assert c13.post(
                "/api/integrations/pull",
                json={"provider": "microsoft_graph", "endpoint_url": ms13_url, "bearer_token": "eyJ.M13_MS"},
            ).status_code == 200
            assert c13.post(
                "/api/integrations/pull",
                json={"provider": "caldav", "endpoint_url": cd13_url},
            ).status_code == 200

            def m13_1() -> str:
                evs_map = {e["uid"]: e for e in c13.get("/api/events").json()}
                e1, e2, e3 = (
                    evs_map["g-evt-1@slotmend.local"],
                    evs_map["g-evt-2@slotmend.local"],
                    evs_map["g-evt-3@slotmend.local"],
                )
                id1, id2, id3 = e1["id"], e2["id"], e3["id"]
                # g-1: local-only location edit -> FAST_FORWARD_PUSH
                assert c13.patch(
                    f"/api/events/{id1}",
                    json={"expected_version": e1["version"], "location": "Quán Mới G1 M13"},
                ).status_code == 200
                # g-2: disjoint server summary drift + local location edit -> SAFE_MERGE_AVAILABLE
                g13_state.events["g-2"]["summary"] = "Họp kỹ thuật (Server đổi tên)"
                g13_state.events["g-2"]["etag"] = '"g-etag-2-drift"'
                assert c13.patch(
                    f"/api/events/{id2}",
                    json={"expected_version": e2["version"], "location": "Phòng 202 Mới"},
                ).status_code == 200
                # g-3: same-field location conflict on server & local -> CONFLICT_STOPPED
                g13_state.events["g-3"]["location"] = "Quán Server G3"
                g13_state.events["g-3"]["etag"] = '"g-etag-3-drift"'
                assert c13.patch(
                    f"/api/events/{id3}",
                    json={"expected_version": e3["version"], "location": "Quán Local G3"},
                ).status_code == 200

                patches_b = g13_state.patch_count
                prev = c13.post(
                    "/api/integrations/queue/reconcile-preview",
                    json={"provider": "google_calendar", "bearer_token": "ya29.M13_TOK"},
                ).json()
                assert g13_state.patch_count == patches_b
                by_id = {it["event_id"]: it for it in prev["items"]}
                assert by_id[id1]["status"] == "FAST_FORWARD_PUSH"
                assert by_id[id2]["status"] == "SAFE_MERGE_AVAILABLE"
                assert by_id[id3]["status"] == "CONFLICT_STOPPED"

                push_res = c13.post(
                    "/api/integrations/queue/reconcile-push",
                    json={
                        "items": [
                            {"event_id": id1, "expected_live_etag": by_id[id1]["live_remote_etag"], "allow_safe_merge": True},
                            {"event_id": id2, "expected_live_etag": by_id[id2]["live_remote_etag"], "allow_safe_merge": True},
                            {"event_id": id3, "expected_live_etag": by_id[id3]["live_remote_etag"], "allow_safe_merge": True},
                        ],
                        "allow_write": True,
                        "confirm_merge": True,
                        "stop_on_conflict": False,
                        "bearer_token": "ya29.M13_TOK",
                    },
                ).json()
                assert push_res["pushed_count"] == 2 and push_res["conflict_count"] == 1
                assert g13_state.events["g-1"]["location"] == "Quán Mới G1 M13"
                assert g13_state.events["g-2"]["location"] == "Phòng 202 Mới"
                assert g13_state.events["g-2"]["summary"] == "Họp kỹ thuật (Server đổi tên)"
                assert g13_state.events["g-3"]["location"] == "Quán Server G3"
                bid = push_res["batch_id"]
                assert bid
                shared_state["batch_id"] = bid

                rb = c13.post(
                    "/api/integrations/queue/rollback",
                    json={"batch_id": bid, "allow_write": True, "confirm_rollback": True, "bearer_token": "ya29.M13_TOK"},
                ).json()
                assert rb["rolled_back_count"] == 2 and rb["conflict_count"] == 0
                assert g13_state.events["g-1"]["location"] == "Quán Cũ Google"
                assert g13_state.events["g-2"]["location"] == "Phòng 201"
                return f"mixed_3_outcomes_pushed=2_conflict=1_rollback=2_batch={bid[:8]}"

            def m13_2() -> str:
                evs_map = {e["uid"]: e for e in c13.get("/api/events").json()}
                e1, e2 = evs_map["g-evt-1@slotmend.local"], evs_map["g-evt-2@slotmend.local"]
                id1, id2 = e1["id"], e2["id"]
                assert c13.patch(
                    f"/api/events/{id1}",
                    json={"expected_version": e1["version"], "location": "Quán TOCTOU 1"},
                ).status_code == 200
                assert c13.patch(
                    f"/api/events/{id2}",
                    json={"expected_version": e2["version"], "location": "Phòng TOCTOU 2"},
                ).status_code == 200
                prev = c13.post(
                    "/api/integrations/queue/reconcile-preview",
                    json={"provider": "google_calendar", "bearer_token": "ya29.M13_TOK"},
                ).json()
                by_id = {it["event_id"]: it for it in prev["items"]}
                # Simulate race: server ETag changes on g-1 AFTER preview, BEFORE push
                g13_state.events["g-1"]["etag"] = '"g-etag-1-race-toctou"'
                patches_b = g13_state.patch_count
                snap2_b = copy.deepcopy(g13_state.events["g-2"])
                res = c13.post(
                    "/api/integrations/queue/reconcile-push",
                    json={
                        "items": [
                            {"event_id": id1, "expected_live_etag": by_id[id1]["live_remote_etag"], "allow_safe_merge": True},
                            {"event_id": id2, "expected_live_etag": by_id[id2]["live_remote_etag"], "allow_safe_merge": True},
                        ],
                        "allow_write": True,
                        "confirm_merge": True,
                        "stop_on_conflict": True,
                        "bearer_token": "ya29.M13_TOK",
                    },
                ).json()
                assert res["pushed_count"] == 0 and res["conflict_count"] >= 1
                assert g13_state.patch_count == patches_b
                assert g13_state.events["g-2"] == snap2_b
                return "toctou_stop_on_conflict=0_http_writes"

            def m13_3() -> str:
                evs = {e["uid"]: e["id"] for e in c13.get("/api/events").json()}
                rec_ids = [
                    ("google_calendar", evs["g-recur-1@slotmend.local"], "ya29.M13_TOK"),
                    ("microsoft_graph", evs["ms-recur-01@slotmend.local"], "eyJ.M13_MS"),
                    ("caldav", evs["cd-recur-1@slotmend.local"], None),
                ]
                gp_b, msp_b, cdp_b = g13_state.patch_count, ms13_state.patch_count, cd13_state.put_count
                for _, rid, tok in rec_ids:
                    payload_p: dict[str, Any] = {"event_id": rid, "allow_write": True, "confirm_push": True}
                    payload_q: dict[str, Any] = {"items": [{"event_id": rid}], "allow_write": True, "confirm_push": True}
                    payload_r: dict[str, Any] = {
                        "event_id": rid,
                        "resolution": "merge_and_push",
                        "allow_write": True,
                        "confirm_merge": True,
                    }
                    if tok:
                        payload_p["bearer_token"] = tok
                        payload_q["bearer_token"] = tok
                        payload_r["bearer_token"] = tok
                    rp = c13.post("/api/integrations/push", json=payload_p)
                    assert rp.status_code in (200, 400)
                    if rp.status_code == 200:
                        assert rp.json()["status"] == "REJECTED"
                    rq = c13.post("/api/integrations/queue/push", json=payload_q)
                    assert rq.status_code == 200 and rq.json()["applied_count"] == 0
                    rr = c13.post("/api/integrations/push/reconcile", json=payload_r)
                    assert rr.status_code in (200, 400)
                    if rr.status_code == 200:
                        assert rr.json()["status"] in ("REJECTED", "CONFLICT_STOPPED")
                assert (g13_state.patch_count, ms13_state.patch_count, cd13_state.put_count) == (gp_b, msp_b, cdp_b)
                return "recurring_rrule_3_providers_3_routes=0_writes"

            def m13_4() -> str:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main(
                        [
                            "sync-audit",
                            "--db-path",
                            str(db13),
                            "--provider",
                            "google_calendar",
                            "--batch-id",
                            shared_state["batch_id"],
                            "--json",
                        ]
                    )
                assert rc == 0
                raw_out = buf.getvalue()
                assert "ya29.M13_TOK" not in raw_out
                rows = json.loads(raw_out)
                assert len(rows) == 2 and all(r["rolled_back"] is True for r in rows)
                return f"cli_sync_audit_json_rows={len(rows)}_all_rolled_back=true"

            def m13_5() -> str:
                bad_urls = [
                    "ftp://127.0.0.1:21/cal",
                    "file:///etc/passwd",
                    "http://127.0.0.1:9999/cal\r\nX-Inject: 1",
                    "javascript:alert(1)",
                ]
                for bad in bad_urls:
                    r = c13.post("/api/integrations/pull", json={"provider": "caldav", "endpoint_url": bad})
                    assert r.status_code == 400, f"expected 400 for {bad!r}, got {r.status_code}"
                return f"malformed_urls_blocked={len(bad_urls)}/4"

            def m13_6() -> str:
                aud_before = c13.get("/api/integrations/push/audit").json()
                assert len(aud_before) >= 2
                exp_res = c13.post("/api/backup/export", json={"passphrase": "SlotMend-M13-Backup-Pass!"})
                assert exp_res.status_code == 200
                blob = exp_res.content
                assert c13.delete("/api/calendar/wipe").status_code == 200
                assert len(c13.get("/api/integrations/push/audit").json()) == 0
                assert len(c13.get("/api/events").json()) == 0
                rest = c13.post(
                    "/api/backup/restore",
                    files={"file": ("m13.smbak", blob, "application/octet-stream")},
                    data={"passphrase": "SlotMend-M13-Backup-Pass!"},
                )
                assert rest.status_code == 200
                aud_after = c13.get("/api/integrations/push/audit").json()
                assert len(aud_after) == len(aud_before), f"audit lost after restore: {len(aud_after)} vs {len(aud_before)}"
                assert {r["push_id"] for r in aud_after} == {r["push_id"] for r in aud_before}
                assert {r["batch_id"] for r in aud_after} == {r["batch_id"] for r in aud_before}
                assert all(r["rolled_back"] is True for r in aud_after if r["batch_id"] == shared_state["batch_id"])
                return f"smbak_roundtrip_preserved_audit={len(aud_after)}_links={rest.json()['links_restored']}"

            for name, fn in [
                ("batch_reconcile_mixed_3_outcomes_and_shared_batch_rollback", m13_1),
                ("batch_reconcile_toctou_drift_with_stop_on_conflict_halts_cleanly", m13_2),
                ("recurring_rrule_write_lock_across_3_providers_all_write_routes", m13_3),
                ("offline_cli_sync_audit_json_reports_pushed_and_rolled_back_rows", m13_4),
                ("malformed_and_control_char_endpoint_urls_rejected_400_zero_outbound", m13_5),
                ("encrypted_smbak_backup_restore_preserves_remote_push_audit_and_links", m13_6),
            ]:
                out.append(_run_check(name, fn))
    finally:
        g13_srv.shutdown()
        g13_srv.server_close()
        ms13_srv.shutdown()
        ms13_srv.server_close()
        cd13_srv.shutdown()
        cd13_srv.server_close()
    return out


def _run_group14_checks(tmp_root: Path) -> list[CheckResult]:
    """Group 14 (#98): Selective-field reconcile-push, queue dry-run zero-write/zero-audit,
    accept_remote + local Undo, REMOTE_DELETED (404) safety, missing confirm/allow_write guards,
    and double-rollback idempotency."""
    out: list[CheckResult] = []
    g14 = _GoogleState()
    g14.events["g-2"] = {
        "id": "g-2",
        "iCalUID": "g14-evt-2@slotmend.local",
        "etag": '"g14-etag-2"',
        "summary": "Họp kỹ thuật G14",
        "location": "Phòng 201",
        "description": "Ghi chú gốc G2",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-19T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-19T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    g14.events["g-3"] = {
        "id": "g-3",
        "iCalUID": "g14-evt-3@slotmend.local",
        "etag": '"g14-etag-3"',
        "summary": "Cà phê G14",
        "location": "Quán Cũ G3",
        "description": "Ghi chú G3",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-20T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-20T16:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    ms14 = _MsGraphState()
    g14_srv, g14_url = _start_mock_google(g14)
    ms14_srv, ms14_url = _start_mock_msgraph(ms14)
    db14 = tmp_root / "group14.db"
    shared: dict[str, Any] = {"batch_id": ""}

    try:
        app14 = create_app(db_path=db14)
        with TestClient(app14) as c14:
            assert c14.post(
                "/api/integrations/pull",
                json={"provider": "google_calendar", "endpoint_url": g14_url, "bearer_token": "ya29.M14_G"},
            ).status_code == 200
            assert c14.post(
                "/api/integrations/pull",
                json={"provider": "microsoft_graph", "endpoint_url": ms14_url, "bearer_token": "eyJ.M14_MS"},
            ).status_code == 200

            def m14_1() -> str:
                evs = {e["uid"]: e for e in c14.get("/api/events").json()}
                eg = evs["g-evt-1@slotmend.local"]
                em = evs["ms-dinner-01@slotmend.local"]
                # Edit BOTH location AND notes locally on both Google & Outlook
                assert c14.patch(
                    f"/api/events/{eg['id']}",
                    json={
                        "expected_version": eg["version"],
                        "location": "Quán Duyệt Google M14",
                        "notes": "Ghi chú riêng tư cục bộ Google",
                    },
                ).status_code == 200
                assert c14.patch(
                    f"/api/events/{em['id']}",
                    json={
                        "expected_version": em["version"],
                        "location": "Phòng Duyệt Outlook M14",
                        "notes": "Ghi chú riêng tư cục bộ Outlook",
                    },
                ).status_code == 200
                orig_g_desc = g14.events["g-1"]["description"]
                orig_ms_body = ms14.events["ms-evt-1"]["body"]["content"]

                r_g = c14.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": eg["id"],
                        "resolution": "merge_and_push",
                        "approved_fields": ["location"],
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "ya29.M14_G",
                    },
                ).json()
                r_m = c14.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": em["id"],
                        "resolution": "merge_and_push",
                        "approved_fields": ["location"],
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "eyJ.M14_MS",
                    },
                ).json()
                assert r_g["status"] == "MERGED_AND_PUSHED"
                assert r_m["status"] == "MERGED_AND_PUSHED"
                assert g14.events["g-1"]["location"] == "Quán Duyệt Google M14"
                assert g14.events["g-1"]["description"] == orig_g_desc
                assert ms14.events["ms-evt-1"]["location"]["displayName"] == "Phòng Duyệt Outlook M14"
                assert ms14.events["ms-evt-1"]["body"]["content"] == orig_ms_body
                return "selective_reconcile_google_and_outlook_notes_private=ok"

            def m14_2() -> str:
                evs = {e["uid"]: e for e in c14.get("/api/events").json()}
                e1 = evs["g-evt-1@slotmend.local"]
                e2 = evs["g14-evt-2@slotmend.local"]
                e3 = evs["g14-evt-3@slotmend.local"]
                # e1: FAST_FORWARD_PUSH; e2: SAFE_MERGE_AVAILABLE; e3: CONFLICT_STOPPED
                assert c14.patch(
                    f"/api/events/{e1['id']}",
                    json={"expected_version": e1["version"], "location": "Quán DryRun G1"},
                ).status_code == 200
                g14.events["g-2"]["summary"] = "Họp kỹ thuật (Server DryRun)"
                g14.events["g-2"]["etag"] = '"g14-etag-2-dr"'
                assert c14.patch(
                    f"/api/events/{e2['id']}",
                    json={"expected_version": e2["version"], "location": "Phòng DryRun G2"},
                ).status_code == 200
                g14.events["g-3"]["location"] = "Quán Server Conflict G3"
                g14.events["g-3"]["etag"] = '"g14-etag-3-dr"'
                assert c14.patch(
                    f"/api/events/{e3['id']}",
                    json={"expected_version": e3["version"], "location": "Quán Local Conflict G3"},
                ).status_code == 200

                patches_b = g14.patch_count
                aud_b = len(c14.get("/api/integrations/push/audit").json())
                dr = c14.post(
                    "/api/integrations/queue/reconcile-push",
                    json={
                        "items": [
                            {"event_id": e1["id"], "allow_safe_merge": True},
                            {"event_id": e2["id"], "allow_safe_merge": True},
                            {"event_id": e3["id"], "allow_safe_merge": True},
                        ],
                        "dry_run": True,
                        "allow_write": False,
                        "confirm_merge": False,
                        "bearer_token": "ya29.M14_G",
                    },
                ).json()
                assert dr["dry_run"] is True
                assert dr["dry_run_count"] == 2 and dr["pushed_count"] == 0 and dr["conflict_count"] == 1
                assert g14.patch_count == patches_b
                assert len(c14.get("/api/integrations/push/audit").json()) == aud_b
                return "queue_reconcile_dry_run_2_ok_1_conflict_0_writes_0_audit"

            def m14_3() -> str:
                evs = {e["uid"]: e for e in c14.get("/api/events").json()}
                e3 = evs["g14-evt-3@slotmend.local"]
                patches_b = g14.patch_count
                acc = c14.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": e3["id"],
                        "resolution": "accept_remote",
                        "bearer_token": "ya29.M14_G",
                    },
                ).json()
                assert acc["status"] == "ACCEPTED_REMOTE_PROPOSAL"
                assert g14.patch_count == patches_b
                prop_id = acc["proposal_id"]
                assert prop_id
                ap = c14.post("/api/proposals/apply", json={"proposal_id": prop_id}).json()
                assert ap["status"] == "APPLIED"
                assert ap["event"]["location"] == "Quán Server Conflict G3"
                # 1-click local Undo restores local edit cleanly with 0 HTTP writes!
                un = c14.post("/api/revisions/undo", json={}).json()
                assert un["status"] == "UNDONE"
                assert un["event"]["location"] == "Quán Local Conflict G3"
                assert g14.patch_count == patches_b
                return "accept_remote_apply_and_local_undo_0_http_writes"

            def m14_4() -> str:
                evs = {e["uid"]: e for e in c14.get("/api/events").json()}
                e3 = evs["g14-evt-3@slotmend.local"]
                # Server deletes g-3 remotely -> reconcile MUST detect REMOTE_DELETED (404), 0 writes
                del g14.events["g-3"]
                patches_b = g14.patch_count
                prev = c14.post(
                    "/api/integrations/push/reconcile",
                    json={"event_id": e3["id"], "resolution": "preview", "bearer_token": "ya29.M14_G"},
                ).json()
                assert prev["status"] == "REMOTE_DELETED"
                push_attempt = c14.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": e3["id"],
                        "resolution": "merge_and_push",
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "ya29.M14_G",
                    },
                ).json()
                assert push_attempt["status"] == "REMOTE_DELETED"
                assert g14.patch_count == patches_b
                assert any(e["id"] == e3["id"] for e in c14.get("/api/events").json())
                return "remote_deleted_404_safe_stop_0_recreate_local_preserved"

            def m14_5() -> str:
                evs = {e["uid"]: e for e in c14.get("/api/events").json()}
                e1 = evs["g-evt-1@slotmend.local"]
                patches_b = g14.patch_count
                aud_b = len(c14.get("/api/integrations/push/audit").json())
                for aw, cm in [(False, True), (True, False), (False, False)]:
                    res = c14.post(
                        "/api/integrations/queue/reconcile-push",
                        json={
                            "items": [{"event_id": e1["id"], "allow_safe_merge": True}],
                            "allow_write": aw,
                            "confirm_merge": cm,
                            "bearer_token": "ya29.M14_G",
                        },
                    )
                    assert res.status_code == 200
                    data = res.json()
                    assert data["pushed_count"] == 0 and data["rejected_count"] >= 1
                assert g14.patch_count == patches_b
                assert len(c14.get("/api/integrations/push/audit").json()) == aud_b

                # Push e1 legitimately once to create a batch_id for rollback guard + m14_6
                ok_push = c14.post(
                    "/api/integrations/queue/reconcile-push",
                    json={
                        "items": [{"event_id": e1["id"], "allow_safe_merge": True}],
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "ya29.M14_G",
                    },
                ).json()
                assert ok_push["pushed_count"] == 1
                shared["batch_id"] = ok_push["batch_id"]

                patches_after_push = g14.patch_count
                for aw, cr in [(False, True), (True, False)]:
                    rb_rej = c14.post(
                        "/api/integrations/queue/rollback",
                        json={
                            "batch_id": shared["batch_id"],
                            "allow_write": aw,
                            "confirm_rollback": cr,
                            "bearer_token": "ya29.M14_G",
                        },
                    )
                    assert rb_rej.status_code == 200 and rb_rej.json()["rolled_back_count"] == 0
                assert g14.patch_count == patches_after_push
                return "missing_write_or_confirm_guards_blocked_0_writes"

            def m14_6() -> str:
                bid = shared["batch_id"]
                assert bid
                rb1 = c14.post(
                    "/api/integrations/queue/rollback",
                    json={
                        "batch_id": bid,
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "ya29.M14_G",
                    },
                ).json()
                assert rb1["rolled_back_count"] == 1
                patches_after_rb1 = g14.patch_count
                loc_after_rb1 = g14.events["g-1"]["location"]

                # Second rollback on the SAME batch_id MUST be idempotent (0 duplicate HTTP writes!)
                rb2 = c14.post(
                    "/api/integrations/queue/rollback",
                    json={
                        "batch_id": bid,
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "ya29.M14_G",
                    },
                ).json()
                assert rb2["rolled_back_count"] == 0
                assert g14.patch_count == patches_after_rb1
                assert g14.events["g-1"]["location"] == loc_after_rb1
                return "double_batch_rollback_idempotent_0_duplicate_writes"

            for name, fn in [
                ("selective_field_reconcile_push_keeps_unapproved_notes_private", m14_1),
                ("queue_reconcile_dry_run_mixed_outcomes_0_writes_0_audit", m14_2),
                ("accept_remote_resolution_apply_and_local_undo_0_http_writes", m14_3),
                ("remote_deleted_404_stops_safely_0_recreate_local_preserved", m14_4),
                ("missing_allow_write_or_confirm_guards_on_reconcile_and_rollback", m14_5),
                ("double_batch_rollback_idempotency_0_duplicate_http_writes", m14_6),
            ]:
                out.append(_run_check(name, fn))
    finally:
        g14_srv.shutdown()
        g14_srv.server_close()
        ms14_srv.shutdown()
        ms14_srv.server_close()
    return out


def _run_group15_checks(tmp_root: Path) -> list[CheckResult]:
    """Group 15 (#102): CalDAV lossless selective VEVENT patching (preserving ORGANIZER, ATTENDEE,
    CATEGORIES, X-* & unapproved DESCRIPTION), CalDAV & Outlook REMOTE_DELETED (404), Outlook batch
    partial approved_fields preserving HTML body, CalDAV 412 -> SAFE_MERGE preserving extra properties,
    and token_file missing/malformed HTTP 400 zero-leak guard."""
    out: list[CheckResult] = []
    cd15 = _CalDavState()
    cd15.resources = {
        "/cal/evt-rich.ics": {
            "etag": '"cd15-etag-1"',
            "ics": (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV15//EN\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:cd15-rich-1@slotmend.local\r\n"
                "SUMMARY:Họp dự án CalDAV\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T153000\r\n"
                "LOCATION:Phòng 201\r\n"
                "DESCRIPTION:Biên bản gốc trên CalDAV\r\n"
                "ORGANIZER;CN=Lead:mailto:lead@example.test\r\n"
                "ATTENDEE;CN=An;PARTSTAT=ACCEPTED:mailto:an@example.test\r\n"
                "CATEGORIES:TEAM,PLANNING\r\n"
                "X-SLOTMEND-ROOM-CODE:R-201\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            ),
        },
        "/cal/evt-del.ics": {
            "etag": '"cd15-del-1"',
            "ics": (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV15//EN\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:cd15-del-1@slotmend.local\r\n"
                "SUMMARY:Lịch sắp xóa CalDAV\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261219T100000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261219T110000\r\n"
                "LOCATION:Phòng 301\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            ),
        },
    }
    cd15_srv, cd15_url = _start_mock_caldav(cd15)
    ms15 = _MsGraphState()
    ms15_srv, ms15_url = _start_mock_msgraph(ms15)
    log_records: list[str] = []

    class _MemHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(self.format(record))

    mem_h = _MemHandler()
    root_log = logging.getLogger()
    root_log.addHandler(mem_h)
    try:
        app15 = create_app(db_path=tmp_root / "g15.db")
        with TestClient(app15) as c15:
            assert (
                c15.post(
                    "/api/integrations/pull",
                    json={"provider": "caldav", "endpoint_url": cd15_url},
                ).status_code
                == 200
            )
            assert (
                c15.post(
                    "/api/integrations/pull",
                    json={
                        "provider": "microsoft_graph",
                        "endpoint_url": ms15_url,
                        "bearer_token": "eyJ.M15_MS",
                    },
                ).status_code
                == 200
            )

            def m15_1() -> str:
                evs = {e["uid"]: e for e in c15.get("/api/events").json()}
                ev = evs["cd15-rich-1@slotmend.local"]
                assert (
                    c15.patch(
                        f"/api/events/{ev['id']}",
                        json={
                            "location": "Phòng 505 Mới",
                            "notes": "Ghi chú nháp CHƯA duyệt",
                            "expected_version": ev["version"],
                        },
                    ).status_code
                    == 200
                )
                res = c15.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                    },
                ).json()
                assert res["status"] == "APPLIED"
                assert cd15.resources is not None
                raw_ics = cd15.resources["/cal/evt-rich.ics"]["ics"]
                assert "Phòng 505 Mới" in raw_ics
                assert "Biên bản gốc trên CalDAV" in raw_ics
                assert "Ghi chú nháp CHƯA duyệt" not in raw_ics
                assert "ORGANIZER" in raw_ics and "lead@example.test" in raw_ics
                assert "ATTENDEE" in raw_ics and "an@example.test" in raw_ics
                assert "CATEGORIES:TEAM,PLANNING" in raw_ics
                assert "X-SLOTMEND-ROOM-CODE:R-201" in raw_ics
                return "caldav_lossless_selective_put_preserves_organizer_attendee_and_unapproved_desc"

            def m15_2() -> str:
                evs = {e["uid"]: e for e in c15.get("/api/events").json()}
                ev = evs["cd15-del-1@slotmend.local"]
                assert cd15.resources is not None
                del cd15.resources["/cal/evt-del.ics"]
                puts_b = cd15.put_count
                prev = c15.post(
                    "/api/integrations/push/reconcile",
                    json={"event_id": ev["id"], "resolution": "preview"},
                ).json()
                assert prev["status"] == "REMOTE_DELETED"
                assert cd15.put_count == puts_b
                return "caldav_remote_deleted_404_detected_0_writes"

            def m15_3() -> str:
                evs = {e["uid"]: e for e in c15.get("/api/events").json()}
                ev = evs["ms-dinner-01@slotmend.local"]
                assert (
                    c15.patch(
                        f"/api/events/{ev['id']}",
                        json={
                            "location": "Quán Batch Partial Outlook",
                            "notes": "Nháp Outlook CHƯA duyệt",
                            "expected_version": ev["version"],
                        },
                    ).status_code
                    == 200
                )
                res = c15.post(
                    "/api/integrations/queue/reconcile-push",
                    json={
                        "items": [
                            {
                                "event_id": ev["id"],
                                "allow_safe_merge": True,
                                "approved_fields": ["location"],
                            }
                        ],
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "eyJ.M15_MS",
                    },
                ).json()
                assert res["pushed_count"] == 1
                assert ms15.events["ms-evt-1"]["location"]["displayName"] == "Quán Batch Partial Outlook"
                assert "<b>tài liệu</b>" in ms15.events["ms-evt-1"]["body"]["content"]
                assert "Nháp Outlook CHƯA duyệt" not in ms15.events["ms-evt-1"]["body"]["content"]
                return "outlook_batch_reconcile_partial_fields_preserves_html_body"

            def m15_4() -> str:
                evs = {e["uid"]: e for e in c15.get("/api/events").json()}
                ev = evs["ms-dinner-01@slotmend.local"]
                del ms15.events["ms-evt-1"]
                patches_b = ms15.patch_count
                prev = c15.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": ev["id"],
                        "resolution": "preview",
                        "bearer_token": "eyJ.M15_MS",
                    },
                ).json()
                assert prev["status"] == "REMOTE_DELETED"
                assert ms15.patch_count == patches_b
                return "outlook_remote_deleted_404_detected_0_writes"

            def m15_5() -> str:
                evs = {e["uid"]: e for e in c15.get("/api/events").json()}
                ev = evs["cd15-rich-1@slotmend.local"]
                assert cd15.resources is not None
                cd15.resources["/cal/evt-rich.ics"]["ics"] = cd15.resources["/cal/evt-rich.ics"][
                    "ics"
                ].replace("Họp dự án CalDAV", "Họp dự án CalDAV (Server sửa)")
                cd15.resources["/cal/evt-rich.ics"]["etag"] = '"cd15-etag-drift"'
                assert (
                    c15.patch(
                        f"/api/events/{ev['id']}",
                        json={
                            "location": "Phòng 606 Sau Merge",
                            "expected_version": ev["version"],
                        },
                    ).status_code
                    == 200
                )
                c412 = c15.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                    },
                ).json()
                assert c412["status"] == "CONFLICT_STOPPED"
                prev = c15.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": ev["id"],
                        "resolution": "preview",
                        "approved_fields": ["location"],
                    },
                ).json()
                assert prev["status"] == "SAFE_MERGE_AVAILABLE"
                merged = c15.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": ev["id"],
                        "resolution": "merge_and_push",
                        "allow_write": True,
                        "confirm_merge": True,
                        "expected_live_etag": prev["live_remote_etag"],
                        "approved_fields": ["location"],
                    },
                ).json()
                assert merged["status"] == "MERGED_AND_PUSHED"
                raw_ics = cd15.resources["/cal/evt-rich.ics"]["ics"]
                assert "Phòng 606 Sau Merge" in raw_ics
                assert "Họp dự án CalDAV (Server sửa)" in raw_ics
                assert "ORGANIZER" in raw_ics and "lead@example.test" in raw_ics
                assert "ATTENDEE" in raw_ics and "an@example.test" in raw_ics
                assert "X-SLOTMEND-ROOM-CODE:R-201" in raw_ics
                return "caldav_412_safe_merge_preserves_server_summary_organizer_attendee"

            def m15_6() -> str:
                missing_tok = str(tmp_root / "does_not_exist.json")
                bad_tok = tmp_root / "broken_secret.json"
                bad_tok.write_text('{"bearer_token": "SECRET_MALFORMED_TOKEN_DO_NOT_LEAK"', encoding="utf-8")
                r_miss = c15.post(
                    "/api/integrations/pull",
                    json={
                        "provider": "google_calendar",
                        "endpoint_url": "http://127.0.0.1:1/never-called",
                        "token_file": missing_tok,
                    },
                )
                assert r_miss.status_code == 400
                r_bad = c15.post(
                    "/api/integrations/pull",
                    json={
                        "provider": "google_calendar",
                        "endpoint_url": "http://127.0.0.1:1/never-called",
                        "token_file": str(bad_tok),
                    },
                )
                assert r_bad.status_code == 400
                assert "SECRET_MALFORMED_TOKEN_DO_NOT_LEAK" not in r_bad.text
                assert "SECRET_MALFORMED_TOKEN_DO_NOT_LEAK" not in "\n".join(log_records)
                return "token_file_missing_and_malformed_400_zero_secret_leak"

            for name, fn in [
                ("caldav_lossless_selective_put_extra_props", m15_1),
                ("caldav_remote_deleted_404_guard", m15_2),
                ("outlook_batch_reconcile_partial_html_preserve", m15_3),
                ("outlook_remote_deleted_404_guard", m15_4),
                ("caldav_412_safe_merge_preserves_extra_props", m15_5),
                ("token_file_missing_and_malformed_zero_leak", m15_6),
            ]:
                out.append(_run_check(name, fn))
    finally:
        root_log.removeHandler(mem_h)
        cd15_srv.shutdown()
        cd15_srv.server_close()
        ms15_srv.shutdown()
        ms15_srv.server_close()
    return out


def _run_group16_checks(tmp_root: Path) -> list[CheckResult]:
    """Group 16 (#106): Selective-field remote rollback across Outlook (preserving HTML body),
    CalDAV (preserving ORGANIZER/ATTENDEE/CATEGORIES/X-*/DESCRIPTION/VALARM), Google partial PATCH rollback,
    multi-provider batch queue rollback by batch_id, and rollback 412 ETag conflict stop."""
    out: list[CheckResult] = []
    cd16 = _CalDavState()
    cd16.resources = {
        "/cal/evt-rb.ics": {
            "etag": '"cd16-etag-1"',
            "ics": (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV16//EN\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:cd16-rb-1@slotmend.local\r\n"
                "SUMMARY:Họp Rollback CalDAV\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T153000\r\n"
                "LOCATION:Phòng 201 Gốc\r\n"
                "DESCRIPTION:Biên bản CalDAV gốc không được ghi đè\r\n"
                "ORGANIZER;CN=Lead:mailto:lead16@example.test\r\n"
                "ATTENDEE;CN=An;PARTSTAT=ACCEPTED:mailto:an16@example.test\r\n"
                "CATEGORIES:TEAM,SYNC16\r\n"
                "X-SLOTMEND-ROOM-CODE:R-160\r\n"
                "BEGIN:VALARM\r\n"
                "ACTION:DISPLAY\r\n"
                "DESCRIPTION:Nhắc gốc CalDAV 45p\r\n"
                "TRIGGER:-PT45M\r\n"
                "END:VALARM\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            ),
        },
    }
    cd16_srv, cd16_url = _start_mock_caldav(cd16)
    g16 = _GoogleState()
    g16_srv, g16_url = _start_mock_google(g16)
    ms16 = _MsGraphState()
    ms16_srv, ms16_url = _start_mock_msgraph(ms16)
    try:
        app16 = create_app(db_path=tmp_root / "g16.db")
        with TestClient(app16) as c16:
            assert (
                c16.post(
                    "/api/integrations/pull",
                    json={"provider": "caldav", "endpoint_url": cd16_url},
                ).status_code
                == 200
            )
            assert (
                c16.post(
                    "/api/integrations/pull",
                    json={
                        "provider": "google_calendar",
                        "endpoint_url": g16_url,
                        "bearer_token": "ya29.M16_G",
                    },
                ).status_code
                == 200
            )
            assert (
                c16.post(
                    "/api/integrations/pull",
                    json={
                        "provider": "microsoft_graph",
                        "endpoint_url": ms16_url,
                        "bearer_token": "eyJ.M16_MS",
                    },
                ).status_code
                == 200
            )

            def m16_1() -> str:
                evs = {e["uid"]: e for e in c16.get("/api/events").json()}
                ev = evs["ms-dinner-01@slotmend.local"]
                orig_loc = ms16.events["ms-evt-1"]["location"]["displayName"]
                assert (
                    c16.patch(
                        f"/api/events/{ev['id']}",
                        json={
                            "location": "Quán Tạm Outlook 16",
                            "notes": "Nháp riêng không duyệt",
                            "expected_version": ev["version"],
                        },
                    ).status_code
                    == 200
                )
                pushed = c16.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "eyJ.M16_MS",
                    },
                ).json()
                assert pushed["status"] == "APPLIED"
                assert "<b>tài liệu</b>" in ms16.events["ms-evt-1"]["body"]["content"]
                rb = c16.post(
                    "/api/integrations/push/rollback",
                    json={
                        "push_id": pushed["push_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "eyJ.M16_MS",
                    },
                ).json()
                assert rb["status"] == "APPLIED"
                assert ms16.events["ms-evt-1"]["location"]["displayName"] == orig_loc
                assert "<b>tài liệu</b>" in ms16.events["ms-evt-1"]["body"]["content"]
                return "outlook_selective_rollback_preserves_html_body"

            def m16_2() -> str:
                evs = {e["uid"]: e for e in c16.get("/api/events").json()}
                ev = evs["cd16-rb-1@slotmend.local"]
                assert (
                    c16.patch(
                        f"/api/events/{ev['id']}",
                        json={
                            "location": "Phòng Tạm CalDAV 16",
                            "notes": "Ghi chú nháp CalDAV không duyệt",
                            "expected_version": ev["version"],
                        },
                    ).status_code
                    == 200
                )
                pushed = c16.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                    },
                ).json()
                assert pushed["status"] == "APPLIED"
                rb = c16.post(
                    "/api/integrations/push/rollback",
                    json={
                        "push_id": pushed["push_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                    },
                ).json()
                assert rb["status"] == "APPLIED"
                assert cd16.resources is not None
                raw_ics = cd16.resources["/cal/evt-rb.ics"]["ics"]
                assert "Phòng 201 Gốc" in raw_ics
                assert "Biên bản CalDAV gốc không được ghi đè" in raw_ics
                assert "lead16@example.test" in raw_ics
                assert "an16@example.test" in raw_ics
                assert "CATEGORIES:TEAM,SYNC16" in raw_ics
                assert "X-SLOTMEND-ROOM-CODE:R-160" in raw_ics
                return "caldav_selective_rollback_preserves_extra_props_and_desc"

            def m16_3() -> str:
                evs = {e["uid"]: e for e in c16.get("/api/events").json()}
                ev = evs["g-evt-1@slotmend.local"]
                orig_loc = g16.events["g-1"]["location"]
                assert (
                    c16.patch(
                        f"/api/events/{ev['id']}",
                        json={
                            "location": "Quán Tạm Google 16",
                            "notes": "Ghi chú nháp Google không duyệt",
                            "expected_version": ev["version"],
                        },
                    ).status_code
                    == 200
                )
                pushed = c16.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "ya29.M16_G",
                    },
                ).json()
                assert pushed["status"] == "APPLIED"
                assert g16.events["g-1"]["description"] == "Ghi chú gốc"
                rb = c16.post(
                    "/api/integrations/push/rollback",
                    json={
                        "push_id": pushed["push_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "ya29.M16_G",
                    },
                ).json()
                assert rb["status"] == "APPLIED"
                assert g16.events["g-1"]["location"] == orig_loc
                assert g16.events["g-1"]["description"] == "Ghi chú gốc"
                return "google_selective_rollback_reverts_only_pushed_fields"

            def m16_4() -> str:
                evs = {e["uid"]: e for e in c16.get("/api/events").json()}
                ev_ms = evs["ms-dinner-01@slotmend.local"]
                ev_cd = evs["cd16-rb-1@slotmend.local"]
                orig_ms_loc = ms16.events["ms-evt-1"]["location"]["displayName"]
                assert (
                    c16.patch(
                        f"/api/events/{ev_ms['id']}",
                        json={"location": "Quán Batch16 MS", "expected_version": ev_ms["version"]},
                    ).status_code
                    == 200
                )
                assert (
                    c16.patch(
                        f"/api/events/{ev_cd['id']}",
                        json={"location": "Phòng Batch16 CD", "expected_version": ev_cd["version"]},
                    ).status_code
                    == 200
                )
                bp = c16.post(
                    "/api/integrations/queue/reconcile-push",
                    json={
                        "items": [
                            {
                                "event_id": ev_ms["id"],
                                "allow_safe_merge": True,
                                "approved_fields": ["location"],
                            },
                            {
                                "event_id": ev_cd["id"],
                                "allow_safe_merge": True,
                                "approved_fields": ["location"],
                            },
                        ],
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "eyJ.M16_MS",
                    },
                ).json()
                assert bp["pushed_count"] == 2 and bp["batch_id"]
                brb = c16.post(
                    "/api/integrations/queue/rollback",
                    json={
                        "batch_id": bp["batch_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "eyJ.M16_MS",
                    },
                ).json()
                assert brb["rolled_back_count"] == 2
                assert ms16.events["ms-evt-1"]["location"]["displayName"] == orig_ms_loc
                assert "<b>tài liệu</b>" in ms16.events["ms-evt-1"]["body"]["content"]
                assert cd16.resources is not None
                raw_ics = cd16.resources["/cal/evt-rb.ics"]["ics"]
                assert "Phòng 201 Gốc" in raw_ics
                assert "lead16@example.test" in raw_ics and "X-SLOTMEND-ROOM-CODE:R-160" in raw_ics
                return "multi_provider_batch_rollback_preserves_outlook_html_and_caldav_props"

            def m16_5() -> str:
                evs = {e["uid"]: e for e in c16.get("/api/events").json()}
                ev = evs["g-evt-1@slotmend.local"]
                assert (
                    c16.patch(
                        f"/api/events/{ev['id']}",
                        json={"location": "Quán Trước Drift 16", "expected_version": ev["version"]},
                    ).status_code
                    == 200
                )
                pushed = c16.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "ya29.M16_G",
                    },
                ).json()
                assert pushed["status"] == "APPLIED"
                # Concurrent remote edit bumps ETag before rollback
                g16.events["g-1"]["location"] = "Quán Server Mới Nhất"
                g16.events["g-1"]["etag"] = '"g-etag-concurrent-rb16"'
                rb = c16.post(
                    "/api/integrations/push/rollback",
                    json={
                        "push_id": pushed["push_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "ya29.M16_G",
                    },
                ).json()
                assert rb["status"] == "CONFLICT_STOPPED"
                assert g16.events["g-1"]["location"] == "Quán Server Mới Nhất"
                aud = [
                    a
                    for a in c16.get("/api/integrations/push/audit").json()
                    if a["push_id"] == pushed["push_id"]
                ]
                assert len(aud) == 1 and aud[0]["rolled_back"] is False
                return "rollback_412_conflict_stops_safely_preserves_server_and_audit_flag"

            def m16_6() -> str:
                # Verify CalDAV existing VALARM (-PT45M) survived selective location push + rollback untouched!
                assert cd16.resources is not None
                raw_ics = cd16.resources["/cal/evt-rb.ics"]["ics"]
                assert "BEGIN:VALARM" in raw_ics
                assert "-PT45M" in raw_ics
                assert "Nhắc gốc CalDAV 45p" in raw_ics
                return "caldav_existing_valarm_preserved_across_selective_push_and_rollback"

            for name, fn in [
                ("outlook_selective_push_rollback_preserves_html_body", m16_1),
                ("caldav_selective_push_rollback_preserves_extra_props_and_desc", m16_2),
                ("google_selective_push_rollback_partial_patch", m16_3),
                ("multi_provider_batch_queue_rollback_preserves_html_and_caldav_props", m16_4),
                ("rollback_412_conflict_stops_safely_preserves_audit_flag", m16_5),
                ("caldav_existing_valarm_preserved_when_reminders_unapproved", m16_6),
            ]:
                out.append(_run_check(name, fn))
    finally:
        cd16_srv.shutdown()
        cd16_srv.server_close()
        g16_srv.shutdown()
        g16_srv.server_close()
        ms16_srv.shutdown()
        ms16_srv.server_close()
    return out


def _run_group17_checks(tmp_root: Path) -> list[CheckResult]:
    """Group 17 (#110): Safe re-pull ETag fast-forward guard across Google, CalDAV & Outlook:
    unpushed local edits keep original base_etag/base_snapshot so 412 & 3-way reconcile NEVER
    silently overwrite concurrent server changes; clean synced events fast-forward smoothly on re-pull."""
    out: list[CheckResult] = []
    cd17 = _CalDavState()
    cd17.resources = {
        "/cal/evt-17.ics": {
            "etag": '"cd17-v1"',
            "ics": (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV17//EN\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:cd17-evt-1@slotmend.local\r\n"
                "SUMMARY:Họp Pull Guard CalDAV\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T153000\r\n"
                "LOCATION:Phòng Cũ 17\r\n"
                "ORGANIZER;CN=Lead:mailto:lead17@example.test\r\n"
                "ATTENDEE;CN=An:mailto:an17@example.test\r\n"
                "X-PULL17:OK\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            ),
        },
    }
    cd17_srv, cd17_url = _start_mock_caldav(cd17)
    g17 = _GoogleState()
    g17.events["g-clean"] = {
        "id": "g-clean",
        "iCalUID": "g17-clean@slotmend.local",
        "etag": '"g17-clean-v1"',
        "summary": "Họp Đồng Bộ Sạch 17",
        "location": "Phòng Clean V1",
        "description": "Gốc",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-19T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-19T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    g17_srv, g17_url = _start_mock_google(g17)
    ms17 = _MsGraphState()
    ms17_srv, ms17_url = _start_mock_msgraph(ms17)
    shared17: dict[str, str] = {}
    try:
        app17 = create_app(db_path=tmp_root / "g17.db")
        with TestClient(app17) as c17:
            assert c17.post("/api/integrations/pull", json={"provider": "caldav", "endpoint_url": cd17_url}).status_code == 200
            assert (
                c17.post(
                    "/api/integrations/pull",
                    json={"provider": "google_calendar", "endpoint_url": g17_url, "bearer_token": "ya29.M17_G"},
                ).status_code
                == 200
            )
            assert (
                c17.post(
                    "/api/integrations/pull",
                    json={"provider": "microsoft_graph", "endpoint_url": ms17_url, "bearer_token": "eyJ.M17_MS"},
                ).status_code
                == 200
            )

            def m17_1() -> str:
                evs = {e["uid"]: e for e in c17.get("/api/events").json()}
                ev = evs["g-evt-1@slotmend.local"]
                assert (
                    c17.patch(
                        f"/api/events/{ev['id']}",
                        json={"location": "Quán Local Chưa Đẩy G17", "expected_version": ev["version"]},
                    ).status_code
                    == 200
                )
                # Concurrent server edit on SAME field + ETag bump
                g17.events["g-1"]["location"] = "Quán Server Đổi G17"
                g17.events["g-1"]["etag"] = '"g17-etag-v2"'
                # User triggers re-pull -> MUST NOT overwrite local edit NOR fast-forward ETag to v2!
                repull = c17.post(
                    "/api/integrations/pull",
                    json={"provider": "google_calendar", "endpoint_url": g17_url, "bearer_token": "ya29.M17_G"},
                ).json()
                shared17["g_repull_msg"] = str(repull.get("message", ""))
                ev_after = next(e for e in c17.get("/api/events").json() if e["uid"] == "g-evt-1@slotmend.local")
                assert ev_after["location"] == "Quán Local Chưa Đẩy G17"
                # Subsequent push MUST hit 412 CONFLICT_STOPPED (never silently clobber server v2!)
                p_res = c17.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "ya29.M17_G",
                    },
                ).json()
                assert p_res["status"] == "CONFLICT_STOPPED"
                assert g17.events["g-1"]["location"] == "Quán Server Đổi G17"
                rec_prev = c17.post(
                    "/api/integrations/push/reconcile",
                    json={"event_id": ev["id"], "resolution": "preview", "bearer_token": "ya29.M17_G"},
                ).json()
                assert rec_prev["status"] == "CONFLICT_STOPPED"
                return "google_repull_keeps_base_etag_and_412_conflict_guard"

            def m17_2() -> str:
                evs = {e["uid"]: e for e in c17.get("/api/events").json()}
                ev = evs["cd17-evt-1@slotmend.local"]
                assert (
                    c17.patch(
                        f"/api/events/{ev['id']}",
                        json={"location": "Phòng Local 17", "expected_version": ev["version"]},
                    ).status_code
                    == 200
                )
                assert cd17.resources is not None
                cd17.resources["/cal/evt-17.ics"]["ics"] = cd17.resources["/cal/evt-17.ics"]["ics"].replace(
                    "Họp Pull Guard CalDAV", "Họp Pull Guard CalDAV (Server)"
                )
                cd17.resources["/cal/evt-17.ics"]["etag"] = '"cd17-v2"'
                assert c17.post("/api/integrations/pull", json={"provider": "caldav", "endpoint_url": cd17_url}).status_code == 200
                p412 = c17.post(
                    "/api/integrations/push",
                    json={"event_id": ev["id"], "allow_write": True, "confirm_push": True, "approved_fields": ["location"]},
                ).json()
                assert p412["status"] == "CONFLICT_STOPPED"
                prev = c17.post(
                    "/api/integrations/push/reconcile",
                    json={"event_id": ev["id"], "resolution": "preview", "approved_fields": ["location"]},
                ).json()
                assert prev["status"] == "SAFE_MERGE_AVAILABLE"
                merged = c17.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": ev["id"],
                        "resolution": "merge_and_push",
                        "allow_write": True,
                        "confirm_merge": True,
                        "expected_live_etag": prev["live_remote_etag"],
                        "approved_fields": ["location"],
                    },
                ).json()
                assert merged["status"] == "MERGED_AND_PUSHED"
                raw = cd17.resources["/cal/evt-17.ics"]["ics"]
                assert "Phòng Local 17" in raw and "Họp Pull Guard CalDAV (Server)" in raw
                assert "lead17@example.test" in raw and "X-PULL17:OK" in raw
                return "caldav_repull_keeps_3way_safe_merge_and_extra_props"

            def m17_3() -> str:
                evs = {e["uid"]: e for e in c17.get("/api/events").json()}
                ev = evs["ms-dinner-01@slotmend.local"]
                assert (
                    c17.patch(
                        f"/api/events/{ev['id']}",
                        json={"location": "Quán Local MS17", "expected_version": ev["version"]},
                    ).status_code
                    == 200
                )
                ms17.events["ms-evt-1"]["location"] = {"displayName": "Quán Server MS17"}
                ms17.events["ms-evt-1"]["@odata.etag"] = 'W/"ms17-v2"'
                assert (
                    c17.post(
                        "/api/integrations/pull",
                        json={"provider": "microsoft_graph", "endpoint_url": ms17_url, "bearer_token": "eyJ.M17_MS"},
                    ).status_code
                    == 200
                )
                p_res = c17.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "eyJ.M17_MS",
                    },
                ).json()
                assert p_res["status"] == "CONFLICT_STOPPED"
                assert ms17.events["ms-evt-1"]["location"]["displayName"] == "Quán Server MS17"
                assert "<b>tài liệu</b>" in ms17.events["ms-evt-1"]["body"]["content"]
                return "outlook_repull_keeps_412_conflict_guard_and_html"

            def m17_4() -> str:
                # Re-pull when remote ETag is UNCHANGED preserves unpushed local edit and still allows clean push
                evs = {e["uid"]: e for e in c17.get("/api/events").json()}
                ev = evs["g17-clean@slotmend.local"]
                assert (
                    c17.patch(
                        f"/api/events/{ev['id']}",
                        json={"location": "Phòng Local Same ETag", "expected_version": ev["version"]},
                    ).status_code
                    == 200
                )
                assert (
                    c17.post(
                        "/api/integrations/pull",
                        json={"provider": "google_calendar", "endpoint_url": g17_url, "bearer_token": "ya29.M17_G"},
                    ).status_code
                    == 200
                )
                ev_after = next(e for e in c17.get("/api/events").json() if e["uid"] == "g17-clean@slotmend.local")
                assert ev_after["location"] == "Phòng Local Same ETag"
                ok = c17.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "ya29.M17_G",
                    },
                ).json()
                assert ok["status"] == "APPLIED"
                assert g17.events["g-clean"]["location"] == "Phòng Local Same ETag"
                return "repull_same_etag_preserves_local_edit_and_allows_clean_push"

            def m17_5() -> str:
                # Now g17-clean is cleanly synced (0 unpushed local edits, version > 1).
                # Server updates location -> re-pull MUST fast-forward local event smoothly with 0 spurious outbound diff!
                g17.events["g-clean"]["location"] = "Phòng Server V3 Sau Sync"
                g17.events["g-clean"]["etag"] = '"g17-clean-v3"'
                assert (
                    c17.post(
                        "/api/integrations/pull",
                        json={"provider": "google_calendar", "endpoint_url": g17_url, "bearer_token": "ya29.M17_G"},
                    ).status_code
                    == 200
                )
                ev_after = next(e for e in c17.get("/api/events").json() if e["uid"] == "g17-clean@slotmend.local")
                assert ev_after["location"] == "Phòng Server V3 Sau Sync"
                prev = c17.post(
                    "/api/integrations/push/preview",
                    json={"event_id": ev_after["id"]},
                ).json()
                assert prev["changed_fields"] == []
                return "repull_clean_synced_event_fast_forwards_smoothly_0_spurious_diff"

            def m17_6() -> str:
                msg = shared17.get("g_repull_msg", "")
                assert "giữ nguyên" in msg.lower() or "chưa đẩy" in msg.lower(), msg
                return "repull_message_reports_protected_unpushed_local_edits"

            for name, fn in [
                ("google_repull_unpushed_edit_preserves_412_guard", m17_1),
                ("caldav_repull_unpushed_edit_preserves_3way_safe_merge", m17_2),
                ("outlook_repull_unpushed_edit_preserves_412_guard", m17_3),
                ("repull_same_etag_preserves_local_edit_clean_push", m17_4),
                ("repull_clean_synced_event_fast_forwards_remote_update", m17_5),
                ("repull_message_reports_protected_local_edits", m17_6),
            ]:
                out.append(_run_check(name, fn))
    finally:
        cd17_srv.shutdown()
        cd17_srv.server_close()
        g17_srv.shutdown()
        g17_srv.server_close()
        ms17_srv.shutdown()
        ms17_srv.server_close()
    return out


def _run_group18_checks(tmp_root: Path) -> list[CheckResult]:
    """Group 18 (#114): Legacy /api/integrations/caldav/pull & /caldav/push parity (remote_snapshot,
    safe re-pull ETag guard, clean fast-forward, audit + rollback), CalDAV approved multi-tier VALARM push
    preserving ORGANIZER/ATTENDEE, and Google/Outlook HTTP 500 transient error zero-phantom-audit guard."""
    out: list[CheckResult] = []
    cd18 = _CalDavState()
    cd18.resources = {
        "/cal/evt-18.ics": {
            "etag": '"cd18-v1"',
            "ics": (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV18//EN\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:cd18-evt-1@slotmend.local\r\n"
                "SUMMARY:Họp Legacy Parity 18\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T153000\r\n"
                "LOCATION:Phòng 180 Gốc\r\n"
                "DESCRIPTION:Biên bản CalDAV 18\r\n"
                "ORGANIZER;CN=Lead:mailto:lead18@example.test\r\n"
                "ATTENDEE;CN=An:mailto:an18@example.test\r\n"
                "X-PARITY18:YES\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            ),
        },
        "/cal/evt-18-rem.ics": {
            "etag": '"cd18-rem-v1"',
            "ics": (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV18//EN\r\n"
                "BEGIN:VEVENT\r\n"
                "UID:cd18-rem-1@slotmend.local\r\n"
                "SUMMARY:Họp Nhắc Đa Tầng 18\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261219T100000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261219T110000\r\n"
                "LOCATION:Phòng 181\r\n"
                "DESCRIPTION:Mô tả gốc nhắc việc 18\r\n"
                "ORGANIZER;CN=Lead:mailto:rem18@example.test\r\n"
                "ATTENDEE;CN=Mai:mailto:mai18@example.test\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            ),
        },
    }
    cd18_srv, cd18_url = _start_mock_caldav(cd18)
    g18 = _GoogleState()
    g18_srv, g18_url = _start_mock_google(g18)
    ms18 = _MsGraphState()
    ms18_srv, ms18_url = _start_mock_msgraph(ms18)
    try:
        app18 = create_app(db_path=tmp_root / "g18.db")
        with TestClient(app18) as c18:
            assert (
                c18.post("/api/integrations/caldav/pull", json={"calendar_url": cd18_url}).status_code == 200
            )
            assert (
                c18.post(
                    "/api/integrations/pull",
                    json={"provider": "google_calendar", "endpoint_url": g18_url, "bearer_token": "ya29.M18_G"},
                ).status_code
                == 200
            )
            assert (
                c18.post(
                    "/api/integrations/pull",
                    json={"provider": "microsoft_graph", "endpoint_url": ms18_url, "bearer_token": "eyJ.M18_MS"},
                ).status_code
                == 200
            )

            def m18_1() -> str:
                evs = {e["uid"]: e for e in c18.get("/api/events").json()}
                ev = evs["cd18-evt-1@slotmend.local"]
                assert (
                    c18.patch(
                        f"/api/events/{ev['id']}",
                        json={"location": "Phòng 180 Đã Sửa", "expected_version": ev["version"]},
                    ).status_code
                    == 200
                )
                prev = c18.post("/api/integrations/push/preview", json={"event_id": ev["id"]}).json()
                fields = [d["field"] for d in prev["changed_fields"]]
                assert fields == ["location"], f"expected ['location'], got {fields}"
                return "legacy_caldav_pull_populates_remote_snapshot_exact_diff"

            def m18_2() -> str:
                evs = {e["uid"]: e for e in c18.get("/api/events").json()}
                ev = evs["cd18-evt-1@slotmend.local"]
                assert cd18.resources is not None
                cd18.resources["/cal/evt-18.ics"]["ics"] = cd18.resources["/cal/evt-18.ics"]["ics"].replace(
                    "Phòng 180 Gốc", "Phòng 180 Server Đổi"
                )
                cd18.resources["/cal/evt-18.ics"]["etag"] = '"cd18-v2"'
                rp = c18.post("/api/integrations/caldav/pull", json={"calendar_url": cd18_url}).json()
                assert "giữ nguyên" in rp["message"].lower() or "chưa đẩy" in rp["message"].lower(), rp
                p412 = c18.post(
                    "/api/integrations/caldav/push",
                    json={"event_id": ev["id"], "allow_write": True},
                ).json()
                assert p412["status"] == "CONFLICT_STOPPED"
                assert "Phòng 180 Server Đổi" in cd18.resources["/cal/evt-18.ics"]["ics"]
                return "legacy_caldav_pull_preserves_unpushed_edit_and_412_guard"

            def m18_3() -> str:
                evs = {e["uid"]: e for e in c18.get("/api/events").json()}
                ev = evs["cd18-evt-1@slotmend.local"]
                # Reset remote to match base ETag v1 so legacy caldav/push succeeds and logs audit + snapshot
                assert cd18.resources is not None
                cd18.resources["/cal/evt-18.ics"]["ics"] = cd18.resources["/cal/evt-18.ics"]["ics"].replace(
                    "Phòng 180 Server Đổi", "Phòng 180 Gốc"
                )
                cd18.resources["/cal/evt-18.ics"]["etag"] = '"cd18-v1"'
                aud_before = len(c18.get("/api/integrations/push/audit").json())
                pushed = c18.post(
                    "/api/integrations/caldav/push",
                    json={"event_id": ev["id"], "allow_write": True},
                ).json()
                assert pushed["status"] == "APPLIED"
                aud_after = c18.get("/api/integrations/push/audit").json()
                assert len(aud_after) == aud_before + 1
                pid = aud_after[0]["push_id"]
                prev_clean = c18.post("/api/integrations/push/preview", json={"event_id": ev["id"]}).json()
                assert prev_clean["changed_fields"] == []
                rb = c18.post(
                    "/api/integrations/push/rollback",
                    json={"push_id": pid, "allow_write": True, "confirm_rollback": True},
                ).json()
                assert rb["status"] == "APPLIED"
                raw = cd18.resources["/cal/evt-18.ics"]["ics"]
                assert "Phòng 180 Gốc" in raw and "lead18@example.test" in raw and "X-PARITY18:YES" in raw
                return "legacy_caldav_push_updates_snapshot_and_records_rollback_audit"

            def m18_4() -> str:
                # After clean rollback (0 unpushed local diff, version > 1), server updates location -> legacy pull fast-forwards!
                assert cd18.resources is not None
                cd18.resources["/cal/evt-18.ics"]["ics"] = cd18.resources["/cal/evt-18.ics"]["ics"].replace(
                    "Phòng 180 Gốc", "Phòng 180 Server V3"
                )
                cd18.resources["/cal/evt-18.ics"]["etag"] = '"cd18-v3"'
                assert c18.post("/api/integrations/caldav/pull", json={"calendar_url": cd18_url}).status_code == 200
                ev_after = next(e for e in c18.get("/api/events").json() if e["uid"] == "cd18-evt-1@slotmend.local")
                assert ev_after["location"] == "Phòng 180 Server V3"
                prev = c18.post("/api/integrations/push/preview", json={"event_id": ev_after["id"]}).json()
                assert prev["changed_fields"] == []
                return "legacy_caldav_pull_clean_synced_fast_forwards_smoothly"

            def m18_5() -> str:
                # Push approved multi-tier relative reminders (30m + 1440m) to CalDAV preserving ORGANIZER/ATTENDEE/DESCRIPTION
                prop = c18.post(
                    "/api/proposals/analyze",
                    json={
                        "chat_text": "Nam: Họp Nhắc Đa Tầng 18 giữ 10h, nhớ nhắc trước 1 ngày và 30 phút nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                ).json()
                assert prop["outcome"] == "PROPOSE_UPDATE"
                ap = c18.post("/api/proposals/apply", json={"proposal_id": prop["proposal_id"]}).json()
                assert ap["status"] == "APPLIED"
                # Also edit notes locally (UNAPPROVED!) and push ONLY relative_reminder_minutes + location
                ev_now = ap["event"]
                assert (
                    c18.patch(
                        f"/api/events/{ev_now['id']}",
                        json={
                            "location": "Phòng 181 Nhắc",
                            "notes": "Nháp nhắc việc CHƯA duyệt",
                            "expected_version": ev_now["version"],
                        },
                    ).status_code
                    == 200
                )
                pushed = c18.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ev_now["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location", "relative_reminder_minutes"],
                    },
                ).json()
                assert pushed["status"] == "APPLIED"
                assert cd18.resources is not None
                raw = cd18.resources["/cal/evt-18-rem.ics"]["ics"]
                assert "-PT30M" in raw and ("-P1D" in raw or "-PT1440M" in raw)
                assert "rem18@example.test" in raw and "mai18@example.test" in raw
                assert "Mô tả gốc nhắc việc 18" in raw and "Nháp nhắc việc CHƯA duyệt" not in raw
                return "caldav_approved_multitier_valarm_push_preserves_organizer_and_desc"

            def m18_6() -> str:
                evs = {e["uid"]: e for e in c18.get("/api/events").json()}
                eg = evs["g-evt-1@slotmend.local"]
                em = evs["ms-dinner-01@slotmend.local"]
                c18.patch(
                    f"/api/events/{eg['id']}",
                    json={"location": "Quán 500 Google", "expected_version": eg["version"]},
                )
                c18.patch(
                    f"/api/events/{em['id']}",
                    json={"location": "Quán 500 Outlook", "expected_version": em["version"]},
                )
                aud_b = len(c18.get("/api/integrations/push/audit").json())
                g18.force_next_patch_status = 500
                rg = c18.post(
                    "/api/integrations/push",
                    json={
                        "event_id": eg["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "ya29.M18_G",
                    },
                ).json()
                ms18.force_next_patch_status = 500
                rm = c18.post(
                    "/api/integrations/push",
                    json={
                        "event_id": em["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "eyJ.M18_MS",
                    },
                ).json()
                assert rg["status"] == "REJECTED" and "500" in rg["message"]
                assert rm["status"] == "REJECTED" and "500" in rm["message"]
                assert len(c18.get("/api/integrations/push/audit").json()) == aud_b
                return "google_and_outlook_http_500_rejected_0_phantom_audit"

            for name, fn in [
                ("legacy_caldav_pull_populates_remote_snapshot_exact_diff", m18_1),
                ("legacy_caldav_pull_preserves_unpushed_edit_and_412_guard", m18_2),
                ("legacy_caldav_push_updates_snapshot_and_records_rollback_audit", m18_3),
                ("legacy_caldav_pull_clean_synced_fast_forwards_smoothly", m18_4),
                ("caldav_approved_multitier_valarm_push_preserves_organizer_and_desc", m18_5),
                ("google_and_outlook_http_500_rejected_0_phantom_audit", m18_6),
            ]:
                out.append(_run_check(name, fn))
    finally:
        cd18_srv.shutdown()
        cd18_srv.server_close()
        g18_srv.shutdown()
        g18_srv.server_close()
        ms18_srv.shutdown()
        ms18_srv.server_close()
    return out


def _run_group19_checks(tmp_root: Path) -> list[CheckResult]:
    """Group 19 (#118): 3-provider relative reminder sync (pull, diff preview,
    selective-field push preserving HTML/ORGANIZER, 3-way merge/conflict & 1-click rollback)."""
    out: list[CheckResult] = []
    g19 = _GoogleState()
    g19.events["g-1"]["reminders"] = {
        "useDefault": False,
        "overrides": [{"method": "popup", "minutes": 15}],
    }
    g19.events["g-2"] = {
        "id": "g-2",
        "iCalUID": "g-rem-merge@slotmend.local",
        "etag": '"g-etag-rem2-1"',
        "summary": "Họp đồng bộ nhắc việc",
        "location": "Phòng 301",
        "description": "Ghi chú Google M19",
        "status": "confirmed",
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 20}]},
        "start": {"dateTime": "2026-12-19T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
        "end": {"dateTime": "2026-12-19T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
    }
    ms19 = _MsGraphState()
    ms19.events["ms-evt-1"]["isReminderOn"] = True
    ms19.events["ms-evt-1"]["reminderMinutesBeforeStart"] = 15
    ms19.events["ms-tokyo-1"]["isReminderOn"] = True
    ms19.events["ms-tokyo-1"]["reminderMinutesBeforeStart"] = 30

    cd19 = _CalDavState()
    cd19.etag = '"cd19-rem-1"'
    cd19.ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//MockCalDAV19//EN\r\n"
        "BEGIN:VEVENT\r\nUID:cd19-rem@slotmend.local\r\nSUMMARY:Ăn tối nhóm CalDAV M19\r\n"
        "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000\r\n"
        "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T210000\r\n"
        "LOCATION:Quán Cũ M19\r\nDESCRIPTION:Biên bản CalDAV M19\r\n"
        "ORGANIZER;CN=Lead:mailto:lead@slotmend.local\r\n"
        "ATTENDEE;CN=Lan:mailto:lan@slotmend.local\r\n"
        "BEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:Nhắc trước 15 phút\r\n"
        "TRIGGER:-PT15M\r\nEND:VALARM\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    )

    g19_srv, g19_url = _start_mock_google(g19)
    ms19_srv, ms19_url = _start_mock_msgraph(ms19)
    cd19_srv, cd19_url = _start_mock_caldav(cd19)
    db19 = tmp_root / "group19.db"

    try:
        app19 = create_app(db_path=db19)
        with TestClient(app19) as c19:
            assert (
                c19.post(
                    "/api/integrations/pull",
                    json={"provider": "google_calendar", "endpoint_url": g19_url, "bearer_token": "ya29.M19_G"},
                ).status_code
                == 200
            )
            assert (
                c19.post(
                    "/api/integrations/pull",
                    json={"provider": "microsoft_graph", "endpoint_url": ms19_url, "bearer_token": "eyJ.M19_MS"},
                ).status_code
                == 200
            )
            assert (
                c19.post(
                    "/api/integrations/pull",
                    json={"provider": "caldav", "endpoint_url": cd19_url},
                ).status_code
                == 200
            )

            def m19_1() -> str:
                evs = {e["uid"]: e for e in c19.get("/api/events").json()}
                eg = evs["g-evt-1@slotmend.local"]
                assert eg["relative_reminder_minutes"] == 15
                prop = c19.post(
                    "/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Ăn tối nhóm Google giữ nguyên giờ, nhớ nhắc trước 45 phút và 1 ngày nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                ).json()
                assert prop["outcome"] == "PROPOSE_UPDATE" and prop["target_event_id"] == eg["id"]
                ap = c19.post(
                    "/api/proposals/apply",
                    json={
                        "proposal_id": prop["proposal_id"],
                        "approved_fields": ["relative_reminder_minutes", "extra_relative_reminders_csv"],
                    },
                ).json()
                assert ap["status"] == "APPLIED"
                prev = c19.post("/api/integrations/push/preview", json={"event_id": eg["id"]}).json()
                diff_fields = {d["field"] for d in prev["changed_fields"]}
                assert "relative_reminder_minutes" in diff_fields and "extra_relative_reminders_csv" in diff_fields

                # Also edit notes locally but do NOT approve notes -> Google description must stay untouched!
                eg_now = next(e for e in c19.get("/api/events").json() if e["id"] == eg["id"])
                c19.patch(
                    f"/api/events/{eg['id']}",
                    json={"notes": "Ghi chú riêng chưa duyệt", "expected_version": eg_now["version"]},
                )
                pushed = c19.post(
                    "/api/integrations/push",
                    json={
                        "event_id": eg["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["relative_reminder_minutes", "extra_relative_reminders_csv"],
                        "bearer_token": "ya29.M19_G",
                    },
                ).json()
                assert pushed["status"] == "APPLIED" and pushed["push_id"]
                ov_mins = sorted(o["minutes"] for o in g19.events["g-1"]["reminders"]["overrides"])
                assert g19.events["g-1"]["reminders"]["useDefault"] is False and ov_mins == [45, 1440]
                assert g19.events["g-1"]["description"] == "Ghi chú gốc"

                rb = c19.post(
                    "/api/integrations/push/rollback",
                    json={
                        "push_id": pushed["push_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "ya29.M19_G",
                    },
                ).json()
                assert rb["status"] == "APPLIED"
                ov_after = [o["minutes"] for o in g19.events["g-1"]["reminders"]["overrides"]]
                assert ov_after == [15]
                eg_rb = next(e for e in c19.get("/api/events").json() if e["id"] == eg["id"])
                assert eg_rb["relative_reminder_minutes"] == 15 and eg_rb["extra_relative_reminders"] == []
                return "google_multitier_reminders_pull_push_preserve_desc_and_rollback=ok"

            def m19_2() -> str:
                evs = {e["uid"]: e for e in c19.get("/api/events").json()}
                em = evs["ms-dinner-01@slotmend.local"]
                assert em["relative_reminder_minutes"] == 15
                c19.patch(
                    f"/api/events/{em['id']}",
                    json={
                        "relative_reminder_minutes": 60,
                        "notes": "Ghi chú phẳng không duyệt",
                        "expected_version": em["version"],
                    },
                )
                prev = c19.post("/api/integrations/push/preview", json={"event_id": em["id"]}).json()
                assert any(
                    d["field"] == "relative_reminder_minutes" and d["remote_before"] == 15 and d["local_after"] == 60
                    for d in prev["changed_fields"]
                )
                pushed = c19.post(
                    "/api/integrations/push",
                    json={
                        "event_id": em["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["relative_reminder_minutes"],
                        "bearer_token": "eyJ.M19_MS",
                    },
                ).json()
                assert pushed["status"] == "APPLIED" and pushed["push_id"]
                assert ms19.events["ms-evt-1"]["isReminderOn"] is True
                assert ms19.events["ms-evt-1"]["reminderMinutesBeforeStart"] == 60
                assert "<b>tài liệu</b>" in ms19.events["ms-evt-1"]["body"]["content"]

                rb = c19.post(
                    "/api/integrations/push/rollback",
                    json={
                        "push_id": pushed["push_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                        "bearer_token": "eyJ.M19_MS",
                    },
                ).json()
                assert rb["status"] == "APPLIED"
                assert ms19.events["ms-evt-1"]["reminderMinutesBeforeStart"] == 15
                assert "<b>tài liệu</b>" in ms19.events["ms-evt-1"]["body"]["content"]
                return "outlook_reminder_selective_push_preserves_html_and_rollback=ok"

            def m19_3() -> str:
                evs = {e["uid"]: e for e in c19.get("/api/events").json()}
                et = evs["ms-tokyo-01@slotmend.local"]
                assert et["relative_reminder_minutes"] == 30
                c19.patch(
                    f"/api/events/{et['id']}",
                    json={
                        "location": "Teams Room M19",
                        "relative_reminder_minutes": 90,
                        "expected_version": et["version"],
                    },
                )
                pushed = c19.post(
                    "/api/integrations/push",
                    json={
                        "event_id": et["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["location"],
                        "bearer_token": "eyJ.M19_MS",
                    },
                ).json()
                assert pushed["status"] == "APPLIED"
                assert ms19.events["ms-tokyo-1"]["location"]["displayName"] == "Teams Room M19"
                assert ms19.events["ms-tokyo-1"]["reminderMinutesBeforeStart"] == 30
                return "outlook_unapproved_reminder_preserved_on_location_push=30m"

            def m19_4() -> str:
                evs = {e["uid"]: e for e in c19.get("/api/events").json()}
                eg2 = evs["g-rem-merge@slotmend.local"]
                assert eg2["relative_reminder_minutes"] == 20
                # Disjoint drift: server updates summary, local updates reminder to 45m
                g19.events["g-2"]["summary"] = "Họp đồng bộ nhắc việc (Bản server)"
                g19.events["g-2"]["etag"] = '"g-etag-rem2-drift"'
                c19.patch(
                    f"/api/events/{eg2['id']}",
                    json={"relative_reminder_minutes": 45, "expected_version": eg2["version"]},
                )
                patches_b = g19.patch_count
                prev = c19.post(
                    "/api/integrations/push/reconcile",
                    json={"event_id": eg2["id"], "resolution": "preview", "bearer_token": "ya29.M19_G"},
                ).json()
                assert g19.patch_count == patches_b
                assert prev["status"] == "SAFE_MERGE_AVAILABLE"
                assert "summary" in prev["remote_changed_fields"]
                assert "relative_reminder_minutes" in prev["local_changed_fields"]
                assert prev["conflicting_fields"] == []

                mres = c19.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": eg2["id"],
                        "resolution": "merge_and_push",
                        "allow_write": True,
                        "confirm_merge": True,
                        "expected_live_etag": prev["live_remote_etag"],
                        "bearer_token": "ya29.M19_G",
                    },
                ).json()
                assert mres["status"] == "MERGED_AND_PUSHED"
                assert g19.events["g-2"]["summary"] == "Họp đồng bộ nhắc việc (Bản server)"
                assert [o["minutes"] for o in g19.events["g-2"]["reminders"]["overrides"]] == [45]
                return "google_3way_safe_merge_disjoint_summary_and_reminder=ok"

            def m19_5() -> str:
                evs = {e["uid"]: e for e in c19.get("/api/events").json()}
                eg2 = evs["g-rem-merge@slotmend.local"]
                em1 = evs["ms-dinner-01@slotmend.local"]
                # Same-field reminder conflict on BOTH Google and Outlook -> CONFLICT_STOPPED & 0 writes
                g19.events["g-2"]["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": 10}]}
                g19.events["g-2"]["etag"] = '"g-etag-rem2-conflict"'
                c19.patch(
                    f"/api/events/{eg2['id']}",
                    json={"relative_reminder_minutes": 60, "expected_version": eg2["version"]},
                )
                ms19.events["ms-evt-1"]["reminderMinutesBeforeStart"] = 5
                ms19.events["ms-evt-1"]["@odata.etag"] = 'W/"ms-etag-rem-conflict"'
                c19.patch(
                    f"/api/events/{em1['id']}",
                    json={"relative_reminder_minutes": 45, "expected_version": em1["version"]},
                )
                gp_b, msp_b = g19.patch_count, ms19.patch_count
                rg = c19.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": eg2["id"],
                        "resolution": "merge_and_push",
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "ya29.M19_G",
                    },
                ).json()
                rm = c19.post(
                    "/api/integrations/push/reconcile",
                    json={
                        "event_id": em1["id"],
                        "resolution": "merge_and_push",
                        "allow_write": True,
                        "confirm_merge": True,
                        "bearer_token": "eyJ.M19_MS",
                    },
                ).json()
                assert rg["status"] == "CONFLICT_STOPPED" and "relative_reminder_minutes" in rg["conflicting_fields"]
                assert rm["status"] == "CONFLICT_STOPPED" and "relative_reminder_minutes" in rm["conflicting_fields"]
                assert (g19.patch_count, ms19.patch_count) == (gp_b, msp_b)
                return "same_field_reminder_conflict_stops_safely_google_and_outlook=0_writes"

            def m19_6() -> str:
                evs = {e["uid"]: e for e in c19.get("/api/events").json()}
                ecd = evs["cd19-rem@slotmend.local"]
                assert ecd["relative_reminder_minutes"] == 15
                prop = c19.post(
                    "/api/proposals/analyze",
                    json={
                        "chat_text": "An: Ăn tối nhóm CalDAV M19 giữ 19h, nhớ nhắc trước 30 phút và 1 ngày nha.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                ).json()
                assert prop["outcome"] == "PROPOSE_UPDATE" and prop["target_event_id"] == ecd["id"]
                assert (
                    c19.post(
                        "/api/proposals/apply",
                        json={
                            "proposal_id": prop["proposal_id"],
                            "approved_fields": ["relative_reminder_minutes", "extra_relative_reminders_csv"],
                        },
                    ).json()["status"]
                    == "APPLIED"
                )
                prev = c19.post("/api/integrations/push/preview", json={"event_id": ecd["id"]}).json()
                diff_fields = {d["field"] for d in prev["changed_fields"]}
                assert "relative_reminder_minutes" in diff_fields and "extra_relative_reminders_csv" in diff_fields

                pushed = c19.post(
                    "/api/integrations/push",
                    json={
                        "event_id": ecd["id"],
                        "allow_write": True,
                        "confirm_push": True,
                        "approved_fields": ["relative_reminder_minutes", "extra_relative_reminders_csv"],
                    },
                ).json()
                assert pushed["status"] == "APPLIED" and pushed["push_id"]
                assert cd19.ics.count("BEGIN:VALARM") == 2
                assert "ORGANIZER" in cd19.ics and "ATTENDEE" in cd19.ics and "Biên bản CalDAV M19" in cd19.ics

                rb = c19.post(
                    "/api/integrations/push/rollback",
                    json={
                        "push_id": pushed["push_id"],
                        "allow_write": True,
                        "confirm_rollback": True,
                    },
                ).json()
                assert rb["status"] == "APPLIED"
                assert cd19.ics.count("BEGIN:VALARM") == 1 and "-PT15M" in cd19.ics
                assert "ORGANIZER" in cd19.ics and "ATTENDEE" in cd19.ics and "Biên bản CalDAV M19" in cd19.ics
                return "caldav_chat_multitier_reminder_preview_push_and_rollback=ok"

            for name, fn in [
                ("google_multitier_reminders_pull_diff_selective_push_and_rollback", m19_1),
                ("outlook_reminder_pull_diff_selective_push_preserves_html_and_rollback", m19_2),
                ("outlook_unapproved_reminder_not_overwritten_when_only_location_pushed", m19_3),
                ("google_3way_reconcile_disjoint_reminder_and_summary_safe_merge", m19_4),
                ("google_and_outlook_same_field_reminder_conflict_stops_safely", m19_5),
                ("caldav_chat_multitier_reminder_preview_selective_push_and_rollback", m19_6),
            ]:
                out.append(_run_check(name, fn))
    finally:
        g19_srv.shutdown()
        g19_srv.server_close()
        ms19_srv.shutdown()
        ms19_srv.server_close()
        cd19_srv.shutdown()
        cd19_srv.server_close()
    return out


if __name__ == "__main__":
    summary = run_benchmark()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["passed"] != summary["total"]:
        raise SystemExit(1)
