"""Timing accuracy, deduplication, and wall-clock jitter benchmark for local reminders."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from slotmend.contracts import CalendarEvent, EventStatus, FixedReminder, ScheduledReminder
from slotmend.reminders.scheduler import LocalReminderWorker, compute_upcoming_reminders


def _ev(
    uid: str,
    summary: str,
    start_at: str,
    end_at: str,
    *,
    tz: str = "Asia/Ho_Chi_Minh",
    rel_min: int | None = None,
    fixed: list[FixedReminder] | None = None,
    status: EventStatus = EventStatus.CONFIRMED,
    is_recurring: bool = False,
    rrule: str | None = None,
    exdates: list[str] | None = None,
    parent_uid: str | None = None,
    recurrence_id: str | None = None,
) -> CalendarEvent:
    return CalendarEvent(
        id=f"id-{uid}",
        uid=uid,
        summary=summary,
        start_at=start_at,
        end_at=end_at,
        timezone=tz,
        status=status,
        relative_reminder_minutes=rel_min,
        fixed_reminders=fixed or [],
        is_recurring=is_recurring,
        rrule=rrule,
        exdates=exdates or [],
        parent_uid=parent_uid,
        recurrence_id=recurrence_id,
    )


def run_reminder_benchmark() -> dict[str, object]:
    results: list[dict[str, object]] = []

    def record(cid: str, ok: bool, detail: str) -> None:
        results.append({"case_id": cid, "passed": ok, "detail": detail})

    # 1. Exact relative reminder fire time (30m before 19:00 -> 18:30)
    ev1 = _ev("e1", "Ăn tối", "2026-04-10T19:00:00+07:00", "2026-04-10T21:00:00+07:00", rel_min=30)
    now1 = datetime.fromisoformat("2026-04-10T18:30:00+07:00")
    r1 = compute_upcoming_reminders([ev1], now1, window_minutes=0, lookback_minutes=1)
    record(
        "rem_01_exact_relative_30m",
        len(r1) == 1 and r1[0].fire_at == "2026-04-10T18:30:00+07:00" and r1[0].seconds_until_fire == 0,
        f"count={len(r1)} fire={r1[0].fire_at if r1 else None}",
    )

    # 2. Not yet due (18:29 -> window_minutes=0 must NOT fire)
    now2 = datetime.fromisoformat("2026-04-10T18:29:00+07:00")
    r2 = compute_upcoming_reminders([ev1], now2, window_minutes=0, lookback_minutes=1)
    record("rem_02_not_premature_1m_early", len(r2) == 0, f"count={len(r2)}")

    # 3. Rescheduling event shifts relative reminder fire time automatically (19:00 -> 20:00 => fire 19:30)
    ev1_moved = ev1.model_copy(
        update={"start_at": "2026-04-10T20:00:00+07:00", "end_at": "2026-04-10T22:00:00+07:00"}
    )
    r3_old = compute_upcoming_reminders([ev1_moved], now1, window_minutes=0, lookback_minutes=5)
    r3_new = compute_upcoming_reminders(
        [ev1_moved], datetime.fromisoformat("2026-04-10T19:30:00+07:00"), window_minutes=0, lookback_minutes=1
    )
    record(
        "rem_03_reschedule_updates_fire_time",
        len(r3_old) == 0 and len(r3_new) == 1 and r3_new[0].fire_at == "2026-04-10T19:30:00+07:00",
        f"old={len(r3_old)} new={len(r3_new)}",
    )

    # 4. Cancelled event suppresses reminder completely
    ev_cancel = ev1.model_copy(update={"status": EventStatus.CANCELLED})
    r4 = compute_upcoming_reminders([ev_cancel], now1, window_minutes=60, lookback_minutes=5)
    record("rem_04_cancelled_suppressed", len(r4) == 0, f"count={len(r4)}")

    # 5. Fixed VALARM duration (-PT15M) evaluated read-only
    ev_fix = _ev(
        "e5",
        "Họp đối tác",
        "2026-04-10T10:00:00+07:00",
        "2026-04-10T11:00:00+07:00",
        fixed=[FixedReminder(trigger="-PT15M", description="Nhắc cố định")],
    )
    r5 = compute_upcoming_reminders(
        [ev_fix], datetime.fromisoformat("2026-04-10T09:45:00+07:00"), window_minutes=0, lookback_minutes=1
    )
    record(
        "rem_05_fixed_valarm_duration",
        len(r5) == 1 and r5[0].kind == "FIXED" and r5[0].offset_minutes == 15,
        f"count={len(r5)} kind={r5[0].kind if r5 else None}",
    )

    # 6. Fixed VALARM absolute UTC trigger evaluated cleanly
    ev_abs = _ev(
        "e6",
        "Chuyến bay",
        "2026-04-10T15:00:00+07:00",
        "2026-04-10T17:00:00+07:00",
        fixed=[FixedReminder(trigger="20260410T060000Z", description="Ra sân bay")],
    )
    r6 = compute_upcoming_reminders(
        [ev_abs], datetime.fromisoformat("2026-04-10T13:00:00+07:00"), window_minutes=0, lookback_minutes=1
    )
    record(
        "rem_06_fixed_valarm_absolute_utc",
        len(r6) == 1 and r6[0].fire_at == "2026-04-10T13:00:00+07:00",
        f"count={len(r6)} fire={r6[0].fire_at if r6 else None}",
    )

    # 7. Recurring RRULE fires on Week +3 occurrence
    ev_rr = _ev(
        "rr1",
        "Standup Tuần",
        "2026-04-01T09:00:00+07:00",
        "2026-04-01T09:30:00+07:00",
        rel_min=15,
        is_recurring=True,
        rrule="FREQ=WEEKLY;BYDAY=WE",
        exdates=["2026-04-15T09:00:00+07:00"],
    )
    r7 = compute_upcoming_reminders(
        [ev_rr], datetime.fromisoformat("2026-04-22T08:45:00+07:00"), window_minutes=0, lookback_minutes=1
    )
    record(
        "rem_07_rrule_future_occurrence_fires",
        len(r7) == 1 and r7[0].event_start_at == "2026-04-22T09:00:00+07:00",
        f"count={len(r7)}",
    )

    # 8. EXDATE excluded occurrence does NOT fire reminder
    r8 = compute_upcoming_reminders(
        [ev_rr], datetime.fromisoformat("2026-04-15T08:45:00+07:00"), window_minutes=0, lookback_minutes=1
    )
    record("rem_08_exdate_suppresses_reminder", len(r8) == 0, f"count={len(r8)}")

    # 9. RECURRENCE-ID moved occurrence suppresses old fire time and fires at new time
    ev_override = _ev(
        "rr1#rec=2026-04-08T09:00:00+07:00",
        "Standup Tuần (Dời)",
        "2026-04-08T11:00:00+07:00",
        "2026-04-08T11:30:00+07:00",
        rel_min=15,
        parent_uid="rr1",
        recurrence_id="2026-04-08T09:00:00+07:00",
    )
    r9_old = compute_upcoming_reminders(
        [ev_rr, ev_override],
        datetime.fromisoformat("2026-04-08T08:45:00+07:00"),
        window_minutes=0,
        lookback_minutes=1,
    )
    r9_new = compute_upcoming_reminders(
        [ev_rr, ev_override],
        datetime.fromisoformat("2026-04-08T10:45:00+07:00"),
        window_minutes=0,
        lookback_minutes=1,
    )
    record(
        "rem_09_recurrence_id_shifts_reminder",
        len(r9_old) == 0 and len(r9_new) == 1 and r9_new[0].fire_at == "2026-04-08T10:45:00+07:00",
        f"old={len(r9_old)} new={len(r9_new)}",
    )

    # 10. DST spring-forward accuracy (America/New_York weekly 09:00 -> fires 08:30 EDT after DST)
    ev_ny = _ev(
        "ny1",
        "NY Sync",
        "2026-03-02T09:00:00-05:00",
        "2026-03-02T10:00:00-05:00",
        tz="America/New_York",
        rel_min=30,
        is_recurring=True,
        rrule="FREQ=WEEKLY;BYDAY=MO",
    )
    r10 = compute_upcoming_reminders(
        [ev_ny], datetime.fromisoformat("2026-03-16T08:30:00-04:00"), window_minutes=0, lookback_minutes=1
    )
    record(
        "rem_10_dst_spring_forward_wall_clock",
        len(r10) == 1 and r10[0].fire_at == "2026-03-16T08:30:00-04:00",
        f"count={len(r10)} fire={r10[0].fire_at if r10 else None}",
    )

    # 11. Deduplication: fired_keys marks already_fired=True and worker never double-notifies
    fired_events: list[ScheduledReminder] = []
    worker = LocalReminderWorker(
        events_provider=lambda: [ev1],
        notifier=fired_events.append,
        clock=lambda: now1,
    )
    d1 = worker.tick()
    d2 = worker.tick()
    record(
        "rem_11_worker_zero_duplicate_fires",
        len(d1) == 1 and len(d2) == 0 and len(fired_events) == 1,
        f"tick1={len(d1)} tick2={len(d2)} total={len(fired_events)}",
    )

    # 12. Sorting order by earliest fire_at across multiple events
    ev_late = _ev("el", "Tối muộn", "2026-04-10T22:00:00+07:00", "2026-04-10T23:00:00+07:00", rel_min=30)
    ev_early = _ev("ee", "Sáng sớm", "2026-04-10T08:00:00+07:00", "2026-04-10T09:00:00+07:00", rel_min=15)
    r12 = compute_upcoming_reminders(
        [ev_late, ev_early], datetime.fromisoformat("2026-04-10T07:00:00+07:00"), window_minutes=1440
    )
    record(
        "rem_12_sorted_chronologically",
        len(r12) == 2 and r12[0].event_uid == "ee" and r12[1].event_uid == "el",
        f"order={[r.event_uid for r in r12]}",
    )

    # 13. Long-lead reminder (-P1D = 1440m) caught cleanly
    ev_1d = _ev(
        "e1d",
        "Hạn nộp hồ sơ",
        "2026-04-12T09:00:00+07:00",
        "2026-04-12T10:00:00+07:00",
        fixed=[FixedReminder(trigger="-P1D", description="Trước 1 ngày")],
    )
    r13 = compute_upcoming_reminders(
        [ev_1d], datetime.fromisoformat("2026-04-11T09:00:00+07:00"), window_minutes=0, lookback_minutes=1
    )
    record("rem_13_long_lead_1day_trigger", len(r13) == 1 and r13[0].offset_minutes == 1440, f"count={len(r13)}")

    # 14. Live wall-clock worker timing accuracy (target fire 150ms ahead, 10ms poll)
    tz_vn = ZoneInfo("Asia/Ho_Chi_Minh")
    now_real = datetime.now(tz_vn)
    target_fire = now_real + timedelta(milliseconds=150)
    live_ev = _ev(
        "live-1",
        "Live Timing Test",
        (target_fire + timedelta(minutes=10)).isoformat(),
        (target_fire + timedelta(minutes=40)).isoformat(),
        rel_min=10,
    )
    fired_at_holder: list[datetime] = []
    done_evt = threading.Event()

    def _on_live_fire(_rem: ScheduledReminder) -> None:
        fired_at_holder.append(datetime.now(tz_vn))
        done_evt.set()

    live_worker = LocalReminderWorker(
        events_provider=lambda: [live_ev],
        notifier=_on_live_fire,
        poll_interval_seconds=0.01,
        lookback_minutes=1,
    )
    live_worker.start()
    try:
        fired_ok = done_evt.wait(timeout=2.0)
    finally:
        live_worker.stop()

    jitter_ms = (
        round((fired_at_holder[0] - target_fire).total_seconds() * 1000.0, 2)
        if fired_at_holder
        else -1.0
    )
    record(
        "rem_14_live_wallclock_jitter_under_150ms",
        fired_ok and 0.0 <= jitter_ms < 150.0,
        f"fired={fired_ok} jitter_ms={jitter_ms}",
    )

    # 15. Snooze shifts fire_at cleanly without altering event or fixed VALARM
    snooze_key = f"{ev1.uid}|{ev1.start_at}|RELATIVE|-30m"
    snooze_target = "2026-04-10T18:45:00+07:00"
    r15 = compute_upcoming_reminders(
        [ev1],
        datetime.fromisoformat("2026-04-10T18:45:00+07:00"),
        window_minutes=0,
        lookback_minutes=2,
        reminder_actions={snooze_key: ("SNOOZED", snooze_target)},
    )
    record(
        "rem_15_snooze_shifts_fire_time",
        len(r15) == 1 and r15[0].fire_at == snooze_target and r15[0].snoozed_until == snooze_target,
        f"fire_at={r15[0].fire_at if r15 else None}",
    )

    # 16. Dismiss suppresses current occurrence cleanly
    r16 = compute_upcoming_reminders(
        [ev1],
        datetime.fromisoformat("2026-04-10T18:30:00+07:00"),
        window_minutes=60,
        lookback_minutes=5,
        reminder_actions={snooze_key: ("DISMISSED", None)},
    )
    record("rem_16_dismiss_suppresses_occurrence", len(r16) == 0, f"remaining={len(r16)}")

    # 17. Rescheduling event auto-rearms a previously dismissed relative reminder
    ev1_moved = ev1.model_copy(
        update={
            "start_at": "2026-04-10T20:00:00+07:00",
            "end_at": "2026-04-10T21:00:00+07:00",
        }
    )
    r17 = compute_upcoming_reminders(
        [ev1_moved],
        datetime.fromisoformat("2026-04-10T19:30:00+07:00"),
        window_minutes=0,
        lookback_minutes=2,
        reminder_actions={snooze_key: ("DISMISSED", None)},
    )
    record(
        "rem_17_reschedule_auto_rearms_dismissed",
        len(r17) == 1 and r17[0].fire_at == "2026-04-10T19:30:00+07:00",
        f"count={len(r17)}",
    )

    # 18. SQLite schema v7 persistence + encrypted .smbak backup preserves snooze & dismiss
    import tempfile

    from slotmend.calendar_core.backup import decrypt_backup_payload, encrypt_backup_payload
    from slotmend.calendar_core.store import CalendarStore

    with tempfile.TemporaryDirectory() as tmp_s:
        st1 = CalendarStore(Path(tmp_s) / "s1.db")
        st2 = CalendarStore(Path(tmp_s) / "s2.db")
        try:
            st1.import_events([ev1], [])
            st1.snooze_reminder(snooze_key, snooze_target)
            st1.dismiss_reminder("other-key|dismissed")
            blob = encrypt_backup_payload(st1.export_state_snapshot(), "BackupPass#2026")
            st2.restore_state_snapshot(decrypt_backup_payload(blob, "BackupPass#2026"))
            acts = st2.get_reminder_actions()
            ok18 = (
                st1.schema_version >= 7
                and acts.get(snooze_key) == ("SNOOZED", snooze_target)
                and acts.get("other-key|dismissed") == ("DISMISSED", None)
            )
            record("rem_18_schema_v7_and_smbak_roundtrip", ok18, f"schema_v={st1.schema_version} acts={len(acts)}")
        finally:
            st1.close()
            st2.close()

    # 19. API POST /api/reminders/snooze & /dismiss + zero PII in API logs
    import logging

    from fastapi.testclient import TestClient

    from slotmend.api.app import create_app

    log_lines: list[str] = []

    class _BufHandler(logging.Handler):
        def emit(self, rec: logging.LogRecord) -> None:
            log_lines.append(self.format(rec))

    api_log = logging.getLogger("slotmend.api")
    bh = _BufHandler()
    api_log.addHandler(bh)
    api_log.setLevel(logging.INFO)
    try:
        with tempfile.TemporaryDirectory() as tmp_api, TestClient(
            create_app(db_path=Path(tmp_api) / "api_rem.db")
        ) as cli:
            cli.post("/api/calendar/load-demo")
            prop = cli.post(
                "/api/proposals/analyze",
                json={
                    "chat_text": "Minh: Ăn tối nhóm sản phẩm giữ 19h, nhớ rời nhà trước 30 phút nhé.",
                    "reference_date": "2026-12-15",
                    "timezone": "Asia/Ho_Chi_Minh",
                },
            ).json()
            cli.post("/api/proposals/apply", json={"proposal_id": prop["proposal_id"]})
            up = cli.get(
                "/api/reminders/upcoming",
                params={"within_minutes": 120, "now_iso": "2026-12-18T18:00:00+07:00"},
            ).json()
            rel_key = next(r["reminder_key"] for r in up if r["kind"] == "RELATIVE")
            sn = cli.post(
                "/api/reminders/snooze",
                json={"reminder_key": rel_key, "snooze_minutes": 20, "now_iso": "2026-12-18T18:30:00+07:00"},
            )
            due_sn = cli.post(
                "/api/reminders/check-due",
                json={"now_iso": "2026-12-18T18:50:00+07:00", "lookback_minutes": 2},
            ).json()
            dm = cli.post("/api/reminders/dismiss", json={"reminder_key": rel_key})
            up_after = cli.get(
                "/api/reminders/upcoming",
                params={"within_minutes": 120, "now_iso": "2026-12-18T18:00:00+07:00"},
            ).json()
            joined = "\n".join(log_lines)
            ok19 = (
                sn.status_code == 200
                and len(due_sn["due_reminders"]) == 1
                and due_sn["due_reminders"][0]["snoozed_until"] == "2026-12-18T18:50:00+07:00"
                and dm.status_code == 200
                and all(r["reminder_key"] != rel_key for r in up_after)
                and "Ăn tối nhóm sản phẩm" not in joined
            )
            record("rem_19_api_snooze_dismiss_zero_pii", ok19, f"due_snoozed={len(due_sn['due_reminders'])}")
    finally:
        api_log.removeHandler(bh)

    # 20. Offline CLI `slotmend reminders` list -> --snooze -> --dismiss
    from slotmend.cli import main as cli_main

    with tempfile.TemporaryDirectory() as tmp_cli:
        db_cli = Path(tmp_cli) / "cli_rem.db"
        st_cli = CalendarStore(db_cli)
        try:
            st_cli.import_events([ev1], [])
        finally:
            st_cli.close()
        rc_list = cli_main(
            ["reminders", "--within-minutes", "120", "--now-iso", "2026-04-10T18:00:00+07:00", "--db-path", str(db_cli), "--json"]
        )
        rc_sn = cli_main(
            [
                "reminders",
                "--snooze",
                snooze_key,
                "--minutes",
                "15",
                "--now-iso",
                "2026-04-10T18:30:00+07:00",
                "--db-path",
                str(db_cli),
                "--json",
            ]
        )
        rc_dm = cli_main(["reminders", "--dismiss", snooze_key, "--db-path", str(db_cli), "--json"])
        st_cli2 = CalendarStore(db_cli)
        try:
            acts_cli = st_cli2.get_reminder_actions()
        finally:
            st_cli2.close()
        record(
            "rem_20_cli_reminders_snooze_dismiss",
            rc_list == 0 and rc_sn == 0 and rc_dm == 0 and acts_cli.get(snooze_key) == ("DISMISSED", None),
            f"rc=({rc_list},{rc_sn},{rc_dm})",
        )

    # 21-26. Multi-tier relative reminders ([-60, -20]), additive merge, per-tier snooze/dismiss, reschedule, clear+undo & schema v8 .smbak
    with tempfile.TemporaryDirectory() as tmp_mt, TestClient(
        create_app(db_path=Path(tmp_mt) / "multi_tier.db")
    ) as cli_mt:
        cli_mt.post("/api/calendar/load-demo")
        # 21. Single chat extracts TWO relative tiers (-60m prep & -20m leave) while preserving fixed VALARM
        p21 = cli_mt.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Ăn tối nhóm sản phẩm giữ 19h nhé, nhắc trước 1 tiếng để chuẩn bị và rời nhà trước 20 phút nha.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        ap21 = cli_mt.post("/api/proposals/apply", json={"proposal_id": p21["proposal_id"]}).json()
        evs21 = cli_mt.get("/api/events").json()
        din21 = next(e for e in evs21 if e["uid"] == "demo-dinner-fri@slotmend.local")
        up21 = cli_mt.get(
            "/api/reminders/upcoming",
            params={"within_minutes": 120, "now_iso": "2026-12-18T17:50:00+07:00"},
        ).json()
        rel_offsets_21 = sorted(r["offset_minutes"] for r in up21 if r["event_uid"] == din21["uid"] and r["kind"] == "RELATIVE")
        record(
            "rem_21_multi_tier_single_chat_60m_and_20m",
            ap21["status"] == "APPLIED"
            and din21["relative_reminder_minutes"] == 20
            and din21["extra_relative_reminders"] == [60]
            and rel_offsets_21 == [20, 60]
            and len(din21["fixed_reminders"]) >= 1,
            f"rel={rel_offsets_21} fixed={len(din21['fixed_reminders'])}",
        )

        # 22. Additive chat ("thêm nhắc trước 10 phút nữa") appends 3rd tier [60, 20, 10] without dropping 60 or 20
        p22 = cli_mt.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Lan: Ăn tối nhóm sản phẩm thêm nhắc trước 10 phút nữa nhé.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        ap22 = cli_mt.post("/api/proposals/apply", json={"proposal_id": p22["proposal_id"]}).json()
        din22 = next(e for e in cli_mt.get("/api/events").json() if e["uid"] == "demo-dinner-fri@slotmend.local")
        record(
            "rem_22_additive_reminder_preserves_existing_tiers",
            ap22["status"] == "APPLIED"
            and din22["relative_reminder_minutes"] == 10
            and din22["extra_relative_reminders"] == [60, 20],
            f"primary={din22['relative_reminder_minutes']} extra={din22['extra_relative_reminders']}",
        )

        # 23. Snoozing/dismissing -60m tier leaves -20m & -10m tiers completely independent
        up23_before = cli_mt.get(
            "/api/reminders/upcoming",
            params={"within_minutes": 120, "now_iso": "2026-12-18T17:50:00+07:00"},
        ).json()
        key_60 = next(r["reminder_key"] for r in up23_before if r["kind"] == "RELATIVE" and r["offset_minutes"] == 60)
        cli_mt.post(
            "/api/reminders/snooze",
            json={"reminder_key": key_60, "snooze_minutes": 15, "now_iso": "2026-12-18T18:00:00+07:00"},
        )
        up23_sn = cli_mt.get(
            "/api/reminders/upcoming",
            params={"within_minutes": 120, "now_iso": "2026-12-18T17:50:00+07:00"},
        ).json()
        sn_60 = next(r for r in up23_sn if r["reminder_key"] == key_60)
        rem_20 = next(r for r in up23_sn if r["kind"] == "RELATIVE" and r["offset_minutes"] == 20)
        cli_mt.post("/api/reminders/dismiss", json={"reminder_key": key_60})
        up23_dm = cli_mt.get(
            "/api/reminders/upcoming",
            params={"within_minutes": 120, "now_iso": "2026-12-18T17:50:00+07:00"},
        ).json()
        dm_offsets = sorted(r["offset_minutes"] for r in up23_dm if r["event_uid"] == din22["uid"] and r["kind"] == "RELATIVE")
        record(
            "rem_23_independent_snooze_and_dismiss_per_tier",
            sn_60["snoozed_until"] is not None
            and rem_20["snoozed_until"] is None
            and dm_offsets == [10, 20],
            f"after_dismiss_offsets={dm_offsets}",
        )

        # 24. Rescheduling event shifts ALL relative tiers (-60, -20, -10) automatically while preserving fixed VALARM
        p24 = cli_mt.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Ăn tối nhóm sản phẩm chốt dời sang 20h30 nhé.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        cli_mt.post("/api/proposals/apply", json={"proposal_id": p24["proposal_id"]})
        up24 = cli_mt.get(
            "/api/reminders/upcoming",
            params={"within_minutes": 120, "now_iso": "2026-12-18T19:20:00+07:00"},
        ).json()
        fires_24 = {
            r["offset_minutes"]: r["fire_at"]
            for r in up24
            if r["event_uid"] == din22["uid"] and r["kind"] == "RELATIVE"
        }
        record(
            "rem_24_reschedule_shifts_all_relative_tiers",
            fires_24.get(60, "").startswith("2026-12-18T19:30")
            and fires_24.get(20, "").startswith("2026-12-18T20:10")
            and fires_24.get(10, "").startswith("2026-12-18T20:20"),
            f"fires={fires_24}",
        )

        # 25. Clearing relative reminders wipes all relative tiers (keeps fixed VALARM) and Undo restores ALL tiers!
        p25 = cli_mt.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "An: Ăn tối nhóm sản phẩm bỏ nhắc tương đối đi nhé.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        ap25 = cli_mt.post("/api/proposals/apply", json={"proposal_id": p25["proposal_id"]}).json()
        din25_cleared = next(e for e in cli_mt.get("/api/events").json() if e["uid"] == "demo-dinner-fri@slotmend.local")
        und25 = cli_mt.post("/api/revisions/undo", json={"revision_id": ap25["revision_id"]}).json()
        din25_undone = next(e for e in cli_mt.get("/api/events").json() if e["uid"] == "demo-dinner-fri@slotmend.local")
        record(
            "rem_25_clear_all_tiers_and_undo_restores_all",
            din25_cleared["relative_reminder_minutes"] is None
            and din25_cleared["extra_relative_reminders"] == []
            and len(din25_cleared["fixed_reminders"]) >= 1
            and und25["status"] == "UNDONE"
            and din25_undone["relative_reminder_minutes"] == 10
            and din25_undone["extra_relative_reminders"] == [60, 20],
            f"undone_primary={din25_undone['relative_reminder_minutes']} extra={din25_undone['extra_relative_reminders']}",
        )

        # 26. Schema v8 & encrypted .smbak backup/restore preserves extra_relative_reminders 100%
        integ = cli_mt.get("/api/storage/integrity").json()
        bak = cli_mt.post("/api/backup/export", json={"passphrase": "MultiTierPass#2026"}).content
        cli_mt.delete("/api/calendar/wipe")
        cli_mt.post(
            "/api/backup/restore",
            files={"file": ("mt.smbak", bak, "application/octet-stream")},
            data={"passphrase": "MultiTierPass#2026"},
        )
        din26 = next(e for e in cli_mt.get("/api/events").json() if e["uid"] == "demo-dinner-fri@slotmend.local")
        record(
            "rem_26_schema_v8_and_smbak_preserves_extra_tiers",
            integ["schema_version"] >= 8
            and din26["relative_reminder_minutes"] == 10
            and din26["extra_relative_reminders"] == [60, 20],
            f"schema_v={integ['schema_version']} extra={din26['extra_relative_reminders']}",
        )

        # 27. Exporting .ics copy emits ALL relative tiers (-PT60M, -PT20M, -PT10M) + fixed VALARM intact
        from slotmend.calendar_core.ics_codec import export_ics_copy, parse_ics_bytes

        ev_list_27 = [CalendarEvent.model_validate(e) for e in cli_mt.get("/api/events").json()]
        exported_27 = export_ics_copy(ev_list_27)
        ics_txt = exported_27.ics_content
        has_all_triggers = (
            "-PT10M" in ics_txt
            and "-PT20M" in ics_txt
            and ("-PT1H" in ics_txt or "-PT60M" in ics_txt)
            and "20261218T020000Z" in ics_txt
        )
        record(
            "rem_27_ics_export_emits_all_multitier_valarms",
            has_all_triggers,
            f"valarm_count={ics_txt.count('BEGIN:VALARM')}",
        )

        # 28. Roundtrip parsing the exported .ics preserves primary, extra_relative_reminders & fixed VALARM 100%
        rt_events, _ = parse_ics_bytes(ics_txt.encode("utf-8"))
        rt_din = next((e for e in rt_events if e.uid == "demo-dinner-fri@slotmend.local"), None)
        record(
            "rem_28_ics_roundtrip_preserves_multitier_and_fixed_valarms",
            rt_din is not None
            and rt_din.relative_reminder_minutes == 10
            and rt_din.extra_relative_reminders == [60, 20]
            and len(rt_din.fixed_reminders) == 1,
            f"rt_primary={rt_din.relative_reminder_minutes if rt_din else None} rt_extra={rt_din.extra_relative_reminders if rt_din else None} rt_fixed={len(rt_din.fixed_reminders) if rt_din else 0}",
        )

        # 29. Natural Vietnamese multi-day & 2h+30m chained leads ('nhắc trước 2 ngày', 'báo trước 2 tiếng và 30 phút')
        p29a = cli_mt.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Gọi điện đối tác kỹ thuật giữ 20h, nhắc trước 2 ngày và 30 phút nha.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        ch29a = {fc["field"]: str(fc["after"] or "") for fc in p29a.get("field_changes", []) if fc["kind"] == "CHANGE"}
        p29b = cli_mt.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Lan: Họp rà soát giao diện giữ 14h, báo trước 2 tiếng với 30 phút nhé.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        ch29b = {fc["field"]: str(fc["after"] or "") for fc in p29b.get("field_changes", []) if fc["kind"] == "CHANGE"}
        record(
            "rem_29_natural_vietnamese_multiday_and_2h_chained_leads",
            p29a["outcome"] == "PROPOSE_UPDATE"
            and ch29a.get("relative_reminder_minutes") == "30"
            and ch29a.get("extra_relative_reminders_csv") == "2880"
            and p29b["outcome"] == "PROPOSE_UPDATE"
            and ch29b.get("relative_reminder_minutes") == "30"
            and ch29b.get("extra_relative_reminders_csv") == "120",
            f"a={ch29a} b={ch29b}",
        )

        # 30. Cancelling an event suppresses ALL relative & fixed reminders, and Undo restores all tiers cleanly
        p30 = cli_mt.post(
            "/api/proposals/analyze",
            json={
                "chat_text": "Minh: Ăn tối nhóm sản phẩm chốt hủy lịch nhé mọi người.",
                "reference_date": "2026-12-15",
                "timezone": "Asia/Ho_Chi_Minh",
            },
        ).json()
        ap30 = cli_mt.post("/api/proposals/apply", json={"proposal_id": p30["proposal_id"]}).json()
        up30_cancelled = [
            r
            for r in cli_mt.get(
                "/api/reminders/upcoming",
                params={"within_minutes": 180, "now_iso": "2026-12-18T19:00:00+07:00"},
            ).json()
            if r["event_uid"] == "demo-dinner-fri@slotmend.local"
        ]
        und30 = cli_mt.post("/api/revisions/undo", json={"revision_id": ap30["revision_id"]}).json()
        up30_restored = [
            r
            for r in cli_mt.get(
                "/api/reminders/upcoming",
                params={"within_minutes": 180, "now_iso": "2026-12-18T19:00:00+07:00"},
            ).json()
            if r["event_uid"] == "demo-dinner-fri@slotmend.local" and r["kind"] == "RELATIVE"
        ]
        record(
            "rem_30_cancelled_event_suppresses_all_tiers_and_undo_restores",
            len(up30_cancelled) == 0 and und30["status"] == "UNDONE" and len(up30_restored) == 3,
            f"cancelled={len(up30_cancelled)} restored_tiers={len(up30_restored)}",
        )

        # 31. Offline CLI `slotmend reminders --json` surfaces all multi-tier relative reminders cleanly
        import io
        from contextlib import redirect_stdout

        from slotmend.cli import main as cli_main

        buf31 = io.StringIO()
        with redirect_stdout(buf31):
            rc31 = cli_main(
                [
                    "reminders",
                    "--db",
                    str(Path(tmp_mt) / "multi_tier.db"),
                    "--within-minutes",
                    "180",
                    "--now-iso",
                    "2026-12-18T19:00:00+07:00",
                    "--json",
                ]
            )
        cli_items_31 = json.loads(buf31.getvalue()) if rc31 == 0 else []
        cli_offsets_31 = sorted(
            r["offset_minutes"]
            for r in cli_items_31
            if r["event_uid"] == "demo-dinner-fri@slotmend.local" and r["kind"] == "RELATIVE"
        )
        record(
            "rem_31_cli_reminders_json_lists_multitier",
            rc31 == 0 and cli_offsets_31 == [10, 20, 60],
            f"rc={rc31} offsets={cli_offsets_31}",
        )

        # 32. DST spring-forward boundary (America/New_York 2026-03-08 03:30 EDT = UTC-04:00):
        #     -60m fires at 01:30 EST (UTC-05:00, exactly 3600s before), NOT non-existent 02:30!
        ev_dst = CalendarEvent(
            id="ev-dst-ny",
            uid="dst-ny@slotmend.local",
            summary="Họp đối tác New York DST",
            start_at="2026-03-08T03:30:00-04:00",
            end_at="2026-03-08T04:30:00-04:00",
            timezone="America/New_York",
            relative_reminder_minutes=15,
            extra_relative_reminders=[60],
        )
        r32 = compute_upcoming_reminders(
            [ev_dst],
            datetime.fromisoformat("2026-03-08T01:00:00-05:00"),
            window_minutes=180,
            lookback_minutes=0,
        )
        by_off_32 = {r.offset_minutes: r.fire_at for r in r32 if r.kind == "RELATIVE"}
        # 03:30 EDT == 07:30 UTC; -60m == 06:30 UTC == 01:30-05:00; -15m == 07:15 UTC == 03:15-04:00
        dt_60 = datetime.fromisoformat(by_off_32[60]) if 60 in by_off_32 else None
        dt_15 = datetime.fromisoformat(by_off_32[15]) if 15 in by_off_32 else None
        ev_start_utc = datetime.fromisoformat(ev_dst.start_at)
        ok32 = (
            dt_60 is not None
            and dt_15 is not None
            and int((ev_start_utc - dt_60).total_seconds()) == 3600
            and int((ev_start_utc - dt_15).total_seconds()) == 900
        )
        record(
            "rem_32_dst_spring_forward_exact_utc_relative_tiers",
            ok32,
            f"fires={by_off_32}",
        )

    passed = sum(1 for r in results if r["passed"])
    failures = [r for r in results if not r["passed"]]
    return {
        "total": len(results),
        "passed": passed,
        "failed": len(failures),
        "live_jitter_ms": jitter_ms,
        "failures": failures,
    }


if __name__ == "__main__":
    report = run_reminder_benchmark()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    out = Path("D:/temp/reminder_bench_last.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
