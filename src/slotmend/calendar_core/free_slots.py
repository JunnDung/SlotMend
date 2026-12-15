"""Deterministic, RRULE/EXDATE/DST-aware free-slot recommender for conflict resolution.

Never mutates any event; returns read-only alternative non-conflicting slots and a
ready-to-copy Vietnamese chat reply when a proposed reschedule collides with another event.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from slotmend.calendar_core.recurrence import expand_event_occurrences
from slotmend.contracts import (
    CalendarEvent,
    EventStatus,
    FreeSlotsResult,
    FreeSlotSuggestion,
    ScheduleConflict,
)

_VN_WEEKDAYS = {
    0: "Thứ Hai",
    1: "Thứ Ba",
    2: "Thứ Tư",
    3: "Thứ Năm",
    4: "Thứ Sáu",
    5: "Thứ Bảy",
    6: "Chủ Nhật",
}


def _is_nonexistent_dst_wall_time(naive_dt: datetime, zone: ZoneInfo) -> bool:
    aware = naive_dt.replace(tzinfo=zone, fold=0)
    rt = aware.astimezone(UTC).astimezone(zone)
    return (
        rt.year != naive_dt.year
        or rt.month != naive_dt.month
        or rt.day != naive_dt.day
        or rt.hour != naive_dt.hour
        or rt.minute != naive_dt.minute
    )


def _format_slot_vi(start_dt: datetime, end_dt: datetime) -> str:
    wd = _VN_WEEKDAYS[start_dt.weekday()]
    if start_dt.date() == end_dt.date():
        return f"{wd}, {start_dt.strftime('%d/%m/%Y')} {start_dt.strftime('%H:%M')}–{end_dt.strftime('%H:%M')}"
    return (
        f"{wd}, {start_dt.strftime('%d/%m/%Y %H:%M')}–"
        f"{_VN_WEEKDAYS[end_dt.weekday()]}, {end_dt.strftime('%d/%m/%Y %H:%M')}"
    )


def _collect_merged_busy_intervals(
    all_events: list[CalendarEvent],
    window_start_utc: datetime,
    window_end_utc: datetime,
    *,
    exclude_event_id: str | None = None,
    buffer_minutes: int = 0,
) -> list[tuple[datetime, datetime]]:
    buf = timedelta(minutes=max(0, buffer_minutes))
    raw_intervals: list[tuple[datetime, datetime]] = []

    excluded_parent_uid: str | None = None
    if exclude_event_id is not None:
        for ev in all_events:
            if ev.id == exclude_event_id:
                excluded_parent_uid = ev.parent_uid
                break

    # Group detached exceptions by parent_uid so recurring expansion skips overridden instances
    detached_by_parent: dict[str, set[datetime]] = {}
    for ev in all_events:
        if ev.parent_uid and ev.recurrence_id:
            try:
                rec_dt = datetime.fromisoformat(ev.recurrence_id)
                detached_by_parent.setdefault(ev.parent_uid, set()).add(
                    rec_dt.astimezone(UTC) if rec_dt.tzinfo else rec_dt.replace(tzinfo=UTC)
                )
            except ValueError:
                pass

    for ev in all_events:
        if ev.status == EventStatus.CANCELLED:
            continue
        if exclude_event_id is not None and ev.id == exclude_event_id:
            continue
        if excluded_parent_uid is not None and ev.uid == excluded_parent_uid:
            continue
        occs = expand_event_occurrences(
            ev,
            window_start_utc - buf,
            window_end_utc + buf,
            overridden_recurrence_ids=detached_by_parent.get(ev.uid),
        )
        for occ_start, occ_end in occs:
            s_utc = occ_start.astimezone(UTC) - buf
            e_utc = occ_end.astimezone(UTC) + buf
            if e_utc > window_start_utc and s_utc < window_end_utc:
                raw_intervals.append((s_utc, e_utc))

    if not raw_intervals:
        return []
    raw_intervals.sort(key=lambda pair: pair[0])
    merged: list[tuple[datetime, datetime]] = [raw_intervals[0]]
    for s, e in raw_intervals[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def _overlaps_any(
    start_utc: datetime,
    end_utc: datetime,
    busy: list[tuple[datetime, datetime]],
) -> bool:
    for b_start, b_end in busy:
        if b_start >= end_utc:
            break
        if b_end > start_utc:
            return True
    return False


def build_vietnamese_conflict_reply(
    desired_start: datetime,
    suggestions: list[FreeSlotSuggestion],
    conflicts: list[ScheduleConflict] | None = None,
) -> str:
    if not suggestions:
        return ""
    desired_hm = desired_start.strftime("%H:%M")
    if conflicts:
        conflict_names = ", ".join(dict.fromkeys(c.conflicting_summary for c in conflicts[:2]))
        prefix = f"Khung giờ {desired_hm} bị trùng lịch ({conflict_names}); "
    else:
        prefix = f"Khung giờ {desired_hm} chưa thuận tiện; "
    labels = [s.display_label for s in suggestions[:3]]
    options = labels[0] if len(labels) == 1 else "; ".join(labels[:-1]) + f" hoặc {labels[-1]}"
    return f"{prefix}mình gợi ý chuyển sang khung giờ trống gần nhất: {options} nhé?"


def find_alternative_free_slots(
    all_events: list[CalendarEvent],
    desired_start_iso: str,
    duration_minutes: int,
    *,
    timezone_name: str = "Asia/Ho_Chi_Minh",
    exclude_event_id: str | None = None,
    max_suggestions: int = 3,
    search_days: int = 3,
    work_start_hour: int = 7,
    work_end_hour: int = 22,
    buffer_minutes: int = 0,
    conflicts: list[ScheduleConflict] | None = None,
) -> FreeSlotsResult:
    """Find up to `max_suggestions` nearest non-conflicting time slots respecting RRULE/EXDATE/DST."""
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("Asia/Ho_Chi_Minh")
        timezone_name = "Asia/Ho_Chi_Minh"

    desired_dt = datetime.fromisoformat(desired_start_iso)
    if desired_dt.tzinfo is None:
        desired_dt = desired_dt.replace(tzinfo=zone)
    else:
        desired_dt = desired_dt.astimezone(zone)

    desired_utc = desired_dt.astimezone(UTC)
    dur = timedelta(minutes=max(5, duration_minutes))

    # Build day search range: same day (0), +1 .. +search_days, and -1 (if search_days >= 1)
    day_offsets: list[int] = [0]
    for offset in range(1, search_days + 1):
        day_offsets.append(offset)
        if offset == 1:
            day_offsets.append(-1)

    min_day: date = desired_dt.date() + timedelta(days=min(day_offsets))
    max_day: date = desired_dt.date() + timedelta(days=max(day_offsets))
    win_start_utc = datetime(min_day.year, min_day.month, min_day.day, 0, 0, tzinfo=zone).astimezone(UTC) - timedelta(hours=2)
    win_end_utc = datetime(max_day.year, max_day.month, max_day.day, 23, 59, tzinfo=zone).astimezone(UTC) + timedelta(hours=2)

    busy = _collect_merged_busy_intervals(
        all_events,
        win_start_utc,
        win_end_utc,
        exclude_event_id=exclude_event_id,
        buffer_minutes=buffer_minutes,
    )

    # Collect exact busy-end boundaries (local time) so odd-minute free gaps are considered too
    extra_starts_by_date: dict[date, set[tuple[int, int]]] = {}
    for _, b_end in busy:
        local_end = b_end.astimezone(zone)
        extra_starts_by_date.setdefault(local_end.date(), set()).add((local_end.hour, local_end.minute))

    # Allow evening events (e.g., 19:00-21:00) to search slightly past work_end_hour if desired end exceeds it
    effective_end_hour = max(work_end_hour, min(23, (desired_dt + dur).hour + 1))

    scored_candidates: list[tuple[tuple[int, int, int], datetime, datetime]] = []

    for d_off in day_offsets:
        cand_date = desired_dt.date() + timedelta(days=d_off)
        hm_set: set[tuple[int, int]] = set()
        for hr in range(work_start_hour, effective_end_hour):
            for mn in (0, 15, 30, 45):
                hm_set.add((hr, mn))
        for hr, mn in extra_starts_by_date.get(cand_date, set()):
            if work_start_hour <= hr < effective_end_hour:
                hm_set.add((hr, mn))

        for hr, mn in sorted(hm_set):
            naive_start = datetime(cand_date.year, cand_date.month, cand_date.day, hr, mn)
            if _is_nonexistent_dst_wall_time(naive_start, zone):
                continue
            cand_start = naive_start.replace(tzinfo=zone, fold=0)
            cand_start_utc = cand_start.astimezone(UTC)
            cand_end_utc = cand_start_utc + dur
            cand_end = cand_end_utc.astimezone(zone)

            # Respect evening cutoff on the same local day
            day_limit = datetime(cand_date.year, cand_date.month, cand_date.day, effective_end_hour, 0, tzinfo=zone)
            if cand_end > day_limit + timedelta(minutes=30):
                continue

            if _overlaps_any(cand_start_utc, cand_end_utc, busy):
                continue

            delta_sec = int((cand_start_utc - desired_utc).total_seconds())
            same_day_rank = 0 if d_off == 0 else (1 if d_off > 0 else 2)
            # Prefer forward shift slightly over backward shift at equal distance
            tie_backward = 1 if delta_sec < 0 else 0
            # For next-day slots, prefer matching the desired clock time closely
            clock_diff = abs((hr * 60 + mn) - (desired_dt.hour * 60 + desired_dt.minute))
            distance_rank = abs(delta_sec) if d_off == 0 else (abs(d_off) * 86400 + clock_diff * 60)
            scored_candidates.append(((same_day_rank, distance_rank, tie_backward), cand_start, cand_end))

    scored_candidates.sort(key=lambda item: item[0])

    suggestions: list[FreeSlotSuggestion] = []
    chosen_starts_utc: list[datetime] = []
    min_spacing_sec = max(30 * 60, min(60 * 60, int(dur.total_seconds() // 2)))

    for _, c_start, c_end in scored_candidates:
        c_start_utc = c_start.astimezone(UTC)
        if any(abs((c_start_utc - prev).total_seconds()) < min_spacing_sec for prev in chosen_starts_utc):
            continue
        delta_mins = int(round((c_start_utc - desired_utc).total_seconds() / 60))
        same_day = c_start.date() == desired_dt.date()
        if same_day:
            if delta_mins > 0:
                reason = f"Cùng ngày, muộn hơn {delta_mins} phút (không trùng lịch khác)."
            elif delta_mins < 0:
                reason = f"Cùng ngày, sớm hơn {abs(delta_mins)} phút (không trùng lịch khác)."
            else:
                reason = "Cùng ngày, không trùng lịch khác."
        else:
            day_diff = (c_start.date() - desired_dt.date()).days
            reason = (
                f"Sau {day_diff} ngày, gần khung giờ mong muốn (không trùng lịch khác)."
                if day_diff > 0
                else f"Trước {abs(day_diff)} ngày, gần khung giờ mong muốn (không trùng lịch khác)."
            )

        suggestions.append(
            FreeSlotSuggestion(
                start_at=c_start.isoformat(),
                end_at=c_end.isoformat(),
                display_label=_format_slot_vi(c_start, c_end),
                delta_minutes=delta_mins,
                same_day=same_day,
                reason=reason,
            )
        )
        chosen_starts_utc.append(c_start_utc)
        if len(suggestions) >= max_suggestions:
            break

    reply = build_vietnamese_conflict_reply(desired_dt, suggestions, conflicts)
    return FreeSlotsResult(
        desired_start_at=desired_dt.isoformat(),
        duration_minutes=duration_minutes,
        timezone=timezone_name,
        suggestions=suggestions,
        reply_draft_vi=reply,
    )
