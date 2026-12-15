"""Local schedule analytics, faceted Vietnamese search, and import-time conflict detection.

Reuses RFC 5545 RRULE / EXDATE / RECURRENCE-ID / DST expansion so recurring overlaps
are detected accurately without ever mutating user events.
"""

from __future__ import annotations

import unicodedata
from datetime import UTC, date, datetime, timedelta

from slotmend.calendar_core.recurrence import expand_event_occurrences
from slotmend.contracts import (
    CalendarConflictPair,
    CalendarEvent,
    CalendarStats,
    EventStatus,
    RevisionRecord,
)

VN_WEEKDAYS = [
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
]


def _fold_vi(text: str) -> str:
    """Fold Vietnamese diacritics and Đ/đ for forgiving local search."""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", replaced)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def filter_events(
    events: list[CalendarEvent],
    *,
    q: str | None = None,
    status: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    recurring: bool | None = None,
    has_reminder: bool | None = None,
    timezone: str | None = None,
    source_calendar: str | None = None,
) -> list[CalendarEvent]:
    """Filter calendar events using diacritic-insensitive Vietnamese search and structured facets."""
    q_folded = _fold_vi(q.strip()) if q and q.strip() else ""
    status_upper = status.strip().upper() if status and status.strip() else ""
    tz_clean = timezone.strip() if timezone and timezone.strip() else ""
    cal_clean = source_calendar.strip().lower() if source_calendar and source_calendar.strip() else ""

    start_bound: date | None = None
    end_bound: date | None = None
    if from_date and from_date.strip():
        start_bound = date.fromisoformat(from_date.strip()[:10])
    if to_date and to_date.strip():
        end_bound = date.fromisoformat(to_date.strip()[:10])

    out: list[CalendarEvent] = []
    for ev in events:
        if status_upper and ev.status.value != status_upper:
            continue
        if recurring is not None and ev.is_recurring != recurring:
            continue
        if has_reminder is not None:
            ev_has_rem = (ev.relative_reminder_minutes is not None) or bool(ev.fixed_reminders)
            if ev_has_rem != has_reminder:
                continue
        if tz_clean and ev.timezone != tz_clean:
            continue
        if cal_clean and (ev.source_calendar or "default").lower() != cal_clean:
            continue
        if start_bound is not None or end_bound is not None:
            try:
                ev_day = datetime.fromisoformat(ev.start_at).date()
            except ValueError:
                continue
            if start_bound is not None and ev_day < start_bound:
                continue
            if end_bound is not None and ev_day > end_bound:
                continue
        if q_folded:
            haystack = _fold_vi(f"{ev.summary} {ev.location} {ev.notes}")
            if q_folded not in haystack:
                continue
        out.append(ev)
    return out


def detect_calendar_conflicts(
    events: list[CalendarEvent],
    *,
    window_days: int = 30,
    cross_calendar_only: bool = False,
) -> list[CalendarConflictPair]:
    """Detect all overlapping active occurrence pairs (including RRULE/EXDATE/RECURRENCE-ID/DST)."""
    active = [e for e in events if e.status != EventStatus.CANCELLED]
    if len(active) < 2:
        return []

    parsed_starts: list[datetime] = []
    parsed_ends: list[datetime] = []
    for ev in active:
        try:
            parsed_starts.append(datetime.fromisoformat(ev.start_at))
            parsed_ends.append(datetime.fromisoformat(ev.end_at))
        except ValueError:
            continue
    if not parsed_starts:
        return []

    win_start = min(dt.astimezone(UTC) for dt in parsed_starts) - timedelta(days=1)
    max_concrete = max(dt.astimezone(UTC) for dt in parsed_ends)
    win_end = min(
        max(max_concrete + timedelta(days=1), win_start + timedelta(days=window_days)),
        win_start + timedelta(days=max(window_days, 60)),
    )

    # Map RECURRENCE-ID overrides per parent UID so overridden slots don't double-fire
    overridden_by_parent: dict[str, set[datetime]] = {}
    for ev in events:
        if ev.parent_uid and ev.recurrence_id:
            try:
                overridden_by_parent.setdefault(ev.parent_uid, set()).add(
                    datetime.fromisoformat(ev.recurrence_id)
                )
            except ValueError:
                continue

    # Collect concrete intervals (start_utc, end_utc, orig_start, orig_end, event)
    intervals: list[tuple[datetime, datetime, datetime, datetime, CalendarEvent]] = []
    for ev in active:
        occs = expand_event_occurrences(
            ev,
            win_start,
            win_end,
            overridden_recurrence_ids=overridden_by_parent.get(ev.uid),
            max_occurrences=128,
        )
        for occ_start, occ_end in occs:
            if occ_end > occ_start:
                intervals.append(
                    (occ_start.astimezone(UTC), occ_end.astimezone(UTC), occ_start, occ_end, ev)
                )

    intervals.sort(key=lambda item: (item[0], item[1]))

    conflicts: list[CalendarConflictPair] = []
    seen_pairs: set[tuple[str, str, int]] = set()
    n = len(intervals)
    for i in range(n):
        s_a_utc, e_a_utc, s_a, _e_a, ev_a = intervals[i]
        for j in range(i + 1, n):
            s_b_utc, e_b_utc, _s_b, _e_b, ev_b = intervals[j]
            if s_b_utc >= e_a_utc:
                break
            if ev_a.uid == ev_b.uid:
                continue
            ov_start_utc = max(s_a_utc, s_b_utc)
            ov_end_utc = min(e_a_utc, e_b_utc)
            ov_mins = int((ov_end_utc - ov_start_utc).total_seconds() // 60)
            if ov_mins <= 0:
                continue
            pair_uids = sorted((ev_a.uid, ev_b.uid))
            dedup_key = (pair_uids[0], pair_uids[1], int(ov_start_utc.timestamp()))
            if dedup_key in seen_pairs:
                continue
            seen_pairs.add(dedup_key)

            is_cross = (ev_a.source_calendar or "default") != (ev_b.source_calendar or "default")
            if cross_calendar_only and not is_cross:
                continue

            display_tz = s_a.tzinfo or UTC
            ov_start_local = ov_start_utc.astimezone(display_tz)
            ov_end_local = ov_end_utc.astimezone(display_tz)
            cal_tag = (
                f" [{ev_a.source_calendar} ↔ {ev_b.source_calendar}]"
                if is_cross
                else ""
            )
            conflicts.append(
                CalendarConflictPair(
                    event_a_id=ev_a.id,
                    event_a_uid=ev_a.uid,
                    event_a_summary=ev_a.summary,
                    event_a_calendar=ev_a.source_calendar or "default",
                    event_b_id=ev_b.id,
                    event_b_uid=ev_b.uid,
                    event_b_summary=ev_b.summary,
                    event_b_calendar=ev_b.source_calendar or "default",
                    is_cross_calendar=is_cross,
                    overlap_start=ov_start_local.isoformat(),
                    overlap_end=ov_end_local.isoformat(),
                    overlap_minutes=ov_mins,
                    message=(
                        f"'{ev_a.summary}' trùng {ov_mins} phút với '{ev_b.summary}'{cal_tag} "
                        f"({ov_start_local.strftime('%d/%m/%Y %H:%M')}–{ov_end_local.strftime('%H:%M')})."
                    ),
                )
            )
    return conflicts


def compute_calendar_stats(
    events: list[CalendarEvent],
    revisions: list[RevisionRecord],
) -> CalendarStats:
    """Compute local-only calendar summary statistics and active conflict diagnostics."""
    active_events = [e for e in events if e.status != EventStatus.CANCELLED]
    cancelled_events = [e for e in events if e.status == EventStatus.CANCELLED]
    recurring_events = [e for e in events if e.is_recurring]
    detached_exceptions = [e for e in events if e.recurrence_id]
    with_reminders = [
        e for e in active_events if (e.relative_reminder_minutes is not None) or bool(e.fixed_reminders)
    ]
    floating_tz = [e for e in events if not e.has_explicit_timezone]

    total_seconds = 0.0
    by_weekday: dict[str, int] = {name: 0 for name in VN_WEEKDAYS}
    tz_set: set[str] = set()
    calendars_count: dict[str, int] = {}

    for ev in active_events:
        tz_set.add(ev.timezone)
        cal_key = ev.source_calendar or "default"
        calendars_count[cal_key] = calendars_count.get(cal_key, 0) + 1
        try:
            st = datetime.fromisoformat(ev.start_at)
            en = datetime.fromisoformat(ev.end_at)
            if en > st:
                total_seconds += (en - st).total_seconds()
            by_weekday[VN_WEEKDAYS[st.weekday()]] += 1
        except ValueError:
            continue

    busiest_weekday = ""
    if active_events:
        top_day, top_cnt = max(by_weekday.items(), key=lambda kv: kv[1])
        if top_cnt > 0:
            busiest_weekday = f"{top_day} ({top_cnt} cuộc hẹn)"

    conflicts = detect_calendar_conflicts(events)
    cross_count = sum(1 for c in conflicts if c.is_cross_calendar)
    active_revs = [r for r in revisions if not r.undone and r.action != "UNDO"]

    return CalendarStats(
        total_events=len(events),
        active_events=len(active_events),
        cancelled_events=len(cancelled_events),
        recurring_events=len(recurring_events),
        detached_exceptions=len(detached_exceptions),
        events_with_reminders=len(with_reminders),
        floating_timezone_events=len(floating_tz),
        total_scheduled_hours=round(total_seconds / 3600.0, 2),
        busiest_weekday=busiest_weekday,
        events_by_weekday=by_weekday,
        timezones_used=sorted(tz_set),
        calendars_count=calendars_count,
        conflict_count=len(conflicts),
        cross_calendar_conflict_count=cross_count,
        conflict_pairs=conflicts,
        active_revisions_count=len(active_revs),
        total_revisions_count=len(revisions),
    )
