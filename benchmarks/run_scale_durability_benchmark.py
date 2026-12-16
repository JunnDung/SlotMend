"""Scale, SQLite WAL concurrency, and encrypted .smbak durability benchmark (500-event annual calendar).

Measures real wall-clock latency and data-safety invariants across 12 scenarios:
  1. Bulk .ics parse & SQLite import of 500 synthetic events (normal + RRULE + reminders + 3 source calendars)
  2. Idempotent re-import of the same 500-event .ics (0 duplicates, unchanged == 500)
  3. Diacritic-folded Vietnamese search & faceted filtering over 500 events
  4. Vietnamese chat analysis, exact target matching out of 500 events, and atomic apply
  5. Full-calendar conflict scan + RRULE-aware free-slot suggestions over 500 events
  6. 8-thread concurrent SQLite WAL read/write stress (0 SQLITE_BUSY / OperationalError)
  7. SQLite PRAGMA integrity_check & foreign_key_check after concurrent stress
  8. Authenticated AES-256-GCM .smbak encrypted backup of full 500-event state
  9. Wrong-passphrase restore rejection with zero mutation of live 500-event DB
 10. Atomic .smbak restore onto a fresh DB preserving all 500 events & revisions
 11. Corrupted SQLite file detection, quarantine, and full recovery from .smbak
 12. Clean local wipe_all() to 0 rows with healthy post-wipe SQLite integrity

100% offline, synthetic data only, zero network calls, zero telemetry.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from slotmend.calendar_core.analytics import detect_calendar_conflicts, filter_events
from slotmend.calendar_core.backup import (
    BackupAuthError,
    decrypt_backup_payload,
    encrypt_backup_payload,
)
from slotmend.calendar_core.durability import (
    check_sqlite_file_integrity,
    recover_db_from_encrypted_backup,
)
from slotmend.calendar_core.free_slots import find_alternative_free_slots
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.calendar_core.store import CalendarStore
from slotmend.contracts import AnalyzeChatRequest, EventManualUpdateRequest, ProposalOutcome
from slotmend.detection.pipeline import analyze_chat_against_calendar


@dataclass
class ScaleCheckResult:
    check_id: str
    passed: bool
    elapsed_ms: float
    detail: str


def generate_synthetic_500_ics() -> tuple[bytes, str]:
    """Generate a deterministic 500-event synthetic annual .ics calendar (all fictional data)."""
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SlotMend//ScaleBenchmark500//VN",
        "X-WR-TIMEZONE:Asia/Ho_Chi_Minh",
    ]
    base_day = date(2026, 1, 5)
    topics = [
        "Họp sản phẩm sprint",
        "Kiểm thử hiệu năng hệ thống",
        "Trao đổi thiết kế giao diện",
        "Đồng bộ tài liệu kỹ thuật",
        "Gặp đối tác triển khai",
        "Khám sức khỏe định kỳ",
        "Tập thể thao cuối chiều",
        "Học ngoại ngữ buổi tối",
        "Rà soát bảo mật nội bộ",
        "Lập kế hoạch quý mới",
    ]
    venues = [
        "Phòng họp B2",
        "Quán Cà Phê Sáng Tạo",
        "Văn phòng tầng 6",
        "Hội trường Trung Tâm",
        "Trực tuyến Google Meet",
        "Tòa nhà Landmark Nam",
        "Thư viện Công Nghệ",
        "Trung tâm Thể thao Quận 3",
    ]
    target_uid = "scale-target-event-2026-12-18@slotmend.local"

    # Event 0: well-known target event on Fri 2026-12-18 19:00-20:30
    lines.extend(
        [
            "BEGIN:VEVENT",
            f"UID:{target_uid}",
            "SUMMARY:Tổng kết dự án Sao Bắc Đẩu",
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T190000",
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T203000",
            "LOCATION:Quán Trà Sen Phố Cổ",
            "DESCRIPTION:Lịch giả lập mục tiêu kiểm thử quy mô 500 sự kiện.",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            "TRIGGER:-PT30M",
            "DESCRIPTION:Rời nhà trước 30 phút",
            "END:VALARM",
            "END:VEVENT",
        ]
    )

    # Event 1: intentional neighbor event overlapping 20:00-21:30 on 2026-12-18 to test conflict & free slots
    lines.extend(
        [
            "BEGIN:VEVENT",
            "UID:scale-conflict-neighbor-2026-12-18@slotmend.local",
            "SUMMARY:Gọi điện tổng kết đối tác miền Nam",
            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T200000",
            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T213000",
            "LOCATION:Trực tuyến Zoom",
            "END:VEVENT",
        ]
    )

    # Remaining 498 events distributed across 2026 (40 recurring RRULE + 458 single events)
    for idx in range(2, 500):
        day_offset = (idx * 3) % 345
        ev_day = base_day + timedelta(days=day_offset)
        start_hour = 8 + (idx % 11)  # 08:00 .. 18:00
        start_min = 0 if idx % 2 == 0 else 30
        start_dt = datetime(ev_day.year, ev_day.month, ev_day.day, start_hour, start_min)
        end_dt = start_dt + timedelta(minutes=60 if idx % 3 != 0 else 90)
        topic = topics[idx % len(topics)]
        venue = venues[idx % len(venues)]
        is_rrule = idx < 42  # 40 recurring events

        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:scale-ev-{idx:04d}@slotmend.local",
                f"SUMMARY:{topic} #{idx:03d}",
                f"DTSTART;TZID=Asia/Ho_Chi_Minh:{start_dt.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND;TZID=Asia/Ho_Chi_Minh:{end_dt.strftime('%Y%m%dT%H%M%S')}",
                f"LOCATION:{venue}",
                f"DESCRIPTION:Ghi chú tổng hợp tự động số {idx:03d}.",
            ]
        )
        if is_rrule:
            lines.append("RRULE:FREQ=WEEKLY;COUNT=6")
        if idx % 5 == 0:
            lead = 15 if idx % 10 == 0 else 30
            lines.extend(
                [
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"TRIGGER:-PT{lead}M",
                    f"DESCRIPTION:Nhắc trước {lead} phút",
                    "END:VALARM",
                ]
            )
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8"), target_uid


def run_scale_durability_benchmark() -> dict[str, Any]:
    """Run all 12 500-event scale, WAL concurrency, and .smbak durability checks."""
    checks: list[ScaleCheckResult] = []
    timings: dict[str, float] = {}
    ics_bytes, target_uid = generate_synthetic_500_ics()
    passphrase = "SlotMend-Scale-Test-Passphrase-2026!"

    with tempfile.TemporaryDirectory(prefix="slotmend_scale500_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        db_path = tmp_root / "scale500.db"
        store = CalendarStore(db_path)

        try:
            # 1. Bulk parse & import 500 events across 3 source calendars
            t0 = time.perf_counter()
            parsed_events, issues = parse_ics_bytes(ics_bytes, default_timezone="Asia/Ho_Chi_Minh")
            t_parse = (time.perf_counter() - t0) * 1000.0
            calendars = ("cong-viec", "ca-nhan", "nhom-du-an")
            for idx, ev in enumerate(parsed_events):
                ev.source_calendar = calendars[idx % len(calendars)]
            t1 = time.perf_counter()
            imp1 = store.import_events(parsed_events, issues)
            t_imp1 = (time.perf_counter() - t1) * 1000.0
            timings["parse_500_ms"] = round(t_parse, 2)
            timings["import_500_ms"] = round(t_imp1, 2)
            all_events = store.list_events()
            ok1 = (
                len(parsed_events) == 500
                and len(issues) == 40  # 40 recurring RRULE events surfaced explicitly as UNSUPPORTED
                and imp1.imported_count == 500
                and len(all_events) == 500
            )
            checks.append(
                ScaleCheckResult(
                    "scale_01_bulk_import_500",
                    ok1,
                    round(t_parse + t_imp1, 2),
                    f"parsed={len(parsed_events)} imported={imp1.imported_count} parse={t_parse:.1f}ms import={t_imp1:.1f}ms",
                )
            )

            # 2. Idempotent re-import of the same 500 events
            t2 = time.perf_counter()
            imp2 = store.import_events(parsed_events, issues)
            t_imp2 = (time.perf_counter() - t2) * 1000.0
            timings["reimport_500_ms"] = round(t_imp2, 2)
            ok2 = (
                imp2.imported_count == 0
                and imp2.updated_count == 0
                and imp2.unchanged_count == 500
                and len(store.list_events()) == 500
            )
            checks.append(
                ScaleCheckResult(
                    "scale_02_idempotent_reimport_500",
                    ok2,
                    round(t_imp2, 2),
                    f"unchanged={imp2.unchanged_count} updated={imp2.updated_count} total={len(store.list_events())}",
                )
            )

            # 3. Diacritic-folded Vietnamese search & faceted calendar filter on 500 events
            all_events = store.list_events()
            t3 = time.perf_counter()
            q_hits = filter_events(all_events, q="kiem thu hieu nang")
            cal_hits = filter_events(all_events, source_calendar="cong-viec", recurring=True)
            target_hits = filter_events(all_events, q="sao bac dau")
            t_search = (time.perf_counter() - t3) * 1000.0
            timings["search_500_ms"] = round(t_search, 2)
            ok3 = len(q_hits) >= 40 and len(cal_hits) >= 10 and len(target_hits) == 1 and target_hits[0].uid == target_uid
            checks.append(
                ScaleCheckResult(
                    "scale_03_vietnamese_folded_search_500",
                    ok3,
                    round(t_search, 2),
                    f"q_hits={len(q_hits)} cal_rrule_hits={len(cal_hits)} target_hits={len(target_hits)}",
                )
            )

            # 4. Analyze Vietnamese chat against all 500 events -> exact match + apply proposal
            t4 = time.perf_counter()
            proposal = analyze_chat_against_calendar(
                AnalyzeChatRequest(
                    chat_text=(
                        "Minh: Buổi tổng kết dự án Sao Bắc Đẩu tối thứ Sáu dời sang 18h30 nhé?\n"
                        "Lan: Ok chốt 18h30, đổi sang Quán Gió Hồ Tây và nhắc trước 45 phút với 15 phút nha."
                    ),
                    reference_date="2026-12-15",
                    timezone="Asia/Ho_Chi_Minh",
                ),
                all_events,
            )
            t_analyze = (time.perf_counter() - t4) * 1000.0
            timings["analyze_500_ms"] = round(t_analyze, 2)
            store.save_proposal(proposal)
            apply_res = store.apply_proposal(proposal.proposal_id)
            revisions = store.list_revisions()
            updated_target = next((e for e in store.list_events() if e.uid == target_uid), None)
            ok4 = (
                proposal.outcome == ProposalOutcome.PROPOSE_UPDATE
                and proposal.target_event_uid == target_uid
                and apply_res.status == "APPLIED"
                and updated_target is not None
                and updated_target.start_at.startswith("2026-12-18T18:30")
                and updated_target.location == "Quán Gió Hồ Tây"
                and updated_target.relative_reminder_minutes == 15
                and updated_target.extra_relative_reminders == [45]
                and len(revisions) == 1
            )
            checks.append(
                ScaleCheckResult(
                    "scale_04_analyze_target_in_500",
                    ok4,
                    round(t_analyze, 2),
                    f"outcome={proposal.outcome.value} apply={apply_res.status} analyze={t_analyze:.1f}ms",
                )
            )

            # 5. Full conflict scan + RRULE-aware free-slot suggestion over 500 events
            all_events = store.list_events()
            t5 = time.perf_counter()
            conflicts_map = detect_calendar_conflicts(all_events)
            free_res = find_alternative_free_slots(
                all_events,
                desired_start_iso="2026-12-18T20:00:00+07:00",
                duration_minutes=60,
                timezone_name="Asia/Ho_Chi_Minh",
                exclude_event_id=updated_target.id if updated_target else None,
                max_suggestions=3,
                search_days=2,
            )
            t_slots = (time.perf_counter() - t5) * 1000.0
            timings["conflicts_and_slots_500_ms"] = round(t_slots, 2)
            ok5 = isinstance(conflicts_map, list) and len(conflicts_map) >= 1 and len(free_res.suggestions) == 3
            checks.append(
                ScaleCheckResult(
                    "scale_05_conflicts_and_free_slots_500",
                    ok5,
                    round(t_slots, 2),
                    f"conflict_pairs={len(conflicts_map)} free_slots={len(free_res.suggestions)}",
                )
            )

            # 6. 8-thread concurrent SQLite WAL read/write stress (0 SQLITE_BUSY)
            editable_ids = [
                e.id for e in all_events if not e.is_recurring and e.uid != target_uid
            ][:8]
            errors: list[str] = []
            err_lock = threading.Lock()
            t6 = time.perf_counter()

            def _worker(worker_idx: int) -> None:
                try:
                    ev_id = editable_ids[worker_idx]
                    for step in range(4):
                        ev_list = store.list_events()
                        _ = filter_events(ev_list, q="hop san pham")
                        store.manual_update_event(
                            ev_id,
                            EventManualUpdateRequest(
                                notes=f"Cập nhật song song luồng {worker_idx} vòng {step}",
                            ),
                        )
                        store.mark_reminder_fired(f"scale-rem-{worker_idx}-{step}", ev_id)
                except Exception as exc:  # noqa: BLE001
                    with err_lock:
                        errors.append(f"w{worker_idx}:{type(exc).__name__}:{exc}")

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(_worker, range(8)))
            t_conc = (time.perf_counter() - t6) * 1000.0
            timings["concurrent_wal_8threads_ms"] = round(t_conc, 2)
            fired_keys = store.get_fired_reminder_keys()
            ok6 = len(errors) == 0 and len(fired_keys) >= 32 and len(store.list_events()) == 500
            checks.append(
                ScaleCheckResult(
                    "scale_06_concurrent_wal_8_threads",
                    ok6,
                    round(t_conc, 2),
                    f"errors={len(errors)} fired_keys={len(fired_keys)} elapsed={t_conc:.1f}ms",
                )
            )

            # 7. SQLite PRAGMA integrity_check & foreign_key_check after stress
            t7 = time.perf_counter()
            store.checkpoint()
            integ = store.check_integrity()
            t_integ = (time.perf_counter() - t7) * 1000.0
            ok7 = (
                integ.healthy
                and integ.integrity_messages == ["ok"]
                and integ.foreign_key_violations == 0
                and integ.schema_version >= 8
                and integ.event_count == 500
            )
            checks.append(
                ScaleCheckResult(
                    "scale_07_sqlite_integrity_after_stress",
                    ok7,
                    round(t_integ, 2),
                    f"healthy={integ.healthy} fk_violations={integ.foreign_key_violations} schema=v{integ.schema_version} events={integ.event_count}",
                )
            )

            # 8. Export full 500-event state to authenticated AES-256-GCM .smbak
            t8 = time.perf_counter()
            snapshot = store.export_state_snapshot()
            smbak_bytes = encrypt_backup_payload(snapshot, passphrase, iterations=60_000)
            t_enc = (time.perf_counter() - t8) * 1000.0
            timings["smbak_encrypt_500_ms"] = round(t_enc, 2)
            no_plaintext_leak = b"Sao Bac Dau" not in smbak_bytes and "Quán Gió Hồ Tây".encode() not in smbak_bytes
            ok8 = len(smbak_bytes) > 512 and smbak_bytes[:4] == b"SMBK" and no_plaintext_leak
            checks.append(
                ScaleCheckResult(
                    "scale_08_encrypted_smbak_export_500",
                    ok8,
                    round(t_enc, 2),
                    f"size_kb={len(smbak_bytes)/1024.0:.1f} plaintext_hidden={no_plaintext_leak}",
                )
            )

            # 9. Wrong passphrase rejected cleanly without mutating live DB
            t9 = time.perf_counter()
            wrong_rejected = False
            try:
                decrypt_backup_payload(smbak_bytes, "Wrong-Passphrase-9999!")
            except BackupAuthError:
                wrong_rejected = True
            t_wrong = (time.perf_counter() - t9) * 1000.0
            ok9 = wrong_rejected and len(store.list_events()) == 500
            checks.append(
                ScaleCheckResult(
                    "scale_09_wrong_passphrase_rejected_500",
                    ok9,
                    round(t_wrong, 2),
                    f"rejected={wrong_rejected} live_events_intact={len(store.list_events())}",
                )
            )

            # 10. Atomic .smbak restore onto a fresh DB recovers all 500 events + revisions + multi-tier reminders
            t10 = time.perf_counter()
            fresh_db = tmp_root / "fresh_restore.db"
            fresh_store = CalendarStore(fresh_db)
            try:
                decrypted = decrypt_backup_payload(smbak_bytes, passphrase)
                restored_counts = fresh_store.restore_state_snapshot(decrypted)
                fresh_target = next((e for e in fresh_store.list_events() if e.uid == target_uid), None)
                fresh_integ = fresh_store.check_integrity()
            finally:
                fresh_store.close()
            t_rest = (time.perf_counter() - t10) * 1000.0
            timings["smbak_restore_500_ms"] = round(t_rest, 2)
            ok10 = (
                restored_counts.get("events_restored") == 500
                and restored_counts.get("revisions_restored", 0) >= 1
                and fresh_target is not None
                and fresh_target.location == "Quán Gió Hồ Tây"
                and fresh_target.extra_relative_reminders == [45]
                and fresh_integ.healthy
            )
            checks.append(
                ScaleCheckResult(
                    "scale_10_atomic_smbak_restore_fresh_500",
                    ok10,
                    round(t_rest, 2),
                    f"events={restored_counts.get('events_restored')} revisions={restored_counts.get('revisions_restored')} healthy={fresh_integ.healthy}",
                )
            )

            # 11. Corrupted SQLite file quarantine & full recovery from .smbak
            t11 = time.perf_counter()
            store.close()
            corrupt_db = tmp_root / "corrupted_live.db"
            corrupt_db.write_bytes(b"CORRUPTED_SQLITE_HEADER_BYTES_FOR_RECOVERY_TEST" * 128)
            pre_integ = check_sqlite_file_integrity(corrupt_db)
            rec = recover_db_from_encrypted_backup(corrupt_db, smbak_bytes, passphrase)
            post_integ = check_sqlite_file_integrity(corrupt_db)
            rec_store = CalendarStore(corrupt_db)
            try:
                rec_count = len(rec_store.list_events())
            finally:
                rec_store.close()
            t_rec = (time.perf_counter() - t11) * 1000.0
            quarantined_exists = bool(rec.quarantined_filename) and (tmp_root / rec.quarantined_filename).exists()
            ok11 = (
                not pre_integ.healthy
                and rec.recovered
                and quarantined_exists
                and post_integ.healthy
                and rec_count == 500
            )
            checks.append(
                ScaleCheckResult(
                    "scale_11_corrupted_db_quarantine_and_recovery",
                    ok11,
                    round(t_rec, 2),
                    f"pre_healthy={pre_integ.healthy} quarantined={quarantined_exists} post_events={rec_count}",
                )
            )

            # 12. Clean local wipe_all() leaves 0 events & healthy SQLite integrity
            t12 = time.perf_counter()
            wipe_store = CalendarStore(corrupt_db)
            try:
                wipe_store.wipe_all()
                wipe_store.checkpoint()
                wipe_events = len(wipe_store.list_events())
                wipe_revs = len(wipe_store.list_revisions())
                wipe_integ = wipe_store.check_integrity()
            finally:
                wipe_store.close()
            t_wipe = (time.perf_counter() - t12) * 1000.0
            ok12 = wipe_events == 0 and wipe_revs == 0 and wipe_integ.healthy
            checks.append(
                ScaleCheckResult(
                    "scale_12_wipe_all_clean_integrity",
                    ok12,
                    round(t_wipe, 2),
                    f"events={wipe_events} revisions={wipe_revs} healthy={wipe_integ.healthy}",
                )
            )
        finally:
            store.close()

    passed_count = sum(1 for c in checks if c.passed)
    return {
        "total": len(checks),
        "passed": passed_count,
        "failed": len(checks) - passed_count,
        "timings_ms": timings,
        "checks": [asdict(c) for c in checks],
    }


def main() -> int:
    report = run_scale_durability_benchmark()
    print(f"SlotMend 500-Event Scale & SQLite WAL Durability: {report['passed']}/{report['total']} PASS")
    for chk in report["checks"]:
        mark = "PASS" if chk["passed"] else "FAIL"
        print(f"  [{mark}] {chk['check_id']} ({chk['elapsed_ms']:.1f} ms) — {chk['detail']}")
    print("Key Timings (ms):", json.dumps(report["timings_ms"], ensure_ascii=False))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
