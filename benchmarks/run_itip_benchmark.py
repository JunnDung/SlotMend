"""24-scenario RFC 5546 iTIP bidirectional (outbound + inbound diff/guard/CLI) benchmark."""

from __future__ import annotations

import json
import logging
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from icalendar import Calendar

from slotmend.api.app import create_app
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.calendar_core.itip import build_itip_message, inspect_itip_to_proposal
from slotmend.calendar_core.store import CalendarStore
from slotmend.cli import main as cli_main
from slotmend.contracts import (
    ApplyStatus,
    CalendarEvent,
    EventStatus,
    FieldKind,
    FixedReminder,
    ProposalOutcome,
    UndoStatus,
)


def _ev(
    uid: str = "itip-01@slotmend.local",
    summary: str = "Ăn tối nhóm sản phẩm",
    start_at: str = "2026-12-18T19:00:00+07:00",
    end_at: str = "2026-12-18T21:00:00+07:00",
    location: str = "Quán Bếp Xanh",
    *,
    status: EventStatus = EventStatus.CONFIRMED,
    sequence: int = 2,
    is_recurring: bool = False,
    rrule: str | None = None,
    parent_uid: str | None = None,
    recurrence_id: str | None = None,
    relative_reminder_minutes: int | None = 30,
    fixed_reminders: list[FixedReminder] | None = None,
) -> CalendarEvent:
    return CalendarEvent(
        id=f"id-{uid}",
        uid=uid,
        summary=summary,
        start_at=start_at,
        end_at=end_at,
        timezone="Asia/Ho_Chi_Minh",
        location=location,
        status=status,
        sequence=sequence,
        is_recurring=is_recurring,
        rrule=rrule,
        parent_uid=parent_uid,
        recurrence_id=recurrence_id,
        relative_reminder_minutes=relative_reminder_minutes,
        fixed_reminders=fixed_reminders or [],
    )


def run_itip_benchmark() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def record(name: str, fn: Any) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn()
            ok = True
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            ok = False
        checks.append(
            {
                "name": name,
                "passed": ok,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
                "detail": detail,
            }
        )

    # 1. AUTO chooses METHOD:REQUEST for confirmed update + DTSTAMP UTC + SEQUENCE >= 1
    def c01() -> str:
        res = build_itip_message(_ev(sequence=2))
        cal = Calendar.from_ical(res.ics_content.encode("utf-8"))
        assert str(cal.get("METHOD")) == "REQUEST"
        vev = next(c for c in cal.walk() if c.name == "VEVENT")
        assert str(vev.get("UID")) == "itip-01@slotmend.local"
        assert int(vev.get("SEQUENCE")) == 2
        assert vev.get("DTSTAMP") is not None
        assert str(vev.get("STATUS")) == "CONFIRMED"
        return f"method={res.method}, seq={res.sequence}"

    # 2. AUTO chooses METHOD:CANCEL + STATUS:CANCELLED for cancelled event & omits VALARM
    def c02() -> str:
        res = build_itip_message(_ev(status=EventStatus.CANCELLED, sequence=3, relative_reminder_minutes=30))
        cal = Calendar.from_ical(res.ics_content.encode("utf-8"))
        assert str(cal.get("METHOD")) == "CANCEL"
        vev = next(c for c in cal.walk() if c.name == "VEVENT")
        assert str(vev.get("STATUS")) == "CANCELLED"
        assert not [c for c in vev.subcomponents if c.name == "VALARM"]
        return "cancel_no_valarm=ok"

    # 3. Sequence bumped to >= 1 when modifying an event whose base sequence was 0
    def c03() -> str:
        res = build_itip_message(_ev(sequence=0), method="REQUEST")
        assert res.sequence == 1
        return f"min_seq_enforced={res.sequence}"

    # 4. PUBLISH method preserves sequence=0 cleanly
    def c04() -> str:
        res = build_itip_message(_ev(sequence=0), method="PUBLISH")
        assert res.method == "PUBLISH" and res.sequence == 0
        assert "METHOD:PUBLISH" in res.ics_content
        return "publish_seq0=ok"

    # 5. Detached single-occurrence exception uses parent_uid as UID + emits RECURRENCE-ID
    def c05() -> str:
        exc_ev = _ev(
            uid="master-weekly@slotmend.local#rec=2026-12-21T09:00:00+07:00",
            summary="Giao ban tuần (dời 1 buổi)",
            start_at="2026-12-21T10:00:00+07:00",
            end_at="2026-12-21T10:30:00+07:00",
            parent_uid="master-weekly@slotmend.local",
            recurrence_id="2026-12-21T09:00:00+07:00",
            sequence=1,
        )
        res = build_itip_message(exc_ev)
        cal = Calendar.from_ical(res.ics_content.encode("utf-8"))
        vev = next(c for c in cal.walk() if c.name == "VEVENT")
        assert res.is_detached_exception is True
        assert str(vev.get("UID")) == "master-weekly@slotmend.local"
        assert vev.get("RECURRENCE-ID") is not None
        assert vev.get("RRULE") is None
        return "detached_recurrence_id=ok"

    # 6. Recurring master series (RRULE without RECURRENCE-ID) MUST be rejected
    def c06() -> str:
        master = _ev(is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=MO")
        try:
            build_itip_message(master)
        except ValueError as exc:
            assert "RRULE" in str(exc)
            return "recurring_master_blocked=ok"
        raise AssertionError("Expected ValueError for recurring master")

    # 7. ORGANIZER + deduplicated ATTENDEE with PARTSTAT=NEEDS-ACTION & RSVP=TRUE
    def c07() -> str:
        res = build_itip_message(
            _ev(),
            organizer_email="lead@example.test",
            attendee_emails=["member1@example.test", "MEMBER1@example.test", "member2@example.test"],
        )
        assert "ORGANIZER:mailto:lead@example.test" in res.ics_content
        assert res.ics_content.count("member1@example.test") == 1
        assert "member2@example.test" in res.ics_content
        assert "RSVP=TRUE" in res.ics_content
        return "organizer_attendees_dedup=ok"

    # 8. CRLF / header injection in ORGANIZER / ATTENDEE rejected strictly
    def c08() -> str:
        for bad in ("a@example.test\r\nSUMMARY:Hacked", "not-an-email", "a@b.c;evil=1"):
            try:
                build_itip_message(_ev(), organizer_email=bad)
                raise AssertionError(f"Should reject {bad!r}")
            except ValueError:
                pass
        return "crlf_email_injection_blocked=ok"

    # 9. Preserves BOTH fixed VALARM and relative VALARM on REQUEST
    def c09() -> str:
        ev = _ev(
            relative_reminder_minutes=45,
            fixed_reminders=[FixedReminder(trigger="-PT2H", description="Chuẩn bị phòng")],
        )
        res = build_itip_message(ev)
        cal = Calendar.from_ical(res.ics_content.encode("utf-8"))
        alarms = [c for c in cal.walk() if c.name == "VALARM"]
        assert len(alarms) == 2
        return f"valarms_preserved={len(alarms)}"

    # 10. COMMENT sanitized (no raw newlines) & included
    def c10() -> str:
        res = build_itip_message(_ev(), comment="Chốt đổi quán\nnhé cả nhóm")
        assert "COMMENT:" in res.ics_content
        assert "Chốt đổi quán nhé cả nhóm" in res.ics_content
        return "comment_sanitized=ok"

    # 11. Round-trip re-import into SlotMend updates exact same event with ZERO duplicates
    def c11() -> str:
        with tempfile.TemporaryDirectory() as tmp:
            store = CalendarStore(Path(tmp) / "rt.db")
            try:
                orig = _ev(location="Quán Cũ", sequence=1)
                store.import_events([orig], [])
                updated = orig.model_copy(update={"location": "Quán Mới iTIP", "sequence": 2})
                itip = build_itip_message(updated)
                parsed, issues = parse_ics_bytes(itip.ics_content.encode("utf-8"))
                assert not issues and len(parsed) == 1
                imp = store.import_events(parsed, issues)
                assert imp.updated_count == 1 and imp.imported_count == 0
                all_evs = store.list_events()
                assert len(all_evs) == 1 and all_evs[0].location == "Quán Mới iTIP"
                return "zero_duplicate_reimport=ok"
            finally:
                store.close()

    # 12. Round-trip re-import of detached RECURRENCE-ID preserves master + exception cleanly
    def c12() -> str:
        exc_ev = _ev(
            uid="m1@slotmend.local#rec=2026-12-21T09:00:00+07:00",
            start_at="2026-12-21T10:30:00+07:00",
            end_at="2026-12-21T11:00:00+07:00",
            parent_uid="m1@slotmend.local",
            recurrence_id="2026-12-21T09:00:00+07:00",
        )
        itip = build_itip_message(exc_ev)
        parsed, issues = parse_ics_bytes(itip.ics_content.encode("utf-8"))
        assert not issues and len(parsed) == 1
        assert parsed[0].parent_uid == "m1@slotmend.local"
        assert parsed[0].recurrence_id is not None
        return "detached_roundtrip=ok"

    # 13. API POST /api/calendar/export-itip works E2E & blocks recurring master with 400
    def c13() -> str:
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "itip.db")) as c:
            c.post("/api/calendar/load-demo")
            evs = c.get("/api/events").json()
            normal = next(e for e in evs if not e["is_recurring"])
            recur = next(e for e in evs if e["is_recurring"])
            r_ok = c.post(
                "/api/calendar/export-itip",
                json={"event_id": normal["id"], "organizer_email": "host@example.test"},
            )
            assert r_ok.status_code == 200
            body = r_ok.json()
            assert body["method"] == "REQUEST" and "METHOD:REQUEST" in body["ics_content"]
            r_bad = c.post("/api/calendar/export-itip", json={"event_id": recur["id"]})
            assert r_bad.status_code == 400
            return f"api_ok={body['filename']}, recurring_400=ok"

    # 14. Privacy: API logs NEVER contain organizer/attendee emails or event summary
    def c14() -> str:
        log_buf: list[str] = []

        class _H(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                log_buf.append(self.format(record))

        api_log = logging.getLogger("slotmend.api")
        h = _H()
        api_log.addHandler(h)
        api_log.setLevel(logging.INFO)
        try:
            with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "priv.db")) as c:
                c.post("/api/calendar/load-demo")
                normal = next(e for e in c.get("/api/events").json() if not e["is_recurring"])
                r = c.post(
                    "/api/calendar/export-itip",
                    json={
                        "event_id": normal["id"],
                        "organizer_email": "secret.org@example.test",
                        "attendee_emails": ["secret.guest@example.test"],
                    },
                )
                assert r.status_code == 200
            joined = "\n".join(log_buf)
            assert "secret.org@example.test" not in joined
            assert "secret.guest@example.test" not in joined
            assert normal["summary"] not in joined
            return "zero_pii_in_logs=ok"
        finally:
            api_log.removeHandler(h)

    # 15. Inbound METHOD:REQUEST -> Proposal -> atomic apply -> idempotent re-apply -> undo
    def c15() -> str:
        with tempfile.TemporaryDirectory() as tmp:
            store = CalendarStore(Path(tmp) / "in15.db")
            try:
                orig = _ev(location="Quán Cũ", sequence=1)
                store.import_events([orig], [])
                updated = orig.model_copy(
                    update={
                        "start_at": "2026-12-18T20:00:00+07:00",
                        "end_at": "2026-12-18T22:00:00+07:00",
                        "location": "Quán Tre Xanh",
                        "sequence": 2,
                    }
                )
                itip = build_itip_message(updated, method="REQUEST")
                prop = inspect_itip_to_proposal(itip.ics_content.encode("utf-8"), store.list_events())
                assert prop.outcome == ProposalOutcome.PROPOSE_UPDATE
                changed = {fc.field for fc in prop.field_changes if fc.kind == FieldKind.CHANGE}
                assert changed == {"start_at", "end_at", "location"}
                store.save_proposal(prop)
                r1 = store.apply_proposal(prop.proposal_id)
                assert r1.status == ApplyStatus.APPLIED
                r2 = store.apply_proposal(prop.proposal_id)
                assert r2.status == ApplyStatus.ALREADY_APPLIED
                assert len(store.list_events()) == 1
                u = store.undo_revision(r1.revision_id or "")
                assert u.status == UndoStatus.UNDONE
                restored = store.list_events()[0]
                assert restored.location == "Quán Cũ" and restored.start_at == orig.start_at
                return "inbound_request_apply_idempotent_undo=ok"
            finally:
                store.close()

    # 16. Inbound METHOD:CANCEL requires explicit approval (PROPOSE_CANCEL, never auto-deletes)
    def c16() -> str:
        orig = _ev(sequence=1)
        cancelled_msg = build_itip_message(orig.model_copy(update={"status": EventStatus.CANCELLED, "sequence": 2}))
        prop = inspect_itip_to_proposal(cancelled_msg.ics_content.encode("utf-8"), [orig])
        assert prop.outcome == ProposalOutcome.PROPOSE_CANCEL
        status_fc = next(fc for fc in prop.field_changes if fc.field == "status")
        assert status_fc.kind == FieldKind.CHANGE and status_fc.after == "CANCELLED"
        return "inbound_cancel_approval_required=ok"

    # 17. Inbound METHOD:COUNTER preserves attendee COMMENT evidence + counter warning
    def c17() -> str:
        orig = _ev(sequence=2)
        counter_ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Test//VN\r\nMETHOD:COUNTER\r\n"
            "BEGIN:VEVENT\r\n"
            f"UID:{orig.uid}\r\n"
            "SEQUENCE:2\r\n"
            "DTSTAMP:20261215T100000Z\r\n"
            "DTSTART:20261218T133000Z\r\n"
            "DTEND:20261218T153000Z\r\n"
            f"SUMMARY:{orig.summary}\r\n"
            f"LOCATION:{orig.location}\r\n"
            "COMMENT:Đề xuất lùi 20h30 cho đỡ kẹt xe\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        prop = inspect_itip_to_proposal(counter_ics.encode("utf-8"), [orig])
        assert prop.outcome == ProposalOutcome.PROPOSE_UPDATE
        assert any("METHOD:COUNTER" in w for w in prop.warnings)
        start_fc = next(fc for fc in prop.field_changes if fc.field == "start_at")
        assert start_fc.kind == FieldKind.CHANGE
        assert any("kẹt xe" in ev.quote for ev in start_fc.evidence)
        return "inbound_counter_comment=ok"

    # 18. RFC 5546 §2.1.4 stale SEQUENCE (< current) rejected safely as NO_CHANGE
    def c18() -> str:
        local = _ev(location="Quán Đã Chốt Mới", sequence=4)
        stale_ev = local.model_copy(update={"location": "Quán Cũ Từ Tuần Trước", "sequence": 2})
        stale_msg = build_itip_message(stale_ev, method="REQUEST")
        prop = inspect_itip_to_proposal(stale_msg.ics_content.encode("utf-8"), [local])
        assert prop.outcome == ProposalOutcome.NO_CHANGE
        assert any("STALE_ITIP_SEQUENCE" in w for w in prop.warnings)
        return "stale_sequence_guarded=ok"

    # 19. Unknown UID NEVER auto-creates a new event (returns NEEDS_CLARIFICATION)
    def c19() -> str:
        existing = _ev(uid="known@slotmend.local")
        unknown = _ev(uid="stranger-99@slotmend.local")
        msg = build_itip_message(unknown, method="REQUEST")
        prop = inspect_itip_to_proposal(msg.ics_content.encode("utf-8"), [existing])
        assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        assert "ITIP_UNKNOWN_UID" in prop.clarification_reasons
        return "unknown_uid_no_autocreate=ok"

    # 20. Inbound update targeting recurring RRULE master without RECURRENCE-ID is blocked
    def c20() -> str:
        master = _ev(uid="weekly@slotmend.local", is_recurring=True, rrule="FREQ=WEEKLY;BYDAY=FR", sequence=1)
        raw_ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\n"
            "BEGIN:VEVENT\r\nUID:weekly@slotmend.local\r\nSEQUENCE:2\r\n"
            "DTSTART:20261218T130000Z\r\nDTEND:20261218T140000Z\r\n"
            "SUMMARY:Giao ban\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        prop = inspect_itip_to_proposal(raw_ics.encode("utf-8"), [master])
        assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        assert "UNSUPPORTED_RECURRING" in prop.clarification_reasons
        return "inbound_recurring_blocked=ok"

    # 21. Inbound METHOD:REQUEST colliding with another event reports conflict + free slots
    def c21() -> str:
        target = _ev(uid="t-conf@slotmend.local", start_at="2026-12-18T14:00:00+07:00", end_at="2026-12-18T15:00:00+07:00", sequence=1)
        other = _ev(uid="other-conf@slotmend.local", summary="Họp khách hàng", start_at="2026-12-18T16:00:00+07:00", end_at="2026-12-18T17:00:00+07:00", sequence=1)
        moved = target.model_copy(update={"start_at": "2026-12-18T16:15:00+07:00", "end_at": "2026-12-18T17:15:00+07:00", "sequence": 2})
        msg = build_itip_message(moved, method="REQUEST")
        prop = inspect_itip_to_proposal(msg.ics_content.encode("utf-8"), [target, other])
        assert prop.outcome == ProposalOutcome.PROPOSE_UPDATE
        assert len(prop.conflicts) == 1
        assert prop.conflicts[0].conflicting_event_uid == other.uid
        assert len(prop.alternative_slots) >= 1
        assert prop.suggested_reply_vi is not None
        return f"conflicts={len(prop.conflicts)}, alt_slots={len(prop.alternative_slots)}"

    # 22. Equivalent instant in UTC (Z) vs local (+07:00) produces NO_CHANGE (0 false diffs)
    def c22() -> str:
        local = _ev(start_at="2026-12-18T19:00:00+07:00", end_at="2026-12-18T21:00:00+07:00", sequence=2)
        utc_same = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\n"
            "BEGIN:VEVENT\r\n"
            f"UID:{local.uid}\r\nSEQUENCE:2\r\n"
            "DTSTART:20261218T120000Z\r\nDTEND:20261218T140000Z\r\n"
            f"SUMMARY:{local.summary}\r\nLOCATION:{local.location}\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        prop = inspect_itip_to_proposal(utc_same.encode("utf-8"), [local])
        assert prop.outcome == ProposalOutcome.NO_CHANGE
        return "tz_equivalent_no_false_diff=ok"

    # 23. API POST /api/calendar/inspect-itip + /apply E2E + zero PII in API logs
    def c23() -> str:
        log_buf: list[str] = []

        class _H2(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                log_buf.append(self.format(record))

        api_log = logging.getLogger("slotmend.api")
        h2 = _H2()
        api_log.addHandler(h2)
        api_log.setLevel(logging.INFO)
        try:
            with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "api23.db")) as c:
                c.post("/api/calendar/load-demo")
                normal = next(e for e in c.get("/api/events").json() if not e["is_recurring"])
                ev_obj = CalendarEvent.model_validate(normal)
                moved = ev_obj.model_copy(update={"location": "Quán Riêng Tư 999", "sequence": ev_obj.sequence + 1})
                itip = build_itip_message(moved, comment="Ghi chú riêng tư 888")
                r_ins = c.post("/api/calendar/inspect-itip", json={"ics_content": itip.ics_content})
                assert r_ins.status_code == 200
                prop_body = r_ins.json()
                assert prop_body["outcome"] == "PROPOSE_UPDATE"
                r_app = c.post("/api/proposals/apply", json={"proposal_id": prop_body["proposal_id"]})
                assert r_app.status_code == 200 and r_app.json()["status"] == "APPLIED"
                after = next(e for e in c.get("/api/events").json() if e["id"] == normal["id"])
                assert after["location"] == "Quán Riêng Tư 999"
            joined = "\n".join(log_buf)
            assert "Quán Riêng Tư 999" not in joined
            assert "Ghi chú riêng tư 888" not in joined
            return "api_inspect_apply_zero_pii=ok"
        finally:
            api_log.removeHandler(h2)

    # 24. Offline CLI export-itip + inspect-itip enforces --yes safety guard
    def c24() -> str:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cli24.db"
            store = CalendarStore(db)
            try:
                orig = _ev(uid="cli-itip@slotmend.local", location="Phòng 1A", sequence=1)
                store.import_events([orig], [])
                ev_id = store.list_events()[0].id
            finally:
                store.close()

            out_ics = Path(tmp) / "out.ics"
            rc_exp = cli_main(["export-itip", "--event-id", ev_id, "--output", str(out_ics), "--db-path", str(db), "--json"])
            assert rc_exp == 0 and out_ics.exists()

            # Mutate the exported iTIP file into an incoming update (SEQUENCE=2)
            upd_ics = Path(tmp) / "incoming.ics"
            upd_ev = orig.model_copy(update={"location": "Phòng 9Z", "sequence": 2})
            upd_ics.write_bytes(build_itip_message(upd_ev).ics_content.encode("utf-8"))

            # Blocked without --yes
            rc_blocked = cli_main(["inspect-itip", str(upd_ics), "--apply", "--db-path", str(db)])
            assert rc_blocked == 2

            # Succeeds with --apply --yes
            rc_ok = cli_main(["inspect-itip", str(upd_ics), "--apply", "--yes", "--db-path", str(db), "--json"])
            assert rc_ok == 0

            store2 = CalendarStore(db)
            try:
                assert store2.list_events()[0].location == "Phòng 9Z"
            finally:
                store2.close()
            return "cli_itip_export_inspect_yes_guard=ok"

    for name, fn in [
        ("01_request_method_dtstamp_seq", c01),
        ("02_cancel_method_no_valarm", c02),
        ("03_sequence_min_1_on_request", c03),
        ("04_publish_preserves_seq_0", c04),
        ("05_detached_recurrence_id", c05),
        ("06_recurring_master_rejected", c06),
        ("07_organizer_attendees_dedup", c07),
        ("08_crlf_email_injection_guard", c08),
        ("09_valarms_preserved_on_request", c09),
        ("10_comment_sanitized", c10),
        ("11_zero_duplicate_roundtrip", c11),
        ("12_detached_roundtrip", c12),
        ("13_api_endpoint_and_400_guard", c13),
        ("14_privacy_zero_email_in_logs", c14),
        ("15_inbound_request_apply_idempotent_undo", c15),
        ("16_inbound_cancel_requires_approval", c16),
        ("17_inbound_counter_with_comment", c17),
        ("18_stale_sequence_rejected_no_change", c18),
        ("19_unknown_uid_never_auto_creates", c19),
        ("20_inbound_recurring_master_blocked", c20),
        ("21_inbound_conflict_and_free_slots", c21),
        ("22_inbound_tz_equivalent_no_false_diff", c22),
        ("23_api_inspect_itip_and_privacy", c23),
        ("24_cli_export_and_inspect_itip_yes_guard", c24),
    ]:
        record(name, fn)

    passed = sum(1 for c in checks if c["passed"])
    return {
        "passed": passed,
        "total": len(checks),
        "total_latency_ms": round(sum(c["latency_ms"] for c in checks), 2),
        "checks": checks,
    }


if __name__ == "__main__":
    out = run_itip_benchmark()
    print(json.dumps(out, indent=2, ensure_ascii=False))
    if out["passed"] != out["total"]:
        raise SystemExit(1)
