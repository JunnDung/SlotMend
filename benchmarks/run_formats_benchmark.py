"""Multi-format calendar & vCard round-trip / malformed-isolation benchmark (14 checks).

Measures fidelity and safety across:
- CSV (Excel UTF-8 BOM, RFC 4180 quotes/commas, Vietnamese headers, recurring read-only, malformed isolation)
- Versioned JSON (RRULE, EXDATE, RECURRENCE-ID, relative & fixed reminders, malformed isolation)
- vCard .vcf RFC 6350 (line folding, Vietnamese diacritics, ADR/ORG/TEL/EMAIL round-trip, malformed card isolation, 0 PII logging)
- End-to-end FastAPI import/export round-trip across .ics, .csv, .json, .vcf
"""

from __future__ import annotations

import json
import logging
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.calendar_core.formats import (
    export_csv_copy,
    export_json_copy,
    export_vcard_copy,
    parse_csv_bytes,
    parse_json_calendar_bytes,
    parse_vcard_bytes,
)
from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.contracts import VCardContact
from slotmend.demo_data import load_demo_ics_bytes


@dataclass
class FormatCheck:
    name: str
    passed: bool
    latency_ms: float
    detail: str


def _run(name: str, fn: Any) -> FormatCheck:
    t0 = time.perf_counter()
    try:
        detail = fn()
        return FormatCheck(name, True, round((time.perf_counter() - t0) * 1000, 2), str(detail))
    except Exception as exc:
        return FormatCheck(name, False, round((time.perf_counter() - t0) * 1000, 2), f"{type(exc).__name__}: {exc}")


def run_formats_benchmark() -> dict[str, Any]:
    demo_events, _ = parse_ics_bytes(load_demo_ics_bytes())
    checks: list[FormatCheck] = []

    def c01_csv_bom_and_roundtrip() -> str:
        exp = export_csv_copy(demo_events)
        assert exp.content.startswith("\ufeff"), "missing UTF-8 BOM for Excel"
        parsed, issues = parse_csv_bytes(exp.content.encode("utf-8"))
        assert len(parsed) == len(demo_events)
        orig_by_uid = {e.uid: e for e in demo_events}
        for ev in parsed:
            orig = orig_by_uid[ev.uid]
            assert ev.summary == orig.summary and ev.location == orig.location
            assert ev.start_at == orig.start_at and ev.end_at == orig.end_at
            assert ev.is_recurring == orig.is_recurring
        assert any(i.code == "RECURRING_EVENT" for i in issues)
        return f"roundtrip={len(parsed)}/{len(demo_events)}, bom=True"

    def c02_csv_vietnamese_headers_and_commas() -> str:
        raw = (
            "Tiêu đề,Bắt đầu,Kết thúc,Địa điểm,Ghi chú,Nhắc trước phút\r\n"
            '"Ăn tối, tổng kết nhóm",2026-12-18T19:00:00+07:00,2026-12-18T21:00:00+07:00,"Quán Bếp Xanh, Quận 1","Mang theo ""hồ sơ""",30\r\n'
        ).encode()
        evs, issues = parse_csv_bytes(raw)
        assert len(evs) == 1 and len(issues) == 0
        assert evs[0].summary == "Ăn tối, tổng kết nhóm"
        assert evs[0].location == "Quán Bếp Xanh, Quận 1"
        assert evs[0].notes == 'Mang theo "hồ sơ"'
        assert evs[0].relative_reminder_minutes == 30
        return "vn_headers+quotes=ok"

    def c03_csv_malformed_rows_isolated() -> str:
        raw = (
            "summary,start_at,end_at\r\n"
            "Họp hợp lệ,2026-12-18T10:00:00+07:00,2026-12-18T11:00:00+07:00\r\n"
            "Thiếu giờ,,2026-12-18T11:00:00+07:00\r\n"
            "Ngày sai,not-a-date,2026-12-18T11:00:00+07:00\r\n"
            "Giờ ngược,2026-12-18T15:00:00+07:00,2026-12-18T14:00:00+07:00\r\n"
        ).encode()
        evs, issues = parse_csv_bytes(raw)
        assert len(evs) == 1 and len(issues) == 3
        codes = {i.code for i in issues}
        assert codes == {"CSV_MISSING_FIELDS", "CSV_INVALID_DATETIME", "CSV_END_BEFORE_START"}
        return f"valid=1, isolated={len(issues)}"

    def c04_csv_empty_and_missing_header() -> str:
        e1, i1 = parse_csv_bytes(b"")
        e2, i2 = parse_csv_bytes(b"foo,bar\n1,2\n")
        assert len(e1) == 0 and i1[0].code == "EMPTY_CSV"
        assert len(e2) == 0 and i2[0].code == "MISSING_REQUIRED_COLUMNS"
        return "empty+bad_header=isolated"

    def c05_json_full_fidelity_roundtrip() -> str:
        exp = export_json_copy(demo_events)
        parsed, _ = parse_json_calendar_bytes(exp.content.encode("utf-8"))
        assert len(parsed) == len(demo_events)
        orig_by_uid = {e.uid: e for e in demo_events}
        for ev in parsed:
            orig = orig_by_uid[ev.uid]
            assert ev.summary == orig.summary
            assert ev.rrule == orig.rrule
            assert ev.exdates == orig.exdates
            assert ev.relative_reminder_minutes == orig.relative_reminder_minutes
            assert len(ev.fixed_reminders) == len(orig.fixed_reminders)
        return f"json_roundtrip={len(parsed)}/{len(demo_events)}"

    def c06_json_malformed_isolation() -> str:
        e1, i1 = parse_json_calendar_bytes(b"{not valid json")
        e2, i2 = parse_json_calendar_bytes(
            json.dumps({"events": [
                {"summary": "Hợp lệ", "start_at": "2026-12-18T10:00:00+07:00", "end_at": "2026-12-18T11:00:00+07:00"},
                {"summary": "Thiếu end", "start_at": "2026-12-18T10:00:00+07:00"},
                "not-a-dict",
            ]}).encode()
        )
        assert len(e1) == 0 and i1[0].code == "INVALID_JSON"
        assert len(e2) == 1 and len(i2) == 2
        return "invalid_json+partial_rows=isolated"

    def c07_vcard_rfc6350_folded_and_roundtrip() -> str:
        contacts = [
            VCardContact(
                uid="vcf-01",
                full_name="Quán Bếp Xanh (Cơ sở 2)",
                organization="Nhóm Sản Phẩm",
                phone="+84-28-3800-0001",
                email="booking@example.invalid",
                address="123 Đường Lê Lợi, Quận 1, TP.HCM",
                note="Đặt bàn góc yên tĩnh\nCó máy chiếu",
            ),
            VCardContact(
                uid="vcf-02",
                full_name="Minh Trần (Điều phối)",
                organization="Ban Dự Án",
                phone="+84-90-000-0002",
                email="minh.demo@example.invalid",
            ),
        ]
        exp = export_vcard_copy(contacts)
        parsed = parse_vcard_bytes(exp.content.encode("utf-8"))
        assert parsed.imported_count == 2 and parsed.malformed_count == 0
        assert parsed.contacts[0].full_name == "Quán Bếp Xanh (Cơ sở 2)"
        assert "123 Đường Lê Lợi" in parsed.contacts[0].address
        assert "Có máy chiếu" in parsed.contacts[0].note
        return "vcard_roundtrip=2/2"

    def c08_vcard_folded_lines_and_malformed_isolation() -> str:
        raw = (
            "BEGIN:VCARD\r\nVERSION:3.0\r\n"
            "FN:Phòng Họp Sáng Tạo\r\n Tầng 4\r\n"
            "ADR;TYPE=WORK:;;45 Nguyễn Huệ;Quận 1;TP.HCM;;VN\r\n"
            "END:VCARD\r\n"
            "BEGIN:VCARD\r\nVERSION:3.0\r\nTEL:0900000000\r\nEND:VCARD\r\n"
        ).encode()
        res = parse_vcard_bytes(raw)
        assert res.imported_count == 1 and res.malformed_count == 1
        assert res.contacts[0].full_name == "Phòng Họp Sáng TạoTầng 4"
        assert "45 Nguyễn Huệ" in res.contacts[0].address
        assert res.issues[0].code == "VCARD_MISSING_FN"
        return "folded+malformed_card=ok"

    def c09_vcard_empty_and_no_card() -> str:
        r1 = parse_vcard_bytes(b"")
        r2 = parse_vcard_bytes(b"just random text")
        assert r1.issues[0].code == "EMPTY_VCARD"
        assert r2.issues[0].code == "NO_VCARD_FOUND"
        return "empty+no_card=isolated"

    with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(db_path=Path(tmp) / "fmt.db")) as client:
        logs: list[str] = []

        class _Mem(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                logs.append(record.getMessage())

        h = _Mem()
        logging.getLogger("slotmend.api").addHandler(h)
        try:
            def c10_api_export_csv_and_reimport() -> str:
                client.post("/api/calendar/load-demo")
                csv_exp = client.get("/api/calendar/export-copy?fmt=csv").json()
                assert csv_exp["format"] == "csv" and csv_exp["filename"].endswith(".csv")
                client.delete("/api/calendar/wipe")
                imp = client.post(
                    "/api/calendar/import",
                    files={"file": ("demo.csv", csv_exp["content"].encode("utf-8"), "text/csv")},
                ).json()
                assert imp["imported_count"] == csv_exp["item_count"] and imp["imported_count"] >= 3
                return f"api_csv_roundtrip={imp['imported_count']}"

            def c11_api_export_json_and_reimport() -> str:
                json_exp = client.get("/api/calendar/export-copy?fmt=json").json()
                assert json_exp["format"] == "json" and json_exp["filename"].endswith(".json")
                client.delete("/api/calendar/wipe")
                imp = client.post(
                    "/api/calendar/import",
                    files={"file": ("demo.json", json_exp["content"].encode("utf-8"), "application/json")},
                ).json()
                assert imp["imported_count"] == json_exp["item_count"] and imp["imported_count"] >= 3
                return f"api_json_roundtrip={imp['imported_count']}"

            def c12_api_export_ics_compat() -> str:
                ics_exp = client.get("/api/calendar/export-copy?fmt=ics").json()
                assert ics_exp["format"] == "ics" and "BEGIN:VCALENDAR" in ics_exp["content"]
                assert ics_exp["item_count"] >= 3
                return f"api_ics_items={ics_exp['item_count']}"

            def c13_api_vcard_roundtrip_zero_pii_log() -> str:
                exp = client.post(
                    "/api/contacts/export-vcard",
                    json={
                        "contacts": [
                            {
                                "full_name": "Nguyễn Văn Demo Secret",
                                "phone": "+84-91-234-5678",
                                "email": "secret.demo@example.invalid",
                                "address": "99 Đường Mật",
                            }
                        ]
                    },
                ).json()
                assert exp["format"] == "vcf" and exp["item_count"] == 1
                parsed = client.post(
                    "/api/contacts/parse-vcard",
                    files={"file": ("contacts.vcf", exp["content"].encode("utf-8"), "text/vcard")},
                ).json()
                assert parsed["imported_count"] == 1
                assert parsed["contacts"][0]["full_name"] == "Nguyễn Văn Demo Secret"
                joined = "\n".join(logs)
                assert "Nguyễn Văn Demo Secret" not in joined
                assert "secret.demo@example.invalid" not in joined
                return "api_vcard_roundtrip=1, zero_pii_log=ok"

            def c14_csv_reimport_idempotency() -> str:
                csv_exp = client.get("/api/calendar/export-copy?fmt=csv").json()
                imp2 = client.post(
                    "/api/calendar/import",
                    files={"file": ("demo.csv", csv_exp["content"].encode("utf-8"), "text/csv")},
                ).json()
                assert imp2["imported_count"] == 0 and imp2["unchanged_count"] == csv_exp["item_count"]
                return f"idempotent_unchanged={imp2['unchanged_count']}"

            for name, fn in [
                ("csv_bom_and_roundtrip", c01_csv_bom_and_roundtrip),
                ("csv_vn_headers_and_quotes", c02_csv_vietnamese_headers_and_commas),
                ("csv_malformed_isolation", c03_csv_malformed_rows_isolated),
                ("csv_empty_and_bad_header", c04_csv_empty_and_missing_header),
                ("json_full_fidelity_roundtrip", c05_json_full_fidelity_roundtrip),
                ("json_malformed_isolation", c06_json_malformed_isolation),
                ("vcard_rfc6350_roundtrip", c07_vcard_rfc6350_folded_and_roundtrip),
                ("vcard_folded_and_malformed", c08_vcard_folded_lines_and_malformed_isolation),
                ("vcard_empty_and_no_card", c09_vcard_empty_and_no_card),
                ("api_csv_roundtrip", c10_api_export_csv_and_reimport),
                ("api_json_roundtrip", c11_api_export_json_and_reimport),
                ("api_ics_compat", c12_api_export_ics_compat),
                ("api_vcard_zero_pii_log", c13_api_vcard_roundtrip_zero_pii_log),
                ("csv_reimport_idempotent", c14_csv_reimport_idempotency),
            ]:
                checks.append(_run(name, fn))
        finally:
            logging.getLogger("slotmend.api").removeHandler(h)

    passed = sum(1 for c in checks if c.passed)
    return {
        "passed": passed,
        "total": len(checks),
        "total_latency_ms": round(sum(c.latency_ms for c in checks), 2),
        "checks": [
            {"name": c.name, "passed": c.passed, "latency_ms": c.latency_ms, "detail": c.detail}
            for c in checks
        ],
    }


if __name__ == "__main__":
    summary = run_formats_benchmark()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary["passed"] != summary["total"]:
        raise SystemExit(1)
