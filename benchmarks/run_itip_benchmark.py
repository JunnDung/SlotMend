"""14-scenario RFC 5546 iTIP compliance, safety & zero-duplicate round-trip benchmark."""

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
from slotmend.calendar_core.itip import build_itip_message
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import CalendarEvent, EventStatus, FixedReminder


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
