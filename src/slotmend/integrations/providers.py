"""Pluggable real-calendar provider adapters (Read-First, Explicit Write-Second with ETag If-Match).

Supported providers:
- `caldav`: Standard RFC 4791 CalDAV (Nextcloud, Radicale, Baikal, iCloud, Fastmail, etc.)
- `google_calendar`: Google Calendar v3 REST format (requires user-supplied OAuth bearer token; never auto-connects)
- `microsoft_graph`: Microsoft Graph / Outlook Calendar v1.0 REST format (requires user-supplied OAuth bearer token; maps Windows TZIDs; never auto-connects)

Privacy invariants:
- Never connects without explicit user action.
- Never stores tokens/passwords on disk or writes them to logs.
- Write-back requires explicit `allow_write=True` + `confirm_push=True` and uses HTTP `If-Match` ETag locking.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from slotmend.calendar_core.ics_codec import resolve_tzid_name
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

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_FRAC_SECONDS_RE = re.compile(r"(\.\d{6})\d+")
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_TOKEN_FILE_BYTES = 32 * 1024


def enforce_secure_remote_url(url: str, *, allow_insecure_http: bool = False) -> str:
    """Validate remote URL and block non-HTTPS cleartext transmission to non-loopback hosts."""
    cleaned = validate_caldav_url(url)
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and host not in _LOOPBACK_HOSTS and not allow_insecure_http:
        raise ValueError(
            "Từ chối kết nối HTTP không mã hóa tới máy chủ ngoài localhost để tránh lộ token/mật khẩu. "
            "Hãy dùng HTTPS (hoặc chỉ dùng HTTP cho mock cục bộ trên 127.0.0.1)."
        )
    return cleaned


def resolve_local_token_file(
    token_file: str | None,
    *,
    bearer_token: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Load credentials from a user-supplied local file (plain token or JSON) without logging/persisting."""
    if not token_file:
        return bearer_token, username, password
    path = Path(token_file).expanduser()
    if not path.exists() or not path.is_file():
        raise ValueError("Không tìm thấy tệp token/thông tin đăng nhập cục bộ do người dùng chỉ định.")
    size = path.stat().st_size
    if size <= 0 or size > MAX_TOKEN_FILE_BYTES:
        raise ValueError("Tệp token cục bộ rỗng hoặc vượt quá giới hạn an toàn (32 KiB).")
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError("Tệp token cục bộ không chứa nội dung hợp lệ.")
    if raw.startswith("{"):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("Tệp JSON chứa token cục bộ không đúng cú pháp.") from exc
        if not isinstance(payload, dict):
            raise ValueError("Tệp JSON token phải là một đối tượng khóa-giá trị.")
        file_bearer = payload.get("bearer_token") or payload.get("access_token") or payload.get("token")
        file_user = payload.get("username")
        file_pass = payload.get("password")
        return (
            bearer_token or (str(file_bearer).strip() if file_bearer else None),
            username or (str(file_user).strip() if file_user else None),
            password or (str(file_pass).strip() if file_pass else None),
        )
    first_line = raw.splitlines()[0].strip()
    return (bearer_token or first_line or None), username, password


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

    primary_rem: int | None = None
    extra_rems: list[int] = []
    rem_obj = item.get("reminders")
    if isinstance(rem_obj, dict) and not bool(rem_obj.get("useDefault")):
        raw_overrides = rem_obj.get("overrides")
        if isinstance(raw_overrides, list):
            mins_found: set[int] = set()
            for ov in raw_overrides:
                if not isinstance(ov, dict):
                    continue
                try:
                    m = int(ov.get("minutes", -1))
                except (TypeError, ValueError):
                    continue
                if 1 <= m <= 10_080:
                    mins_found.add(m)
            if mins_found:
                asc = sorted(mins_found)
                primary_rem = asc[0]
                extra_rems = sorted(asc[1:], reverse=True)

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
        relative_reminder_minutes=primary_rem,
        extra_relative_reminders=extra_rems,
        has_explicit_timezone=True,
    )
    remote_href = f"{base_events_url.rstrip('/')}/{quote(ev_id, safe='')}"
    etag = str(item.get("etag", "") or "").strip()
    return PulledRemoteItem(event=ev, provider="google_calendar", remote_href=remote_href, remote_etag=etag), issue


def _strip_html_text(raw: str) -> str:
    if not raw:
        return ""
    no_tags = _HTML_TAG_RE.sub(" ", raw)
    unescaped = html.unescape(no_tags)
    return " ".join(unescaped.split()).strip()


def _parse_graph_datetime(
    raw_dt: str,
    tz_raw: str | None,
    default_timezone: str,
) -> tuple[str, str]:
    """Parse Microsoft Graph dateTime + Windows/IANA timeZone into offset-aware ISO-8601."""
    tz_name = resolve_tzid_name(str(tz_raw or "")) or default_timezone
    normalized = _FRAC_SECONDS_RE.sub(r"\1", raw_dt.strip()).replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    zone = ZoneInfo(tz_name)
    dt = dt.replace(tzinfo=zone) if dt.tzinfo is None else dt.astimezone(zone)
    return dt.isoformat(), tz_name


def _parse_microsoft_graph_item(
    item: dict[str, Any],
    base_events_url: str,
    default_timezone: str,
) -> tuple[PulledRemoteItem | None, ImportIssue | None]:
    ev_id = str(item.get("id", "") or "").strip()
    uid = str(item.get("iCalUId", "") or ev_id).strip()
    summary = str(item.get("subject", "") or "(Không có tiêu đề)").strip()
    if not ev_id or not uid:
        return None, ImportIssue(
            kind=ImportIssueKind.MALFORMED,
            code="MSGRAPH_MISSING_ID",
            message="Sự kiện Outlook/Microsoft Graph thiếu id/iCalUId.",
        )

    if bool(item.get("isAllDay")):
        return None, ImportIssue(
            uid=uid,
            summary=summary,
            kind=ImportIssueKind.UNSUPPORTED,
            code="ALL_DAY_EVENT",
            message="Sự kiện cả ngày Outlook chưa hỗ trợ chỉnh sửa tự động.",
        )

    start_obj = item.get("start") or {}
    end_obj = item.get("end") or {}
    start_dt_raw = start_obj.get("dateTime")
    end_dt_raw = end_obj.get("dateTime")
    if not start_dt_raw or not end_dt_raw:
        return None, ImportIssue(
            uid=uid,
            summary=summary,
            kind=ImportIssueKind.MALFORMED,
            code="INVALID_DATETIME",
            message="Sự kiện Outlook thiếu thời gian bắt đầu/kết thúc.",
        )

    try:
        start_iso, tz_name = _parse_graph_datetime(
            str(start_dt_raw), start_obj.get("timeZone"), default_timezone
        )
        end_iso, _ = _parse_graph_datetime(
            str(end_dt_raw), end_obj.get("timeZone") or start_obj.get("timeZone"), tz_name
        )
    except ValueError:
        return None, ImportIssue(
            uid=uid,
            summary=summary,
            kind=ImportIssueKind.MALFORMED,
            code="INVALID_DATETIME",
            message="Thời gian sự kiện Outlook không hợp lệ.",
        )

    ev_type = str(item.get("type", "") or "").lower()
    recurrence_obj = item.get("recurrence")
    is_recurring = bool(recurrence_obj) or ev_type == "seriesmaster" or bool(item.get("seriesMasterId"))
    rrule: str | None = None
    if isinstance(recurrence_obj, dict):
        pattern = recurrence_obj.get("pattern") or {}
        ptype = str(pattern.get("type", "") or "").upper()
        if ptype:
            rrule = f"FREQ={ptype}"

    issue: ImportIssue | None = None
    if is_recurring:
        issue = ImportIssue(
            uid=uid,
            summary=summary,
            kind=ImportIssueKind.UNSUPPORTED,
            code="RECURRING_EVENT",
            message="Sự kiện lặp lại Outlook được nhập ở chế độ chỉ đọc.",
        )

    status = EventStatus.CANCELLED if bool(item.get("isCancelled")) else EventStatus.CONFIRMED
    loc_obj = item.get("location") or {}
    location = str(loc_obj.get("displayName", "") or "").strip() if isinstance(loc_obj, dict) else ""

    body_obj = item.get("body") or {}
    notes = ""
    if isinstance(body_obj, dict):
        raw_content = str(body_obj.get("content", "") or "")
        content_type = str(body_obj.get("contentType", "text") or "text").lower()
        notes = _strip_html_text(raw_content) if content_type == "html" else raw_content.strip()

    ms_rem: int | None = None
    if item.get("isReminderOn") is True:
        try:
            raw_rem_min = int(item.get("reminderMinutesBeforeStart", -1))
            if 1 <= raw_rem_min <= 10_080:
                ms_rem = raw_rem_min
        except (TypeError, ValueError):
            ms_rem = None

    ev = CalendarEvent(
        id=f"msgraph-{ev_id}",
        uid=uid,
        summary=summary,
        start_at=start_iso,
        end_at=end_iso,
        timezone=tz_name,
        location=location,
        notes=notes,
        status=status,
        is_recurring=is_recurring,
        rrule=rrule,
        sequence=0,
        version=1,
        relative_reminder_minutes=ms_rem,
        has_explicit_timezone=True,
    )
    remote_href = f"{base_events_url.rstrip('/')}/{quote(ev_id, safe='')}"
    etag = str(item.get("@odata.etag", "") or item.get("changeKey", "") or "").strip()
    return (
        PulledRemoteItem(
            event=ev,
            provider="microsoft_graph",
            remote_href=remote_href,
            remote_etag=etag,
        ),
        issue,
    )


MAX_REMOTE_PAGES = 20


def _sanitize_retry_after(header_val: str | None) -> str:
    if not header_val:
        return ""
    m = re.match(r"^\s*(\d{1,5})\s*$", header_val)
    if not m:
        return ""
    secs = min(3600, max(1, int(m.group(1))))
    return str(secs)


def _format_http_error(provider_label: str, status_code: int, retry_after: str | None = None) -> str:
    if status_code == 401:
        return (
            f"{provider_label}: Xác thực không hợp lệ hoặc token/mật khẩu đã hết hạn (HTTP 401). "
            "Hãy kiểm tra lại thông tin đăng nhập tạm thời."
        )
    if status_code == 403:
        return f"{provider_label}: Không đủ quyền truy cập hoặc ghi lịch (HTTP 403)."
    if status_code == 429:
        secs = _sanitize_retry_after(retry_after)
        hint = f" — vui lòng thử lại sau {secs} giây" if secs else ""
        return f"{provider_label}: Vượt giới hạn tốc độ yêu cầu (HTTP 429){hint}."
    if status_code == 503:
        secs = _sanitize_retry_after(retry_after)
        hint = f" (thử lại sau {secs} giây)" if secs else ""
        return f"{provider_label}: Máy chủ tạm thời không khả dụng (HTTP 503){hint}. Dữ liệu cục bộ vẫn nguyên vẹn."
    return f"{provider_label} trả về mã HTTP {status_code}."


def _with_query_param(url: str, key: str, value: str) -> str:
    parts = urlsplit(url)
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != key]
    params.append((key, value))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))


def _origin_tuple(url: str) -> tuple[str, str, int]:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    return (scheme, host, port)


def _validate_same_origin_next_link(
    base_url: str,
    next_link: str,
    *,
    allow_insecure_http: bool,
) -> str:
    safe_next = enforce_secure_remote_url(next_link, allow_insecure_http=allow_insecure_http)
    if _origin_tuple(safe_next) != _origin_tuple(base_url):
        raise ValueError(
            "Từ chối liên kết phân trang (@odata.nextLink) trỏ sang máy chủ/cổng khác nguồn gốc "
            "để ngăn rò rỉ Bearer Token (chống SSRF)."
        )
    return safe_next


def pull_remote_calendar(
    provider: str,
    endpoint_url: str,
    *,
    username: str | None = None,
    password: str | None = None,
    bearer_token: str | None = None,
    allow_insecure_http: bool = False,
    default_timezone: str = "Asia/Ho_Chi_Minh",
    timeout_s: float = 15.0,
) -> RemotePullOutput:
    """Provider-agnostic Read-First pull."""
    safe_url = enforce_secure_remote_url(endpoint_url, allow_insecure_http=allow_insecure_http)
    if provider == "caldav":
        res = pull_caldav_calendar(
            calendar_url=safe_url,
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
        import httpx

        url = safe_url
        headers: dict[str, str] = {"Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        items: list[PulledRemoteItem] = []
        issues: list[ImportIssue] = []
        seen_tokens: set[str] = set()
        page_url = url
        with httpx.Client(trust_env=False, timeout=timeout_s, follow_redirects=False) as client:
            for _ in range(MAX_REMOTE_PAGES):
                resp = client.get(page_url, headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(
                        _format_http_error(
                            "Google Calendar REST",
                            resp.status_code,
                            resp.headers.get("Retry-After"),
                        )
                    )
                try:
                    payload = resp.json()
                except ValueError as exc:
                    raise RuntimeError(
                        "Google Calendar REST trả về dữ liệu JSON không hợp lệ."
                    ) from exc
                if not isinstance(payload, dict):
                    raise RuntimeError(
                        "Google Calendar REST trả về cấu trúc JSON không đúng định dạng đối tượng."
                    )
                for raw_item in payload.get("items", []):
                    if not isinstance(raw_item, dict):
                        continue
                    pulled_item, issue = _parse_google_item(raw_item, url, default_timezone)
                    if issue is not None:
                        issues.append(issue)
                    if pulled_item is not None:
                        items.append(pulled_item)
                next_token = payload.get("nextPageToken")
                if not isinstance(next_token, str) or not next_token.strip():
                    break
                if next_token in seen_tokens:
                    break
                seen_tokens.add(next_token)
                page_url = _with_query_param(url, "pageToken", next_token)
        return RemotePullOutput(items=items, issues=issues, is_read_only_feed=False)

    if provider == "microsoft_graph":
        import httpx

        url = safe_url
        headers_ms: dict[str, str] = {"Accept": "application/json"}
        if bearer_token:
            headers_ms["Authorization"] = f"Bearer {bearer_token}"
        ms_items: list[PulledRemoteItem] = []
        ms_issues: list[ImportIssue] = []
        seen_urls: set[str] = {url}
        page_url_ms = url
        with httpx.Client(trust_env=False, timeout=timeout_s, follow_redirects=False) as client:
            for _ in range(MAX_REMOTE_PAGES):
                resp = client.get(page_url_ms, headers=headers_ms)
                if resp.status_code != 200:
                    raise RuntimeError(
                        _format_http_error(
                            "Microsoft Graph",
                            resp.status_code,
                            resp.headers.get("Retry-After"),
                        )
                    )
                try:
                    payload = resp.json()
                except ValueError as exc:
                    raise RuntimeError(
                        "Microsoft Graph trả về dữ liệu JSON không hợp lệ."
                    ) from exc
                if not isinstance(payload, dict):
                    raise RuntimeError(
                        "Microsoft Graph trả về cấu trúc JSON không đúng định dạng đối tượng."
                    )
                for raw_item in payload.get("value", []):
                    if not isinstance(raw_item, dict):
                        continue
                    pulled_item, issue = _parse_microsoft_graph_item(
                        raw_item, url, default_timezone
                    )
                    if issue is not None:
                        ms_issues.append(issue)
                    if pulled_item is not None:
                        ms_items.append(pulled_item)
                raw_next = payload.get("@odata.nextLink")
                if not isinstance(raw_next, str) or not raw_next.strip():
                    break
                next_url = _validate_same_origin_next_link(
                    url, raw_next.strip(), allow_insecure_http=allow_insecure_http
                )
                if next_url in seen_urls:
                    break
                seen_urls.add(next_url)
                page_url_ms = next_url
        return RemotePullOutput(items=ms_items, issues=ms_issues, is_read_only_feed=False)

    raise ValueError(f"Nhà cung cấp lịch '{provider}' không được hỗ trợ.")


def _parse_reminder_minutes(val: SnapshotValue) -> int | None:
    if val is None or val == "":
        return None
    try:
        iv = int(val)
    except (TypeError, ValueError):
        return None
    return iv if 1 <= iv <= 10_080 else None


def _parse_extra_reminders_csv(val: SnapshotValue) -> list[int]:
    if val is None or val == "":
        return []
    out: set[int] = set()
    for part in str(val).split(","):
        s = part.strip()
        if not s:
            continue
        try:
            iv = int(s)
        except ValueError:
            continue
        if 1 <= iv <= 10_080:
            out.add(iv)
    return sorted(out, reverse=True)


def compute_outbound_diff(
    event: CalendarEvent,
    remote_snapshot: dict[str, SnapshotValue],
) -> list[dict[str, SnapshotValue | str]]:
    """Compute exact field-by-field diff between last-pulled remote state and current local event."""
    local_snap = event.mutable_snapshot()
    diffs: list[dict[str, SnapshotValue | str]] = []
    for field in REMOTE_SYNC_FIELDS:
        before = remote_snapshot.get(field)
        after = local_snap.get(field)
        if not _same_sync_value(field, before, after):
            diffs.append({"field": field, "remote_before": before, "local_after": after})
    return diffs


def build_selective_outbound_event(
    local_event: CalendarEvent,
    remote_snapshot: dict[str, SnapshotValue],
    approved_fields: list[str] | None = None,
) -> tuple[CalendarEvent, list[str]]:
    """Build outbound CalendarEvent applying ONLY user-approved fields over remote_snapshot.

    Unapproved fields retain their last-pulled remote values so partial pushes never overwrite
    unrelated fields on the remote calendar.
    """
    diffs = compute_outbound_diff(local_event, remote_snapshot)
    diff_field_names = [str(d["field"]) for d in diffs]
    if approved_fields is None:
        selected = diff_field_names
        return local_event, selected

    allowed = set(approved_fields)
    selected = [f for f in diff_field_names if f in allowed]
    if not remote_snapshot:
        return local_event, selected

    merged: dict[str, Any] = {}
    local_snap = local_event.mutable_snapshot()
    for field in REMOTE_SYNC_FIELDS:
        if field in allowed:
            val = local_snap.get(field)
        else:
            val = remote_snapshot.get(field, local_snap.get(field))
        if field == "status":
            merged[field] = EventStatus(str(val or local_event.status.value))
        elif field == "relative_reminder_minutes":
            merged["relative_reminder_minutes"] = _parse_reminder_minutes(val)
        elif field == "extra_relative_reminders_csv":
            merged["extra_relative_reminders"] = _parse_extra_reminders_csv(val)
        else:
            merged[field] = str(val or "")

    return local_event.model_copy(update=merged), selected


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
    allow_insecure_http: bool = False,
    approved_fields: list[str] | None = None,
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
    try:
        safe_href = enforce_secure_remote_url(remote_href, allow_insecure_http=allow_insecure_http)
    except ValueError as exc:
        return CalDavPushOutput(status="REJECTED", message=str(exc))

    if provider == "caldav":
        return push_event_to_caldav(
            event=event,
            remote_href=safe_href,
            remote_etag=remote_etag,
            allow_write=True,
            username=username,
            password=password,
            approved_fields=approved_fields,
            timeout_s=timeout_s,
        )

    if provider == "google_calendar":
        import httpx

        href = validate_caldav_url(remote_href)
        headers: dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        if remote_etag:
            headers["If-Match"] = remote_etag

        allowed_g = set(approved_fields) if approved_fields is not None else None
        full_body_g: dict[str, tuple[str, Any]] = {
            "summary": ("summary", event.summary),
            "location": ("location", event.location),
            "notes": ("description", event.notes),
            "status": ("status", "cancelled" if event.status == EventStatus.CANCELLED else "confirmed"),
            "start_at": ("start", {"dateTime": event.start_at, "timeZone": event.timezone}),
            "end_at": ("end", {"dateTime": event.end_at, "timeZone": event.timezone}),
        }
        body: dict[str, Any] = {
            g_key: g_val
            for field_name, (g_key, g_val) in full_body_g.items()
            if allowed_g is None or field_name in allowed_g
        }
        rem_approved_g = allowed_g is not None and (
            "relative_reminder_minutes" in allowed_g or "extra_relative_reminders_csv" in allowed_g
        )
        all_rems_g = sorted(event.all_relative_reminders())
        if rem_approved_g or (allowed_g is None and all_rems_g):
            body["reminders"] = {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": m} for m in all_rems_g],
            }
        if not body:
            body = {g_key: g_val for g_key, g_val in full_body_g.values()}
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
                message=_format_http_error(
                    "Google Calendar",
                    resp.status_code,
                    resp.headers.get("Retry-After"),
                ),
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

    if provider == "microsoft_graph":
        import httpx

        href = validate_caldav_url(remote_href)
        headers_ms: dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
        if bearer_token:
            headers_ms["Authorization"] = f"Bearer {bearer_token}"
        if remote_etag:
            headers_ms["If-Match"] = remote_etag

        allowed_ms = set(approved_fields) if approved_fields is not None else None
        with httpx.Client(trust_env=False, timeout=timeout_s, follow_redirects=False) as client:
            if event.status == EventStatus.CANCELLED and (allowed_ms is None or "status" in allowed_ms):
                cancel_url = f"{href.rstrip('/')}/cancel"
                resp = client.post(
                    cancel_url,
                    json={"comment": "Đã hủy sau khi duyệt trong SlotMend."},
                    headers=headers_ms,
                )
            else:
                start_dt = datetime.fromisoformat(event.start_at)
                end_dt = datetime.fromisoformat(event.end_at)
                full_body_ms: dict[str, tuple[str, Any]] = {
                    "summary": ("subject", event.summary),
                    "location": ("location", {"displayName": event.location}),
                    "notes": ("body", {"contentType": "text", "content": event.notes}),
                    "start_at": (
                        "start",
                        {
                            "dateTime": start_dt.replace(tzinfo=None).isoformat(),
                            "timeZone": event.timezone,
                        },
                    ),
                    "end_at": (
                        "end",
                        {
                            "dateTime": end_dt.replace(tzinfo=None).isoformat(),
                            "timeZone": event.timezone,
                        },
                    ),
                }
                body_ms: dict[str, Any] = {
                    ms_key: ms_val
                    for field_name, (ms_key, ms_val) in full_body_ms.items()
                    if allowed_ms is None or field_name in allowed_ms
                }
                rem_approved_ms = allowed_ms is not None and "relative_reminder_minutes" in allowed_ms
                if rem_approved_ms or (allowed_ms is None and event.relative_reminder_minutes is not None):
                    if event.relative_reminder_minutes is not None and event.relative_reminder_minutes > 0:
                        body_ms["isReminderOn"] = True
                        body_ms["reminderMinutesBeforeStart"] = int(event.relative_reminder_minutes)
                    else:
                        body_ms["isReminderOn"] = False
                        body_ms["reminderMinutesBeforeStart"] = 0
                if not body_ms:
                    body_ms = {ms_key: ms_val for ms_key, ms_val in full_body_ms.values()}
                resp = client.patch(href, json=body_ms, headers=headers_ms)

        if resp.status_code == 412:
            return CalDavPushOutput(
                status="CONFLICT_STOPPED",
                message=(
                    "Sự kiện trên Outlook/Microsoft Graph đã thay đổi sau lần tải về "
                    "(HTTP 412 ETag không khớp). Đã dừng đẩy để tránh ghi đè dữ liệu mới hơn."
                ),
            )
        if resp.status_code not in (200, 202, 204):
            return CalDavPushOutput(
                status="REJECTED",
                message=_format_http_error(
                    "Microsoft Graph",
                    resp.status_code,
                    resp.headers.get("Retry-After"),
                ),
            )
        new_etag = resp.headers.get("ETag")
        if not new_etag and resp.status_code == 200:
            try:
                new_etag = str(resp.json().get("@odata.etag", "") or remote_etag)
            except Exception:
                new_etag = remote_etag
        return CalDavPushOutput(
            status="APPLIED",
            new_etag=new_etag or remote_etag,
            message="Đã đẩy bản đã duyệt lên Outlook/Microsoft Graph an toàn (khớp ETag).",
        )

    return CalDavPushOutput(status="REJECTED", message=f"Nhà cung cấp '{provider}' không được hỗ trợ.")


REMOTE_SYNC_FIELDS: tuple[str, ...] = (
    "summary",
    "start_at",
    "end_at",
    "location",
    "notes",
    "status",
    "relative_reminder_minutes",
    "extra_relative_reminders_csv",
)


def _same_sync_value(field: str, a: SnapshotValue, b: SnapshotValue) -> bool:
    if a == b:
        return True
    if field == "relative_reminder_minutes":
        return _parse_reminder_minutes(a) == _parse_reminder_minutes(b)
    if field == "extra_relative_reminders_csv":
        return _parse_extra_reminders_csv(a) == _parse_extra_reminders_csv(b)
    if field in ("start_at", "end_at") and isinstance(a, str) and isinstance(b, str):
        try:
            da = datetime.fromisoformat(a)
            db = datetime.fromisoformat(b)
            if da.tzinfo is not None and db.tzinfo is not None:
                return da.astimezone(UTC) == db.astimezone(UTC)
            return da == db
        except ValueError:
            return a == b
    return str(a or "").strip() == str(b or "").strip()


def fetch_live_remote_event(
    provider: str,
    calendar_url: str,
    remote_href: str,
    event_uid: str,
    *,
    username: str | None = None,
    password: str | None = None,
    bearer_token: str | None = None,
    default_timezone: str = "Asia/Ho_Chi_Minh",
    allow_insecure_http: bool = False,
    timeout_s: float = 15.0,
) -> tuple[CalendarEvent | None, str]:
    """Read-only fetch of the current live remote event and ETag for 3-way drift comparison."""
    pulled = pull_remote_calendar(
        provider=provider,
        endpoint_url=calendar_url,
        username=username,
        password=password,
        bearer_token=bearer_token,
        default_timezone=default_timezone,
        allow_insecure_http=allow_insecure_http,
        timeout_s=timeout_s,
    )
    for item in pulled.items:
        if item.event.uid == event_uid or (remote_href and item.remote_href == remote_href):
            return item.event, item.remote_etag
    return None, ""


def compute_3way_remote_reconcile(
    base_snapshot: dict[str, SnapshotValue],
    live_remote_event: CalendarEvent,
    local_event: CalendarEvent,
    *,
    approved_fields: list[str] | None = None,
) -> dict[str, Any]:
    """3-way comparison: Base (last synced) vs Live Remote vs Local working event.

    - Disjoint edits (e.g., remote edited `notes`, local edited `location`) produce a safe merged snapshot.
    - Same-field edits to different values are flagged as `CONFLICT_STOPPED` (never silently overwritten).
    """
    live_snap = live_remote_event.mutable_snapshot()
    local_snap = local_event.mutable_snapshot()
    allowed = set(approved_fields) if approved_fields is not None else set(REMOTE_SYNC_FIELDS)

    remote_changed: list[str] = []
    local_changed: list[str] = []
    conflicting: list[str] = []
    merged_snap: dict[str, SnapshotValue] = {}

    for field in REMOTE_SYNC_FIELDS:
        base_v = base_snapshot.get(field)
        rem_v = live_snap.get(field)
        loc_v = local_snap.get(field)

        rem_dirty = not _same_sync_value(field, base_v, rem_v)
        loc_dirty = (field in allowed) and (not _same_sync_value(field, base_v, loc_v))

        if rem_dirty:
            remote_changed.append(field)
        if loc_dirty:
            local_changed.append(field)

        if rem_dirty and loc_dirty:
            if _same_sync_value(field, rem_v, loc_v):
                merged_snap[field] = loc_v
            else:
                conflicting.append(field)
                merged_snap[field] = rem_v
        elif loc_dirty:
            merged_snap[field] = loc_v
        elif rem_dirty:
            merged_snap[field] = rem_v
        else:
            merged_snap[field] = rem_v

    # Semantic guardrail: if either side cancelled the event while the other side
    # edited another field (not merely a convergent cancellation), force CONFLICT_STOPPED.
    remote_cancelled_vs_local = (
        "status" in remote_changed
        and str(live_snap.get("status") or "").upper() == EventStatus.CANCELLED.value
        and any(f != "status" for f in local_changed)
    )
    local_cancelled_vs_remote = (
        "status" in local_changed
        and str(local_snap.get("status") or "").upper() == EventStatus.CANCELLED.value
        and any(f != "status" for f in remote_changed)
    )
    if (remote_cancelled_vs_local or local_cancelled_vs_remote) and "status" not in conflicting:
        conflicting.append("status")

    if conflicting:
        status = "CONFLICT_STOPPED"
    elif not local_changed and not remote_changed:
        status = "UP_TO_DATE"
    elif local_changed and not remote_changed:
        status = "FAST_FORWARD_PUSH"
    elif local_changed and remote_changed:
        status = "SAFE_MERGE_AVAILABLE"
    else:
        status = "UP_TO_DATE"

    merged_updates: dict[str, Any] = {}
    for field in REMOTE_SYNC_FIELDS:
        val = merged_snap.get(field)
        if field == "status":
            merged_updates[field] = EventStatus(str(val or local_event.status.value))
        elif field == "relative_reminder_minutes":
            merged_updates["relative_reminder_minutes"] = _parse_reminder_minutes(val)
        elif field == "extra_relative_reminders_csv":
            merged_updates["extra_relative_reminders"] = _parse_extra_reminders_csv(val)
        else:
            merged_updates[field] = str(val or "")
    merged_event = local_event.model_copy(update=merged_updates)

    return {
        "status": status,
        "remote_changed_fields": remote_changed,
        "local_changed_fields": local_changed,
        "conflicting_fields": conflicting,
        "live_remote_snapshot": {f: live_snap.get(f) for f in REMOTE_SYNC_FIELDS},
        "local_snapshot": {f: local_snap.get(f) for f in REMOTE_SYNC_FIELDS},
        "merged_snapshot": merged_snap,
        "merged_event": merged_event,
    }


def build_accept_remote_proposal(
    provider: str,
    local_event: CalendarEvent,
    live_remote_event: CalendarEvent,
    all_events: list[CalendarEvent],
    live_etag: str,
) -> Any:
    """Turn live remote calendar edits into a standard reviewable SlotMend Proposal (never auto-mutates)."""
    import uuid as _uuid

    from slotmend.calendar_core.free_slots import find_alternative_free_slots
    from slotmend.contracts import (
        ChatEvidence,
        EngineMode,
        FieldChange,
        FieldKind,
        Proposal,
        ProposalOutcome,
    )
    from slotmend.detection.validator import _compute_fingerprint, _find_schedule_conflicts

    proposal_id = str(_uuid.uuid4())
    local_snap = local_event.mutable_snapshot()
    live_snap = live_remote_event.mutable_snapshot()
    ev_ref = ChatEvidence(
        turn_index=0,
        speaker=provider,
        quote=f"Bản cập nhật từ lịch ngoài {provider} (ETag={live_etag or 'n/a'})",
    )

    field_changes: list[FieldChange] = []
    changed = 0
    for field in REMOTE_SYNC_FIELDS:
        lv = local_snap.get(field)
        rv = live_snap.get(field)
        if _same_sync_value(field, lv, rv):
            field_changes.append(
                FieldChange(
                    field=field,
                    kind=FieldKind.KEEP,
                    before=lv,
                    after=lv,
                    reason="Không đổi giữa bản cục bộ và lịch ngoài.",
                    evidence=[],
                )
            )
        else:
            changed += 1
            field_changes.append(
                FieldChange(
                    field=field,
                    kind=FieldKind.CHANGE,
                    before=lv,
                    after=rv,
                    reason=f"Chấp nhận giá trị mới hơn từ lịch ngoài ({provider}).",
                    evidence=[ev_ref],
                )
            )

    if changed == 0:
        return Proposal(
            proposal_id=proposal_id,
            proposal_fingerprint=f"remote-noop-{local_event.uid}",
            outcome=ProposalOutcome.NO_CHANGE,
            engine_mode=EngineMode.RULES,
            target_event_id=local_event.id,
            target_event_uid=local_event.uid,
            target_summary=local_event.summary,
            base_version=local_event.version,
            base_snapshot=local_snap,
            field_changes=field_changes,
            warnings=["Bản lịch cục bộ đã khớp hoàn toàn với lịch ngoài."],
        )

    outcome = (
        ProposalOutcome.PROPOSE_CANCEL
        if live_remote_event.status == EventStatus.CANCELLED
        and local_event.status != EventStatus.CANCELLED
        else ProposalOutcome.PROPOSE_UPDATE
    )
    time_changed = (not _same_sync_value("start_at", local_event.start_at, live_remote_event.start_at)) or (
        not _same_sync_value("end_at", local_event.end_at, live_remote_event.end_at)
    )
    conflicts = (
        _find_schedule_conflicts(local_event, live_remote_event.start_at, live_remote_event.end_at, all_events)
        if time_changed and outcome != ProposalOutcome.PROPOSE_CANCEL
        else []
    )
    alt_slots = []
    suggested_reply_vi = None
    if conflicts:
        try:
            ps = datetime.fromisoformat(live_remote_event.start_at)
            pe = datetime.fromisoformat(live_remote_event.end_at)
            dur = max(15, int((pe - ps).total_seconds() // 60))
            fs = find_alternative_free_slots(
                all_events,
                live_remote_event.start_at,
                dur,
                timezone_name=local_event.timezone or "Asia/Ho_Chi_Minh",
                exclude_event_id=local_event.id,
                max_suggestions=3,
                conflicts=conflicts,
            )
            alt_slots = fs.suggestions
            suggested_reply_vi = fs.reply_draft_vi or None
        except Exception:
            alt_slots = []

    return Proposal(
        proposal_id=proposal_id,
        proposal_fingerprint=_compute_fingerprint(local_event.uid, field_changes),
        outcome=outcome,
        engine_mode=EngineMode.RULES,
        target_event_id=local_event.id,
        target_event_uid=local_event.uid,
        target_summary=local_event.summary,
        base_version=local_event.version,
        base_snapshot=local_snap,
        field_changes=field_changes,
        conflicts=conflicts,
        alternative_slots=alt_slots,
        suggested_reply_vi=suggested_reply_vi,
        warnings=[
            f"Đề xuất đồng bộ chiều về từ {provider} — cần bạn xem và duyệt (hỗ trợ Hoàn tác)."
        ],
    )
