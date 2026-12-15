"""RFC 5545 RRULE / EXDATE / RECURRENCE-ID occurrence expansion for conflict detection."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrulestr  # type: ignore[import-untyped]

from slotmend.contracts import CalendarEvent

DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"
_UNTIL_RE = re.compile(r"(?:^|;)UNTIL=([0-9T]+Z?)", re.IGNORECASE)
_COUNT_RE = re.compile(r"(?:^|;)COUNT=(\d+)", re.IGNORECASE)
_INTERVAL_RE = re.compile(r"(?:^|;)INTERVAL=(-?\d+)", re.IGNORECASE)


def _safe_zone(tz_name: str, fallback_tz: timezone | ZoneInfo | None) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if fallback_tz is not None:
            return fallback_tz
        return ZoneInfo(DEFAULT_TIMEZONE)


def _normalize_rrule_for_local_wallclock(
    rrule_str: str,
    zone: ZoneInfo | timezone,
) -> str | None:
    """Sanitize RRULE string and normalize UNTIL into naive local wall-clock for dateutil."""
    cleaned = rrule_str.strip()
    if cleaned.upper().startswith("RRULE:"):
        cleaned = cleaned[6:].strip()
    if not cleaned:
        return None

    # Guard against non-positive INTERVAL or COUNT that could hang or crash dateutil
    iv_m = _INTERVAL_RE.search(cleaned)
    if iv_m and int(iv_m.group(1)) <= 0:
        return None
    cnt_m = _COUNT_RE.search(cleaned)
    if cnt_m and int(cnt_m.group(1)) <= 0:
        return None

    def _replace_until(match: re.Match[str]) -> str:
        raw_val = match.group(1).upper()
        prefix = match.group(0)[: match.group(0).upper().index("UNTIL=")]
        try:
            if raw_val.endswith("Z"):
                utc_dt = datetime.strptime(raw_val, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                local_naive = utc_dt.astimezone(zone).replace(tzinfo=None)
                return f"{prefix}UNTIL={local_naive.strftime('%Y%m%dT%H%M%S')}"
            if "T" in raw_val:
                # Already floating local timestamp
                datetime.strptime(raw_val, "%Y%m%dT%H%M%S")
                return f"{prefix}UNTIL={raw_val}"
            # Date-only UNTIL: include full local day
            d = datetime.strptime(raw_val, "%Y%m%d")
            return f"{prefix}UNTIL={d.strftime('%Y%m%d')}T235959"
        except ValueError:
            return match.group(0)

    return _UNTIL_RE.sub(_replace_until, cleaned)


def _to_utc_epoch(dt: datetime) -> int:
    return int(round(dt.astimezone(UTC).timestamp()))


def expand_event_occurrences(
    event: CalendarEvent,
    window_start: datetime,
    window_end: datetime,
    overridden_recurrence_ids: set[datetime] | None = None,
    max_occurrences: int = 256,
) -> list[tuple[datetime, datetime]]:
    """Return concrete (start, end) occurrences overlapping [window_start, window_end].

    Expands RFC 5545 RRULE in the event's local wall-clock timezone so DST shifts preserve
    local wall-clock time, then removes EXDATE exclusions and RECURRENCE-ID overrides.
    """
    ev_start = datetime.fromisoformat(event.start_at)
    ev_end = datetime.fromisoformat(event.end_at)
    duration = max(timedelta(0), ev_end - ev_start)

    if (
        not event.is_recurring
        or not event.rrule
        or event.rrule in ("RDATE", "RECURRENCE-ID")
    ):
        if ev_start < window_end and ev_end > window_start:
            return [(ev_start, ev_end)]
        return []

    zone = _safe_zone(event.timezone, ev_start.tzinfo if isinstance(ev_start.tzinfo, (ZoneInfo, timezone)) else None)
    normalized_rule = _normalize_rrule_for_local_wallclock(event.rrule, zone)
    if not normalized_rule:
        if ev_start < window_end and ev_end > window_start:
            return [(ev_start, ev_end)]
        return []

    # Build exclusion sets (exact UTC epoch and local wall-clock date/time for safety)
    excluded_epochs: set[int] = set()
    for ex_iso in event.exdates:
        try:
            excluded_epochs.add(_to_utc_epoch(datetime.fromisoformat(ex_iso)))
        except ValueError:
            continue
    if overridden_recurrence_ids:
        for rec_dt in overridden_recurrence_ids:
            excluded_epochs.add(_to_utc_epoch(rec_dt))

    local_start_naive = ev_start.astimezone(zone).replace(tzinfo=None)
    # Pad search window by event duration + 1 day on both sides to catch cross-midnight & TZ edges
    pad = duration + timedelta(days=1)
    search_start_naive = (window_start.astimezone(zone) - pad).replace(tzinfo=None)
    search_end_naive = (window_end.astimezone(zone) + timedelta(days=1)).replace(tzinfo=None)

    # Guard against absurdly distant search spans for pathological inputs
    if search_end_naive < local_start_naive:
        return []

    try:
        rule = rrulestr(normalized_rule, dtstart=local_start_naive, ignoretz=True)
        raw_hits = rule.between(search_start_naive, search_end_naive, inc=True)
    except (ValueError, TypeError, OverflowError):
        if ev_start < window_end and ev_end > window_start:
            return [(ev_start, ev_end)]
        return []

    occurrences: list[tuple[datetime, datetime]] = []
    for occ_naive in raw_hits:
        if len(occurrences) >= max_occurrences:
            break
        occ_start = occ_naive.replace(tzinfo=zone)
        occ_epoch = _to_utc_epoch(occ_start)
        if occ_epoch in excluded_epochs:
            continue
        occ_end = occ_start + duration
        if occ_start < window_end and occ_end > window_start:
            occurrences.append((occ_start, occ_end))

    return occurrences
