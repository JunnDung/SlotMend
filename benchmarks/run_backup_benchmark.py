"""Benchmark & adversarial tamper-resistance audit for AES-256-GCM encrypted local backups."""

from __future__ import annotations

import json
import struct
import tempfile
import time
from pathlib import Path

from slotmend.calendar_core.backup import (
    BackupAuthError,
    BackupError,
    BackupFormatError,
    decrypt_backup_payload,
    encrypt_backup_payload,
)
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.calendar_core.store import CalendarStore
from slotmend.demo_data import load_demo_ics_bytes


def run_backup_benchmark() -> dict[str, object]:
    checks: list[dict[str, object]] = []

    def rec(cid: str, ok: bool, detail: str) -> None:
        checks.append({"case_id": cid, "passed": ok, "detail": detail})

    with tempfile.TemporaryDirectory() as tmp:
        store = CalendarStore(Path(tmp) / "src.db")
        try:
            evs, issues = parse_ics_bytes(load_demo_ics_bytes())
            store.import_events(evs, issues)
            snap = store.export_state_snapshot()
        finally:
            store.close()

        raw_json_bytes = len(json.dumps(snap, ensure_ascii=False).encode("utf-8"))
        pw = "SlotMend-Strong-Pass-2026!"

        t0 = time.perf_counter()
        blob = encrypt_backup_payload(snap, pw)
        enc_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        t1 = time.perf_counter()
        dec = decrypt_backup_payload(blob, pw)
        dec_ms = round((time.perf_counter() - t1) * 1000.0, 2)

        # 1. Exact round-trip fidelity
        rec("bak_01_roundtrip_exact_match", dec == snap, f"events={len(dec['events'])}")

        # 2. Zero plaintext leakage in ciphertext
        rec(
            "bak_02_zero_plaintext_leak",
            ("Ăn tối nhóm sản phẩm".encode() not in blob) and (b"demo-dinner" not in blob),
            f"raw={raw_json_bytes}B encrypted={len(blob)}B",
        )

        # 3. Wrong passphrase rejected (BackupAuthError)
        try:
            decrypt_backup_payload(blob, "Wrong-Passphrase-999!")
            rec("bak_03_wrong_passphrase_rejected", False, "unexpectedly succeeded")
        except BackupAuthError:
            rec("bak_03_wrong_passphrase_rejected", True, "rejected with BackupAuthError")

        # 4. Short passphrase rejected on encrypt
        try:
            encrypt_backup_payload(snap, "short")
            rec("bak_04_short_passphrase_rejected", False, "unexpectedly succeeded")
        except BackupError:
            rec("bak_04_short_passphrase_rejected", True, "rejected < 8 chars")

        # 5. 1-bit ciphertext flip rejected
        tampered_ct = bytearray(blob)
        tampered_ct[-20] ^= 0x01
        try:
            decrypt_backup_payload(bytes(tampered_ct), pw)
            rec("bak_05_1bit_ciphertext_flip_rejected", False, "unexpectedly succeeded")
        except BackupAuthError:
            rec("bak_05_1bit_ciphertext_flip_rejected", True, "GCM tag rejected 1-bit flip")

        # 6. 1-bit GCM auth tag flip rejected
        tampered_tag = bytearray(blob)
        tampered_tag[-1] ^= 0x80
        try:
            decrypt_backup_payload(bytes(tampered_tag), pw)
            rec("bak_06_1bit_tag_flip_rejected", False, "unexpectedly succeeded")
        except BackupAuthError:
            rec("bak_06_1bit_tag_flip_rejected", True, "GCM tag rejected")

        # 7. 1-bit AAD header tamper rejected
        (hlen,) = struct.unpack(">I", blob[4:8])
        tampered_hdr = bytearray(blob)
        # Flip last digit of created_at in header JSON (stays valid JSON, changes AAD!)
        idx_ts = blob.find(b"created_at")
        tampered_hdr[idx_ts + 20] ^= 0x01
        try:
            decrypt_backup_payload(bytes(tampered_hdr), pw)
            rec("bak_07_header_aad_tamper_rejected", False, "unexpectedly succeeded")
        except (BackupAuthError, BackupFormatError):
            rec("bak_07_header_aad_tamper_rejected", True, f"header_len={hlen} AAD protected")

        # 8. Truncated file rejected
        try:
            decrypt_backup_payload(blob[: len(blob) // 2], pw)
            rec("bak_08_truncated_file_rejected", False, "unexpectedly succeeded")
        except (BackupAuthError, BackupFormatError):
            rec("bak_08_truncated_file_rejected", True, "truncated rejected")

        # 9. Wrong magic / random garbage rejected
        try:
            decrypt_backup_payload(b"NOT_SMBK_GARBAGE_BYTES_0123456789", pw)
            rec("bak_09_invalid_magic_rejected", False, "unexpectedly succeeded")
        except BackupFormatError:
            rec("bak_09_invalid_magic_rejected", True, "magic checked")

        # 10. Atomic rollback: corrupted event inside restore leaves existing DB 100% untouched!
        dest = CalendarStore(Path(tmp) / "dest.db")
        try:
            dest.import_events(evs, issues)
            before_count = len(dest.list_events())
            bad_snap = {
                "events": [{"id": "bad", "uid": "u1", "summary": "x"}],  # missing start_at/end_at
                "revisions": [],
                "applied_fingerprints": [],
                "caldav_links": [],
                "fired_reminders": [],
            }
            rollback_ok = False
            try:
                dest.restore_state_snapshot(bad_snap)
            except Exception:
                rollback_ok = len(dest.list_events()) == before_count
            rec(
                "bak_10_atomic_rollback_preserves_db",
                rollback_ok,
                f"before={before_count} after={len(dest.list_events())}",
            )
        finally:
            dest.close()

    passed = sum(1 for c in checks if c["passed"])
    failures = [c for c in checks if not c["passed"]]
    return {
        "total": len(checks),
        "passed": passed,
        "failed": len(failures),
        "raw_json_bytes": raw_json_bytes,
        "encrypted_bytes": len(blob),
        "compression_ratio": round(len(blob) / max(1, raw_json_bytes), 3),
        "encrypt_ms": enc_ms,
        "decrypt_ms": dec_ms,
        "failures": failures,
    }


if __name__ == "__main__":
    report = run_backup_benchmark()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    out = Path("D:/temp/backup_bench_last.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
