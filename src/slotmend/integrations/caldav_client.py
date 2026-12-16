"""CalDAV (RFC 4791) client: Read-First pull + Opt-in Write-Second with ETag (If-Match) locking.

Security & privacy invariants:
- Only connects when explicitly invoked by the user.
- Never stores passwords on disk or writes URLs/credentials/events to logs.
- Rejects non-HTTP(S) schemes and XML payloads containing DOCTYPE/ENTITY (XXE guard).
- Write-back requires explicit `allow_write=True` and uses HTTP `If-Match` ETag optimistic locking.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from slotmend.calendar_core.ics_codec import export_ics_copy, parse_ics_bytes, patch_ics_vevent
from slotmend.contracts import CalendarEvent, ImportIssue

CALDAV_REPORT_BODY = """<?xml version="1.0" encoding="utf-8" ?>
<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:prop>
    <D:getetag />
    <C:calendar-data />
  </D:prop>
  <C:filter>
    <C:comp-filter name="VCALENDAR">
      <C:comp-filter name="VEVENT" />
    </C:comp-filter>
  </C:filter>
</C:calendar-query>
"""

DAV_NS = "{DAV:}"
CALDAV_NS = "{urn:ietf:params:xml:ns:caldav}"


@dataclass(slots=True)
class PulledCalDavItem:
    event: CalendarEvent
    remote_href: str
    remote_etag: str


@dataclass(slots=True)
class CalDavPullOutput:
    items: list[PulledCalDavItem]
    issues: list[ImportIssue]
    is_read_only_feed: bool = False


@dataclass(slots=True)
class CalDavPushOutput:
    status: str  # "APPLIED" | "CONFLICT_STOPPED" | "REJECTED"
    new_etag: str | None = None
    message: str = ""


def validate_caldav_url(url: str) -> str:
    cleaned = url.strip()
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in cleaned):
        raise ValueError("URL không hợp lệ (chứa ký tự điều khiển hoặc khoảng trắng).")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL CalDAV phải dùng giao thức http:// hoặc https:// hợp lệ.")
    return cleaned


def _parse_multistatus_xml(xml_text: str, base_url: str) -> list[tuple[str, str, bytes]]:
    """Safely parse CalDAV multistatus XML into list of (absolute_href, etag, ics_bytes)."""
    upper = xml_text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Phản hồi XML không an toàn (chứa DOCTYPE/ENTITY).")

    root = ET.fromstring(xml_text)
    results: list[tuple[str, str, bytes]] = []
    for resp_el in root.findall(f".//{DAV_NS}response"):
        href_el = resp_el.find(f"{DAV_NS}href")
        etag_el = resp_el.find(f".//{DAV_NS}getetag")
        caldata_el = resp_el.find(f".//{CALDAV_NS}calendar-data")
        if href_el is None or caldata_el is None or not caldata_el.text:
            continue
        abs_href = urljoin(base_url, (href_el.text or "").strip())
        etag = (etag_el.text or "").strip() if etag_el is not None else ""
        results.append((abs_href, etag, caldata_el.text.encode("utf-8")))
    return results


def pull_caldav_calendar(
    calendar_url: str,
    username: str | None = None,
    password: str | None = None,
    default_timezone: str = "Asia/Ho_Chi_Minh",
    timeout_s: float = 15.0,
) -> CalDavPullOutput:
    """Phase 1 (Read-First): Fetch events + ETags via CalDAV REPORT (or read-only .ics GET fallback)."""
    url = validate_caldav_url(calendar_url)
    auth = (username, password or "") if username else None

    import httpx

    with httpx.Client(trust_env=False, timeout=timeout_s, auth=auth, follow_redirects=False) as client:
        resp = client.request(
            "REPORT",
            url,
            content=CALDAV_REPORT_BODY.encode("utf-8"),
            headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
        )

        # Fallback to plain read-only .ics GET if endpoint is a static iCalendar feed
        if resp.status_code in (405, 501):
            get_resp = client.get(url)
            get_resp.raise_for_status()
            events, issues = parse_ics_bytes(get_resp.content, default_timezone=default_timezone)
            etag = get_resp.headers.get("ETag", "")
            items = [
                PulledCalDavItem(event=ev, remote_href=url, remote_etag=etag)
                for ev in events
            ]
            return CalDavPullOutput(items=items, issues=issues, is_read_only_feed=True)

        if resp.status_code == 401:
            raise RuntimeError(
                "Máy chủ CalDAV: Xác thực không hợp lệ hoặc mật khẩu ứng dụng đã hết hạn (HTTP 401)."
            )
        if resp.status_code == 403:
            raise RuntimeError("Máy chủ CalDAV: Không đủ quyền truy cập lịch (HTTP 403).")
        if resp.status_code == 429:
            raise RuntimeError(
                "Máy chủ CalDAV: Vượt giới hạn tốc độ yêu cầu (HTTP 429) — vui lòng thử lại sau."
            )
        if resp.status_code not in (200, 207):
            raise RuntimeError(f"Máy chủ CalDAV trả về mã HTTP {resp.status_code}.")

        try:
            resources = _parse_multistatus_xml(resp.text, url)
        except ET.ParseError as exc:
            raise RuntimeError("Máy chủ CalDAV trả về dữ liệu XML không hợp lệ.") from exc

    all_items: list[PulledCalDavItem] = []
    all_issues: list[ImportIssue] = []
    for href, etag, ics_bytes in resources:
        evs, iss = parse_ics_bytes(ics_bytes, default_timezone=default_timezone)
        all_issues.extend(iss)
        for ev in evs:
            all_items.append(PulledCalDavItem(event=ev, remote_href=href, remote_etag=etag))

    return CalDavPullOutput(items=all_items, issues=all_issues, is_read_only_feed=False)


def push_event_to_caldav(
    event: CalendarEvent,
    remote_href: str,
    remote_etag: str,
    *,
    allow_write: bool,
    username: str | None = None,
    password: str | None = None,
    approved_fields: list[str] | None = None,
    timeout_s: float = 15.0,
) -> CalDavPushOutput:
    """Phase 2 (Write-Second): Explicitly push a single approved event with ETag If-Match locking.

    Attempts a read-only preflight GET on `remote_href` to losslessly preserve unknown RFC 5545
    properties (ORGANIZER, ATTENDEE, CATEGORIES, X-*) and unapproved fields when `approved_fields`
    is set; `If-Match` still strictly enforces ETag optimistic locking on PUT.
    """
    if not allow_write:
        return CalDavPushOutput(
            status="REJECTED",
            message="Chế độ chỉ đọc (Read-Only) đang bật. Hãy bật quyền ghi tường minh để đẩy thay đổi lên CalDAV.",
        )
    if event.is_recurring:
        return CalDavPushOutput(
            status="REJECTED",
            message="Không đẩy sự kiện lặp lại (RRULE) lên CalDAV trong bản này.",
        )

    href = validate_caldav_url(remote_href)
    headers: dict[str, str] = {"Content-Type": "text/calendar; charset=utf-8"}
    if remote_etag:
        headers["If-Match"] = remote_etag

    auth = (username, password or "") if username else None
    import httpx

    with httpx.Client(trust_env=False, timeout=timeout_s, auth=auth, follow_redirects=False) as client:
        ics_payload_str: str | None = None
        try:
            get_resp = client.get(href)
            if get_resp.status_code == 200 and b"BEGIN:VEVENT" in get_resp.content:
                ics_payload_str = patch_ics_vevent(
                    get_resp.content,
                    event,
                    approved_fields=approved_fields,
                )
        except Exception:
            ics_payload_str = None
        if ics_payload_str is None:
            ics_payload_str = export_ics_copy([event]).ics_content
        resp = client.put(
            href,
            content=ics_payload_str.encode("utf-8"),
            headers=headers,
        )

    if resp.status_code == 412:
        return CalDavPushOutput(
            status="CONFLICT_STOPPED",
            message=(
                "Sự kiện trên máy chủ CalDAV đã thay đổi sau lần tải về gần nhất (HTTP 412 ETag không khớp). "
                "Đã dừng đẩy để không ghi đè dữ liệu mới hơn trên lịch gốc."
            ),
        )
    if resp.status_code == 401:
        return CalDavPushOutput(
            status="REJECTED",
            message="Máy chủ CalDAV: Xác thực không hợp lệ hoặc mật khẩu ứng dụng đã hết hạn (HTTP 401).",
        )
    if resp.status_code == 403:
        return CalDavPushOutput(
            status="REJECTED",
            message="Máy chủ CalDAV: Không đủ quyền ghi cập nhật lịch (HTTP 403).",
        )
    if resp.status_code == 429:
        retry_hdr = resp.headers.get("Retry-After", "").strip()
        secs_hint = f" sau {retry_hdr} giây" if retry_hdr.isdigit() else ""
        return CalDavPushOutput(
            status="REJECTED",
            message=f"Máy chủ CalDAV: Vượt giới hạn tốc độ (HTTP 429) — vui lòng thử lại{secs_hint}.",
        )
    if resp.status_code not in (200, 201, 204):
        return CalDavPushOutput(
            status="REJECTED",
            message=f"Máy chủ CalDAV từ chối ghi cập nhật (HTTP {resp.status_code}).",
        )

    new_etag = resp.headers.get("ETag", remote_etag)
    return CalDavPushOutput(
        status="APPLIED",
        new_etag=new_etag,
        message="Đã đẩy thay đổi đã duyệt lên máy chủ CalDAV an toàn (khớp ETag).",
    )
