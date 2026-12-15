"""Pluggable real-calendar provider adapters (Read-First, Explicit Write-Second with ETag If-Match).

Supported providers:
- `caldav`: Standard RFC 4791 CalDAV (Nextcloud, Radicale, Baikal, iCloud, Fastmail, etc.)
- `google_calendar`: Google Calendar v3 REST format (requires user-supplied OAuth bearer token; never auto-connects)

Privacy invariants:
- Never connects without explicit user action.
- Never stores tokens/passwords on disk or writes them to logs.
- Write-back requires explicit `allow_write=True` + `confirm_push=True` and uses HTTP `If-Match` ETag locking.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from slotmend.contracts import (
    CalendarEvent,
    EventStatus,
    ImportIssue,
    ImportIssueKind,
    SnapshotValue,
)
from slotmend.integrations.caldav_client import (
    CalDavPushOutput,
    pull_caldav_calendar,
    push_event_to_caldav,
    validate_caldav_url,
)


@dataclass(slots=True)
class PulledRemoteItem:
    event: CalendarEvent
    provider: str
    remote_href: str
    remote_etag: str


@dataclass(slots=True)
class RemotePullOutput:
    items: list[PulledRemoteItem]
    issues: list[ImportIssue]
    is_read_only_feed: bool = False


def _parse_google_item(
    item: dict[str, Any],
    base_events_url: str,
    default_timezone: str,
) -> tuple[PulledRemoteItem | None, ImportIssue | None]:
    ev_id = str(item.get("id", "") or "").strip()
    uid = str(item.get("iCalUID", "") or ev_id).strip()
    summary = str(item.get("summary", "") or "(Không có tiêu đề)").strip()
    if not ev_id or not uid:
        return None, ImportIssue(
            kind=ImportIssueKind.MALFORMED,
            code="GOOGLE_MISSING_ID",
            message="Sự kiện Google Calendar thiếu id/iCalUID.",
        )

    start_obj = item.get("start") or {}
    end_obj = item.get("end") or {}
    start_dt_raw = start_obj.get("dateTime")
    end_dt_raw = end_obj.get("dateTime")
    if not start_dt_raw or not end_dt_raw:
        return None, ImportIssue(
            uid=uid,
            summary=summary,
            kind=ImportIssueKind.UNSUPPORTED,
            code="ALL_DAY_EVENT",
            message="Sự kiện cả ngày Google Calendar chưa hỗ trợ chỉnh sửa tự động.",
        )

    tz_name = str(start_obj.get("timeZone") or default_timezone)
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz_name = default_timezone

    try:
        start_iso = datetime.fromisoformat(str(start_dt_raw).replace("Z", "+00:00")).isoformat()
        end_iso = datetime.fromisoformat(str(end_dt_raw).replace("Z", "+00:00")).isoformat()
    except ValueError:
        return None, ImportIssue(
            uid=uid,
            summary=summary,
            kind=ImportIssueKind.MALFORMED,
            code="INVALID_DATETIME",
            message="Thời gian sự kiện Google Calendar không hợp lệ.",
        )

    recurrence = item.get("recurrence") or []
    is_recurring = bool(recurrence) or bool(item.get("recurringEventId"))
    rrule = ";".join(str(x) for x in recurrence) if recurrence else None
    issue: ImportIssue | None = None
    if is_recurring:
        issue = ImportIssue(
            uid=uid,
            summary=summary,
            kind=ImportIssueKind.UNSUPPORTED,
            code="RECURRING_EVENT",
            message="Sự kiện lặp lại được nhập ở chế độ chỉ đọc.",
        )

    raw_status = str(item.get("status", "confirmed") or "confirmed").lower()
    status = EventStatus.CANCELLED if raw_status == "cancelled" else EventStatus.CONFIRMED

    ev = CalendarEvent(
        id=f"gcal-{ev_id}",
        uid=uid,
        summary=summary,
        start_at=start_iso,
        end_at=end_iso,
        timezone=tz_name,
        location=str(item.get("location", "") or "").strip(),
        notes=str(item.get("description", "") or "").strip(),
        status=status,
        is_recurring=is_recurring,
        rrule=rrule,
        sequence=int(item.get("sequence", 0) or 0),
        version=1,
        has_explicit_timezone=True,
    )
    remote_href = f"{base_events_url.rstrip('/')}/{quote(ev_id, safe='')}"
    etag = str(item.get("etag", "") or "").strip()
    return PulledRemoteItem(event=ev, provider="google_calendar", remote_href=remote_href, remote_etag=etag), issue


def pull_remote_calendar(
    provider: str,
    endpoint_url: str,
    *,
    username: str | None = None,
    password: str | None = None,
    bearer_token: str | None = None,
    default_timezone: str = "Asia/Ho_Chi_Minh",
    timeout_s: float = 15.0,
) -> RemotePullOutput:
    """Provider-agnostic Read-First pull."""
    if provider == "caldav":
        res = pull_caldav_calendar(
            calendar_url=endpoint_url,
            username=username,
            password=password,
            default_timezone=default_timezone,
            timeout_s=timeout_s,
        )
        return RemotePullOutput(
            items=[
                PulledRemoteItem(
                    event=it.event,
                    provider="caldav",
                    remote_href=it.remote_href,
                    remote_etag=it.remote_etag,
                )
                for it in res.items
            ],
            issues=res.issues,
            is_read_only_feed=res.is_read_only_feed,
        )

    if provider == "google_calendar":
        url = validate_caldav_url(endpoint_url)
        headers: dict[str, str] = {"Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        with httpx.Client(trust_env=False, timeout=timeout_s, follow_redirects=False) as client:
            resp = client.get(url, headers=headers)
            if resp.status_code != 200:
                raise RuntimeError(f"Google Calendar REST trả về HTTP {resp.status_code}.")
            payload = resp.json()

        items: list[PulledRemoteItem] = []
        issues: list[ImportIssue] = []
        for raw_item in payload.get("items", []):
            if not isinstance(raw_item, dict):
                continue
            pulled_item, issue = _parse_google_item(raw_item, url, default_timezone)
            if issue is not None:
                issues.append(issue)
            if pulled_item is not None:
                items.append(pulled_item)
        return RemotePullOutput(items=items, issues=issues, is_read_only_feed=False)

    raise ValueError(f"Nhà cung cấp lịch '{provider}' không được hỗ trợ.")


def compute_outbound_diff(
    event: CalendarEvent,
    remote_snapshot: dict[str, SnapshotValue],
) -> list[dict[str, SnapshotValue | str]]:
    """Compute exact field-by-field diff between last-pulled remote state and current local event."""
    local_snap = event.mutable_snapshot()
    diffs: list[dict[str, SnapshotValue | str]] = []
    for field in ("summary", "start_at", "end_at", "location", "notes", "status"):
        before = remote_snapshot.get(field)
        after = local_snap.get(field)
        if before != after:
            diffs.append({"field": field, "remote_before": before, "local_after": after})
    return diffs


def push_remote_event(
    provider: str,
    event: CalendarEvent,
    remote_href: str,
    remote_etag: str,
    *,
    allow_write: bool,
    confirm_push: bool,
    username: str | None = None,
    password: str | None = None,
    bearer_token: str | None = None,
    timeout_s: float = 15.0,
) -> CalDavPushOutput:
    """Provider-agnostic explicit Write-Second push with ETag If-Match optimistic locking."""
    if not allow_write or not confirm_push:
        return CalDavPushOutput(
            status="REJECTED",
            message=(
                "Ghi ngược bị khóa mặc định (Read-First). "
                "Cần bật allow_write=True và xác nhận bản xem trước (confirm_push=True)."
            ),
        )
    if event.is_recurring:
        return CalDavPushOutput(
            status="REJECTED",
            message="Không đẩy sự kiện lặp lại lên lịch gốc.",
        )

    if provider == "caldav":
        return push_event_to_caldav(
            event=event,
            remote_href=remote_href,
            remote_etag=remote_etag,
            allow_write=True,
            username=username,
            password=password,
            timeout_s=timeout_s,
        )

    if provider == "google_calendar":
        href = validate_caldav_url(remote_href)
        headers: dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        if remote_etag:
            headers["If-Match"] = remote_etag

        body: dict[str, Any] = {
            "summary": event.summary,
            "location": event.location,
            "description": event.notes,
            "status": "cancelled" if event.status == EventStatus.CANCELLED else "confirmed",
            "start": {"dateTime": event.start_at, "timeZone": event.timezone},
            "end": {"dateTime": event.end_at, "timeZone": event.timezone},
        }
        with httpx.Client(trust_env=False, timeout=timeout_s, follow_redirects=False) as client:
            resp = client.patch(href, json=body, headers=headers)

        if resp.status_code == 412:
            return CalDavPushOutput(
                status="CONFLICT_STOPPED",
                message=(
                    "Sự kiện trên Google Calendar đã thay đổi sau lần tải về (HTTP 412 ETag không khớp). "
                    "Đã dừng đẩy để tránh ghi đè dữ liệu mới hơn."
                ),
            )
        if resp.status_code not in (200, 204):
            return CalDavPushOutput(
                status="REJECTED",
                message=f"Google Calendar từ chối cập nhật (HTTP {resp.status_code}).",
            )
        new_etag = resp.headers.get("ETag")
        if not new_etag and resp.status_code == 200:
            try:
                new_etag = str(resp.json().get("etag", "") or remote_etag)
            except Exception:
                new_etag = remote_etag
        return CalDavPushOutput(
            status="APPLIED",
            new_etag=new_etag or remote_etag,
            message="Đã đẩy bản đã duyệt lên Google Calendar an toàn (khớp ETag).",
        )

    return CalDavPushOutput(status="REJECTED", message=f"Nhà cung cấp '{provider}' không được hỗ trợ.")
