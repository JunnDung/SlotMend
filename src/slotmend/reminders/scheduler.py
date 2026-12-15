"""Deterministic local reminder scheduler & optional zero-telemetry Windows Toast bridge."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from slotmend.calendar_core.recurrence import expand_event_occurrences
from slotmend.contracts import CalendarEvent, EventStatus, ScheduledReminder

_ISO_DUR_RE = re.compile(
    r"^(?P<sign>[+-])?P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$",
    re.IGNORECASE,
)
_ABS_TRIG_RE = re.compile(r"^(\d{8}T\d{6}Z)$")


def _parse_fixed_trigger_fire_time(trigger: str, occ_start: datetime) -> tuple[datetime, int] | None:
    """Resolve an RFC 5545 VALARM TRIGGER string to (fire_at, offset_minutes)."""
    raw = trigger.strip()
    m_dur = _ISO_DUR_RE.match(raw)
    if m_dur and any(m_dur.group(k) for k in ("days", "hours", "minutes", "seconds")):
        sign = -1 if m_dur.group("sign") == "-" else 1
        delta = timedelta(
            days=int(m_dur.group("days") or 0),
            hours=int(m_dur.group("hours") or 0),
            minutes=int(m_dur.group("minutes") or 0),
            seconds=int(m_dur.group("seconds") or 0),
        )
        signed = delta * sign
        fire_at = occ_start + signed
        offset_mins = int(round((occ_start - fire_at).total_seconds() / 60.0))
        return fire_at, offset_mins

    m_abs = _ABS_TRIG_RE.match(raw)
    if m_abs:
        try:
            abs_dt = datetime.strptime(m_abs.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            fire_at = abs_dt.astimezone(occ_start.tzinfo or UTC)
            offset_mins = int(round((occ_start - fire_at).total_seconds() / 60.0))
            return fire_at, offset_mins
        except ValueError:
            return None
    return None


def compute_upcoming_reminders(
    events: list[CalendarEvent],
    now: datetime,
    *,
    window_minutes: int = 1440,
    lookback_minutes: int = 5,
    fired_keys: set[str] | None = None,
    reminder_actions: dict[str, tuple[str, str | None]] | None = None,
) -> list[ScheduledReminder]:
    """Compute all scheduled reminders whose fire_at lies in [now - lookback, now + window].

    - Respects RRULE expansion, EXDATE exclusions, and RECURRENCE-ID overrides.
    - Suppresses CANCELLED events and DISMISSED reminders automatically.
    - Honors SNOOZED overrides without mutating calendar events or fixed VALARMs.
    - Recomputes relative reminders cleanly whenever an event is rescheduled.
    """
    fired = fired_keys or set()
    actions = reminder_actions or {}
    now_aware = now if now.tzinfo is not None else now.replace(tzinfo=ZoneInfo("Asia/Ho_Chi_Minh"))
    fire_low = now_aware - timedelta(minutes=max(0, lookback_minutes))
    fire_high = now_aware + timedelta(minutes=max(0, window_minutes))

    # Build RECURRENCE-ID override suppression map (including CANCELLED overrides!)
    overrides_by_parent: dict[str, set[datetime]] = {}
    for ev in events:
        if ev.parent_uid and ev.recurrence_id:
            try:
                overrides_by_parent.setdefault(ev.parent_uid, set()).add(
                    datetime.fromisoformat(ev.recurrence_id)
                )
            except ValueError:
                continue

    reminders: list[ScheduledReminder] = []
    # Pad occurrence search forward by up to 7 days so long-lead reminders (e.g. -P1D) are caught
    occ_search_start = fire_low - timedelta(days=1)
    occ_search_end = fire_high + timedelta(days=7)

    for ev in events:
        if ev.status == EventStatus.CANCELLED:
            continue
        if ev.relative_reminder_minutes is None and not ev.fixed_reminders:
            continue

        occurrences = expand_event_occurrences(
            ev,
            window_start=occ_search_start,
            window_end=occ_search_end,
            overridden_recurrence_ids=overrides_by_parent.get(ev.uid),
        )
        for occ_start, _occ_end in occurrences:
            occ_iso = occ_start.isoformat()
            # 1. Relative reminder (e.g., "rời nhà trước 30 phút")
            if ev.relative_reminder_minutes is not None:
                key = f"{ev.uid}|{occ_iso}|RELATIVE|-{ev.relative_reminder_minutes}m"
                act = actions.get(key)
                if act and act[0] == "DISMISSED":
                    pass
                else:
                    fire_at = occ_start - timedelta(minutes=ev.relative_reminder_minutes)
                    snoozed_until: str | None = None
                    if act and act[0] == "SNOOZED" and act[1]:
                        try:
                            fire_at = datetime.fromisoformat(act[1])
                            snoozed_until = act[1]
                        except ValueError:
                            snoozed_until = None
                    if fire_low <= fire_at <= fire_high:
                        secs = int(round((fire_at - now_aware).total_seconds()))
                        reminders.append(
                            ScheduledReminder(
                                reminder_key=key,
                                event_id=ev.id,
                                event_uid=ev.uid,
                                summary=ev.summary,
                                location=ev.location,
                                event_start_at=occ_iso,
                                fire_at=fire_at.isoformat(),
                                offset_minutes=ev.relative_reminder_minutes,
                                kind="RELATIVE",
                                seconds_until_fire=secs,
                                already_fired=key in fired,
                                snoozed_until=snoozed_until,
                            )
                        )

            # 2. Fixed reminders (read-only evaluation)
            for idx, fixed in enumerate(ev.fixed_reminders):
                parsed = _parse_fixed_trigger_fire_time(fixed.trigger, occ_start)
                if parsed is None:
                    continue
                fire_at, offset_mins = parsed
                key = f"{ev.uid}|{occ_iso}|FIXED|{idx}:{fixed.trigger}"
                act_f = actions.get(key)
                if act_f and act_f[0] == "DISMISSED":
                    continue
                snoozed_f: str | None = None
                if act_f and act_f[0] == "SNOOZED" and act_f[1]:
                    try:
                        fire_at = datetime.fromisoformat(act_f[1])
                        snoozed_f = act_f[1]
                    except ValueError:
                        snoozed_f = None
                if fire_low <= fire_at <= fire_high:
                    secs = int(round((fire_at - now_aware).total_seconds()))
                    reminders.append(
                        ScheduledReminder(
                            reminder_key=key,
                            event_id=ev.id,
                            event_uid=ev.uid,
                            summary=ev.summary,
                            location=ev.location,
                            event_start_at=occ_iso,
                            fire_at=fire_at.isoformat(),
                            offset_minutes=offset_mins,
                            kind="FIXED",
                            seconds_until_fire=secs,
                            already_fired=key in fired,
                            snoozed_until=snoozed_f,
                        )
                    )

    reminders.sort(key=lambda r: (datetime.fromisoformat(r.fire_at), r.summary, r.reminder_key))
    return reminders


def notify_windows_toast(title: str, body: str, timeout_seconds: float = 5.0) -> bool:
    """Dispatch a 100% local Windows Toast notification using built-in WinRT (no cloud/telemetry).

    Passes text via environment variables to avoid shell/PowerShell injection.
    Returns True if dispatched, False on non-Windows OS or unavailable shell.
    """
    if platform.system() != "Windows":
        return False

    ps_script = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$title = [System.Security.SecurityElement]::Escape($env:SLOTMEND_TOAST_TITLE)
$body  = [System.Security.SecurityElement]::Escape($env:SLOTMEND_TOAST_BODY)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$title</text><text>$body</text></binding></visual></toast>")
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
"""
    env = os.environ.copy()
    env["SLOTMEND_TOAST_TITLE"] = title[:120]
    env["SLOTMEND_TOAST_BODY"] = body[:240]
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            env=env,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


class LocalReminderWorker:
    """Lightweight opt-in background reminder polling loop with injectable clock & notifier."""

    def __init__(
        self,
        events_provider: Callable[[], list[CalendarEvent]],
        notifier: Callable[[ScheduledReminder], None],
        *,
        clock: Callable[[], datetime] | None = None,
        poll_interval_seconds: float = 15.0,
        lookback_minutes: int = 2,
    ) -> None:
        self._events_provider = events_provider
        self._notifier = notifier
        self._clock = clock or (lambda: datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")))
        self._poll_interval = max(0.005, poll_interval_seconds)
        self._lookback_minutes = lookback_minutes
        self._fired: set[str] = set()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> list[ScheduledReminder]:
        now = self._clock()
        due = compute_upcoming_reminders(
            self._events_provider(),
            now,
            window_minutes=0,
            lookback_minutes=self._lookback_minutes,
            fired_keys=self._fired,
        )
        dispatched: list[ScheduledReminder] = []
        for rem in due:
            if rem.already_fired:
                continue
            self._fired.add(rem.reminder_key)
            self._notifier(rem)
            dispatched.append(rem)
        return dispatched

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                self.tick()
                self._stop_event.wait(self._poll_interval)

        self._thread = threading.Thread(target=_loop, name="slotmend-reminders", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
