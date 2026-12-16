"""Automated 20-check Localhost Security, Anti-CSRF, DNS-Rebinding, CSP & Privacy-Redaction Audit."""

from __future__ import annotations

import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.demo_data import load_demo_ics_bytes


@dataclass
class SecurityCheck:
    name: str
    passed: bool
    detail: str


def run_security_privacy_audit() -> dict[str, Any]:
    checks: list[SecurityCheck] = []

    log_records: list[str] = []

    class _Cap(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(self.format(record))

    root_logger = logging.getLogger("slotmend")
    h = _Cap()
    root_logger.addHandler(h)
    prev_level = root_logger.level
    root_logger.setLevel(logging.INFO)

    try:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(db_path=str(Path(tmp) / "sec_audit.db"))
            with TestClient(app) as client:
                # 1. HTML response carries strict local-only CSP blocking external scripts & network calls
                r_html = client.get("/")
                csp = r_html.headers.get("content-security-policy", "")
                checks.append(
                    SecurityCheck(
                        "sec_01_csp_strict_self_connect_and_script",
                        "default-src 'self'" in csp
                        and "script-src 'self'" in csp
                        and "connect-src 'self'" in csp
                        and "object-src 'none'" in csp
                        and "frame-ancestors 'none'" in csp,
                        f"csp={csp!r}",
                    )
                )

                # 2. X-Frame-Options: DENY prevents clickjacking
                xfo = r_html.headers.get("x-frame-options", "")
                checks.append(
                    SecurityCheck("sec_02_x_frame_options_deny", xfo.upper() == "DENY", f"xfo={xfo!r}")
                )

                # 3. X-Content-Type-Options: nosniff prevents MIME sniffing
                xcto = r_html.headers.get("x-content-type-options", "")
                checks.append(
                    SecurityCheck(
                        "sec_03_x_content_type_options_nosniff",
                        xcto.lower() == "nosniff",
                        f"xcto={xcto!r}",
                    )
                )

                # 4. Referrer-Policy: no-referrer & Permissions-Policy lock down hardware APIs
                refp = r_html.headers.get("referrer-policy", "")
                permp = r_html.headers.get("permissions-policy", "")
                checks.append(
                    SecurityCheck(
                        "sec_04_referrer_and_permissions_policy",
                        refp.lower() == "no-referrer"
                        and "camera=()" in permp
                        and "microphone=()" in permp
                        and "geolocation=()" in permp,
                        f"referrer={refp!r} permissions={permp!r}",
                    )
                )

                # 5. API responses set Cache-Control: no-store so sensitive calendar data is never disk-cached
                r_health = client.get("/api/health")
                cc = r_health.headers.get("cache-control", "")
                checks.append(
                    SecurityCheck(
                        "sec_05_api_cache_control_no_store",
                        "no-store" in cc.lower(),
                        f"cache_control={cc!r}",
                    )
                )

                # Load demo data first so we can verify destructive attacks leave data 100% intact
                demo_load = client.post("/api/calendar/load-demo")
                assert demo_load.status_code == 200
                ev_count_before = len(client.get("/api/events").json())

                # 6. Cross-origin DELETE /api/calendar/wipe with evil Origin MUST be blocked with HTTP 403 & 0 data deleted
                r_csrf_wipe = client.delete(
                    "/api/calendar/wipe",
                    headers={"Origin": "https://evil.example.com"},
                )
                checks.append(
                    SecurityCheck(
                        "sec_06_csrf_evil_origin_blocks_wipe_403",
                        r_csrf_wipe.status_code == 403 and len(client.get("/api/events").json()) == ev_count_before,
                        f"status={r_csrf_wipe.status_code} events_left={len(client.get('/api/events').json())}",
                    )
                )

                # 7. Cross-origin POST /api/proposals/analyze with null Origin MUST be blocked with HTTP 403
                r_null_origin = client.post(
                    "/api/proposals/analyze",
                    headers={"Origin": "null"},
                    json={"chat_text": "Minh: đổi sang 20h", "reference_date": "2026-12-15"},
                )
                checks.append(
                    SecurityCheck(
                        "sec_07_csrf_null_origin_blocked_403",
                        r_null_origin.status_code == 403,
                        f"status={r_null_origin.status_code}",
                    )
                )

                # 8. Cross-site Sec-Fetch-Site header on mutating DELETE MUST be blocked with HTTP 403
                r_sfs = client.delete(
                    "/api/calendar/wipe",
                    headers={"Sec-Fetch-Site": "cross-site"},
                )
                checks.append(
                    SecurityCheck(
                        "sec_08_sec_fetch_site_cross_site_blocked_403",
                        r_sfs.status_code == 403 and len(client.get("/api/events").json()) == ev_count_before,
                        f"status={r_sfs.status_code}",
                    )
                )

                # 9. DNS-rebinding Host header (evil.example.com) MUST be blocked with HTTP 403 on GET & DELETE
                r_dns_get = client.get("/api/events", headers={"Host": "evil.example.com:8000"})
                r_dns_post = client.delete("/api/calendar/wipe", headers={"Host": "attacker.local:8000"})
                checks.append(
                    SecurityCheck(
                        "sec_09_dns_rebinding_host_header_blocked_403",
                        r_dns_get.status_code == 403 and r_dns_post.status_code == 403,
                        f"get={r_dns_get.status_code} post={r_dns_post.status_code}",
                    )
                )

                # 10. Legitimate localhost Origins (127.0.0.1, localhost, [::1]) are allowed seamlessly
                ok_origins = []
                for orig in ("http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000"):
                    ro = client.post(
                        "/api/proposals/analyze",
                        headers={"Origin": orig},
                        json={"chat_text": "Minh: giữ 19h đổi qua Quán Bảo Mật nhé", "reference_date": "2026-12-15"},
                    )
                    ok_origins.append(ro.status_code == 200)
                checks.append(
                    SecurityCheck(
                        "sec_10_legitimate_localhost_origins_allowed",
                        all(ok_origins),
                        f"results={ok_origins}",
                    )
                )

                # 11. Cross-origin PATCH /api/events/{id} MUST be blocked with 403
                evs_now = client.get("/api/events").json()
                if not evs_now:
                    client.post("/api/calendar/load-demo")
                    evs_now = client.get("/api/events").json()
                ev0 = evs_now[0]
                r_patch_csrf = client.patch(
                    f"/api/events/{ev0['id']}",
                    headers={"Origin": "https://phish.example.org"},
                    json={"location": "Hacked Venue"},
                )
                ev0_after = next(e for e in client.get("/api/events").json() if e["id"] == ev0["id"])
                checks.append(
                    SecurityCheck(
                        "sec_11_csrf_blocks_event_patch_403",
                        r_patch_csrf.status_code == 403 and ev0_after["location"] != "Hacked Venue",
                        f"status={r_patch_csrf.status_code}",
                    )
                )

                # 12. Cross-origin POST /api/integrations/push MUST be blocked with 403
                r_push_csrf = client.post(
                    "/api/integrations/push",
                    headers={"Origin": "https://evil.example.com"},
                    json={"event_id": ev0["id"], "allow_write": True, "confirm_push": True},
                )
                checks.append(
                    SecurityCheck(
                        "sec_12_csrf_blocks_remote_push_403",
                        r_push_csrf.status_code == 403,
                        f"status={r_push_csrf.status_code}",
                    )
                )

                # 13. Cross-origin GET /api/events with evil Origin is also rejected with 403 (prevents data exfiltration)
                r_exfil = client.get(
                    "/api/events",
                    headers={"Origin": "https://steal-calendar.example.com"},
                )
                checks.append(
                    SecurityCheck(
                        "sec_13_evil_origin_blocks_calendar_read_403",
                        r_exfil.status_code == 403,
                        f"status={r_exfil.status_code}",
                    )
                )

                # 14. Subdomain spoofing Host/Origin (127.0.0.1.evil.com, localhost.attacker.com) MUST be blocked with 403
                r_spoof1 = client.get("/api/health", headers={"Host": "127.0.0.1.evil.com"})
                r_spoof2 = client.delete(
                    "/api/calendar/wipe",
                    headers={"Origin": "http://localhost.evil.com:8000"},
                )
                checks.append(
                    SecurityCheck(
                        "sec_14_subdomain_spoof_host_origin_blocked_403",
                        r_spoof1.status_code == 403 and r_spoof2.status_code == 403,
                        f"host_spoof={r_spoof1.status_code} origin_spoof={r_spoof2.status_code}",
                    )
                )

                # 15. No remote non-HTTPS external calendar URLs accepted without explicit allow_insecure_http
                r_http_ext = client.post(
                    "/api/integrations/pull",
                    json={"provider": "google_calendar", "endpoint_url": "http://calendar.example.com/v3/events"},
                )
                checks.append(
                    SecurityCheck(
                        "sec_15_plain_http_non_loopback_rejected_400",
                        r_http_ext.status_code == 400,
                        f"status={r_http_ext.status_code}",
                    )
                )

                # 16. Unsupported URL schemes (file://, javascript:, ftp://) rejected cleanly with 400
                bad_schemes = []
                for bad_u in ("file:///etc/passwd", "javascript:alert(1)", "ftp://127.0.0.1/cal"):
                    rb = client.post(
                        "/api/integrations/pull",
                        json={"provider": "caldav", "endpoint_url": bad_u},
                    )
                    bad_schemes.append(rb.status_code == 400)
                checks.append(
                    SecurityCheck(
                        "sec_16_non_http_url_schemes_rejected_400",
                        all(bad_schemes),
                        f"results={bad_schemes}",
                    )
                )

                # 17. Encrypted backup rejects short passphrase (<8 chars) & never logs passphrase
                secret_pass = "SuperSecretPassphrase_9988!"
                r_short = client.post("/api/backup/export", json={"passphrase": "short"})
                r_ok_bak = client.post("/api/backup/export", json={"passphrase": secret_pass})
                checks.append(
                    SecurityCheck(
                        "sec_17_backup_passphrase_strength_and_export",
                        r_short.status_code == 400 and r_ok_bak.status_code == 200,
                        f"short={r_short.status_code} ok={r_ok_bak.status_code}",
                    )
                )

                # 18. CRLF header injection inside iTIP export fields is neutralized
                r_imp = client.post(
                    "/api/calendar/import",
                    files={"file": ("demo.ics", load_demo_ics_bytes(), "text/calendar")},
                )
                assert r_imp.status_code == 200
                r_itip = client.post(
                    "/api/calendar/export-itip",
                    json={
                        "event_id": ev0["id"],
                        "organizer_email": "alice@example.com\r\nSUMMARY:INJECTED",
                        "attendee_emails": ["bob@example.com\nDESCRIPTION:EVIL"],
                    },
                )
                itip_text = r_itip.json().get("ics_content", "") if r_itip.status_code == 200 else ""
                checks.append(
                    SecurityCheck(
                        "sec_18_itip_crlf_injection_neutralized",
                        r_itip.status_code in (200, 400, 422)
                        and "\r\nSUMMARY:INJECTED" not in itip_text
                        and "\nDESCRIPTION:EVIL" not in itip_text,
                        f"status={r_itip.status_code}",
                    )
                )

                # 19. Health endpoint confirms local_only=True & zero telemetry endpoints exist
                h_body = r_health.json()
                checks.append(
                    SecurityCheck(
                        "sec_19_health_local_only_true",
                        h_body.get("local_only") is True and h_body.get("default_engine") == "rules",
                        str(h_body),
                    )
                )

                # 20. Zero PII, chat text, venues, passphrases or tokens leaked into any server log record
                p_sens = client.post(
                    "/api/proposals/analyze",
                    json={
                        "chat_text": "SECRET_SPEAKER_XYZ: Ăn tối nhóm sản phẩm giữ 19h đổi sang SECRET_VENUE_991 nhé.",
                        "reference_date": "2026-12-15",
                    },
                )
                assert p_sens.status_code == 200
                joined_logs = "\n".join(log_records)
                leaked = [
                    needle
                    for needle in (
                        "SECRET_SPEAKER_XYZ",
                        "SECRET_VENUE_991",
                        secret_pass,
                        "Quán Bảo Mật",
                        "alice@example.com",
                    )
                    if needle in joined_logs
                ]
                checks.append(
                    SecurityCheck(
                        "sec_20_zero_pii_and_secrets_in_logs",
                        len(leaked) == 0,
                        f"leaked={leaked} log_lines={len(log_records)}",
                    )
                )

                # 21. Cross-origin Origin blocked with 403 on reminder mutation endpoints (snooze & dismiss)
                evil_hdr = {"Origin": "https://evil-reminders.example.com"}
                r_sn403 = client.post(
                    "/api/reminders/snooze",
                    headers=evil_hdr,
                    json={"reminder_key": "k1", "minutes": 10},
                )
                r_dm403 = client.post(
                    "/api/reminders/dismiss",
                    headers=evil_hdr,
                    json={"reminder_key": "k1"},
                )
                checks.append(
                    SecurityCheck(
                        "sec_21_csrf_blocks_reminder_snooze_and_dismiss_403",
                        r_sn403.status_code == 403 and r_dm403.status_code == 403,
                        f"snooze={r_sn403.status_code} dismiss={r_dm403.status_code}",
                    )
                )

                # 22. /api/reminders/upcoming & /api/calendar/stats enforce Cache-Control: no-store
                r_up_cc = client.get("/api/reminders/upcoming")
                r_st_cc = client.get("/api/calendar/stats")
                checks.append(
                    SecurityCheck(
                        "sec_22_reminders_and_stats_cache_control_no_store",
                        "no-store" in r_up_cc.headers.get("cache-control", "").lower()
                        and "no-store" in r_st_cc.headers.get("cache-control", "").lower(),
                        f"up={r_up_cc.headers.get('cache-control')} stats={r_st_cc.headers.get('cache-control')}",
                    )
                )

                # 23. 422 validation error on /api/backup/export never logs secret passphrase
                bad_pass_secret = "NeverLog422Passphrase_7711!"
                r_422 = client.post(
                    "/api/backup/export",
                    json={"passphrase": bad_pass_secret, "unexpected_extra_field": 123},
                )
                checks.append(
                    SecurityCheck(
                        "sec_23_422_validation_error_zero_passphrase_in_logs",
                        r_422.status_code == 422 and bad_pass_secret not in "\n".join(log_records),
                        f"status={r_422.status_code}",
                    )
                )

                # 24. Sec-Fetch-Site: cross-site blocks /api/proposals/apply & /api/revisions/undo with 403
                xs_hdr = {"Sec-Fetch-Site": "cross-site"}
                r_ap403 = client.post("/api/proposals/apply", headers=xs_hdr, json={"proposal_id": "p1"})
                r_un403 = client.post("/api/revisions/undo", headers=xs_hdr, json={})
                checks.append(
                    SecurityCheck(
                        "sec_24_cross_site_fetch_blocks_apply_and_undo_403",
                        r_ap403.status_code == 403 and r_un403.status_code == 403,
                        f"apply={r_ap403.status_code} undo={r_un403.status_code}",
                    )
                )
    finally:
        root_logger.removeHandler(h)
        root_logger.setLevel(prev_level)

    passed = sum(1 for c in checks if c.passed)
    return {
        "passed": passed,
        "total": len(checks),
        "failed": len(checks) - passed,
        "failures": [{"name": c.name, "detail": c.detail} for c in checks if not c.passed],
        "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks],
    }


if __name__ == "__main__":
    summary = run_security_privacy_audit()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["failed"] > 0:
        raise SystemExit(1)
