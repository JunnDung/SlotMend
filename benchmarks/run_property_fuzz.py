"""Seeded 1,500-case property-based & mutation fuzzing suite for SlotMend.

Tests 5 critical subsystems against strict mathematical invariants (zero crashes,
bounded latency, lossless round-trip, NEEDS_CLARIFICATION non-mutation, and 3-way merge safety).
"""

from __future__ import annotations

import json
import random
import tempfile
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from slotmend.calendar_core.formats import (
    export_csv_copy,
    export_json_copy,
    export_vcard_copy,
    parse_csv_bytes,
    parse_json_calendar_bytes,
    parse_vcard_bytes,
)
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.calendar_core.recurrence import expand_event_occurrences
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import (
    AnalyzeChatRequest,
    ApplyStatus,
    CalendarEvent,
    EventManualCreateRequest,
    EventManualUpdateRequest,
    FieldKind,
    ProposalOutcome,
    VCardContact,
)
from slotmend.demo_data import load_demo_ics_bytes
from slotmend.detection.pipeline import analyze_chat_against_calendar
from slotmend.watcher.chat_watcher import looks_like_scheduling_chat

SEED = 20261216


def _rand_vi_string(rng: random.Random, *, allow_newlines: bool = False) -> str:
    tokens = [
        "Quán", "Phòng", "Họp", "Ăn tối", "Bếp Xanh", "Đà Nẵng", "Hồ Chí Minh",
        "số 12, ngõ 3", '"VIP"', "tầng;4", "A\\B", "🚀", "cà phê", "nhóm dự án",
    ]
    if allow_newlines:
        tokens.append("dòng 1\ndòng 2")
    parts = [rng.choice(tokens) for _ in range(rng.randint(1, 4))]
    s = " ".join(parts).strip()
    if rng.random() < 0.25:
        s = unicodedata.normalize("NFD", s)
    return s


def _fuzz_nlp_400(rng: random.Random, demo_events: list[CalendarEvent]) -> dict[str, Any]:
    speakers = ["Minh", "Lan", "Huy", "An", "19:00", "", "Quản trị"]
    verbs = [
        "đổi sang", "dời sang", "chuyển qua", "lùi lại", "sớm hơn", "giữ nguyên",
        "hủy", "không hủy", "đừng hủy", "nếu mưa thì đổi sang", "quay lại", "chốt",
    ]
    times = [
        "19h", "20h30", "7 giờ", "0h00", "25h99", "99:99", "12h30 trưa", "7r tối",
        "19h-20h30", "21h-18h", "30 phút", "999999 phút", "19h giờ Nhật", "8h giờ Mỹ",
    ]
    dates = [
        "thứ Sáu", "t7", "cn", "ngày mai", "29/02/2025", "29/02/2028", "31/02/2026",
        "00/00/0000", "32/13/2026", "tuần sau", "ngày 22/12", "",
    ]
    venues = [
        "Quán Bếp Xanh", "Google Meet", "Zoom", "Phòng 402", "Quán Cũ",
        "quán " + "a" * 80, "\u200b\u202eQuán Ẩn\x00", "",
    ]
    suffixes = ["nhé", "được không?", "ok chốt", "thôi", "nhắc trước 30p", "nhắc trước 9999p", ""]

    failures: list[str] = []
    max_ms = 0.0
    total = 400
    for i in range(total):
        turn_count = rng.randint(1, 5)
        lines: list[str] = []
        for _ in range(turn_count):
            spk = rng.choice(speakers)
            body = " ".join(
                [
                    rng.choice(["Ăn tối nhóm sản phẩm", "Họp rà soát giao diện", "Điểm tin đầu ngày", ""]),
                    rng.choice(verbs),
                    rng.choice(times),
                    rng.choice(dates),
                    rng.choice(venues),
                    rng.choice(suffixes),
                ]
            )
            if rng.random() < 0.15:
                body = unicodedata.normalize("NFD", body)
            if rng.random() < 0.08:
                body = body + (" " + "a" * 300)
            lines.append(f"{spk}: {body}" if spk else body)
        chat = "\n".join(lines).strip() or "ok"
        ref_date = rng.choice(["2026-12-15", None, "2026-02-28"])
        tz = rng.choice(["Asia/Ho_Chi_Minh", "Asia/Tokyo", "UTC", None, "Invalid/Zone"])
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date=ref_date, timezone=tz),
                demo_events,
            )
            ms = (time.perf_counter() - t0) * 1000.0
            max_ms = max(max_ms, ms)
            if ms > 150.0:
                failures.append(f"nlp_{i}: slow {ms:.1f}ms")
            if prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION and any(
                fc.kind == FieldKind.CHANGE for fc in prop.field_changes
            ):
                failures.append(f"nlp_{i}: NEEDS_CLARIFICATION emitted CHANGE field")
        except Exception as exc:
            failures.append(f"nlp_{i}: {type(exc).__name__}: {exc}")

    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_ics_300(rng: random.Random) -> dict[str, Any]:
    base_ics = load_demo_ics_bytes()
    tzids = ["Asia/Ho_Chi_Minh", "SE Asia Standard Time", "UTC+07:00", "Fake/Zone", "", "America/New_York"]
    dt_vals = [
        "20261218T190000", "20260229T100000", "20260308T023000", "20261101T013000",
        "20261218", "NOTADATE", "99999999T999999Z", "",
    ]
    rrules = [
        "", "FREQ=DAILY;COUNT=3", "FREQ=WEEKLY;INTERVAL=0", "FREQ=MONTHLY;BYDAY=-1FR",
        "FREQ=BOGUS;COUNT=-5", "RRULE:GARBAGE;;;",
    ]
    failures: list[str] = []
    total = 300
    for i in range(total):
        mode = i % 3
        if mode == 0:
            # Byte-level mutation of real demo ICS
            buf = bytearray(base_ics)
            for _ in range(rng.randint(1, 8)):
                op = rng.randint(0, 2)
                pos = rng.randint(0, max(0, len(buf) - 1))
                if op == 0 and buf:
                    buf[pos] = rng.randint(0, 255)
                elif op == 1 and len(buf) > 20:
                    cut = rng.randint(1, len(buf) - 1)
                    buf = buf[:cut]
                else:
                    buf[pos:pos] = rng.choice([b"\x00", b"\xff\xfe", b"\r\n ", b"BEGIN:VALARM\r\nBAD\r\n"])
            raw = bytes(buf)
        elif mode == 1:
            tz = rng.choice(tzids)
            tz_param = f";TZID={tz}" if tz else ""
            ds = rng.choice(dt_vals)
            de = rng.choice(dt_vals)
            rr = rng.choice(rrules)
            rr_line = f"RRULE:{rr}\r\n" if rr else ""
            raw = (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
                f"UID:fuzz-{i}@slotmend.local\r\nSUMMARY:{_rand_vi_string(rng)}\r\n"
                f"DTSTART{tz_param}:{ds}\r\nDTEND{tz_param}:{de}\r\n"
                f"{rr_line}END:VEVENT\r\nEND:VCALENDAR\r\n"
            ).encode("utf-8", errors="ignore")
        else:
            raw = bytes(rng.randint(0, 255) for _ in range(rng.randint(0, 256)))

        try:
            evs, _issues = parse_ics_bytes(raw)
            for ev in evs:
                assert ev.uid.strip() != "", "empty uid"
                s = datetime.fromisoformat(ev.start_at)
                e = datetime.fromisoformat(ev.end_at)
                assert e >= s, f"end < start: {ev.start_at}..{ev.end_at}"
        except Exception as exc:
            failures.append(f"ics_{i}: {type(exc).__name__}: {exc}")

    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_formats_300(rng: random.Random) -> dict[str, Any]:
    failures: list[str] = []
    total = 300
    for i in range(total):
        try:
            if i < 100:
                # CSV lossless round-trip on random Vietnamese + special CSV chars
                ev = CalendarEvent(
                    id=f"c-{i}",
                    uid=f"csv-prop-{i}@slotmend.local",
                    summary=_rand_vi_string(rng),
                    start_at="2026-12-18T19:00:00+07:00",
                    end_at="2026-12-18T20:30:00+07:00",
                    timezone="Asia/Ho_Chi_Minh",
                    location=_rand_vi_string(rng),
                    notes=_rand_vi_string(rng),
                )
                exp = export_csv_copy([ev])
                parsed, _ = parse_csv_bytes(exp.content.encode("utf-8"))
                assert len(parsed) == 1
                assert parsed[0].summary == ev.summary
                assert parsed[0].location == ev.location
                assert parsed[0].notes == ev.notes
            elif i < 200:
                # JSON lossless round-trip + vCard lossless round-trip
                ev = CalendarEvent(
                    id=f"j-{i}",
                    uid=f"json-prop-{i}@slotmend.local",
                    summary=_rand_vi_string(rng),
                    start_at="2026-12-18T19:00:00+07:00",
                    end_at="2026-12-18T20:30:00+07:00",
                    timezone="Asia/Ho_Chi_Minh",
                    location=_rand_vi_string(rng),
                    notes=_rand_vi_string(rng, allow_newlines=True),
                    source_calendar=rng.choice(["work", "personal", "default"]),
                )
                j_exp = export_json_copy([ev])
                j_parsed, _ = parse_json_calendar_bytes(j_exp.content.encode("utf-8"))
                assert len(j_parsed) == 1 and j_parsed[0].summary == ev.summary and j_parsed[0].notes == ev.notes

                vc = VCardContact(
                    uid=f"v-{i}",
                    full_name=_rand_vi_string(rng),
                    organization=_rand_vi_string(rng),
                    note=_rand_vi_string(rng, allow_newlines=True),
                )
                v_exp = export_vcard_copy([vc])
                v_res = parse_vcard_bytes(v_exp.content.encode("utf-8"))
                assert v_res.imported_count == 1 and v_res.contacts[0].full_name == vc.full_name
            else:
                # Garbage bytes must NEVER crash CSV / JSON / vCard parsers
                garbage = bytes(rng.randint(0, 255) for _ in range(rng.randint(0, 180)))
                parse_csv_bytes(garbage)
                parse_json_calendar_bytes(garbage)
                parse_vcard_bytes(garbage)
        except Exception as exc:
            failures.append(f"fmt_{i}: {type(exc).__name__}: {exc}")

    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_recurrence_200(rng: random.Random) -> dict[str, Any]:
    freqs = ["DAILY", "WEEKLY", "MONTHLY", "YEARLY", "BOGUS"]
    intervals = [-2, 0, 1, 2, 7, 500]
    counts = [-1, 0, 1, 5, 100000]
    tzs = ["Asia/Ho_Chi_Minh", "America/New_York", "Europe/London", "Australia/Sydney", "UTC", "Bad/Zone"]
    failures: list[str] = []
    total = 200
    w_start = datetime(2026, 3, 1, tzinfo=UTC)
    w_end = w_start + timedelta(days=60)
    for i in range(total):
        freq = rng.choice(freqs)
        iv = rng.choice(intervals)
        cnt = rng.choice(counts)
        rrule = f"FREQ={freq};INTERVAL={iv};COUNT={cnt}"
        ev = CalendarEvent(
            id=f"rr-{i}",
            uid=f"rr-{i}@slotmend.local",
            summary="Fuzz Recurrence",
            start_at="2026-03-02T09:00:00+07:00",
            end_at="2026-03-02T09:30:00+07:00",
            timezone=rng.choice(tzs),
            is_recurring=True,
            rrule=rrule,
            exdates=["2026-03-09T09:00:00+07:00", "NOT-AN-EXDATE"],
        )
        try:
            occs = expand_event_occurrences(ev, w_start, w_end, max_occurrences=32)
            assert len(occs) <= 32, f"unbounded occurrences: {len(occs)}"
            for s, e in occs:
                assert s.tzinfo is not None and e.tzinfo is not None and e >= s
        except Exception as exc:
            failures.append(f"rrule_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_store_merge_invariants_300(rng: random.Random) -> dict[str, Any]:
    failures: list[str] = []
    total = 300
    with tempfile.TemporaryDirectory() as tmp:
        store = CalendarStore(Path(tmp) / "prop.db")
        try:
            evs, issues = parse_ics_bytes(load_demo_ics_bytes())
            store.import_events(evs, issues)
            for i in range(total):
                try:
                    venue = f"Quán Property {i}"
                    prop = analyze_chat_against_calendar(
                        AnalyzeChatRequest(
                            chat_text=f"Minh: Ăn tối nhóm sản phẩm giữ 19h chốt đổi sang {venue} nhé.",
                            reference_date="2026-12-15",
                            timezone="Asia/Ho_Chi_Minh",
                        ),
                        store.list_events(),
                    )
                    store.save_proposal(prop)
                    assert prop.target_event_id is not None

                    mode = i % 3
                    if mode == 0:
                        # Same-field manual edit BEFORE apply -> MUST return CONFLICT_STOPPED!
                        manual_venue = f"Quán Thủ Công {i}"
                        store.manual_update_event(
                            prop.target_event_id, EventManualUpdateRequest(location=manual_venue)
                        )
                        ap = store.apply_proposal(prop.proposal_id)
                        assert ap.status == ApplyStatus.CONFLICT_STOPPED, f"expected CONFLICT_STOPPED, got {ap.status}"
                        cur = store.get_event(prop.target_event_id)
                        assert cur is not None and cur.location == manual_venue
                    elif mode == 1:
                        # Disjoint-field manual edit (notes) -> MUST return MERGE_REQUIRED, confirm keeps BOTH!
                        manual_note = f"Ghi chú {i}"
                        store.manual_update_event(
                            prop.target_event_id, EventManualUpdateRequest(notes=manual_note)
                        )
                        ap1 = store.apply_proposal(prop.proposal_id, confirm_merge=False)
                        assert ap1.status == ApplyStatus.MERGE_REQUIRED
                        ap2 = store.apply_proposal(prop.proposal_id, confirm_merge=True)
                        assert ap2.status == ApplyStatus.APPLIED
                        cur = store.get_event(prop.target_event_id)
                        assert cur is not None and cur.location == venue and cur.notes == manual_note
                        # Idempotency check
                        ap3 = store.apply_proposal(prop.proposal_id, confirm_merge=True)
                        assert ap3.status == ApplyStatus.ALREADY_APPLIED
                    else:
                        # Clean apply -> idempotent re-apply -> clean undo restores previous location
                        before_ev = store.get_event(prop.target_event_id)
                        assert before_ev is not None
                        prev_loc = before_ev.location
                        ap = store.apply_proposal(prop.proposal_id)
                        assert ap.status == ApplyStatus.APPLIED
                        ap_dup = store.apply_proposal(prop.proposal_id)
                        assert ap_dup.status == ApplyStatus.ALREADY_APPLIED
                        u = store.undo_revision()
                        assert u.status.value == "UNDONE"
                        after_undo = store.get_event(prop.target_event_id)
                        assert after_undo is not None and after_undo.location == prev_loc
                except Exception as exc:
                    failures.append(f"store_{i}: {type(exc).__name__}: {exc}")
        finally:
            store.close()
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_itip_250(rng: random.Random, demo_events: list[CalendarEvent]) -> dict[str, Any]:
    """250 RFC 5546 iTIP mutation & safety invariant cases (CRLF injection, stale SEQUENCE, unknown UID, garbage bytes)."""
    from slotmend.calendar_core.itip import build_itip_message, inspect_itip_to_proposal
    from slotmend.contracts import ProposalOutcome

    failures: list[str] = []
    normal = next(e for e in demo_events if not e.is_recurring)
    total = 250
    for i in range(total):
        try:
            mode = i % 5
            if mode == 0:
                # Stale SEQUENCE MUST ALWAYS return NO_CHANGE (never PROPOSE_UPDATE / PROPOSE_CANCEL)
                local_seq = rng.randint(2, 10)
                stale_seq = rng.randint(1, local_seq - 1)
                local_ev = normal.model_copy(update={"sequence": local_seq})
                inc_ev = normal.model_copy(
                    update={"sequence": stale_seq, "location": f"Stale Loc {i}"}
                )
                msg = build_itip_message(inc_ev, method="REQUEST")
                prop = inspect_itip_to_proposal(msg.ics_content.encode("utf-8"), [local_ev])
                assert prop.outcome == ProposalOutcome.NO_CHANGE
            elif mode == 1:
                # Unknown UID MUST NEVER auto-create -> NEEDS_CLARIFICATION (ITIP_UNKNOWN_UID)
                stranger = normal.model_copy(update={"uid": f"unknown-{i}-{rng.randint(1,999)}@slotmend.local"})
                msg = build_itip_message(stranger, method="REQUEST")
                prop = inspect_itip_to_proposal(msg.ics_content.encode("utf-8"), [normal])
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
                assert "ITIP_UNKNOWN_UID" in prop.clarification_reasons
            elif mode == 2:
                # CRLF / semicolon injection in organizer/attendee email MUST ALWAYS raise ValueError
                bad_email = rng.choice(
                    [
                        f"a{i}@example.test\r\nSUMMARY:Injected",
                        f"a{i}@example.test\nLOCATION:Bad",
                        f"a{i}@example.test;ROLE=CHAIR",
                        "not-an-email",
                    ]
                )
                try:
                    build_itip_message(normal, organizer_email=bad_email)
                    raise AssertionError(f"Expected ValueError for {bad_email!r}")
                except ValueError:
                    pass
            elif mode == 3:
                # Arbitrary garbage/truncated/binary bytes MUST NEVER crash inspect_itip_to_proposal
                junk = bytes(rng.getrandbits(8) for _ in range(rng.randint(1, 200)))
                prop = inspect_itip_to_proposal(junk, [normal])
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
            else:
                # Valid newer REQUEST or CANCEL round-trip with random venue/comment
                loc = f"Quán Fuzz {i}"
                inc_ev = normal.model_copy(update={"sequence": normal.sequence + 1, "location": loc})
                msg = build_itip_message(inc_ev, method="REQUEST", comment=f"Note {i}\r\nline2")
                assert "\r\nline2" not in msg.ics_content
                prop = inspect_itip_to_proposal(msg.ics_content.encode("utf-8"), [normal])
                assert prop.outcome == ProposalOutcome.PROPOSE_UPDATE
                assert any(fc.field == "location" and fc.after == loc for fc in prop.field_changes)
        except Exception as exc:
            failures.append(f"itip_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_reconcile_3way_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized 3-way remote drift reconciliation algebraic invariants."""
    from slotmend.contracts import EventStatus
    from slotmend.integrations.providers import REMOTE_SYNC_FIELDS, compute_3way_remote_reconcile

    failures: list[str] = []
    total = 250
    base_ev = CalendarEvent(
        id="fuzz-rec-1",
        uid="fuzz-rec-1@slotmend.local",
        summary="Họp gốc",
        start_at="2026-12-18T14:00:00+07:00",
        end_at="2026-12-18T15:00:00+07:00",
        timezone="Asia/Ho_Chi_Minh",
        location="Phòng Gốc",
        notes="Ghi chú gốc",
        status=EventStatus.CONFIRMED,
    )
    base_snap = base_ev.mutable_snapshot()
    rem_alts: dict[str, Any] = {
        "summary": "Họp Remote",
        "start_at": "2026-12-18T15:00:00+07:00",
        "end_at": "2026-12-18T16:00:00+07:00",
        "location": "Phòng Remote",
        "notes": "Ghi chú Remote",
        "status": EventStatus.CANCELLED,
        "relative_reminder_minutes": 15,
        "extra_relative_reminders_csv": "60",
    }
    loc_alts: dict[str, Any] = {
        "summary": "Họp Local",
        "start_at": "2026-12-18T16:00:00+07:00",
        "end_at": "2026-12-18T17:00:00+07:00",
        "location": "Phòng Local",
        "notes": "Ghi chú Local",
        "status": EventStatus.CANCELLED,
        "relative_reminder_minutes": 45,
        "extra_relative_reminders_csv": "1440",
    }

    def _to_model_updates(field_map: dict[str, Any]) -> dict[str, Any]:
        out_upd: dict[str, Any] = {}
        for k, v in field_map.items():
            if k == "extra_relative_reminders_csv":
                out_upd["extra_relative_reminders"] = [int(x) for x in str(v).split(",") if x.strip()]
            else:
                out_upd[k] = v
        return out_upd

    for i in range(total):
        try:
            k_rem = rng.randint(0, 3)
            k_loc = rng.randint(0, 3)
            rem_fields = set(rng.sample(list(REMOTE_SYNC_FIELDS), k_rem))
            loc_fields = set(rng.sample(list(REMOTE_SYNC_FIELDS), k_loc))

            rem_upd: dict[str, Any] = {f: rem_alts[f] for f in rem_fields}
            loc_upd: dict[str, Any] = {f: loc_alts[f] for f in loc_fields}
            # Occasionally make both sides edit the same field to the SAME value (convergent edit -> no conflict!)
            if i % 7 == 0 and (rem_fields & loc_fields):
                for f in rem_fields & loc_fields:
                    loc_upd[f] = rem_upd[f]

            rem_ev = base_ev.model_copy(update=_to_model_updates(rem_upd))
            loc_ev = base_ev.model_copy(update=_to_model_updates(loc_upd))
            res = compute_3way_remote_reconcile(base_snap, rem_ev, loc_ev)

            expected_conflicts = {
                f
                for f in (rem_fields & loc_fields)
                if str(rem_upd[f]) != str(loc_upd[f])
            }
            # Semantic cancellation guardrail: cancelling on one side vs editing another field on the opposite side
            if ("status" in rem_fields and rem_upd["status"] == EventStatus.CANCELLED and (loc_fields - {"status"})) or (
                "status" in loc_fields and loc_upd["status"] == EventStatus.CANCELLED and (rem_fields - {"status"})
            ):
                expected_conflicts.add("status")
            assert set(res["conflicting_fields"]) == expected_conflicts
            if expected_conflicts:
                assert res["status"] == "CONFLICT_STOPPED"
            else:
                assert res["status"] != "CONFLICT_STOPPED"
                # Disjoint preservation: EVERY remote-only edit AND EVERY local-only edit survives in merged_snapshot!
                merged = res["merged_snapshot"]
                rem_snap = rem_ev.mutable_snapshot()
                loc_snap = loc_ev.mutable_snapshot()
                for f in rem_fields - loc_fields:
                    assert merged[f] == rem_snap[f]
                for f in loc_fields - rem_fields:
                    assert merged[f] == loc_snap[f]
        except Exception as exc:
            failures.append(f"reconcile_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_bilingual_v12_250(rng: random.Random, events: list[CalendarEvent]) -> dict[str, Any]:
    """250 randomized VN-EN workplace code-switching, address & bilingual reminder fuzz cases."""
    verbs = ["move sang", "reschedule qua", "push back", "bring forward", "keep", "switch venue qua", "cancel"]
    times = ["3pm", "9:30am", "10:15am", "2:30pm - 4pm", "19h3o", "18g45", "7 o'clock", "15 mins", "30 mins", "45 mins"]
    days = ["Fri", "next Monday", "tomorrow", "today", "thứ Sáu", "t5 tuan sau", "thu 7 tuan nay", ""]
    addrs = [
        "125 Nguyễn Huệ, Quận 1",
        "Tầng 8, Tòa nhà Ánh Dương",
        "Phòng 12A - Tòa B",
        "Số 42 Lê Lợi",
        "Zoom",
        "Microsoft Teams",
        "Quán Bếp Xanh",
    ]
    rems = ["", "remind 30 mins before", "nhắc 20m trước", "nhớ rời nhà trước 15 phút"]
    tails = ["nhé team.", "confirmed!", "maybe?", "not sure...", "sounds good!", ""]

    failures: list[str] = []
    max_ms = 0.0
    total = 250
    for i in range(total):
        ev_name = rng.choice(["Ăn tối nhóm sản phẩm", "Họp rà soát giao diện", "Gọi điện đối tác kỹ thuật"])
        chat = (
            f"Minh: {ev_name} {rng.choice(verbs)} {rng.choice(days)} {rng.choice(times)} "
            f"tại {rng.choice(addrs)} {rng.choice(rems)} {rng.choice(tails)}"
        )
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            ms = (time.perf_counter() - t0) * 1000
            max_ms = max(max_ms, ms)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            # Recurring events MUST NEVER be proposed for direct mutation
            if prop.target_event_uid and any(e.uid == prop.target_event_uid and e.is_recurring for e in events):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"bilingual_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_regional_social_v13_250(rng: random.Random, events: list[CalendarEvent]) -> dict[str, Any]:
    """250 randomized Vietnamese regional dialect, spoken-time, slang-cancel & vague-time fuzz cases."""
    verbs = ["dời qua", "chốt sang", "đổi qua", "trễ lại", "sớm lại", "dời xuống", "giữ y chang giờ cũ, đổi qua", "bể kèo rồi", "xù kèo", "tưởng bể kèo mà không nha, giữ nguyên"]
    days = ["bữa mốt", "sáng mốt", "chiều mốt", "bữa kia", "thứ Sáu", "Chủ Nhật", ""]
    times = ["7 rưỡi tối", "9 kém 15 sáng", "3 giờ rưỡi chiều", "11 giờ 45 trưa", "45p", "30 phút", "20p", "xế chiều", "tầm chiều", "7 rưỡi", ""]
    addrs = ["Hẻm 42 Lê Lợi, Phường Bến Nghé", "Tầng 5 TTTM Vincom", "Sân Cầu Lông Phú Thọ", "Quán Gió Mới", ""]
    rems = ["", "nhắc tui trước 45 phút", "nhắc trước 1 tiếng và trước 20 phút", "khỏi dời giờ nha"]
    tails = ["giùm tui nha.", "nha mọi người.", "có khi nào bể kèo không ta?", "ok chốt!", ""]

    failures: list[str] = []
    max_ms = 0.0
    total = 250
    for i in range(total):
        ev_name = rng.choice(["Ăn tối nhóm sản phẩm", "Họp rà soát giao diện", "Gọi điện đối tác kỹ thuật"])
        chat = (
            f"Vy: {ev_name} {rng.choice(verbs)} {rng.choice(days)} {rng.choice(times)} "
            f"{('tại ' + addr) if (addr := rng.choice(addrs)) else ''} {rng.choice(rems)} {rng.choice(tails)}"
        )
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            ms = (time.perf_counter() - t0) * 1000
            max_ms = max(max_ms, ms)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            if prop.target_event_uid and any(e.uid == prop.target_event_uid and e.is_recurring for e in events):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"regional_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_service_booking_v14_250(rng: random.Random, events: list[CalendarEvent]) -> dict[str, Any]:
    """250 randomized compound-shift, weekday-vs-date mismatch guard, & 1-day reminder fuzz cases."""
    shifts = [
        "delay 1 tiếng 15 phút",
        "trễ 1h20p",
        "lùi 2 giờ 10 phút",
        "đẩy lên 1 tiếng 30 phút",
        "dời sang thứ Sáu ngày 19/12 lúc 19h",  # Intentional mismatch: 2026-12-19 is Saturday!
        "dời sang thứ Sáu ngày 18/12 lúc 19h30",
        "chốt 20h, nhắc trước 1 ngày nha",
        "giữ 19h, nhắc trước 45 phút với 15 phút nhé",
    ]
    venues = ["", "đổi qua Phòng Khám Hòa Hảo", "chuyển sang Quán Trà Chiều", "ở 125 Nguyễn Huệ, Quận 1"]
    tails = ["nhé.", "nha mọi người.", "hay để hôm sau?", "ok chốt!", ""]

    failures: list[str] = []
    max_ms = 0.0
    total = 250
    for i in range(total):
        ev_name = rng.choice(["Ăn tối nhóm sản phẩm", "Họp rà soát giao diện", "Gọi điện đối tác kỹ thuật"])
        sh = rng.choice(shifts)
        vn = rng.choice(venues)
        tl = rng.choice(tails)
        chat = f"Khách: {ev_name} {sh} {vn} {tl}"
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            ms = (time.perf_counter() - t0) * 1000
            max_ms = max(max_ms, ms)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            # Weekday-vs-date mismatch ('thứ Sáu ngày 19/12' in Dec 2026) MUST NEVER silently update!
            if "thứ Sáu ngày 19/12" in sh:
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
            if prop.target_event_uid and any(e.uid == prop.target_event_uid and e.is_recurring for e in events):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"service_v14_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_consensus_v15_250(rng: random.Random, events: list[CalendarEvent]) -> dict[str, Any]:
    """250 randomized multi-person consensus (+1/vote), multi-bubble, & mobile shorthand (t6/t7/hnay/ngmai) fuzz cases."""
    patterns = [
        "Minh: {ev} dời sang 8h30 sáng nhé?\nLan: +1\nHùng: Ai cũng ok 8h30 rồi, chốt luôn nha.",
        "An: {ev} chốt t6 16h nhé mn.",
        "Bình: {ev} dời qua ngmai 10h sáng nhé.",
        "Chi: {ev} đẩy lên hnay 16h30 tại Phòng 402 nha.",
        "Dũng: {ev} định hủy?\nEm: ko huy dau, vẫn giữ nguyên nha.",
        "Giang: {ev} hay dời 18h?\nHà: Tớ chọn 19h.\nKhánh: Mình thích 18h hơn.",
        "Nga: {ev} giữ Chủ Nhật 8h nhưng đổi qua Công Viên Tao Đàn nhé.",
        "Lâm: {ev}\nLâm: dời sang t7 15h nhé\nLâm: nhắc trước 1 tiếng với 15 phút.",
    ]

    failures: list[str] = []
    max_ms = 0.0
    total = 250
    for i in range(total):
        ev_name = rng.choice(["Ăn tối nhóm sản phẩm", "Họp rà soát giao diện", "Gọi điện đối tác kỹ thuật"])
        tmpl = rng.choice(patterns)
        chat = tmpl.format(ev=ev_name)
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            ms = (time.perf_counter() - t0) * 1000
            max_ms = max(max_ms, ms)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            if "ko huy dau" in chat:
                assert prop.outcome != ProposalOutcome.PROPOSE_CANCEL
            if prop.target_event_uid and any(e.uid == prop.target_event_uid and e.is_recurring for e in events):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"consensus_v15_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_written_time_and_travel_v16_v17_250(rng: random.Random, events: list[CalendarEvent]) -> dict[str, Any]:
    """250 randomized Vietnamese written-number times, self-corrections, hybrid switches, travel delays & partial negations."""
    patterns = [
        "An: {ev} chốt dời sang tám giờ tối nhé mọi người.",
        "An: {ev} dời sang 18h30 tại Quán Mây Xanh nhé.\nAn: *19h30, nhầm quán, ý mình là Quán Mây Trắng nha.",
        "Lan: {ev} giữ 14h nhưng chuyển qua họp online Google Meet, nhắc trước 2 ngày và 30 phút nha.",
        "Hùng: {ev} delay 2 tiếng 15 phút nha mọi người.",
        "Quân: {ev} không đổi giờ nữa, chỉ đổi địa điểm qua Phòng 601 thôi nhé.",
        "Vy: {ev} chốt dời sang Chủ Nhật ngày 19/12 lúc 19h nhé.",
        "Minh: {ev} giữ 19h nhưng kéo dài đến 22h30 nhé.",
        "Huy: {ev} chuyển sang mười giờ kém mười lăm sáng nhé.",
    ]

    failures: list[str] = []
    max_ms = 0.0
    total = 250
    for i in range(total):
        ev_name = rng.choice(["Ăn tối nhóm sản phẩm", "Họp rà soát giao diện", "Gọi điện đối tác kỹ thuật"])
        chat = rng.choice(patterns).format(ev=ev_name)
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            ms = (time.perf_counter() - t0) * 1000
            max_ms = max(max_ms, ms)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            if "Chủ Nhật ngày 19/12" in chat:
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
            if prop.target_event_uid and any(e.uid == prop.target_event_uid and e.is_recurring for e in events):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"v16_v17_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_multitier_valarm_roundtrip_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized multi-tier VALARM .ics export -> parse roundtrip & fixed VALARM preservation invariants."""
    from slotmend.calendar_core.ics_codec import export_ics_copy
    from slotmend.contracts import FixedReminder

    failures: list[str] = []
    pool_mins = [5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 720, 1440, 2880, 4320]
    total = 250
    for i in range(total):
        try:
            k = rng.randint(1, 4)
            chosen = sorted(rng.sample(pool_mins, k))
            primary = chosen[0]
            extras = sorted(chosen[1:], reverse=True)
            n_fixed = rng.randint(0, 2)
            fixed_list = [
                FixedReminder(
                    trigger=f"20261218T0{f_idx + 1}0000Z",
                    description=f"Nhắc cố định {f_idx + 1}",
                )
                for f_idx in range(n_fixed)
            ]
            ev = CalendarEvent(
                id=f"fz-valarm-{i}",
                uid=f"fz-valarm-{i}@slotmend.local",
                summary=f"Sự kiện nhắc đa tầng #{i}",
                start_at="2026-12-18T19:00:00+07:00",
                end_at="2026-12-18T20:30:00+07:00",
                timezone="Asia/Ho_Chi_Minh",
                location="Phòng Kiểm Thử",
                relative_reminder_minutes=primary,
                extra_relative_reminders=extras,
                fixed_reminders=fixed_list,
            )
            exported = export_ics_copy([ev])
            parsed, issues = parse_ics_bytes(exported.ics_content.encode("utf-8"))
            assert len(issues) == 0 and len(parsed) == 1
            rt = parsed[0]
            assert rt.relative_reminder_minutes == primary
            assert rt.extra_relative_reminders == extras
            assert len(rt.fixed_reminders) == n_fixed
        except Exception as exc:
            failures.append(f"valarm_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_multi_event_numbered_v23_250(
    rng: random.Random,
    events: list[CalendarEvent],
) -> dict[str, Any]:
    """250 randomized numbered-list multi-event chats, excuse-clause guards, & standalone *time corrections."""
    from slotmend.detection.multi_event import analyze_multi_event_chat

    total = 250
    failures: list[str] = []
    max_ms = 0.0
    p1_opts = [
        "1) Ăn tối nhóm sản phẩm dời sang 20h tại Quán Hoa Mai\n*19h30",
        "1. Ăn tối nhóm sản phẩm giữ 19h nhưng đổi qua Quán Bến Sông",
        "- Ăn tối nhóm sản phẩm hủy nhé vì kẹt xe",
        "1) Điểm tin đầu ngày dời sang 10h sáng",
    ]
    p2_opts = [
        "2) Họp rà soát giao diện đổi qua Phòng 602 lúc 15h30 nhé.",
        "2. Cà phê cuối tuần dời sang 10h30 tại Quán Nắng Sớm.",
        "- Gọi điện đối tác kỹ thuật delay 30 phút nha.",
        "2) Vì 16h bận đón con nên Họp rà soát giao diện dời sang 15h00 nhé.",
    ]
    for i in range(total):
        chat = f"{rng.choice(p1_opts)}\n{rng.choice(p2_opts)}"
        try:
            t0 = time.perf_counter()
            batch = analyze_multi_event_chat(
                AnalyzeChatRequest(
                    chat_text=chat,
                    reference_date="2026-12-15",
                    timezone="Asia/Ho_Chi_Minh",
                ),
                events,
            )
            max_ms = max(max_ms, (time.perf_counter() - t0) * 1000)
            assert len(batch.proposals) >= 1
            for prop in batch.proposals:
                if prop.target_event_uid and any(
                    e.uid == prop.target_event_uid and e.is_recurring for e in events
                ):
                    assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"multi23_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_url_and_smbak_audit_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized malformed/control-char URL rejection + remote_push_audit snapshot integrity checks."""
    from slotmend.integrations.caldav_client import validate_caldav_url

    total = 250
    failures: list[str] = []
    bad_schemes = ["ftp://", "file:///", "javascript:", "gopher://", "ws://", ""]
    ctrl_chars = ["\r\nX-Inject: 1", "\nBad: 1", "\x00null", "\tspace", " middle"]
    for i in range(total):
        try:
            if i % 2 == 0:
                url = f"{rng.choice(bad_schemes)}127.0.0.1:8000/cal/{i}"
            else:
                url = f"http://127.0.0.1:8000/cal/{i}{rng.choice(ctrl_chars)}"
            rejected = False
            try:
                validate_caldav_url(url)
            except ValueError:
                rejected = True
            assert rejected, f"URL unexpectedly accepted: {url!r}"
        except Exception as exc:
            failures.append(f"url23_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_casual_chains_v18_250(
    rng: random.Random,
    events: list[CalendarEvent],
) -> dict[str, Any]:
    """250 randomized v18 casual shorthand, old orthography (huỷ/toà/hoà), chained shifts & piano-like non-location guards."""
    total = 250
    failures: list[str] = []
    max_ms = 0.0
    templates = [
        "Nam: {ev} chốt dời sang 14h30 nhé.\nLinh: Thôi lùi thêm 30 phút nữa đi.\nNam: Ok chốt!",
        "Vy: {ev} giữ 19h nha, nhưng kéo dài thêm 30 phút nhé.",
        "Quân: {ev} giữ 14h nhưng rút ngắn bớt 30 phút cho gọn.",
        "Huy: {ev} lùi nửa tiếng nha mọi người.",
        "Mai: {ev} huỷ kèo nha cả nhà, ai cũng bận hết.",
        "Tuấn: {ev} giữ nguyên giờ, đổi wa Toà nhà Hoà Bình nha.",
        "Bình: {ev} chốt 19 giờ kém 15 nhé cả nhà.",
        "Lâm: {ev} chuyển sang 19g45 nhé.",
        "Vũ: {ev} chốt dời sang 15h30, nhắc trước 1 tiếng với nửa tiếng nha.",
        "Lan: {ev} gặp nhau tầm gần 8h tối nha, để xem lại chứ chưa chốt hẳn đâu.",
    ]
    ev_names = [e.summary for e in events]
    for i in range(total):
        ev_name = rng.choice(ev_names)
        chat = rng.choice(templates).format(ev=ev_name)
        try:
            t0 = time.perf_counter()
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(
                    chat_text=chat,
                    reference_date="2026-12-15",
                    timezone="Asia/Ho_Chi_Minh",
                ),
                events,
            )
            max_ms = max(max_ms, (time.perf_counter() - t0) * 1000)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            if prop.target_event_uid and any(
                e.uid == prop.target_event_uid and e.is_recurring for e in events
            ):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"v18_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_partial_patch_reconcile_v24_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized approved_fields subsets verifying compute_3way_remote_reconcile NEVER leaks unapproved local edits."""
    from slotmend.integrations.providers import compute_3way_remote_reconcile

    total = 250
    failures: list[str] = []
    all_fields = ["summary", "location", "notes"]
    for i in range(total):
        try:
            base = CalendarEvent(
                id=f"p24-{i}",
                uid=f"p24-{i}@slotmend.local",
                summary="Họp gốc",
                start_at="2026-12-18T19:00:00+07:00",
                end_at="2026-12-18T20:00:00+07:00",
                timezone="Asia/Ho_Chi_Minh",
                location="Phòng Cũ",
                notes="Ghi chú gốc",
            )
            local = base.model_copy(
                update={
                    "summary": f"Họp local #{i}",
                    "location": f"Phòng local #{i}",
                    "notes": f"Ghi chú riêng tư #{i}",
                }
            )
            live = base.model_copy()
            k = rng.randint(1, 2)
            approved = sorted(rng.sample(all_fields, k))
            unapproved = [f for f in all_fields if f not in approved]
            calc = compute_3way_remote_reconcile(
                base.mutable_snapshot(), live, local, approved_fields=approved
            )
            merged = calc["merged_snapshot"]
            for uf in unapproved:
                assert merged[uf] == base.mutable_snapshot()[uf], (
                    f"unapproved field {uf} leaked: {merged[uf]!r}"
                )
            for af in approved:
                assert merged[af] == local.mutable_snapshot()[af]
        except Exception as exc:
            failures.append(f"p24_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_uncancel_and_multiweek_v19_250(
    rng: random.Random, events: list[CalendarEvent]
) -> dict[str, Any]:
    """250 randomized v19 un-cancel reversals, multi-week dates, Vietnamese-word day offsets & mid-day windows."""
    total = 250
    failures: list[str] = []
    max_ms = 0.0
    topics = ["Họp rà soát giao diện", "Ăn tối nhóm sản phẩm", "Điểm tin đầu ngày", "Gọi điện đối tác"]
    bodies = [
        "Hủy đi nhé.\nLan: Khoan, đừng hủy, dời sang 16h nhé.",
        "Chắc hủy kèo mất.\nAn: Thôi không hủy nữa, chuyển sang 19h30 ở Quán Bếp Xưa nhé.",
        "đổi sang thứ Năm tuần sau nữa lúc 15h nhé.",
        "chuyển sang thứ Sáu 2 tuần nữa lúc 18h30 nha.",
        "dời sang ba ngày nữa lúc 10h30 sáng nhé.",
        "chuyển sang đầu giờ chiều lúc 13h30 nhé.",
        "lùi 1 tiếng rưỡi nhé.",
        "đẩy sớm 1 tiếng rưỡi nha.",
        "dời sang 16h SGT thứ Năm nhé.",
        "dời sang đầu giờ chiều thứ Năm nhé.",
        "chuyển sang lúc tan làm thứ Tư nha.",
        "dời sang tuần sau nữa nhé.",
    ]
    for i in range(total):
        chat = f"Nam: {rng.choice(topics)} {rng.choice(bodies)}"
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            max_ms = max(max_ms, (time.perf_counter() - t0) * 1000)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            if prop.target_event_uid and any(
                e.uid == prop.target_event_uid and e.is_recurring for e in events
            ):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"v19_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_caldav_lossless_patch_v25_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized patch_ics_vevent calls verifying ORGANIZER/ATTENDEE/X-* & unapproved fields are 100% preserved."""
    from slotmend.calendar_core.ics_codec import patch_ics_vevent
    from slotmend.contracts import EventStatus

    total = 250
    failures: list[str] = []
    all_fields = ["summary", "location", "notes", "status"]
    for i in range(total):
        try:
            raw_ics = (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Fuzz25//EN\r\n"
                "BEGIN:VEVENT\r\n"
                f"UID:f25-{i}@slotmend.local\r\n"
                f"SUMMARY:TieuDeGoc-{i}\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T150000\r\n"
                f"LOCATION:DiaDiemCu-{i}\r\n"
                f"DESCRIPTION:GhiChuGoc-{i}\r\n"
                "STATUS:CONFIRMED\r\n"
                f"ORGANIZER;CN=Lead:mailto:lead{i}@example.test\r\n"
                f"ATTENDEE;CN=User:mailto:u{i}@example.test\r\n"
                f"X-SLOTMEND-TAG:TAG-{i}\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            )
            ev = CalendarEvent(
                id=f"f25-{i}",
                uid=f"f25-{i}@slotmend.local",
                summary=f"TieuDeMoi-{i}",
                start_at="2026-12-18T16:00:00+07:00",
                end_at="2026-12-18T17:00:00+07:00",
                timezone="Asia/Ho_Chi_Minh",
                location=f"DiaDiemMoi-{i}",
                notes=f"GhiChuMoi-{i}",
                status=EventStatus.CANCELLED,
                sequence=i % 5 + 1,
            )
            k = rng.randint(1, len(all_fields))
            approved = rng.sample(all_fields, k)
            patched = patch_ics_vevent(raw_ics, ev, approved_fields=approved)
            assert f"lead{i}@example.test" in patched
            assert f"u{i}@example.test" in patched
            assert f"X-SLOTMEND-TAG:TAG-{i}" in patched
            if "summary" in approved:
                assert f"TieuDeMoi-{i}" in patched
            else:
                assert f"TieuDeGoc-{i}" in patched and f"TieuDeMoi-{i}" not in patched
            if "location" in approved:
                assert f"DiaDiemMoi-{i}" in patched
            else:
                assert f"DiaDiemCu-{i}" in patched and f"DiaDiemMoi-{i}" not in patched
            if "notes" in approved:
                assert f"GhiChuMoi-{i}" in patched
            else:
                assert f"GhiChuGoc-{i}" in patched and f"GhiChuMoi-{i}" not in patched
        except Exception as exc:
            failures.append(f"c25_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_colloquial_v20_and_speaker_guard_250(
    rng: random.Random, events: list[CalendarEvent]
) -> dict[str, Any]:
    """250 randomized v20 colloquial/'mùng' dates/compound durations + speaker 'An:' non-collision invariant."""
    total = 250
    failures: list[str] = []
    max_ms = 0.0
    speakers = ["An", "Nam", "Lan", "Minh", "Vy"]
    bodies = [
        "dời sang mùng 2/1 lúc 14h30 nhé.",
        "chuyển sang mồng 5 tháng 1 lúc 15h nhé.",
        "giữ 14h nhưng họp 2 tiếng rưỡi nhé.",
        "kéo dài thành 1 tiếng rưỡi nha.",
        "rút ngắn còn nửa tiếng thôi nhé.",
        "đổi sang 3 giờ bốn lăm chiều nhé.",
        "đổi sang 20h kém 10, nhắc trước 1h30p nhé.",
        "chuyển từ online sang gặp trực tiếp ở Phòng 301 nhé.",
        "dời sang ngày 31/11 lúc 14h nhé.",
        "dời sang tuần sau rảnh hôm nào báo mình nhé.",
    ]
    dinner_uid = next((e.uid for e in events if "Ăn tối" in e.summary), None)
    for i in range(total):
        spk = rng.choice(speakers)
        topic = "Họp rà soát giao diện" if i % 2 == 0 else rng.choice(
            ["Họp rà soát giao diện", "Ăn tối nhóm sản phẩm", "Điểm tin đầu ngày"]
        )
        chat = f"{spk}: {topic} {rng.choice(bodies)}"
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            max_ms = max(max_ms, (time.perf_counter() - t0) * 1000)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            # Speaker 'An:' talking about 'Họp rà soát giao diện' MUST NEVER mis-match 'Ăn tối'
            if spk == "An" and topic == "Họp rà soát giao diện" and dinner_uid is not None:
                assert prop.target_event_uid != dinner_uid
            if prop.target_event_uid and any(
                e.uid == prop.target_event_uid and e.is_recurring for e in events
            ):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"v20_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_selective_rollback_invariants_v26_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized selective rollback diffs verifying rollback_fields + patch_ics_vevent preserve VALARM & extra props."""
    from slotmend.calendar_core.ics_codec import patch_ics_vevent
    from slotmend.contracts import EventStatus

    total = 250
    failures: list[str] = []
    fields = ["summary", "location", "notes"]
    for i in range(total):
        try:
            before = {
                "summary": f"OrigSum-{i}",
                "start_at": "2026-12-18T14:00:00+07:00",
                "end_at": "2026-12-18T15:00:00+07:00",
                "location": f"OrigLoc-{i}",
                "notes": f"OrigNote-{i}",
                "status": "CONFIRMED",
            }
            changed = rng.sample(fields, rng.randint(1, len(fields)))
            after = dict(before)
            for cf in changed:
                after[cf] = f"Pushed-{cf}-{i}"
            rollback_fields = [
                k
                for k in ("summary", "start_at", "end_at", "location", "notes", "status")
                if before.get(k) != after.get(k)
            ]
            assert set(rollback_fields) == set(changed)
            raw_after = (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Fuzz26//EN\r\n"
                "BEGIN:VEVENT\r\n"
                f"UID:rb26-{i}@slotmend.local\r\n"
                f"SUMMARY:{after['summary']}\r\n"
                "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T150000\r\n"
                f"LOCATION:{after['location']}\r\n"
                f"DESCRIPTION:{after['notes']}\r\n"
                f"ORGANIZER;CN=Lead:mailto:rb{i}@example.test\r\n"
                f"X-RB26:KEEP-{i}\r\n"
                "BEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:AlarmOrig26\r\nTRIGGER:-PT45M\r\nEND:VALARM\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            )
            reverted = CalendarEvent(
                id=f"rb26-{i}",
                uid=f"rb26-{i}@slotmend.local",
                summary=before["summary"],
                start_at=before["start_at"],
                end_at=before["end_at"],
                timezone="Asia/Ho_Chi_Minh",
                location=before["location"],
                notes=before["notes"],
                status=EventStatus.CONFIRMED,
                sequence=3,
            )
            patched = patch_ics_vevent(raw_after, reverted, approved_fields=rollback_fields)
            assert f"rb{i}@example.test" in patched
            assert f"X-RB26:KEEP-{i}" in patched
            assert "AlarmOrig26" in patched and "-PT45M" in patched
            for cf in changed:
                assert before[cf] in patched and after[cf] not in patched
        except Exception as exc:
            failures.append(f"rb26_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_day_deltas_and_invalid_clock_v21_250(
    rng: random.Random, events: list[CalendarEvent]
) -> dict[str, Any]:
    """250 randomized v21 event-relative day deltas, workplace durations & invalid-clock safety guards."""
    total = 250
    failures: list[str] = []
    max_ms = 0.0
    topics = ["Họp rà soát giao diện", "Ăn tối nhóm sản phẩm", "Điểm tin đầu ngày"]
    valid_bodies = [
        "lùi lại 1 ngày nhé.",
        "dời lùi 2 ngày sang 19h nhé.",
        "dời sang hôm sau lúc 15h nhé.",
        "đẩy sớm lên 1 ngày nha.",
        "đổi sớm hơn 2 ngày lúc 14h30 nhé.",
        "họp gọn trong 30 phút thôi nhé.",
        "cắt ngắn xuống 45 phút nha.",
        "tăng thời lượng lên 2 tiếng nhé.",
        "dời lên sớm hơn mấy ngày nhé.",
    ]
    invalid_clocks = ["đổi sang 25h30 nhé.", "chuyển sang 15h80 nhé.", "dời sang 28h15 nhé."]
    for i in range(total):
        topic = rng.choice(topics)
        is_inv = i % 5 == 0
        body = rng.choice(invalid_clocks) if is_inv else rng.choice(valid_bodies)
        chat = f"Nam: {topic} {body}"
        t0 = time.perf_counter()
        try:
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                events,
            )
            max_ms = max(max_ms, (time.perf_counter() - t0) * 1000)
            assert prop.outcome in {
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
                ProposalOutcome.NO_CHANGE,
                ProposalOutcome.NEEDS_CLARIFICATION,
            }
            if is_inv:
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
            if prop.target_event_uid and any(
                e.uid == prop.target_event_uid and e.is_recurring for e in events
            ):
                assert prop.outcome == ProposalOutcome.NEEDS_CLARIFICATION
        except Exception as exc:
            failures.append(f"v21_{i}: {type(exc).__name__}: {exc}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_repull_etag_guard_v27_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized store import_events force_update_uids invariants (protect unpushed edits vs fast-forward clean synced)."""
    from slotmend.contracts import EventManualUpdateRequest, EventStatus

    total = 250
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        st = CalendarStore(Path(tmp) / "fuzz27.db")
        try:
            for i in range(total):
                uid = f"f27-{i}@slotmend.local"
                base = CalendarEvent(
                    id=f"id-{i}",
                    uid=uid,
                    summary=f"SumBase-{i}",
                    start_at="2026-12-18T14:00:00+07:00",
                    end_at="2026-12-18T15:00:00+07:00",
                    timezone="Asia/Ho_Chi_Minh",
                    location=f"LocBase-{i}",
                    status=EventStatus.CONFIRMED,
                )
                st.import_events([base], [])
                ev = st.get_event_by_uid(uid)
                assert ev is not None
                # Simulate local edit (bumps version to 2)
                st.manual_update_event(
                    ev.id,
                    EventManualUpdateRequest(
                        expected_version=ev.version,
                        location=f"LocLocal-{i}",
                    ),
                )
                remote_new = base.model_copy(update={"location": f"LocServer-{i}"})
                allow_ff = bool(rng.randint(0, 1))
                st.import_events([remote_new], [], force_update_uids={uid} if allow_ff else set())
                after = st.get_event_by_uid(uid)
                assert after is not None
                if allow_ff:
                    assert after.location == f"LocServer-{i}"
                else:
                    assert after.location == f"LocLocal-{i}"
        except Exception as exc:
            failures.append(f"f27: {type(exc).__name__}: {exc}")
        finally:
            st.close()
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_week_deltas_and_word_reminders_v22_250(
    rng: random.Random, demo_events: list[CalendarEvent]
) -> dict[str, Any]:
    """250 randomized v22 week deltas, hom-truoc, Vietnamese-word reminders, 12h30 dem, & non-leap guards."""
    total = 250
    failures: list[str] = []
    speakers = ["Minh", "Huy", "Lan", "An"]
    week_shifts = [
        ("lùi lại 1 tuần", "2026-12-25"),
        ("lùi một tuần", "2026-12-25"),
        ("đẩy sớm lên 1 tuần", "2026-12-11"),
        ("lùi lại hai ngày", "2026-12-20"),
    ]
    word_rems = [
        ("nhắc trước hai tiếng", 120),
        ("nhắc trước một tiếng", 60),
        ("nhắc trước một ngày", 1440),
        ("nhắc trước hai ngày", 2880),
    ]
    for i in range(total):
        sp = rng.choice(speakers)
        kind = i % 5
        if kind == 0:
            phrase, expected_day = rng.choice(week_shifts)
            rem_phrase, expected_rem = rng.choice(word_rems)
            chat = f"{sp}: Ăn tối nhóm sản phẩm {phrase} và {rem_phrase} nhé."
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                demo_events,
            )
            ch = {str(fc.field): str(fc.after or "") for fc in prop.field_changes}
            if (
                prop.outcome != ProposalOutcome.PROPOSE_UPDATE
                or not ch.get("start_at", "").startswith(expected_day)
                or ch.get("relative_reminder_minutes") != str(expected_rem)
            ):
                failures.append(f"v22_week_{i}: {prop.outcome} {ch}")
        elif kind == 1:
            hr = rng.choice([14, 15, 16])
            chat = f"{sp}: Họp rà soát giao diện dời lên hôm trước lúc {hr}h nhé."
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                demo_events,
            )
            ch = {str(fc.field): str(fc.after or "") for fc in prop.field_changes}
            if prop.outcome != ProposalOutcome.PROPOSE_UPDATE or not ch.get("start_at", "").startswith(
                f"2026-12-16T{hr:02d}:00"
            ):
                failures.append(f"v22_homtruoc_{i}: {prop.outcome} {ch}")
        elif kind == 2:
            chat = f"{sp}: Ăn tối nhóm sản phẩm dời sang 12h30 đêm nhé."
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                demo_events,
            )
            ch = {str(fc.field): str(fc.after or "") for fc in prop.field_changes}
            if prop.outcome != ProposalOutcome.PROPOSE_UPDATE or not ch.get("start_at", "").startswith(
                "2026-12-18T00:30"
            ):
                failures.append(f"v22_midnight_{i}: {prop.outcome} {ch}")
        elif kind == 3:
            yr = rng.choice([2027, 2029, 2030])
            chat = f"{sp}: Họp rà soát giao diện dời sang ngày 29/02/{yr} lúc 14h nhé."
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                demo_events,
            )
            if prop.outcome != ProposalOutcome.NEEDS_CLARIFICATION or any(
                fc.kind != FieldKind.ASK for fc in prop.field_changes
            ):
                failures.append(f"v22_nonleap_{i}: {prop.outcome}")
        else:
            vague = rng.choice(["mấy tuần", "vài tuần"])
            chat = f"{sp}: Họp rà soát giao diện dời lại {vague} nữa nhé."
            prop = analyze_chat_against_calendar(
                AnalyzeChatRequest(chat_text=chat, reference_date="2026-12-15", timezone="Asia/Ho_Chi_Minh"),
                demo_events,
            )
            if prop.outcome != ProposalOutcome.NEEDS_CLARIFICATION or any(
                fc.kind != FieldKind.ASK for fc in prop.field_changes
            ):
                failures.append(f"v22_vague_{i}: {prop.outcome}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_legacy_caldav_parity_v28_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized remote_snapshot diff + CalDAV lossless VALARM/ORGANIZER selective patch invariants."""
    from slotmend.calendar_core.ics_codec import patch_ics_vevent
    from slotmend.contracts import EventStatus
    from slotmend.integrations.providers import compute_outbound_diff

    total = 250
    failures: list[str] = []
    for i in range(total):
        old_loc = f"Phòng Cũ {i}"
        new_loc = f"Phòng Mới {i}"
        rem_mins = rng.choice([15, 30, 60, 120])
        base_ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Fuzz28//EN\r\n"
            "BEGIN:VEVENT\r\n"
            f"UID:f28-{i}@slotmend.local\r\n"
            f"SUMMARY:Họp Fuzz28 {i}\r\n"
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T150000\r\n"
            f"LOCATION:{old_loc}\r\n"
            "DESCRIPTION:Biên bản gốc 28\r\n"
            "ORGANIZER;CN=Lead:mailto:lead28@example.test\r\n"
            "ATTENDEE;CN=An:mailto:an28@example.test\r\n"
            "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-PT10M\r\nDESCRIPTION:Nhắc gốc\r\nEND:VALARM\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        remote_ev = CalendarEvent(
            id=f"id28-{i}",
            uid=f"f28-{i}@slotmend.local",
            summary=f"Họp Fuzz28 {i}",
            start_at="2026-12-18T14:00:00+07:00",
            end_at="2026-12-18T15:00:00+07:00",
            timezone="Asia/Ho_Chi_Minh",
            location=old_loc,
            notes="Biên bản gốc 28",
            status=EventStatus.CONFIRMED,
            relative_reminder_minutes=10,
        )
        local_ev = remote_ev.model_copy(
            update={"location": new_loc, "relative_reminder_minutes": rem_mins}
        )
        diff_fields = {
            str(d["field"]) for d in compute_outbound_diff(local_ev, remote_ev.mutable_snapshot())
        }
        if diff_fields != {"location", "relative_reminder_minutes"}:
            failures.append(f"f28_diff_{i}: {diff_fields}")
            continue

        include_rem = bool(i % 2)
        approved = {"location", "relative_reminder_minutes"} if include_rem else {"location"}
        patched = patch_ics_vevent(base_ics, local_ev, approved_fields=approved)
        if (
            new_loc not in patched
            or "lead28@example.test" not in patched
            or "an28@example.test" not in patched
            or "Biên bản gốc 28" not in patched
        ):
            failures.append(f"f28_loss_{i}")
            continue
        parsed_evs, _ = parse_ics_bytes(patched.encode("utf-8"))
        expected_rem = rem_mins if include_rem else 10
        if not parsed_evs or parsed_evs[0].relative_reminder_minutes != expected_rem:
            failures.append(
                f"f28_rem_roundtrip_{i}: got {parsed_evs[0].relative_reminder_minutes if parsed_evs else None} expected {expected_rem}"
            )
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_v23_ranges_nhac_som_and_next_month_250(
    rng: random.Random,
    demo_events: list[CalendarEvent],
) -> dict[str, Any]:
    """250 randomized v23 rưỡi/kém ranges, nhắc sớm/báo sớm, relative-month dates & 'gì đó' guards."""
    total = 250
    failures: list[str] = []
    max_ms = 0.0
    rem_verbs = ["nhắc sớm", "báo sớm", "nhắc trước"]
    range_templates = [
        ("từ 14h30 tới 16h rưỡi", "14:30", "16:30"),
        ("từ 14h kém 15 đến 15h30", "13:45", "15:30"),
        ("từ 15h rưỡi đến 17h kém 15", "15:30", "16:45"),
        ("từ 2 giờ rưỡi đến 4 giờ chiều", "14:30", "16:00"),
    ]
    for i in range(total):
        mode = i % 4
        if mode == 0:
            r_txt, exp_s, exp_e = rng.choice(range_templates)
            rem_v = rng.choice(rem_verbs)
            rem_m = rng.choice([15, 30, 45, 60])
            chat = f"Minh: Họp rà soát giao diện dời sang {r_txt} và {rem_v} {rem_m} phút nhé."
            exp_kind = "RANGE"
        elif mode == 1:
            day_n = rng.randint(2, 10)
            chat = f"Lan: Họp rà soát giao diện chuyển sang mùng {day_n} tháng sau lúc 15h nhé."
            exp_s = f"2027-01-{day_n:02d}T15:00"
            exp_e = ""
            rem_m = 0
            exp_kind = "NEXT_MONTH"
        elif mode == 2:
            hr = rng.choice([14, 15, 16, 19, 20])
            chat = f"An: Họp rà soát giao diện dời sang tầm {hr}h gì đó nhé."
            exp_s, exp_e, rem_m = "", "", 0
            exp_kind = "APPROX_ASK"
        else:
            chat = "Huy: Ăn tối nhóm sản phẩm dời sang nửa đêm 12h nhé."
            exp_s, exp_e, rem_m = "00:00", "", 0
            exp_kind = "MIDNIGHT"

        t0 = time.perf_counter()
        prop = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text=chat,
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
            ),
            demo_events,
        )
        max_ms = max(max_ms, (time.perf_counter() - t0) * 1000.0)
        ch = {fc.field: str(fc.after or "") for fc in prop.field_changes if fc.kind.value == "CHANGE"}
        if exp_kind == "RANGE":
            if (
                prop.outcome != ProposalOutcome.PROPOSE_UPDATE
                or f"T{exp_s}" not in ch.get("start_at", "")
                or f"T{exp_e}" not in ch.get("end_at", "")
                or ch.get("relative_reminder_minutes") != str(rem_m)
            ):
                failures.append(f"v23_range_{i}: {prop.outcome.value} {ch}")
        elif exp_kind == "NEXT_MONTH":
            if prop.outcome != ProposalOutcome.PROPOSE_UPDATE or not ch.get("start_at", "").startswith(exp_s):
                failures.append(f"v23_nextm_{i}: {prop.outcome.value} {ch}")
        elif exp_kind == "APPROX_ASK":
            if prop.outcome != ProposalOutcome.NEEDS_CLARIFICATION:
                failures.append(f"v23_approx_{i}: got {prop.outcome.value}")
        else:
            if prop.outcome != ProposalOutcome.PROPOSE_UPDATE or "T00:00" not in ch.get("start_at", ""):
                failures.append(f"v23_midnight_{i}: {prop.outcome.value} {ch}")
    return {"total": total, "failures": len(failures), "max_ms": round(max_ms, 2), "sample": failures[:5]}


def _fuzz_3provider_reminder_sync_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized Google/Outlook/CalDAV reminder parsing, diff, selective outbound & 3-way merge invariants."""
    from slotmend.contracts import EventStatus
    from slotmend.integrations.providers import (
        _parse_google_item,
        _parse_microsoft_graph_item,
        build_selective_outbound_event,
        compute_3way_remote_reconcile,
        compute_outbound_diff,
    )

    total = 250
    failures: list[str] = []
    for i in range(total):
        base_m = rng.choice([10, 15, 20, 30])
        new_m = rng.choice([45, 60, 90, 120])
        extra_m = rng.choice([720, 1440, 2880])
        if i % 2 == 0:
            g_item, g_issue = _parse_google_item(
                {
                    "id": f"fg-{i}",
                    "iCalUID": f"fg-{i}@slotmend.local",
                    "summary": f"Họp G29 {i}",
                    "location": f"Phòng G {i}",
                    "description": "Ghi chú gốc G",
                    "start": {"dateTime": "2026-12-18T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                    "end": {"dateTime": "2026-12-18T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                    "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": base_m}]},
                },
                "http://127.0.0.1:9999/events",
                "Asia/Ho_Chi_Minh",
            )
            if g_issue is not None or g_item is None or g_item.event.relative_reminder_minutes != base_m:
                failures.append(f"g_parse_{i}")
                continue
            base_snap = g_item.event.mutable_snapshot()
            local_ev = g_item.event.model_copy(
                update={
                    "relative_reminder_minutes": new_m,
                    "extra_relative_reminders": [extra_m],
                    "notes": "Nháp chưa duyệt",
                }
            )
            diff_f = {str(d["field"]) for d in compute_outbound_diff(local_ev, base_snap)}
            if not {"relative_reminder_minutes", "extra_relative_reminders_csv", "notes"}.issubset(diff_f):
                failures.append(f"g_diff_{i}: {diff_f}")
                continue
            sel_ev, sel_fields = build_selective_outbound_event(
                local_ev, base_snap, ["relative_reminder_minutes", "extra_relative_reminders_csv"]
            )
            if (
                sel_ev.notes != "Ghi chú gốc G"
                or sel_ev.relative_reminder_minutes != new_m
                or sel_ev.extra_relative_reminders != [extra_m]
                or set(sel_fields) != {"relative_reminder_minutes", "extra_relative_reminders_csv"}
            ):
                failures.append(f"g_sel_{i}")
                continue
            live_ev = g_item.event.model_copy(update={"summary": f"Họp G29 Remote {i}"})
            rec = compute_3way_remote_reconcile(
                base_snap, live_ev, local_ev, approved_fields=["relative_reminder_minutes"]
            )
            if rec["status"] != "SAFE_MERGE_AVAILABLE" or rec["merged_event"].relative_reminder_minutes != new_m:
                failures.append(f"g_rec_{i}: {rec['status']}")
        else:
            ms_item, ms_issue = _parse_microsoft_graph_item(
                {
                    "id": f"fms-{i}",
                    "iCalUId": f"fms-{i}@slotmend.local",
                    "subject": f"Họp MS29 {i}",
                    "location": {"displayName": f"Teams {i}"},
                    "start": {"dateTime": "2026-12-18T14:00:00", "timeZone": "SE Asia Standard Time"},
                    "end": {"dateTime": "2026-12-18T15:00:00", "timeZone": "SE Asia Standard Time"},
                    "isReminderOn": True,
                    "reminderMinutesBeforeStart": base_m,
                },
                "http://127.0.0.1:9999/me/events",
                "Asia/Ho_Chi_Minh",
            )
            if ms_issue is not None or ms_item is None or ms_item.event.relative_reminder_minutes != base_m:
                failures.append(f"ms_parse_{i}")
                continue
            base_snap = ms_item.event.mutable_snapshot()
            live_ev = ms_item.event.model_copy(update={"relative_reminder_minutes": 5, "status": EventStatus.CONFIRMED})
            local_ev = ms_item.event.model_copy(update={"relative_reminder_minutes": new_m})
            rec = compute_3way_remote_reconcile(base_snap, live_ev, local_ev)
            if rec["status"] != "CONFLICT_STOPPED" or "relative_reminder_minutes" not in rec["conflicting_fields"]:
                failures.append(f"ms_conflict_{i}: {rec['status']} {rec['conflicting_fields']}")
    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_propose_create_and_idempotency_250(
    rng: random.Random, demo_events: list[CalendarEvent]
) -> dict[str, Any]:
    """250 randomized cases: PROPOSE_CREATE extraction, strict allow_create_new=False isolation,
    safety stops on vague/ambiguous/topic-less chats, and idempotent CREATE + FK-safe Undo."""
    failures: list[str] = []
    total = 250
    speakers = ["Minh", "Lan", "An", "Vy", "Quân", "Huy"]
    dates = ["ngày mai", "thứ Bảy này", "Chủ Nhật này", "ngày 22/12", "ngày 24/12"]
    times = ["14h30", "19h", "15h-17h", "9h sáng", "20h15", "16h30 chiều"]
    topics = [
        "đi khám nha khoa",
        "đi ăn lẩu nhóm thiết kế",
        "đánh cầu lông cuối tuần",
        "đưa mèo đi tiêm phòng",
        "học tiếng Nhật giao tiếp",
        "gặp đối tác mới",
    ]
    venues = ["ở Phòng khám Nụ Cười", "tại Quán Gió Mới", "ở Sân Hoa Lư", ""]
    rems = ["nhắc trước 30 phút", "nhắc trước 45 phút", ""]

    # 1. 125 valid new-event creation chats + backward-compat allow_create_new=False check
    for i in range(125):
        spk = rng.choice(speakers)
        dt_tok = rng.choice(dates)
        tm_tok = rng.choice(times)
        top = rng.choice(topics)
        ven = rng.choice(venues)
        rem = rng.choice(rems)
        tail = " ".join(x for x in (ven, rem) if x).strip()
        chat = f"{spk}: {dt_tok} {tm_tok} {top} {tail} nhé.".replace("  ", " ")
        p_create = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text=chat,
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            demo_events,
        )
        p_compat = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text=chat,
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=False,
            ),
            demo_events,
        )
        if p_create.outcome != ProposalOutcome.PROPOSE_CREATE:
            failures.append(f"create_{i}: got {p_create.outcome} for {chat!r}")
            continue
        if p_compat.outcome == ProposalOutcome.PROPOSE_CREATE:
            failures.append(f"compat_{i}: leaked PROPOSE_CREATE when allow_create_new=False")
            continue
        ch = {fc.field: str(fc.after or "") for fc in p_create.field_changes if fc.kind == FieldKind.CHANGE}
        if not ch.get("summary") or len(ch["summary"]) < 3 or not ch.get("start_at") or not ch.get("end_at"):
            failures.append(f"fields_{i}: missing summary/time in {ch}")
            continue
        try:
            st_dt = datetime.fromisoformat(ch["start_at"])
            en_dt = datetime.fromisoformat(ch["end_at"])
            if en_dt <= st_dt:
                failures.append(f"order_{i}: end <= start ({ch['start_at']}..{ch['end_at']})")
        except ValueError as exc:
            failures.append(f"iso_{i}: {exc}")

    # 2. 75 safety-stop cases (ambiguous 12h, vague, tentative, topic-less edit-only)
    unsafe_templates = [
        "{spk}: {dt} đi khám nha khoa lúc 7 giờ nha.",
        "{spk}: {dt} đi ăn lẩu nhóm thiết kế tầm 8h tối gì đó nhé.",
        "{spk}: {dt} có khi đi đánh cầu lông lúc 16h nhé?",
        "{spk}: Chốt đổi sang 16h30 nhé.",
    ]
    for i in range(75):
        chat = rng.choice(unsafe_templates).format(spk=rng.choice(speakers), dt=rng.choice(dates))
        p_safe = analyze_chat_against_calendar(
            AnalyzeChatRequest(
                chat_text=chat,
                reference_date="2026-12-15",
                timezone="Asia/Ho_Chi_Minh",
                allow_create_new=True,
            ),
            demo_events,
        )
        if p_safe.outcome != ProposalOutcome.NEEDS_CLARIFICATION:
            failures.append(f"unsafe_{i}: expected NEEDS_CLARIFICATION, got {p_safe.outcome} for {chat!r}")

    # 3. 50 idempotent CREATE apply + FK-safe Undo invariants on SQLite
    with tempfile.TemporaryDirectory() as tmp:
        st = CalendarStore(Path(tmp) / "fuzz_create.db")
        try:
            st.import_events(demo_events, [])
            base_cnt = len(st.list_events())
            for i in range(50):
                day_num = 21 + (i % 8)
                hr = 13 + (i % 9)
                chat = f"Minh: Ngày {day_num}/12 {hr}h đi học workshop thiết kế số {i} ở Phòng Studio {i} nhé."
                prop = analyze_chat_against_calendar(
                    AnalyzeChatRequest(
                        chat_text=chat,
                        reference_date="2026-12-15",
                        timezone="Asia/Ho_Chi_Minh",
                        allow_create_new=True,
                    ),
                    st.list_events(),
                )
                if prop.outcome != ProposalOutcome.PROPOSE_CREATE:
                    failures.append(f"store_prop_{i}: {prop.outcome}")
                    continue
                st.save_proposal(prop)
                a1 = st.apply_proposal(prop.proposal_id)
                a2 = st.apply_proposal(prop.proposal_id)
                after_cnt = len(st.list_events())
                u1 = st.undo_revision(a1.revision_id)
                restored_cnt = len(st.list_events())
                if (
                    a1.status != ApplyStatus.APPLIED
                    or a2.status != ApplyStatus.ALREADY_APPLIED
                    or after_cnt != base_cnt + 1
                    or u1.status.value != "UNDONE"
                    or restored_cnt != base_cnt
                ):
                    failures.append(
                        f"store_idem_{i}: a1={a1.status} a2={a2.status} cnt={after_cnt}/{restored_cnt} u={u1.status}"
                    )
        finally:
            st.close()

    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def _fuzz_watcher_noise_filter_and_manual_crud_250(rng: random.Random) -> dict[str, Any]:
    """250 randomized cases: LocalChatWatcher noise/signal filter precision + SQLite v9
    manual event create validation, Undo, and app_settings persistence invariants."""
    failures: list[str] = []
    total = 250

    noise_pools = [
        "https://example.com/docs/v{n}?ref=tab_{n}",
        '{{"id": {n}, "status": "ok", "items": [1, 2, 3]}}',
        "def compute_value_{n}(x: int) -> int:\n    return x * 2",
        "SELECT * FROM events WHERE id = 'evt-{n}';",
        "ok bạn ơi cảm ơn nhiều nha {n}",
        "hahaha vui quá trời luôn {n}",
        "git commit -m 'chore: clean build {n}'",
        "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a{n:02d}",
    ]
    for i in range(100):
        txt = rng.choice(noise_pools).format(n=i)
        if looks_like_scheduling_chat(txt):
            failures.append(f"noise_fp_{i}: {txt!r}")

    signal_pools = [
        "Minh: Thứ Sáu này {h}h họp nhóm sản phẩm ở Phòng {n} nhé.",
        "Lan: Ngày mai {h}h30 đi ăn trưa cùng team ở Quán Xanh {n} nha.",
        "An: Cuộc họp chiều nay dời sang {h}h15 nhé mọi người.",
        "Vy: Chủ Nhật lúc {h}h đi khám nha khoa, nhắc trước 30 phút nhé.",
        "Huy: Hủy kèo cà phê sáng mai nha cả nhà, bận đột xuất.",
    ]
    for i in range(100):
        txt = rng.choice(signal_pools).format(h=rng.randint(8, 21), n=i)
        if not looks_like_scheduling_chat(txt):
            failures.append(f"signal_fn_{i}: {txt!r}")

    with tempfile.TemporaryDirectory() as tmp:
        st = CalendarStore(Path(tmp) / "fuzz_manual.db")
        try:
            for i in range(30):
                day = 10 + (i % 18)
                hr = 8 + (i % 10)
                rem = rng.choice([None, 15, 30, 45, 60, 120, 1440])
                req = EventManualCreateRequest(
                    summary=f"Lịch tạo tay Fuzz {i}",
                    start_at=f"2026-12-{day:02d}T{hr:02d}:00:00+07:00",
                    end_at=f"2026-12-{day:02d}T{hr + 1:02d}:30:00+07:00",
                    timezone="Asia/Ho_Chi_Minh",
                    location=f"Phòng Fuzz {i}",
                    notes=f"Ghi chú {i}",
                    relative_reminder_minutes=rem,
                )
                status, ev, _msg = st.create_event_manual(req)
                st.set_setting(f"fuzz_k_{i}", {"idx": i, "rem": rem})
                got_setting = st.get_setting(f"fuzz_k_{i}")
                u = st.undo_revision()
                if (
                    status != ApplyStatus.APPLIED
                    or ev is None
                    or ev.relative_reminder_minutes != rem
                    or got_setting != {"idx": i, "rem": rem}
                    or u.status.value != "UNDONE"
                    or len(st.list_events()) != 0
                ):
                    failures.append(f"manual_valid_{i}: status={status} u={u.status}")

            bad_cases: list[dict[str, Any]] = [
                {
                    "summary": "Giờ ngược",
                    "start_at": "2026-12-20T15:00:00+07:00",
                    "end_at": "2026-12-20T14:00:00+07:00",
                    "timezone": "Asia/Ho_Chi_Minh",
                },
                {
                    "summary": "   ",
                    "start_at": "2026-12-20T15:00:00+07:00",
                    "end_at": "2026-12-20T16:00:00+07:00",
                    "timezone": "Asia/Ho_Chi_Minh",
                },
                {
                    "summary": "Múi giờ sai",
                    "start_at": "2026-12-20T15:00:00+07:00",
                    "end_at": "2026-12-20T16:00:00+07:00",
                    "timezone": "Mars/Olympus",
                },
                {
                    "summary": "Nhắc việc âm",
                    "start_at": "2026-12-20T15:00:00+07:00",
                    "end_at": "2026-12-20T16:00:00+07:00",
                    "timezone": "Asia/Ho_Chi_Minh",
                    "relative_reminder_minutes": -10,
                },
            ]
            for i in range(20):
                payload = bad_cases[i % len(bad_cases)]
                rejected = False
                try:
                    req_bad = EventManualCreateRequest(**payload)
                    st_bad, ev_bad, _m_bad = st.create_event_manual(req_bad)
                    rejected = st_bad == ApplyStatus.REJECTED and ev_bad is None
                except ValueError:
                    rejected = True
                if not rejected or len(st.list_events()) != 0:
                    failures.append(f"manual_invalid_{i}: not rejected ({payload})")
        finally:
            st.close()

    return {"total": total, "failures": len(failures), "sample": failures[:5]}


def run_property_fuzz() -> dict[str, Any]:
    rng = random.Random(SEED)
    demo_events, _ = parse_ics_bytes(load_demo_ics_bytes())
    t0 = time.perf_counter()

    sections = {
        "nlp_400": _fuzz_nlp_400(rng, demo_events),
        "ics_300": _fuzz_ics_300(rng),
        "formats_300": _fuzz_formats_300(rng),
        "recurrence_200": _fuzz_recurrence_200(rng),
        "store_merge_300": _fuzz_store_merge_invariants_300(rng),
        "itip_250": _fuzz_itip_250(rng, demo_events),
        "reconcile_3way_250": _fuzz_reconcile_3way_250(rng),
        "bilingual_v12_250": _fuzz_bilingual_v12_250(rng, demo_events),
        "regional_social_v13_250": _fuzz_regional_social_v13_250(rng, demo_events),
        "service_booking_v14_250": _fuzz_service_booking_v14_250(rng, demo_events),
        "consensus_v15_250": _fuzz_consensus_v15_250(rng, demo_events),
        "written_time_and_travel_v16_v17_250": _fuzz_written_time_and_travel_v16_v17_250(rng, demo_events),
        "multitier_valarm_roundtrip_250": _fuzz_multitier_valarm_roundtrip_250(rng),
        "multi_event_numbered_v23_250": _fuzz_multi_event_numbered_v23_250(rng, demo_events),
        "url_control_char_guard_v23_250": _fuzz_url_and_smbak_audit_250(rng),
        "casual_chains_v18_250": _fuzz_casual_chains_v18_250(rng, demo_events),
        "partial_patch_reconcile_v24_250": _fuzz_partial_patch_reconcile_v24_250(rng),
        "uncancel_and_multiweek_v19_250": _fuzz_uncancel_and_multiweek_v19_250(rng, demo_events),
        "caldav_lossless_patch_v25_250": _fuzz_caldav_lossless_patch_v25_250(rng),
        "colloquial_v20_and_speaker_guard_250": _fuzz_colloquial_v20_and_speaker_guard_250(rng, demo_events),
        "selective_rollback_invariants_v26_250": _fuzz_selective_rollback_invariants_v26_250(rng),
        "day_deltas_and_invalid_clock_v21_250": _fuzz_day_deltas_and_invalid_clock_v21_250(rng, demo_events),
        "repull_etag_guard_v27_250": _fuzz_repull_etag_guard_v27_250(rng),
        "week_deltas_and_word_reminders_v22_250": _fuzz_week_deltas_and_word_reminders_v22_250(rng, demo_events),
        "legacy_caldav_parity_v28_250": _fuzz_legacy_caldav_parity_v28_250(rng),
        "v23_ranges_nhac_som_and_next_month_250": _fuzz_v23_ranges_nhac_som_and_next_month_250(rng, demo_events),
        "three_provider_reminder_sync_250": _fuzz_3provider_reminder_sync_250(rng),
        "propose_create_and_idempotency_250": _fuzz_propose_create_and_idempotency_250(rng, demo_events),
        "watcher_noise_filter_and_manual_crud_250": _fuzz_watcher_noise_filter_and_manual_crud_250(rng),
    }
    total_cases = sum(s["total"] for s in sections.values())
    total_failures = sum(s["failures"] for s in sections.values())
    return {
        "seed": SEED,
        "total_cases": total_cases,
        "total_failures": total_failures,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "sections": sections,
    }


if __name__ == "__main__":
    summary = run_property_fuzz()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary["total_failures"] > 0:
        raise SystemExit(1)
