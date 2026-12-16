"""Windows standalone packaging benchmark & full HTTP smoke test (onedir bundle).

Measures:
- Bundle directory size, ZIP size, and file count (with cryptography AES-256-GCM bundled)
- Cold-start latency to HTTP 200 /api/health across 3 fresh launches (min / median / max)
- End-to-end frozen-binary smoke test: UI HTML, demo import, chat analyze+apply,
  reminders API, AND encrypted .smbak AES-256-GCM export -> wipe -> restore!
- Isolated sandbox install + uninstall script verification (zero Registry/Start Menu writes)
"""

from __future__ import annotations

import json
import socket
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _measure_single_launch(exe_path: Path, db_path: Path, run_smoke: bool) -> tuple[float, dict[str, bool]]:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        [str(exe_path), "serve", "--host", "127.0.0.1", "--port", str(port), "--db-path", str(db_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    smoke_checks: dict[str, bool] = {}
    try:
        deadline = time.time() + 25.0
        cold_ms = -1.0
        with httpx.Client(trust_env=False, timeout=5.0) as client:
            while time.time() < deadline:
                if proc.poll() is not None:
                    err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
                    raise RuntimeError(f"slotmend.exe exited early ({proc.returncode}): {err}")
                try:
                    r = client.get(f"{base}/api/health")
                    if r.status_code == 200:
                        cold_ms = round((time.perf_counter() - t0) * 1000, 1)
                        break
                except Exception:
                    time.sleep(0.04)
            if cold_ms < 0:
                raise TimeoutError("slotmend.exe did not become healthy within 25s")

            if run_smoke:
                r_ui = client.get(f"{base}/")
                smoke_checks["ui_html_200"] = r_ui.status_code == 200 and "SlotMend" in r_ui.text

                r_demo = client.post(f"{base}/api/calendar/load-demo")
                smoke_checks["load_demo_200"] = r_demo.status_code == 200 and r_demo.json()["imported_count"] >= 3

                r_an = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Exe Smoke, nhắc rời nhà trước 30 phút nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                prop = r_an.json()
                r_ap = client.post(f"{base}/api/proposals/apply", json={"proposal_id": prop["proposal_id"]})
                smoke_checks["analyze_and_apply"] = r_ap.status_code == 200 and r_ap.json()["status"] == "APPLIED"

                r_rem = client.get(f"{base}/api/reminders/upcoming?within_minutes=14400")
                smoke_checks["reminders_api"] = r_rem.status_code == 200 and isinstance(r_rem.json(), list)

                r_stats = client.get(f"{base}/api/calendar/stats")
                smoke_checks["calendar_stats_api"] = (
                    r_stats.status_code == 200 and r_stats.json()["total_events"] >= 3
                )

                r_int = client.get(f"{base}/api/storage/integrity")
                smoke_checks["storage_integrity_v5"] = (
                    r_int.status_code == 200
                    and r_int.json()["healthy"] is True
                    and r_int.json()["schema_version"] >= 5
                )

                r_csv = client.get(f"{base}/api/calendar/export-copy?fmt=csv")
                smoke_checks["csv_export_bom"] = (
                    r_csv.status_code == 200 and r_csv.json()["content"].startswith("\ufeff")
                )

                r_fs = client.post(
                    f"{base}/api/calendar/free-slots",
                    json={"desired_start_at": "2026-12-18T20:30:00+07:00", "duration_minutes": 120},
                )
                r_batch = client.post(
                    f"{base}/api/proposals/analyze-batch",
                    json={
                        "chat_text": (
                            "Minh: Họp rà soát giao diện dời sang 15h30 nhé. "
                            "Còn buổi Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán Exe Batch nha."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                smoke_checks["free_slots_and_batch_api"] = (
                    r_fs.status_code == 200
                    and len(r_fs.json()["suggestions"]) >= 2
                    and r_batch.status_code == 200
                    and r_batch.json()["is_multi_event"] is True
                )

                # Prove cryptography AES-256-GCM + PBKDF2-600k works inside the frozen exe!
                r_bak = client.post(f"{base}/api/backup/export", json={"passphrase": "FrozenExePassword#2026"})
                bak_bytes = r_bak.content
                smoke_checks["encrypted_backup_export"] = r_bak.status_code == 200 and len(bak_bytes) > 100

                client.delete(f"{base}/api/calendar/wipe")
                r_res = client.post(
                    f"{base}/api/backup/restore",
                    files={"file": ("slotmend-backup.smbak", bak_bytes, "application/octet-stream")},
                    data={"passphrase": "FrozenExePassword#2026"},
                )
                evs = client.get(f"{base}/api/events").json()
                smoke_checks["encrypted_backup_restore"] = (
                    r_res.status_code == 200
                    and any(e["location"] == "Quán Exe Smoke" for e in evs)
                )

                # RFC 5546 bidirectional iTIP export + inbound inspect inside the frozen exe
                normal_ev = next(e for e in evs if not e["is_recurring"])
                r_itip_exp = client.post(
                    f"{base}/api/calendar/export-itip",
                    json={"event_id": normal_ev["id"], "method": "REQUEST"},
                )
                itip_ok = False
                if r_itip_exp.status_code == 200:
                    ics_body = r_itip_exp.json()["ics_content"]
                    patched_ics = ics_body.replace(
                        f"SEQUENCE:{r_itip_exp.json()['sequence']}",
                        f"SEQUENCE:{int(r_itip_exp.json()['sequence']) + 1}",
                    ).replace(
                        f"LOCATION:{normal_ev['location']}",
                        "LOCATION:Quán Exe iTIP Verified",
                    )
                    r_itip_ins = client.post(
                        f"{base}/api/calendar/inspect-itip",
                        json={"ics_content": patched_ics},
                    )
                    itip_ok = (
                        r_itip_ins.status_code == 200
                        and r_itip_ins.json()["outcome"] == "PROPOSE_UPDATE"
                    )
                smoke_checks["itip_export_and_inspect_api"] = itip_ok

                # Verify v8/v9 messy Vietnamese chat (quote + 'kém' idiom + emoji/sticker) & 7 demo presets inside frozen exe
                r_pre = client.get(f"{base}/api/demo/presets")
                r_v9 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "> Minh: Ăn tối nhóm sản phẩm tối thứ Sáu 19h\n"
                            "Lan: Chốt đổi sang 8h kém 15 tối tại Quán Hoa Mai nhé 🎉🍜\n"
                            "Huy: [Sticker]\n"
                            "An: ok chot"
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v9_ok = False
                if r_pre.status_code == 200 and len(r_pre.json()) >= 7 and r_v9.status_code == 200:
                    p9 = r_v9.json()
                    changed = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p9.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v9_ok = (
                        p9.get("outcome") == "PROPOSE_UPDATE"
                        and changed.get("start_at", "").startswith("2026-12-18T19:45")
                        and changed.get("location") == "Quán Hoa Mai"
                    )
                smoke_checks["v9_messy_chat_and_presets_api"] = v9_ok

                # Verify v10 cross-year & international timezone (Europe/Paris CET -> VN) inside frozen exe
                r_v10 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Gọi điện đối tác kỹ thuật chốt dời sang 10h sáng giờ Pháp (CET) ngày 2/1 nhé.",
                        "reference_date": "2026-12-28",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v10_ok = False
                if r_v10.status_code == 200:
                    p10 = r_v10.json()
                    ch10 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p10.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v10_ok = (
                        p10.get("outcome") == "PROPOSE_UPDATE"
                        and ch10.get("start_at", "").startswith("2027-01-02T16:00")
                    )
                smoke_checks["v10_cross_year_intl_tz_api"] = v10_ok

                # Verify reminder Snooze & Dismiss persistence inside frozen exe
                r_rem_prop = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Ăn tối nhóm sản phẩm giữ 19h nhé, nhớ rời nhà trước 30 phút.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                rem_api_ok = False
                if r_rem_prop.status_code == 200:
                    rp = r_rem_prop.json()
                    r_ap = client.post(
                        f"{base}/api/proposals/apply",
                        json={
                            "proposal_id": rp["proposal_id"],
                            "approved_fields": ["relative_reminders"],
                        },
                    )
                    r_up = client.get(
                        f"{base}/api/reminders/upcoming",
                        params={"now_iso": "2026-12-18T18:20:00+07:00", "within_minutes": 180},
                    )
                    if r_ap.status_code == 200 and r_up.status_code == 200:
                        rem_items = r_up.json()
                        if isinstance(rem_items, list) and rem_items:
                            rkey = rem_items[0]["reminder_key"]
                            r_sn = client.post(
                                f"{base}/api/reminders/snooze",
                                json={
                                    "reminder_key": rkey,
                                    "snooze_minutes": 15,
                                    "now_iso": "2026-12-18T18:30:00+07:00",
                                },
                            )
                            r_dm = client.post(
                                f"{base}/api/reminders/dismiss",
                                json={"reminder_key": rkey},
                            )
                            rem_api_ok = (
                                r_sn.status_code == 200
                                and r_sn.json().get("action") == "SNOOZED"
                                and r_dm.status_code == 200
                                and r_dm.json().get("action") == "DISMISSED"
                            )
                smoke_checks["reminders_snooze_dismiss_api"] = rem_api_ok

                # Verify v11 real-world typos ('19h3o') + contrastive anti-bleed inside frozen exe
                r_v11 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "Minh: Họp rà soát giao diện vẫn giữ 14h như cũ nha. "
                            "Còn buổi Ăn tối nhóm sản phẩm thì chốt đổi sang 19h3o tại Quán Lụa Mới nhé."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v11_ok = False
                if r_v11.status_code == 200:
                    p11 = r_v11.json()
                    ch11 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p11.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v11_ok = (
                        p11.get("outcome") == "PROPOSE_UPDATE"
                        and p11.get("target_event_uid") == "demo-dinner-fri@slotmend.local"
                        and ch11.get("start_at", "").startswith("2026-12-18T19:30")
                        and ch11.get("location") == "Quán Lụa Mới"
                    )
                smoke_checks["v11_typos_and_anti_bleed_api"] = v11_ok

                # Verify v12 VN-EN code-switching ('move sang 3pm') & Vietnamese street address inside frozen exe
                r_v12 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "Minh: Họp rà soát giao diện chốt move sang 3pm "
                            "và đổi địa điểm sang 125 Nguyễn Huệ, Quận 1 nhé team."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v12_ok = False
                if r_v12.status_code == 200:
                    p12 = r_v12.json()
                    ch12 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p12.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v12_ok = (
                        p12.get("outcome") == "PROPOSE_UPDATE"
                        and ch12.get("start_at", "").startswith("2026-12-17T15:00")
                        and ch12.get("location") == "125 Nguyễn Huệ, Quận 1"
                    )
                smoke_checks["v12_bilingual_and_address_api"] = v12_ok

                # Verify #68 multi-tier relative reminders (60m + 20m) inside frozen exe
                r_mt = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "Minh: Họp rà soát giao diện giữ nguyên giờ nhé, "
                            "nhắc trước 1 tiếng và trước 20 phút để chuẩn bị."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                mt_ok = False
                if r_mt.status_code == 200:
                    pmt = r_mt.json()
                    if pmt.get("outcome") == "PROPOSE_UPDATE" and pmt.get("proposal_id"):
                        r_mt_ap = client.post(
                            f"{base}/api/proposals/apply",
                            json={"proposal_id": pmt["proposal_id"]},
                        )
                        if r_mt_ap.status_code == 200 and r_mt_ap.json().get("status") == "APPLIED":
                            r_evs = client.get(f"{base}/api/events").json()
                            rev_mt = next(
                                (e for e in r_evs if e.get("uid") == "demo-design-review@slotmend.local"),
                                None,
                            )
                            if rev_mt:
                                tiers = set()
                                if rev_mt.get("relative_reminder_minutes"):
                                    tiers.add(int(rev_mt["relative_reminder_minutes"]))
                                for extra_m in rev_mt.get("extra_relative_reminders", []):
                                    tiers.add(int(extra_m))
                                mt_ok = {60, 20}.issubset(tiers)
                smoke_checks["multi_tier_relative_reminders_api"] = mt_ok

                # Verify #70 Dark Mode WCAG assets & #71 batch rollback UI bundled inside frozen exe
                r_html = client.get(f"{base}/")
                r_css = client.get(f"{base}/static/styles.css")
                r_js = client.get(f"{base}/static/app.js")
                smoke_checks["dark_mode_and_batch_rollback_ui_assets"] = (
                    r_html.status_code == 200
                    and 'id="btn-theme-toggle"' in r_html.text
                    and r_css.status_code == 200
                    and '[data-theme="dark"]' in r_css.text
                    and r_js.status_code == 200
                    and "slotmend_theme" in r_js.text
                    and "btn-remote-audit-rollback-batch" in r_js.text
                )

                # Verify #72 v13 regional dialect ('bữa mốt', '3 giờ rưỡi chiều', 'Hẻm 42') inside frozen exe
                r_v13 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "Vy: Họp rà soát giao diện dời qua bữa mốt 3 giờ rưỡi chiều "
                            "tại Hẻm 42 Lê Lợi, Phường Bến Nghé giùm tui nha."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v13_ok = False
                if r_v13.status_code == 200:
                    p13 = r_v13.json()
                    ch13 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p13.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v13_ok = (
                        p13.get("outcome") == "PROPOSE_UPDATE"
                        and ch13.get("start_at", "").startswith("2026-12-17T15:30")
                        and ch13.get("location") == "Hẻm 42 Lê Lợi, Phường Bến Nghé"
                    )
                smoke_checks["v13_regional_dialect_and_alley_api"] = v13_ok

                # Verify #74 multi-page Google pull & HTTP 429 Retry-After guard inside frozen exe
                from benchmarks.run_integrations_benchmark import _GoogleState, _start_mock_google

                g_sm = _GoogleState()
                g_sm.events["g-p2"] = {
                    "id": "g-p2",
                    "iCalUID": "g-smoke-p2@slotmend.local",
                    "etag": '"g-smoke-p2-v1"',
                    "summary": "Họp Smoke Trang 2",
                    "location": "Phòng Smoke Cũ",
                    "description": "Smoke",
                    "status": "confirmed",
                    "start": {"dateTime": "2026-12-21T10:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                    "end": {"dateTime": "2026-12-21T11:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                }
                g_sm.page_size = 2
                g_srv, g_url = _start_mock_google(g_sm)
                paged_429_ok = False
                try:
                    rp = client.post(
                        f"{base}/api/integrations/pull",
                        json={"provider": "google_calendar", "endpoint_url": g_url, "bearer_token": "ya29.SMOKE"},
                    )
                    if rp.status_code == 200 and rp.json().get("linked_count") == 3 and g_sm.get_count == 2:
                        evs_sm = client.get(f"{base}/api/events").json()
                        p2_ev = next((e for e in evs_sm if e.get("uid") == "g-smoke-p2@slotmend.local"), None)
                        if p2_ev:
                            client.patch(f"{base}/api/events/{p2_ev['id']}", json={"location": "Phòng Smoke Mới"})
                            g_sm.force_next_patch_status = 429
                            g_sm.force_next_patch_retry_after = "25"
                            r429 = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": p2_ev["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "bearer_token": "ya29.SMOKE",
                                },
                            )
                            paged_429_ok = (
                                r429.status_code == 200
                                and r429.json().get("status") == "REJECTED"
                                and "429" in r429.json().get("message", "")
                                and "25" in r429.json().get("message", "")
                            )
                finally:
                    g_srv.shutdown()
                    g_srv.server_close()
                smoke_checks["multipage_pagination_and_429_guard_api"] = paged_429_ok

                # Verify #76 v14 compound shift ('delay 1 tiếng 15 phút') + weekday-vs-date mismatch guard inside frozen exe
                r_v14_ok = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Họp rà soát giao diện delay 1 tiếng 15 phút nha mọi người.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v14_mis = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Ăn tối nhóm sản phẩm chốt dời sang thứ Sáu ngày 19/12 lúc 19h nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v14_ok = False
                if r_v14_ok.status_code == 200 and r_v14_mis.status_code == 200:
                    p14 = r_v14_ok.json()
                    ch14 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p14.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    pmis = r_v14_mis.json()
                    v14_ok = (
                        p14.get("outcome") == "PROPOSE_UPDATE"
                        and ch14.get("start_at", "").startswith("2026-12-17T15:15")
                        and pmis.get("outcome") == "NEEDS_CLARIFICATION"
                        and "WEEKDAY_DATE_MISMATCH" in pmis.get("clarification_reasons", [])
                    )
                smoke_checks["v14_compound_shift_and_date_mismatch_api"] = v14_ok

                # Verify #77 localhost CSP headers & cross-origin CSRF 403 block inside frozen exe
                r_sec_hdr = client.get(f"{base}/")
                r_csrf_403 = client.delete(
                    f"{base}/api/calendar/wipe",
                    headers={"Origin": "https://evil.example.com"},
                )
                smoke_checks["localhost_csp_and_csrf_403_guard_api"] = (
                    "default-src 'self'" in r_sec_hdr.headers.get("content-security-policy", "")
                    and r_sec_hdr.headers.get("x-frame-options", "").upper() == "DENY"
                    and r_csrf_403.status_code == 403
                    and len(client.get(f"{base}/api/events").json()) >= 1
                )

                # Verify #80/#81 v15 mobile shorthand ('chốt t6 16h') + chained reminder with 'với' inside frozen exe
                r_v15 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "An: Họp rà soát giao diện chốt t6 16h nhé mn, "
                            "nhắc trước 45 phút với 15 phút nha."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v15_ok = False
                if r_v15.status_code == 200:
                    p15 = r_v15.json()
                    ch15 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p15.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v15_ok = (
                        p15.get("outcome") == "PROPOSE_UPDATE"
                        and ch15.get("start_at", "").startswith("2026-12-18T16:00")
                        and ch15.get("relative_reminder_minutes") == "15"
                        and ch15.get("extra_relative_reminders_csv") == "45"
                    )
                smoke_checks["v15_consensus_and_shorthand_api"] = v15_ok

                # Verify #82 Copy Proposal Summary (Alt+C) & WAI-ARIA tablist keyboard nav assets inside frozen exe
                r_app_js = client.get(f"{base}/static/app.js")
                smoke_checks["copy_summary_and_aria_tablist_ui_assets"] = (
                    "btn-copy-proposal-summary" in r_sec_hdr.text
                    and "Alt+C" in r_sec_hdr.text
                    and r_app_js.status_code == 200
                    and "buildProposalSummaryText" in r_app_js.text
                    and "ArrowRight" in r_app_js.text
                    and "ArrowLeft" in r_app_js.text
                )

                # Verify #84 v16 written-time ('tám giờ tối') + self-correction ('*19h30, nhầm quán, ý mình là ...') inside frozen exe
                r_v16 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "An: Ăn tối nhóm sản phẩm dời sang tám giờ tối tại Quán Mây Xanh nhé.\n"
                            "An: *19h30, nhầm quán, ý mình là Quán Mây Trắng nha."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v16_ok = False
                if r_v16.status_code == 200:
                    p16 = r_v16.json()
                    ch16 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in p16.get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v16_ok = (
                        p16.get("outcome") == "PROPOSE_UPDATE"
                        and ch16.get("start_at", "").startswith("2026-12-18T19:30")
                        and ch16.get("location") == "Quán Mây Trắng"
                    )
                smoke_checks["v16_written_time_and_self_correction_api"] = v16_ok

                # Verify #86 HTTP 503 Retry-After safe rejection + storage integrity v8 inside frozen exe
                g503_state = _GoogleState()
                g503_srv, g503_url = _start_mock_google(g503_state)
                sync_503_ok = False
                try:
                    rp = client.post(
                        f"{base}/api/integrations/pull",
                        json={"provider": "google_calendar", "endpoint_url": g503_url, "bearer_token": "ya29.SMOKE503"},
                    )
                    if rp.status_code == 200:
                        evs_now = client.get(f"{base}/api/events").json()
                        g_ev = next((e for e in evs_now if e["uid"] == "g-evt-1@slotmend.local"), None)
                        if g_ev:
                            client.patch(f"{base}/api/events/{g_ev['id']}", json={"location": "Phòng Smoke 503"})
                            g503_state.force_next_patch_status = 503
                            g503_state.force_next_patch_retry_after = "18"
                            r503 = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": g_ev["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "bearer_token": "ya29.SMOKE503",
                                },
                            )
                            r_int = client.get(f"{base}/api/storage/integrity")
                            sync_503_ok = (
                                r503.status_code == 200
                                and r503.json().get("status") == "REJECTED"
                                and "503" in r503.json().get("message", "")
                                and "18" in r503.json().get("message", "")
                                and r_int.status_code == 200
                                and r_int.json().get("healthy") is True
                                and int(r_int.json().get("schema_version", 0)) >= 8
                            )
                finally:
                    g503_srv.shutdown()
                    g503_srv.server_close()
                smoke_checks["sync_503_retry_after_and_scale_integrity_api"] = sync_503_ok

                # Verify #88 multi-tier VALARM .ics export/roundtrip ('nhắc trước 2 ngày và 30 phút') inside frozen exe
                r_rem88 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Vy: Gọi điện đối tác kỹ thuật giữ 20h nha, nhắc trước 2 ngày và 30 phút nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                valarm_rt_ok = False
                if r_rem88.status_code == 200 and r_rem88.json().get("outcome") == "PROPOSE_UPDATE":
                    ap88 = client.post(
                        f"{base}/api/proposals/apply",
                        json={"proposal_id": r_rem88.json()["proposal_id"]},
                    )
                    if ap88.status_code == 200 and ap88.json().get("status") == "APPLIED":
                        exp88 = client.get(f"{base}/api/calendar/export-copy?fmt=ics")
                        ics_body = exp88.json().get("content", "") if exp88.status_code == 200 else ""
                        valarm_rt_ok = (
                            "-PT30M" in ics_body
                            and ("-P2D" in ics_body or "-PT2880M" in ics_body)
                        )
                smoke_checks["multitier_valarm_ics_roundtrip_api"] = valarm_rt_ok

                # Verify #89 v17 partial negation ('không đổi giờ nữa, chỉ đổi qua Phòng 601') & travel delay inside frozen exe
                r_v17a = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Quân: Họp rà soát giao diện không đổi giờ nữa, chỉ đổi địa điểm qua Phòng 601 thôi nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v17b = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Hùng: Họp rà soát giao diện delay 2 tiếng 15 phút nha mọi người.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v17_ok = False
                if r_v17a.status_code == 200 and r_v17b.status_code == 200:
                    ch_a = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in r_v17a.json().get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    ch_b = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in r_v17b.json().get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    v17_ok = (
                        ch_a.get("location") == "Phòng 601"
                        and "start_at" not in ch_a
                        and ch_b.get("start_at", "").startswith("2026-12-17T16:15")
                    )
                smoke_checks["v17_partial_negation_and_travel_delay_api"] = v17_ok

                # Verify #92 numbered multi-event list + standalone '*19h30' correction inside frozen exe
                r_b23_multi = client.post(
                    f"{base}/api/proposals/analyze-batch",
                    json={
                        "chat_text": (
                            "1) Ăn tối nhóm sản phẩm dời sang 20h tại Quán Hoa Mai\n"
                            "*19h30\n"
                            "2) Họp rà soát giao diện đổi qua Phòng 602 lúc 15h30 nhé."
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                b23_multi_ok = False
                if r_b23_multi.status_code == 200:
                    props = r_b23_multi.json().get("proposals", [])
                    if len(props) == 2:
                        p0_ch = {
                            fc["field"]: str(fc["after"] or "")
                            for fc in props[0].get("field_changes", [])
                            if fc.get("kind") == "CHANGE"
                        }
                        p1_ch = {
                            fc["field"]: str(fc["after"] or "")
                            for fc in props[1].get("field_changes", [])
                            if fc.get("kind") == "CHANGE"
                        }
                        b23_multi_ok = (
                            p0_ch.get("location") == "Quán Hoa Mai"
                            and p0_ch.get("start_at", "").startswith("2026-12-18T19:30")
                            and p1_ch.get("location") == "Phòng 602"
                            and p1_ch.get("start_at", "").startswith("2026-12-17T15:30")
                        )
                smoke_checks["batch23_numbered_multi_event_and_star_time_api"] = b23_multi_ok

                # Verify #94 CRLF URL control-char guard (400) inside frozen exe
                r_b23_url = client.post(
                    f"{base}/api/integrations/pull",
                    json={
                        "provider": "caldav",
                        "endpoint_url": "http://127.0.0.1:9999/cal\r\nX-Inject: 1",
                    },
                )
                smoke_checks["batch23_crlf_url_control_char_rejected_400"] = (
                    r_b23_url.status_code == 400
                )

                # Verify #96 v18 chained time shift + 'đổi wa' old orthography inside frozen exe
                r_b24_v18 = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "Nam: Họp rà soát giao diện chốt dời sang 14h30 và đổi wa Toà nhà Hoà Bình nhé.\n"
                            "Linh: Thôi lùi thêm 30 phút nữa đi cho chắc nha.\n"
                            "Nam: Ok chốt vậy nhé!"
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                b24_v18_ok = False
                if r_b24_v18.status_code == 200:
                    ch24 = {
                        fc["field"]: str(fc["after"] or "")
                        for fc in r_b24_v18.json().get("field_changes", [])
                        if fc.get("kind") == "CHANGE"
                    }
                    b24_v18_ok = (
                        ch24.get("location") == "Toà nhà Hoà Bình"
                        and ch24.get("start_at", "").startswith("2026-12-17T15:00")
                    )
                smoke_checks["batch24_v18_chained_shift_and_doi_wa_api"] = b24_v18_ok

                # Verify #98 true partial-field PATCH preserves Outlook HTML body untouched inside frozen exe
                from benchmarks.run_integrations_benchmark import _MsGraphState, _start_mock_msgraph

                ms_sm = _MsGraphState()
                ms_srv, ms_url = _start_mock_msgraph(ms_sm)
                b24_ms_ok = False
                try:
                    rp_ms = client.post(
                        f"{base}/api/integrations/pull",
                        json={
                            "provider": "microsoft_graph",
                            "endpoint_url": ms_url,
                            "bearer_token": "eyJ.SMOKE24",
                        },
                    )
                    if rp_ms.status_code == 200:
                        ms_ev = next(
                            (e for e in client.get(f"{base}/api/events").json() if e["uid"] == "ms-dinner-01@slotmend.local"),
                            None,
                        )
                        if ms_ev is not None:
                            client.patch(
                                f"{base}/api/events/{ms_ev['id']}",
                                json={
                                    "expected_version": ms_ev["version"],
                                    "location": "Quán Partial Smoke24",
                                    "notes": "Ghi chú riêng tư smoke24",
                                },
                            )
                            r_push_ms = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": ms_ev["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "approved_fields": ["location"],
                                    "bearer_token": "eyJ.SMOKE24",
                                },
                            )
                            b24_ms_ok = (
                                r_push_ms.status_code == 200
                                and r_push_ms.json().get("status") == "APPLIED"
                                and ms_sm.events["ms-evt-1"]["location"]["displayName"] == "Quán Partial Smoke24"
                                and "Mang <b>tài liệu</b> nhé" in ms_sm.events["ms-evt-1"]["body"]["content"]
                            )
                finally:
                    ms_srv.shutdown()
                    ms_srv.server_close()
                smoke_checks["batch24_msgraph_partial_patch_preserves_html_api"] = b24_ms_ok

                # Verify #100 v19 un-cancel + multi-week + vague mid-day guard inside frozen exe
                r_v19_uc = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": (
                            "Nam: Hủy buổi họp rà soát giao diện thứ Năm đi nhé\n"
                            "Lan: Khoan, đừng hủy, dời sang 16h nhé"
                        ),
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v19_mw = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Họp rà soát giao diện đổi sang thứ Năm tuần sau nữa lúc 15h nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v19_ask = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Lan: Họp rà soát giao diện dời sang đầu giờ chiều thứ Năm nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v19_ok = False
                if r_v19_uc.status_code == 200 and r_v19_mw.status_code == 200 and r_v19_ask.status_code == 200:
                    uc_p = r_v19_uc.json()
                    mw_p = r_v19_mw.json()
                    ask_p = r_v19_ask.json()
                    uc_ch = {fc["field"]: fc["after"] for fc in uc_p.get("field_changes", [])}
                    mw_ch = {fc["field"]: fc["after"] for fc in mw_p.get("field_changes", [])}
                    v19_ok = (
                        uc_p.get("outcome") == "PROPOSE_UPDATE"
                        and str(uc_ch.get("start_at", "")).startswith("2026-12-17T16:00")
                        and mw_p.get("outcome") == "PROPOSE_UPDATE"
                        and str(mw_ch.get("start_at", "")).startswith("2026-12-31T15:00")
                        and ask_p.get("outcome") == "NEEDS_CLARIFICATION"
                    )
                smoke_checks["v19_uncancel_multiweek_and_vague_guard_api"] = v19_ok

                # Verify #102 CalDAV lossless selective PUT preserving ORGANIZER/ATTENDEE/X-*/unapproved DESCRIPTION inside frozen exe
                from benchmarks.run_integrations_benchmark import _CalDavState, _start_mock_caldav

                cd_sm = _CalDavState()
                cd_sm.resources = {
                    "/cal/smoke25.ics": {
                        "etag": '"cd-sm25-1"',
                        "ics": (
                            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Smoke25//EN\r\n"
                            "BEGIN:VEVENT\r\n"
                            "UID:cd-sm25-1@slotmend.local\r\n"
                            "SUMMARY:Họp Smoke25 CalDAV\r\n"
                            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261218T140000\r\n"
                            "DTEND;TZID=Asia/Ho_Chi_Minh:20261218T150000\r\n"
                            "LOCATION:Phòng Cũ Smoke25\r\n"
                            "DESCRIPTION:Biên bản CalDAV gốc\r\n"
                            "ORGANIZER;CN=Lead:mailto:lead@example.test\r\n"
                            "ATTENDEE;CN=An:mailto:an@example.test\r\n"
                            "X-SLOTMEND-SMOKE:OK25\r\n"
                            "END:VEVENT\r\nEND:VCALENDAR\r\n"
                        ),
                    }
                }
                cd_srv, cd_url = _start_mock_caldav(cd_sm)
                b25_cd_ok = False
                try:
                    rp_cd = client.post(
                        f"{base}/api/integrations/pull",
                        json={"provider": "caldav", "endpoint_url": cd_url},
                    )
                    if rp_cd.status_code == 200:
                        evs_cd = {e["uid"]: e for e in client.get(f"{base}/api/events").json()}
                        ev_cd = evs_cd.get("cd-sm25-1@slotmend.local")
                        if ev_cd:
                            client.patch(
                                f"{base}/api/events/{ev_cd['id']}",
                                json={
                                    "location": "Phòng Mới Smoke25",
                                    "notes": "Nháp CHƯA duyệt Smoke25",
                                    "expected_version": ev_cd["version"],
                                },
                            )
                            r_push_cd = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": ev_cd["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "approved_fields": ["location"],
                                },
                            )
                            raw_after = cd_sm.resources["/cal/smoke25.ics"]["ics"]
                            b25_cd_ok = (
                                r_push_cd.status_code == 200
                                and r_push_cd.json().get("status") == "APPLIED"
                                and "Phòng Mới Smoke25" in raw_after
                                and "Biên bản CalDAV gốc" in raw_after
                                and "Nháp CHƯA duyệt Smoke25" not in raw_after
                                and "lead@example.test" in raw_after
                                and "an@example.test" in raw_after
                                and "X-SLOTMEND-SMOKE:OK25" in raw_after
                            )
                finally:
                    cd_srv.shutdown()
                    cd_srv.server_close()
                smoke_checks["batch25_caldav_lossless_selective_put_api"] = b25_cd_ok

                # Verify #104 v20 'mùng 2/1' + '2 tiếng rưỡi' + speaker 'An:' non-collision + '31/11' ask inside frozen exe
                r_v20_mung = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "An: Họp rà soát giao diện dời sang mùng 2/1 lúc 14h30 và họp 2 tiếng rưỡi nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v20_inv = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Họp rà soát giao diện dời sang ngày 31/11 lúc 14h nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v20_ok = False
                if r_v20_mung.status_code == 200 and r_v20_inv.status_code == 200:
                    p_m = r_v20_mung.json()
                    p_i = r_v20_inv.json()
                    ch_m = {fc["field"]: str(fc["after"] or "") for fc in p_m.get("field_changes", [])}
                    v20_ok = (
                        p_m.get("outcome") == "PROPOSE_UPDATE"
                        and "giao diện" in str(p_m.get("target_summary", "")).lower()
                        and ch_m.get("start_at", "").startswith("2027-01-02T14:30")
                        and ch_m.get("end_at", "").startswith("2027-01-02T17:00")
                        and p_i.get("outcome") == "NEEDS_CLARIFICATION"
                    )
                smoke_checks["v20_mung_date_compound_duration_and_speaker_guard_api"] = v20_ok

                # Verify #106 Outlook selective rollback preserves original HTML body inside frozen exe
                ms_rb = _MsGraphState()
                ms_rb.events["ms-evt-1"]["iCalUId"] = "ms-smoke26-rb@slotmend.local"
                ms_rb_srv, ms_rb_url = _start_mock_msgraph(ms_rb)
                b26_rb_ok = False
                try:
                    rp_rb = client.post(
                        f"{base}/api/integrations/pull",
                        json={
                            "provider": "microsoft_graph",
                            "endpoint_url": ms_rb_url,
                            "bearer_token": "eyJ.SMOKE26",
                        },
                    )
                    if rp_rb.status_code == 200:
                        ev_rb = next(
                            (
                                e
                                for e in client.get(f"{base}/api/events").json()
                                if e["uid"] == "ms-smoke26-rb@slotmend.local"
                            ),
                            None,
                        )
                        if ev_rb is not None:
                            orig_loc_rb = ms_rb.events["ms-evt-1"]["location"]["displayName"]
                            client.patch(
                                f"{base}/api/events/{ev_rb['id']}",
                                json={
                                    "expected_version": ev_rb["version"],
                                    "location": "Quán Tạm Rollback Smoke26",
                                    "notes": "Ghi chú nháp Smoke26",
                                },
                            )
                            r_p26 = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": ev_rb["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "approved_fields": ["location"],
                                    "bearer_token": "eyJ.SMOKE26",
                                },
                            )
                            if r_p26.status_code == 200 and r_p26.json().get("status") == "APPLIED":
                                r_rb26 = client.post(
                                    f"{base}/api/integrations/push/rollback",
                                    json={
                                        "push_id": r_p26.json()["push_id"],
                                        "allow_write": True,
                                        "confirm_rollback": True,
                                        "bearer_token": "eyJ.SMOKE26",
                                    },
                                )
                                b26_rb_ok = (
                                    r_rb26.status_code == 200
                                    and r_rb26.json().get("status") == "APPLIED"
                                    and ms_rb.events["ms-evt-1"]["location"]["displayName"] == orig_loc_rb
                                    and "<b>tài liệu</b>" in ms_rb.events["ms-evt-1"]["body"]["content"]
                                )
                finally:
                    ms_rb_srv.shutdown()
                    ms_rb_srv.server_close()
                smoke_checks["batch26_outlook_selective_rollback_preserves_html_api"] = b26_rb_ok

                # Verify #108 v21 event-relative 'hôm sau' + workplace 'họp gọn trong 45 phút' + invalid '25h30' inside frozen exe
                r_v21_ok = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Họp rà soát giao diện dời sang hôm sau lúc 16h, họp gọn trong 45 phút nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v21_bad = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Ăn tối nhóm sản phẩm đổi sang 25h30 nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v21_smoke_ok = False
                if r_v21_ok.status_code == 200 and r_v21_bad.status_code == 200:
                    p21 = r_v21_ok.json()
                    ch21 = {fc["field"]: str(fc["after"] or "") for fc in p21.get("field_changes", [])}
                    v21_smoke_ok = (
                        p21.get("outcome") == "PROPOSE_UPDATE"
                        and ch21.get("start_at", "").startswith("2026-12-18T16:00")
                        and ch21.get("end_at", "").startswith("2026-12-18T16:45")
                        and r_v21_bad.json().get("outcome") == "NEEDS_CLARIFICATION"
                    )
                smoke_checks["v21_day_deltas_workplace_duration_and_invalid_clock_api"] = v21_smoke_ok

                # Verify #110 safe re-pull ETag guard preserves unpushed local edit & 412 conflict check inside frozen exe
                g27 = _GoogleState()
                g27.events = {
                    "g27-1": {
                        "id": "g27-1",
                        "iCalUID": "g27-smoke@slotmend.local",
                        "etag": '"g27-v1"',
                        "summary": "Họp Smoke27 Guard",
                        "location": "Phòng Gốc 27",
                        "description": "Gốc",
                        "status": "confirmed",
                        "start": {"dateTime": "2026-12-20T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                        "end": {"dateTime": "2026-12-20T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                    }
                }
                g27_srv, g27_url = _start_mock_google(g27)
                b27_guard_ok = False
                try:
                    if (
                        client.post(
                            f"{base}/api/integrations/pull",
                            json={"provider": "google_calendar", "endpoint_url": g27_url, "bearer_token": "ya29.SM27"},
                        ).status_code
                        == 200
                    ):
                        ev27 = next(
                            (e for e in client.get(f"{base}/api/events").json() if e["uid"] == "g27-smoke@slotmend.local"),
                            None,
                        )
                        if ev27 is not None:
                            client.patch(
                                f"{base}/api/events/{ev27['id']}",
                                json={"expected_version": ev27["version"], "location": "Phòng Local 27"},
                            )
                            g27.events["g27-1"]["location"] = "Phòng Server 27"
                            g27.events["g27-1"]["etag"] = '"g27-v2"'
                            client.post(
                                f"{base}/api/integrations/pull",
                                json={"provider": "google_calendar", "endpoint_url": g27_url, "bearer_token": "ya29.SM27"},
                            )
                            r_p27 = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": ev27["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "approved_fields": ["location"],
                                    "bearer_token": "ya29.SM27",
                                },
                            )
                            ev27_after = next(
                                (e for e in client.get(f"{base}/api/events").json() if e["uid"] == "g27-smoke@slotmend.local"),
                                None,
                            )
                            b27_guard_ok = (
                                r_p27.status_code == 200
                                and r_p27.json().get("status") == "CONFLICT_STOPPED"
                                and ev27_after is not None
                                and ev27_after["location"] == "Phòng Local 27"
                                and g27.events["g27-1"]["location"] == "Phòng Server 27"
                            )
                finally:
                    g27_srv.shutdown()
                    g27_srv.server_close()
                smoke_checks["batch27_repull_etag_guard_preserves_412_api"] = b27_guard_ok

                # Verify #112 v22 week deltas + hom-truoc + Vietnamese-word reminder + non-leap 29/02/2027 inside frozen exe
                r_v22_wk = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Huy: Ăn tối nhóm sản phẩm lùi lại 1 tuần và nhắc trước hai tiếng nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v22_ht = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Họp rà soát giao diện dời lên hôm trước lúc 15h nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v22_nl = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Họp rà soát giao diện dời sang ngày 29/02/2027 lúc 14h nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v22_smoke_ok = False
                if r_v22_wk.status_code == 200 and r_v22_ht.status_code == 200 and r_v22_nl.status_code == 200:
                    p22_wk = r_v22_wk.json()
                    ch22_wk = {fc["field"]: str(fc["after"] or "") for fc in p22_wk.get("field_changes", [])}
                    p22_ht = r_v22_ht.json()
                    ch22_ht = {fc["field"]: str(fc["after"] or "") for fc in p22_ht.get("field_changes", [])}
                    v22_smoke_ok = (
                        p22_wk.get("outcome") == "PROPOSE_UPDATE"
                        and ch22_wk.get("start_at", "").startswith("2026-12-25")
                        and ch22_wk.get("relative_reminder_minutes") == "120"
                        and p22_ht.get("outcome") == "PROPOSE_UPDATE"
                        and ch22_ht.get("start_at", "").startswith("2026-12-16T15:00")
                        and r_v22_nl.json().get("outcome") == "NEEDS_CLARIFICATION"
                    )
                smoke_checks["v22_week_delta_hom_truoc_word_reminder_and_non_leap_api"] = v22_smoke_ok

                # Verify #114 legacy CalDAV pull/push full safety parity (snapshot preview + audit + rollback) inside frozen exe
                cd28 = _CalDavState()
                cd28.resources = {
                    "/cal/smoke28_leg.ics": {
                        "etag": '"cd-sm28-1"',
                        "ics": (
                            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//SlotMend//Smoke28//EN\r\n"
                            "BEGIN:VEVENT\r\n"
                            "UID:cd-smoke28-leg@slotmend.local\r\n"
                            "SUMMARY:Họp Smoke28 Legacy CalDAV\r\n"
                            "DTSTART;TZID=Asia/Ho_Chi_Minh:20261221T140000\r\n"
                            "DTEND;TZID=Asia/Ho_Chi_Minh:20261221T150000\r\n"
                            "LOCATION:Phòng Gốc Smoke28\r\n"
                            "DESCRIPTION:Biên bản CalDAV 28\r\n"
                            "ORGANIZER;CN=Lead28:mailto:lead28@example.test\r\n"
                            "ATTENDEE;CN=An28:mailto:an28@example.test\r\n"
                            "END:VEVENT\r\nEND:VCALENDAR\r\n"
                        ),
                    }
                }
                cd28_srv, cd28_url = _start_mock_caldav(cd28)
                b28_leg_ok = False
                try:
                    if (
                        client.post(
                            f"{base}/api/integrations/caldav/pull",
                            json={"calendar_url": cd28_url},
                        ).status_code
                        == 200
                    ):
                        ev28 = next(
                            (
                                e
                                for e in client.get(f"{base}/api/events").json()
                                if e["uid"] == "cd-smoke28-leg@slotmend.local"
                            ),
                            None,
                        )
                        if ev28 is not None:
                            client.patch(
                                f"{base}/api/events/{ev28['id']}",
                                json={"expected_version": ev28["version"], "location": "Phòng Mới Smoke28"},
                            )
                            r_prev28 = client.post(
                                f"{base}/api/integrations/push/preview",
                                json={"event_id": ev28["id"]},
                            )
                            prev_fields = (
                                [d["field"] for d in r_prev28.json().get("changed_fields", [])]
                                if r_prev28.status_code == 200
                                else []
                            )
                            r_push28 = client.post(
                                f"{base}/api/integrations/caldav/push",
                                json={"event_id": ev28["id"], "allow_write": True},
                            )
                            aud28 = client.get(f"{base}/api/integrations/push/audit").json()
                            rec28 = next(
                                (a for a in aud28 if a.get("event_id") == ev28["id"] and a.get("status") == "APPLIED"),
                                None,
                            )
                            if r_push28.status_code == 200 and r_push28.json().get("status") == "APPLIED" and rec28 is not None:
                                r_rb28 = client.post(
                                    f"{base}/api/integrations/push/rollback",
                                    json={
                                        "push_id": rec28["push_id"],
                                        "allow_write": True,
                                        "confirm_rollback": True,
                                    },
                                )
                                raw28 = cd28.resources["/cal/smoke28_leg.ics"]["ics"]
                                b28_leg_ok = (
                                    prev_fields == ["location"]
                                    and r_rb28.status_code == 200
                                    and r_rb28.json().get("status") == "APPLIED"
                                    and "Phòng Gốc Smoke28" in raw28
                                    and "Phòng Mới Smoke28" not in raw28
                                    and "lead28@example.test" in raw28
                                    and "an28@example.test" in raw28
                                )
                finally:
                    cd28_srv.shutdown()
                    cd28_srv.server_close()
                smoke_checks["batch28_legacy_caldav_pull_push_parity_and_rollback_api"] = b28_leg_ok

                # Verify #116 v23 rưỡi/kém ranges + nhắc sớm + mùng D tháng sau + 'gì đó' safety guard inside frozen exe
                r_v23_rng = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Họp rà soát giao diện dời sang từ 14h30 tới 16h rưỡi và nhắc sớm 45 phút nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v23_nm = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Lan: Họp rà soát giao diện dời sang mùng 5 tháng sau lúc 15h nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                r_v23_gd = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "An: Họp rà soát giao diện dời sang tầm 15h gì đó nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                v23_smoke_ok = False
                if r_v23_rng.status_code == 200 and r_v23_nm.status_code == 200 and r_v23_gd.status_code == 200:
                    p23_r = r_v23_rng.json()
                    ch23_r = {fc["field"]: str(fc["after"] or "") for fc in p23_r.get("field_changes", [])}
                    p23_n = r_v23_nm.json()
                    ch23_n = {fc["field"]: str(fc["after"] or "") for fc in p23_n.get("field_changes", [])}
                    v23_smoke_ok = (
                        p23_r.get("outcome") == "PROPOSE_UPDATE"
                        and "T14:30" in ch23_r.get("start_at", "")
                        and "T16:30" in ch23_r.get("end_at", "")
                        and ch23_r.get("relative_reminder_minutes") == "45"
                        and p23_n.get("outcome") == "PROPOSE_UPDATE"
                        and ch23_n.get("start_at", "").startswith("2027-01-05T15:00")
                        and r_v23_gd.json().get("outcome") == "NEEDS_CLARIFICATION"
                    )
                smoke_checks["v23_ruoi_kem_range_nhac_som_next_month_and_gi_do_api"] = v23_smoke_ok

                # Verify #118 3-provider reminder sync (Google multi-tier + Outlook HTML-safe selective push & rollback) inside frozen exe
                g29 = _GoogleState()
                g29.events = {
                    "g29-1": {
                        "id": "g29-1",
                        "iCalUID": "g29-smoke-rem@slotmend.local",
                        "etag": '"g29-etag-1"',
                        "summary": "Họp Google Smoke29 Nhắc Việc",
                        "location": "Phòng G29",
                        "description": "Ghi chú gốc G29",
                        "status": "confirmed",
                        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 15}]},
                        "start": {"dateTime": "2026-12-21T14:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                        "end": {"dateTime": "2026-12-21T15:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"},
                    }
                }
                ms29 = _MsGraphState()
                ms29.events = {
                    "ms29-1": {
                        "id": "ms29-1",
                        "iCalUId": "ms29-smoke-rem@slotmend.local",
                        "@odata.etag": 'W/"ms29-etag-1"',
                        "subject": "Họp Outlook Smoke29 Nhắc Việc",
                        "location": {"displayName": "Teams 29"},
                        "body": {"contentType": "html", "content": "<div><p>Giữ <b>HTML29</b></p></div>"},
                        "isAllDay": False,
                        "isCancelled": False,
                        "type": "singleInstance",
                        "isReminderOn": True,
                        "reminderMinutesBeforeStart": 20,
                        "start": {"dateTime": "2026-12-22T10:00:00.0000000", "timeZone": "SE Asia Standard Time"},
                        "end": {"dateTime": "2026-12-22T11:00:00.0000000", "timeZone": "SE Asia Standard Time"},
                    }
                }
                g29_srv, g29_url = _start_mock_google(g29)
                ms29_srv, ms29_url = _start_mock_msgraph(ms29)
                b29_rem_ok = False
                try:
                    rg_p = client.post(
                        f"{base}/api/integrations/pull",
                        json={"provider": "google_calendar", "endpoint_url": g29_url, "bearer_token": "ya29.SM29"},
                    )
                    rm_p = client.post(
                        f"{base}/api/integrations/pull",
                        json={"provider": "microsoft_graph", "endpoint_url": ms29_url, "bearer_token": "eyJ.SM29"},
                    )
                    if rg_p.status_code == 200 and rm_p.status_code == 200:
                        evs29 = {e["uid"]: e for e in client.get(f"{base}/api/events").json()}
                        eg29 = evs29.get("g29-smoke-rem@slotmend.local")
                        em29 = evs29.get("ms29-smoke-rem@slotmend.local")
                        if eg29 and em29 and eg29.get("relative_reminder_minutes") == 15 and em29.get("relative_reminder_minutes") == 20:
                            client.patch(
                                f"{base}/api/events/{eg29['id']}",
                                json={"relative_reminder_minutes": 45, "notes": "Nháp G29", "expected_version": eg29["version"]},
                            )
                            client.patch(
                                f"{base}/api/events/{em29['id']}",
                                json={"relative_reminder_minutes": 60, "notes": "Nháp MS29", "expected_version": em29["version"]},
                            )
                            pg29 = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": eg29["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "approved_fields": ["relative_reminder_minutes"],
                                    "bearer_token": "ya29.SM29",
                                },
                            ).json()
                            pm29 = client.post(
                                f"{base}/api/integrations/push",
                                json={
                                    "event_id": em29["id"],
                                    "allow_write": True,
                                    "confirm_push": True,
                                    "approved_fields": ["relative_reminder_minutes"],
                                    "bearer_token": "eyJ.SM29",
                                },
                            ).json()
                            if pg29.get("status") == "APPLIED" and pm29.get("status") == "APPLIED":
                                g_ok = (
                                    [o["minutes"] for o in g29.events["g29-1"]["reminders"]["overrides"]] == [45]
                                    and g29.events["g29-1"]["description"] == "Ghi chú gốc G29"
                                )
                                ms_ok = (
                                    ms29.events["ms29-1"]["reminderMinutesBeforeStart"] == 60
                                    and "<b>HTML29</b>" in ms29.events["ms29-1"]["body"]["content"]
                                )
                                rbg = client.post(
                                    f"{base}/api/integrations/push/rollback",
                                    json={
                                        "push_id": pg29["push_id"],
                                        "allow_write": True,
                                        "confirm_rollback": True,
                                        "bearer_token": "ya29.SM29",
                                    },
                                ).json()
                                rbm = client.post(
                                    f"{base}/api/integrations/push/rollback",
                                    json={
                                        "push_id": pm29["push_id"],
                                        "allow_write": True,
                                        "confirm_rollback": True,
                                        "bearer_token": "eyJ.SM29",
                                    },
                                ).json()
                                b29_rem_ok = (
                                    g_ok
                                    and ms_ok
                                    and rbg.get("status") == "APPLIED"
                                    and rbm.get("status") == "APPLIED"
                                    and [o["minutes"] for o in g29.events["g29-1"]["reminders"]["overrides"]] == [15]
                                    and ms29.events["ms29-1"]["reminderMinutesBeforeStart"] == 20
                                    and "<b>HTML29</b>" in ms29.events["ms29-1"]["body"]["content"]
                                )
                finally:
                    g29_srv.shutdown()
                    g29_srv.server_close()
                    ms29_srv.shutdown()
                    ms29_srv.server_close()
                smoke_checks["batch29_3provider_reminder_sync_and_rollback_api"] = b29_rem_ok

                # Verify #120 PROPOSE_CREATE + idempotent apply + atomic undo + Auto-Pilot /api/watcher/ingest inside frozen exe
                r_cr = client.post(
                    f"{base}/api/proposals/analyze",
                    json={
                        "chat_text": "Minh: Thứ Bảy này 19h đi ăn lẩu nhóm thiết kế ở Quán Gió Mới và nhắc trước 30 phút nhé.",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                        "allow_create_new": True,
                    },
                )
                create_smoke_ok = False
                if r_cr.status_code == 200 and r_cr.json().get("outcome") == "PROPOSE_CREATE":
                    pid_cr = r_cr.json()["proposal_id"]
                    a1 = client.post(f"{base}/api/proposals/apply", json={"proposal_id": pid_cr}).json()
                    a2 = client.post(f"{base}/api/proposals/apply", json={"proposal_id": pid_cr}).json()
                    u_cr = client.post(f"{base}/api/revisions/undo", json={"revision_id": a1.get("revision_id")}).json()
                    create_smoke_ok = (
                        a1.get("status") == "APPLIED"
                        and a2.get("status") == "ALREADY_APPLIED"
                        and u_cr.get("status") == "UNDONE"
                    )
                smoke_checks["auto_create_new_idempotent_and_undo_api"] = create_smoke_ok

                r_ing = client.post(
                    f"{base}/api/watcher/ingest",
                    json={
                        "chat_text": "An: Chủ Nhật 15h chiều đi khám nha khoa ở Phòng khám Nụ Cười nhé.",
                        "source": "manual_stream",
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                        "allow_create_new": True,
                        "auto_apply": True,
                    },
                )
                r_wst = client.get(f"{base}/api/watcher/status")
                watcher_smoke_ok = (
                    r_ing.status_code == 200
                    and r_ing.json().get("auto_applied_count") == 1
                    and r_wst.status_code == 200
                    and r_wst.json().get("auto_applied_count", 0) >= 1
                )
                smoke_checks["watcher_ingest_auto_pilot_api"] = watcher_smoke_ok

                # Verify #121 SQLite schema v9 + watcher config persistence & #122 manual event create/full patch/undo inside frozen exe
                r_wcfg = client.post(
                    f"{base}/api/watcher/config",
                    json={
                        "enabled": False,
                        "auto_create_new": True,
                        "auto_apply": True,
                        "watch_clipboard": False,
                        "watch_clipboard_images": True,
                        "notify_on_auto_action": False,
                    },
                )
                r_wst9 = client.get(f"{base}/api/watcher/status")
                r_int9 = client.get(f"{base}/api/storage/integrity")
                smoke_checks["schema_v9_watcher_config_persist_api"] = (
                    r_wcfg.status_code == 200
                    and r_wst9.status_code == 200
                    and r_wst9.json().get("config", {}).get("auto_apply") is True
                    and r_wst9.json().get("config", {}).get("watch_clipboard_images") is True
                    and r_int9.status_code == 200
                    and int(r_int9.json().get("schema_version", 0)) >= 9
                )

                r_bad_path = client.post(
                    f"{base}/api/watcher/config",
                    json={"watch_file_path": "Z:/nonexistent_dir_slotmend_smoke/chat\x00.txt"},
                )
                smoke_checks["watcher_invalid_path_rejected_400_api"] = r_bad_path.status_code == 400

                r_mcreate = client.post(
                    f"{base}/api/events",
                    json={
                        "summary": "Lịch tạo tay Smoke 124",
                        "start_at": "2026-12-22T09:00:00+07:00",
                        "end_at": "2026-12-22T10:00:00+07:00",
                        "timezone": "Asia/Ho_Chi_Minh",
                        "location": "Phòng Smoke 124",
                        "relative_reminder_minutes": 45,
                    },
                )
                r_mcreate_bad = client.post(
                    f"{base}/api/events",
                    json={
                        "summary": "Giờ ngược Smoke",
                        "start_at": "2026-12-22T12:00:00+07:00",
                        "end_at": "2026-12-22T10:00:00+07:00",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                manual_create_ok = False
                manual_patch_ok = False
                if r_mcreate.status_code == 200:
                    mc_ev = r_mcreate.json()
                    mc_id = mc_ev.get("id")
                    mc_ver = mc_ev.get("version")
                    r_mpatch = client.patch(
                        f"{base}/api/events/{mc_id}",
                        json={
                            "start_at": "2026-12-22T09:30:00+07:00",
                            "end_at": "2026-12-22T11:00:00+07:00",
                            "relative_reminder_minutes": 60,
                            "status": "CANCELLED",
                            "expected_version": mc_ver,
                        },
                    )
                    if r_mpatch.status_code == 200:
                        mp_ev = r_mpatch.json()
                        manual_patch_ok = (
                            mp_ev.get("start_at", "").startswith("2026-12-22T09:30")
                            and mp_ev.get("relative_reminder_minutes") == 60
                            and mp_ev.get("status") == "CANCELLED"
                        )
                    u_patch = client.post(f"{base}/api/revisions/undo", json={})
                    u_create = client.post(f"{base}/api/revisions/undo", json={})
                    evs_after = client.get(f"{base}/api/events").json()
                    manual_create_ok = (
                        r_mcreate_bad.status_code == 400
                        and mc_ev.get("relative_reminder_minutes") == 45
                        and u_patch.status_code == 200
                        and u_patch.json().get("status") == "UNDONE"
                        and u_create.status_code == 200
                        and u_create.json().get("status") == "UNDONE"
                        and all(e.get("id") != mc_id for e in evs_after)
                    )
                smoke_checks["manual_create_event_post_and_undo_api"] = manual_create_ok
                smoke_checks["manual_full_patch_datetime_and_reminder_api"] = manual_patch_ok
        return cold_ms, smoke_checks
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def run_packaging_smoke(
    bundle_dir: Path = Path("D:/temp/slotmend-exe/slotmend-portable"),
    zip_path: Path = Path("D:/temp/slotmend-exe/slotmend-windows-portable.zip"),
    runs: int = 3,
) -> dict[str, Any]:
    exe_path = bundle_dir / "slotmend.exe"
    if not exe_path.exists():
        raise FileNotFoundError(f"Missing standalone bundle: {exe_path}")

    files = [p for p in bundle_dir.rglob("*") if p.is_file()]
    dir_mb = round(sum(p.stat().st_size for p in files) / (1024 * 1024), 2)
    zip_mb = round(zip_path.stat().st_size / (1024 * 1024), 2) if zip_path.exists() else 0.0

    cold_starts: list[float] = []
    smoke_checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(dir="D:/temp") as tmp:
        for i in range(runs):
            ms, checks = _measure_single_launch(
                exe_path, Path(tmp) / f"smoke_{i}.db", run_smoke=(i == runs - 1)
            )
            cold_starts.append(ms)
            if checks:
                smoke_checks = checks

        # Direct offline CLI check on the frozen Windows binary (`slotmend.exe doctor --json`)
        doc_proc = subprocess.run(
            [str(exe_path), "doctor", "--db-path", str(Path(tmp) / "cli_doctor.db"), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        doc_ok = False
        if doc_proc.returncode == 0 and doc_proc.stdout.strip():
            doc_json = json.loads(doc_proc.stdout)
            doc_ok = bool(doc_json.get("db_healthy")) and int(doc_json.get("schema_version", 0)) >= 8
        smoke_checks["frozen_cli_doctor_json"] = doc_ok

        # Direct offline CLI reminders check (`slotmend.exe reminders --json`)
        rem_cli_proc = subprocess.run(
            [str(exe_path), "reminders", "--db-path", str(Path(tmp) / "cli_doctor.db"), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        rem_cli_ok = False
        if rem_cli_proc.returncode == 0 and rem_cli_proc.stdout.strip():
            rem_cli_json = json.loads(rem_cli_proc.stdout)
            rem_cli_ok = isinstance(rem_cli_json, list)
        smoke_checks["frozen_cli_reminders_json"] = rem_cli_ok

        # Direct offline CLI sync-audit check (`slotmend.exe sync-audit --json`)
        aud_cli_proc = subprocess.run(
            [str(exe_path), "sync-audit", "--db-path", str(Path(tmp) / "cli_doctor.db"), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        aud_cli_ok = False
        if aud_cli_proc.returncode == 0 and aud_cli_proc.stdout.strip():
            aud_cli_ok = isinstance(json.loads(aud_cli_proc.stdout), list)
        smoke_checks["frozen_cli_sync_audit_json"] = aud_cli_ok

        # Direct offline CLI RFC 5546 iTIP export + inspect --yes guard on the frozen Windows binary
        itip_db = Path(tmp) / "cli_itip.db"
        repo_root = Path(__file__).resolve().parent.parent
        demo_ics = repo_root / "src" / "slotmend" / "demo_data" / "demo_calendar.ics"
        imp_proc = subprocess.run(
            [str(exe_path), "import", str(demo_ics), "--db-path", str(itip_db), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        out_itip = Path(tmp) / "cli_out.ics"
        exp_proc = subprocess.run(
            [
                str(exe_path),
                "export-itip",
                "--uid",
                "demo-dinner-fri@slotmend.local",
                "--output",
                str(out_itip),
                "--db-path",
                str(itip_db),
                "--json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        guard_proc = subprocess.run(
            [str(exe_path), "inspect-itip", str(out_itip), "--apply", "--db-path", str(itip_db)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        smoke_checks["frozen_cli_itip_and_yes_guard"] = (
            imp_proc.returncode == 0
            and exp_proc.returncode == 0
            and out_itip.exists()
            and guard_proc.returncode == 2
        )

        # Sandbox install + uninstall script test (zero registry / shortcut side effects)
        sandbox_install = Path(tmp) / "installed_app"
        sandbox_data = Path(tmp) / "user_data"
        sandbox_data.mkdir(parents=True, exist_ok=True)
        sentinel = sandbox_data / "keep_me.txt"
        sentinel.write_text("user calendar safe", encoding="utf-8")
        inst = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(repo_root / "scripts" / "install-windows-portable.ps1"),
                "-SourceDir",
                str(bundle_dir),
                "-InstallDir",
                str(sandbox_install),
                "-SkipShortcuts",
                "-SkipRegistry",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        installed_ok = (
            inst.returncode == 0
            and (sandbox_install / "slotmend.exe").exists()
            and (sandbox_install / "uninstall-slotmend.ps1").exists()
        )

        uninst = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(sandbox_install / "uninstall-slotmend.ps1"),
                "-InstallDir",
                str(sandbox_install),
                "-DataDir",
                str(sandbox_data),
                "-SkipShortcuts",
                "-SkipRegistry",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        uninstalled_ok = (
            uninst.returncode == 0
            and not sandbox_install.exists()
            and sentinel.exists()  # User data preserved by default!
        )
        smoke_checks["sandbox_install_script"] = installed_ok
        smoke_checks["sandbox_uninstall_preserves_data"] = uninstalled_ok

    return {
        "bundle_dir_mb": dir_mb,
        "zip_mb": zip_mb,
        "file_count": len(files),
        "cold_start_ms_runs": cold_starts,
        "cold_start_ms_min": min(cold_starts),
        "cold_start_ms_median": round(statistics.median(cold_starts), 1),
        "cold_start_ms_max": max(cold_starts),
        "smoke_checks": smoke_checks,
        "all_passed": all(smoke_checks.values()),
    }


if __name__ == "__main__":
    report = run_packaging_smoke()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["all_passed"]:
        raise SystemExit(1)
