"""CLI entrypoint for SlotMend (localhost web server + offline local power-user commands).

Privacy & safety invariants:
- Offline CLI commands (`import`, `list`, `search`, `stats`, `analyze`, `export`, `backup`, `doctor`)
  run 100% locally with zero network calls and zero telemetry.
- `analyze` is read-only by default; applying changes requires BOTH `--apply` AND `--yes`.
- `backup` reads passphrases ONLY from `SLOTMEND_BACKUP_PASSPHRASE` env var or interactive prompt
  (never as a CLI argument) and never prints passphrases.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import threading
import time
import webbrowser
from contextlib import suppress
from pathlib import Path
from typing import Any

from slotmend import __version__


def _resolve_db_path(explicit_db_path: str | None) -> Path:
    if explicit_db_path:
        return Path(explicit_db_path)
    env_path = os.environ.get("SLOTMEND_DB_PATH")
    if env_path:
        return Path(env_path)
    if getattr(sys, "frozen", False):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "SlotMendData" / "slotmend.db"
    return Path("data") / "slotmend.db"


def _open_browser_delayed(url: str) -> None:
    time.sleep(1.2)
    webbrowser.open(url)


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from slotmend.api.app import create_app

    host = str(getattr(args, "host", "127.0.0.1"))
    port = int(getattr(args, "port", 8000))
    db_path = getattr(args, "db_path", None)
    open_browser = bool(getattr(args, "open_browser", False))
    enable_reminders = bool(getattr(args, "enable_reminders", False))
    reminder_interval = float(getattr(args, "reminder_interval", 30.0))
    if db_path:
        os.environ["SLOTMEND_DB_PATH"] = str(db_path)
    if open_browser:
        threading.Thread(
            target=_open_browser_delayed,
            args=(f"http://{host}:{port}",),
            daemon=True,
        ).start()
    app_instance = create_app(
        db_path=db_path,
        enable_reminders=enable_reminders,
        reminder_interval_seconds=reminder_interval,
    )
    uvicorn.run(
        app_instance,
        host=host,
        port=port,
        log_level="warning",
        http="h11",
        ws="none",
    )
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.formats import parse_calendar_file_bytes
    from slotmend.calendar_core.store import CalendarStore

    src = Path(args.file)
    if not src.exists() or not src.is_file():
        print(f"Lỗi: Không tìm thấy tệp lịch '{src}'.", file=sys.stderr)
        return 2

    raw = src.read_bytes()
    events, issues = parse_calendar_file_bytes(
        raw,
        filename=src.name,
        default_timezone=args.default_timezone,
    )
    cal_tag = (args.source_calendar or "default").strip() or "default"
    if cal_tag != "default":
        events = [ev.model_copy(update={"source_calendar": cal_tag}) for ev in events]

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        res = store.import_events(events, issues)
    finally:
        store.close()

    if args.json:
        _print_json(res.model_dump())
    else:
        print(
            f"Đã nhập từ {src.name} (nguồn={cal_tag}): "
            f"mới={res.imported_count}, cập nhật={res.updated_count}, "
            f"giữ nguyên={res.unchanged_count}, chưa hỗ trợ={res.unsupported_count}, "
            f"lỗi định dạng={res.malformed_count}."
        )
        if res.import_conflicts:
            print(f"Cảnh báo: phát hiện {len(res.import_conflicts)} cặp xung đột lịch sau khi nhập.")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.analytics import filter_events
    from slotmend.calendar_core.store import CalendarStore

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        all_events = store.list_events()
    finally:
        store.close()

    matched = filter_events(
        all_events,
        status=args.status,
        source_calendar=args.source_calendar,
    )
    if args.json:
        _print_json([ev.model_dump() for ev in matched])
    else:
        if not matched:
            print("Chưa có cuộc hẹn nào khớp điều kiện.")
        for ev in matched:
            loc = f" @ {ev.location}" if ev.location else ""
            cal = f" [{ev.source_calendar}]" if ev.source_calendar != "default" else ""
            print(f"- {ev.start_at} | {ev.summary}{loc}{cal} ({ev.status.value})")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.analytics import detect_calendar_conflicts, filter_events
    from slotmend.calendar_core.store import CalendarStore

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        all_events = store.list_events()
    finally:
        store.close()

    matched = filter_events(
        all_events,
        q=args.query,
        source_calendar=args.source_calendar,
    )
    if args.conflicts_only:
        conflict_ids: set[str] = set()
        for pair in detect_calendar_conflicts(all_events):
            conflict_ids.add(pair.event_a_id)
            conflict_ids.add(pair.event_b_id)
        matched = [ev for ev in matched if ev.id in conflict_ids]
    if args.json:
        _print_json([ev.model_dump() for ev in matched])
    else:
        print(f"Tìm thấy {len(matched)} cuộc hẹn:")
        for ev in matched:
            loc = f" @ {ev.location}" if ev.location else ""
            print(f"- {ev.start_at} | {ev.summary}{loc}")
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.analytics import compute_calendar_stats
    from slotmend.calendar_core.store import CalendarStore

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        stats = compute_calendar_stats(store.list_events(), store.list_revisions())
    finally:
        store.close()

    if args.json:
        _print_json(stats.model_dump())
    else:
        print(
            f"Tổng sự kiện: {stats.total_events} (hoạt động: {stats.active_events}, "
            f"đã hủy: {stats.cancelled_events}, lặp: {stats.recurring_events})"
        )
        print(
            f"Xung đột: {stats.conflict_count} "
            f"(liên lịch: {stats.cross_calendar_conflict_count}) | "
            f"Tổng giờ lịch: {stats.total_scheduled_hours}h"
        )
    return 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.store import CalendarStore
    from slotmend.contracts import AnalyzeChatRequest, ApplyStatus, ProposalOutcome
    from slotmend.detection.multi_event import analyze_multi_event_chat
    from slotmend.detection.pipeline import analyze_chat_against_calendar

    if args.apply and not args.yes:
        print(
            "An toàn: `--apply` bị chặn khi chưa có cờ xác nhận tường minh `--yes`. "
            "Hãy chạy xem trước trước, sau đó dùng `--apply --yes` nếu đã duyệt.",
            file=sys.stderr,
        )
        return 2

    chat_text = ""
    if args.text:
        chat_text = str(args.text)
    elif args.file:
        chat_path = Path(args.file)
        if not chat_path.exists() or not chat_path.is_file():
            print(f"Lỗi: Không tìm thấy tệp chat '{chat_path}'.", file=sys.stderr)
            return 2
        chat_text = chat_path.read_text(encoding="utf-8")
    else:
        print("Lỗi: Cần truyền `--text` hoặc `--file`.", file=sys.stderr)
        return 2

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        events = store.list_events()
        req = AnalyzeChatRequest(
            chat_text=chat_text,
            reference_date=args.ref_date,
            timezone=args.timezone,
            engine_mode="rules",
        )
        if args.batch:
            batch_res = analyze_multi_event_chat(req, events)
            proposals = batch_res.proposals
        else:
            proposals = [analyze_chat_against_calendar(req, events)]

        applied_results: list[dict[str, Any]] = []
        for prop in proposals:
            store.save_proposal(prop)
            if args.apply and args.yes and prop.outcome in (
                ProposalOutcome.PROPOSE_UPDATE,
                ProposalOutcome.PROPOSE_CANCEL,
            ):
                ap = store.apply_proposal(prop.proposal_id)
                applied_results.append(ap.model_dump())
    finally:
        store.close()

    if args.json:
        payload: dict[str, Any] = {
            "proposals": [p.model_dump() for p in proposals],
            "applied": applied_results,
        }
        _print_json(payload)
    else:
        for idx, prop in enumerate(proposals, start=1):
            print(f"[{idx}] {prop.outcome.value} -> {prop.target_summary or '(Chưa xác định)'}")
            for fc in prop.field_changes:
                if fc.kind.value == "CHANGE":
                    print(f"    ĐỔI {fc.field}: {fc.display_before} -> {fc.display_after}")
            if prop.clarification_question:
                print(f"    CẦN HỎI: {prop.clarification_question}")
            if prop.conflicts:
                print(f"    XUNG ĐỘT: {len(prop.conflicts)} lịch khác")
                if prop.suggested_reply_vi:
                    print(f"    GỢI Ý TRẢ LỜI: {prop.suggested_reply_vi}")
        if applied_results:
            ok_n = sum(1 for a in applied_results if a.get("status") == ApplyStatus.APPLIED.value)
            print(f"Đã lưu nguyên tử {ok_n}/{len(applied_results)} đề xuất.")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.formats import export_calendar_copy_by_format
    from slotmend.calendar_core.store import CalendarStore

    out_path = Path(args.output)
    fmt = (args.format or out_path.suffix.lstrip(".") or "ics").lower()
    if fmt not in ("ics", "csv", "json"):
        print(f"Lỗi: Định dạng xuất không được hỗ trợ: {fmt} (hỗ trợ: ics, csv, json).", file=sys.stderr)
        return 2

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        events = store.list_events()
    finally:
        store.close()

    exported = export_calendar_copy_by_format(events, fmt)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(exported.content.encode("utf-8"))

    if args.json:
        _print_json(
            {
                "output": str(out_path),
                "format": exported.format,
                "event_count": exported.item_count,
                "warning": exported.warning,
            }
        )
    else:
        print(f"Đã xuất {exported.item_count} sự kiện ra {out_path} ({exported.format}).")
        if exported.warning:
            print(f"Lưu ý: {exported.warning}")
    return 0


def _cmd_backup(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.backup import (
        BackupError,
        decrypt_backup_payload,
        encrypt_backup_payload,
    )
    from slotmend.calendar_core.store import CalendarStore

    passphrase = os.environ.get("SLOTMEND_BACKUP_PASSPHRASE")
    if not passphrase:
        if not sys.stdin.isatty():
            print(
                "Lỗi: Cần đặt biến môi trường SLOTMEND_BACKUP_PASSPHRASE khi chạy không tương tác.",
                file=sys.stderr,
            )
            return 2
        passphrase = getpass.getpass("Nhập mật khẩu sao lưu (.smbak, tối thiểu 8 ký tự): ")

    target = Path(args.file)
    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        if args.backup_action == "export":
            snap = store.export_state_snapshot()
            blob = encrypt_backup_payload(snap, passphrase)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(blob)
            out: dict[str, Any] = {
                "action": "export",
                "file": str(target),
                "bytes": len(blob),
                "events": len(snap.get("events", [])),
            }
        else:
            if not target.exists() or not target.is_file():
                print(f"Lỗi: Không tìm thấy tệp sao lưu '{target}'.", file=sys.stderr)
                return 2
            state_data = decrypt_backup_payload(target.read_bytes(), passphrase)
            counts = store.restore_state_snapshot(state_data)
            out = {"action": "restore", "file": str(target), **counts}
    except BackupError as exc:
        print(f"Lỗi sao lưu/khôi phục: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close()

    if args.json:
        _print_json(out)
    else:
        print(f"Sao lưu/khôi phục ({out['action']}) thành công: {out}")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.analytics import compute_calendar_stats
    from slotmend.calendar_core.durability import CURRENT_SCHEMA_VERSION
    from slotmend.calendar_core.store import CalendarStore
    from slotmend.ocr.vision_ocr import is_tesseract_available, is_winrt_ocr_available

    db_path = _resolve_db_path(args.db_path)
    store = CalendarStore(db_path)
    try:
        integrity = store.check_integrity()
        stats = compute_calendar_stats(store.list_events(), store.list_revisions())
    finally:
        store.close()

    ocr_engines = {
        "tesseract": is_tesseract_available(),
        "windows_winrt": is_winrt_ocr_available(),
    }
    report: dict[str, Any] = {
        "version": __version__,
        "local_only": True,
        "telemetry": False,
        "db_exists": db_path.exists(),
        "db_healthy": integrity.healthy,
        "schema_version": integrity.schema_version,
        "expected_schema_version": CURRENT_SCHEMA_VERSION,
        "events_count": stats.total_events,
        "active_events": stats.active_events,
        "conflict_count": stats.conflict_count,
        "ocr_offline_engines": ocr_engines,
    }
    if args.json:
        _print_json(report)
    else:
        status_label = "KHỎE MẠNH" if integrity.healthy else "PHÁT HIỆN LỖI"
        print(f"SlotMend v{__version__} Doctor — DB: {status_label} (schema v{integrity.schema_version})")
        print(
            f"Sự kiện: {stats.total_events} (hoạt động: {stats.active_events}, "
            f"xung đột: {stats.conflict_count}) | Telemetry: TẮT"
        )
        print(
            f"OCR offline: Tesseract={ocr_engines['tesseract']}, "
            f"Windows WinRT={ocr_engines['windows_winrt']}"
        )
    return 0 if integrity.healthy else 1


def _cmd_export_itip(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.itip import build_itip_message
    from slotmend.calendar_core.store import CalendarStore

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        ev = None
        if args.event_id:
            ev = store.get_event(args.event_id)
        elif args.uid:
            ev = next((e for e in store.list_events() if e.uid == args.uid), None)
    finally:
        store.close()

    if ev is None:
        print("Lỗi: Không tìm thấy cuộc hẹn cần xuất iTIP (truyền --event-id hoặc --uid).", file=sys.stderr)
        return 2

    try:
        res = build_itip_message(
            ev,
            method=args.method,
            organizer_email=args.organizer,
            attendee_emails=list(args.attendee or []),
            comment=args.comment,
        )
    except ValueError as exc:
        print(f"Lỗi xuất iTIP: {exc}", file=sys.stderr)
        return 2

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(res.ics_content.encode("utf-8"))

    if args.json:
        _print_json(res.model_dump())
    elif args.output:
        print(f"Đã xuất RFC 5546 iTIP ({res.method}, SEQUENCE={res.sequence}) tới {args.output}")
    else:
        print(res.ics_content)
    return 0


def _cmd_inspect_itip(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.itip import inspect_itip_to_proposal
    from slotmend.calendar_core.store import CalendarStore
    from slotmend.contracts import FieldKind, ProposalOutcome

    if args.apply and not args.yes:
        print("Bị chặn vì an toàn: dùng --apply bắt buộc phải kèm --yes.", file=sys.stderr)
        return 2

    src = Path(args.file)
    if not src.exists() or not src.is_file():
        print(f"Lỗi: Không tìm thấy tệp iTIP '{src}'.", file=sys.stderr)
        return 2

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        prop = inspect_itip_to_proposal(
            src.read_bytes(),
            store.list_events(),
            default_timezone=args.default_timezone,
        )
        store.save_proposal(prop)
        applied_res = None
        if args.apply and args.yes and prop.outcome in (
            ProposalOutcome.PROPOSE_UPDATE,
            ProposalOutcome.PROPOSE_CANCEL,
        ):
            applied_res = store.apply_proposal(prop.proposal_id)
    finally:
        store.close()

    if args.json:
        payload: dict[str, Any] = {"proposal": prop.model_dump()}
        if applied_res is not None:
            payload["applied"] = applied_res.model_dump()
        _print_json(payload)
        return 0

    print(f"Kết quả kiểm tra iTIP: {prop.outcome.value} | mục tiêu: {prop.target_summary or '—'}")
    for fc in prop.field_changes:
        if fc.kind == FieldKind.CHANGE:
            print(f"  [ĐỔI] {fc.field}: {fc.before!r} -> {fc.after!r}")
    if prop.clarification_question:
        print(f"  [CẦN HỎI] {prop.clarification_question}")
    if applied_res is not None:
        print(f"  [ĐÃ ÁP DỤNG] {applied_res.status.value}: {applied_res.message}")
    return 0


def _cmd_reminders(args: argparse.Namespace) -> int:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from slotmend.calendar_core.store import CalendarStore
    from slotmend.reminders.scheduler import compute_upcoming_reminders

    now = (
        datetime.fromisoformat(args.now_iso)
        if args.now_iso
        else datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    )
    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        if args.snooze:
            mins = max(5, min(int(args.minutes), 240))
            until_iso = (now + timedelta(minutes=mins)).isoformat()
            store.snooze_reminder(args.snooze, until_iso)
            res = {"action": "SNOOZED", "reminder_key": args.snooze, "snoozed_until": until_iso}
            if args.json:
                _print_json(res)
            else:
                print(f"Đã hoãn nhắc việc thêm {mins} phút tới {until_iso}")
            return 0

        if args.dismiss:
            store.dismiss_reminder(args.dismiss)
            res = {"action": "DISMISSED", "reminder_key": args.dismiss}
            if args.json:
                _print_json(res)
            else:
                print(f"Đã đánh dấu xong nhắc việc: {args.dismiss}")
            return 0

        rems = compute_upcoming_reminders(
            store.list_events(),
            now,
            window_minutes=max(0, min(int(args.within_minutes), 43200)),
            lookback_minutes=5,
            fired_keys=store.get_fired_reminder_keys(),
            reminder_actions=store.get_reminder_actions(),
        )
    finally:
        store.close()

    if args.json:
        _print_json([r.model_dump() for r in rems])
        return 0
    if not rems:
        print("Không có nhắc việc nào trong khoảng thời gian đã chọn.")
        return 0
    for r in rems:
        tag = f"[{r.kind} -{r.offset_minutes}p]" + (" [ĐÃ HOÃN]" if r.snoozed_until else "")
        print(f"{r.fire_at}  {tag}  {r.summary}  (key={r.reminder_key})")
    return 0


def _cmd_sync_audit(args: argparse.Namespace) -> int:
    from slotmend.calendar_core.store import CalendarStore

    store = CalendarStore(_resolve_db_path(args.db_path))
    try:
        recs = store.list_remote_push_audit(
            limit=int(args.limit),
            provider=args.provider,
            batch_id=args.batch_id,
        )
    finally:
        store.close()

    if args.json:
        _print_json([r.model_dump() for r in recs])
        return 0
    if not recs:
        print("Chưa có lịch sử đẩy hoặc hoàn tác lịch ngoài nào.")
        return 0
    for r in recs:
        rb = "ĐÃ HOÀN TÁC" if r.rolled_back else r.status
        batch_tag = f" batch={r.batch_id[:8]}" if r.batch_id else ""
        print(
            f"{r.created_at}  [{r.provider}]  {rb}{batch_tag}  push={r.push_id[:8]}  "
            f"etag={r.before_etag} -> {r.after_etag}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slotmend",
        description="SlotMend — Plans change. Your calendar should keep up.",
    )
    sub = parser.add_subparsers(dest="command")

    # 1. serve
    serve_cmd = sub.add_parser("serve", help="Chạy ứng dụng web cục bộ trên 127.0.0.1")
    serve_cmd.add_argument("--host", default="127.0.0.1", help="Bind host (mặc định: 127.0.0.1)")
    serve_cmd.add_argument("--port", type=int, default=8000, help="Bind port (mặc định: 8000)")
    serve_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    serve_cmd.add_argument("--open-browser", action="store_true", help="Tự mở trình duyệt cục bộ")
    serve_cmd.add_argument("--enable-reminders", action="store_true", help="Bật bộ nhắc việc nền cục bộ")
    serve_cmd.add_argument("--reminder-interval", type=float, default=30.0, help="Chu kỳ kiểm tra nhắc (giây)")

    # 2. import
    imp_cmd = sub.add_parser("import", help="Nhập tệp lịch .ics / .csv / .json vào SQLite cục bộ")
    imp_cmd.add_argument("file", help="Đường dẫn tệp lịch (.ics, .csv, .json)")
    imp_cmd.add_argument("--source-calendar", default="default", help="Nhãn nguồn lịch (ví dụ: work, personal)")
    imp_cmd.add_argument("--default-timezone", default="Asia/Ho_Chi_Minh", help="Múi giờ mặc định")
    imp_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    imp_cmd.add_argument("--json", action="store_true", help="Xuất kết quả dạng JSON")

    # 3. list
    ls_cmd = sub.add_parser("list", help="Liệt kê các cuộc hẹn trong bản lịch cục bộ")
    ls_cmd.add_argument("--status", choices=["CONFIRMED", "CANCELLED"], default=None, help="Lọc theo trạng thái")
    ls_cmd.add_argument("--source-calendar", default=None, help="Lọc theo nhãn nguồn lịch")
    ls_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    ls_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 4. search
    sr_cmd = sub.add_parser("search", help="Tìm kiếm cuộc hẹn hỗ trợ tiếng Việt không dấu")
    sr_cmd.add_argument("query", nargs="?", default="", help="Từ khóa tìm kiếm")
    sr_cmd.add_argument("--source-calendar", default=None, help="Lọc theo nguồn lịch")
    sr_cmd.add_argument("--conflicts-only", action="store_true", help="Chỉ hiện sự kiện có xung đột")
    sr_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    sr_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 5. stats
    st_cmd = sub.add_parser("stats", help="Xem thống kê lịch cục bộ & xung đột")
    st_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    st_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 6. analyze
    an_cmd = sub.add_parser("analyze", help="Phân tích đoạn chat tiếng Việt (chỉ đọc mặc định)")
    an_cmd.add_argument("--text", default=None, help="Nội dung đoạn chat tiếng Việt")
    an_cmd.add_argument("--file", default=None, help="Tệp văn bản chứa đoạn chat")
    an_cmd.add_argument("--ref-date", default=None, help="Ngày mốc YYYY-MM-DD")
    an_cmd.add_argument("--timezone", default="Asia/Ho_Chi_Minh", help="Múi giờ mốc IANA")
    an_cmd.add_argument("--batch", action="store_true", help="Tách nhiều cuộc hẹn trong cùng đoạn chat")
    an_cmd.add_argument("--apply", action="store_true", help="Áp dụng thay đổi (bắt buộc kèm --yes)")
    an_cmd.add_argument("--yes", action="store_true", help="Xác nhận tường minh khi dùng --apply")
    an_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    an_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 7. export
    ex_cmd = sub.add_parser("export", help="Xuất bản sao lịch ra .ics / .csv / .json")
    ex_cmd.add_argument("output", help="Đường dẫn tệp xuất")
    ex_cmd.add_argument("--format", choices=["ics", "csv", "json"], default=None, help="Định dạng xuất")
    ex_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    ex_cmd.add_argument("--json", action="store_true", help="Xuất thông tin dạng JSON")

    # 8. backup
    bk_cmd = sub.add_parser("backup", help="Sao lưu / khôi phục mã hóa AES-256-GCM (.smbak)")
    bk_cmd.add_argument("backup_action", choices=["export", "restore"], help="export hoặc restore")
    bk_cmd.add_argument("file", help="Đường dẫn tệp .smbak")
    bk_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    bk_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 9. doctor
    doc_cmd = sub.add_parser("doctor", help="Kiểm tra sức khỏe SQLite, schema và OCR ngoại tuyến")
    doc_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    doc_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 10. export-itip
    eitip_cmd = sub.add_parser("export-itip", help="Xuất gói cập nhật chuẩn RFC 5546 iTIP (.ics)")
    eitip_cmd.add_argument("--event-id", default=None, help="ID cuộc hẹn nội bộ")
    eitip_cmd.add_argument("--uid", default=None, help="UID chuẩn iCalendar của cuộc hẹn")
    eitip_cmd.add_argument(
        "--method",
        choices=["AUTO", "REQUEST", "CANCEL", "PUBLISH"],
        default="AUTO",
        help="Phương thức iTIP (mặc định: AUTO)",
    )
    eitip_cmd.add_argument("--organizer", default=None, help="Email ORGANIZER (tùy chọn)")
    eitip_cmd.add_argument("--attendee", action="append", default=[], help="Email ATTENDEE (có thể lặp)")
    eitip_cmd.add_argument("--comment", default=None, help="Ghi chú COMMENT kèm gói iTIP")
    eitip_cmd.add_argument("--output", default=None, help="Đường dẫn lưu tệp .ics đầu ra")
    eitip_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    eitip_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 11. inspect-itip
    iitip_cmd = sub.add_parser("inspect-itip", help="Kiểm tra gói iTIP (.ics) gửi tới & xem diff trước khi duyệt")
    iitip_cmd.add_argument("file", help="Đường dẫn tệp iTIP .ics gửi tới")
    iitip_cmd.add_argument("--default-timezone", default="Asia/Ho_Chi_Minh", help="Múi giờ mặc định")
    iitip_cmd.add_argument("--apply", action="store_true", help="Áp dụng thay đổi (bắt buộc kèm --yes)")
    iitip_cmd.add_argument("--yes", action="store_true", help="Xác nhận tường minh khi dùng --apply")
    iitip_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    iitip_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 12. reminders
    rem_cmd = sub.add_parser("reminders", help="Xem, tạm hoãn (--snooze) hoặc đánh dấu xong (--dismiss) nhắc việc cục bộ")
    rem_cmd.add_argument("--within-minutes", type=int, default=1440, help="Cửa sổ tìm nhắc sắp tới (phút)")
    rem_cmd.add_argument("--now-iso", default=None, help="Mốc thời gian hiện tại ISO-8601 (tùy chọn)")
    rem_cmd.add_argument("--snooze", default=None, help="reminder_key cần tạm hoãn")
    rem_cmd.add_argument("--minutes", type=int, default=15, help="Số phút hoãn (5–240, mặc định 15)")
    rem_cmd.add_argument("--dismiss", default=None, help="reminder_key cần đánh dấu xong")
    rem_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    rem_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    # 13. sync-audit
    aud_cmd = sub.add_parser("sync-audit", help="Xem nhật ký kiểm toán đẩy/hoàn tác lịch ngoài (chỉ đọc)")
    aud_cmd.add_argument("--provider", default=None, help="Lọc theo nguồn (caldav / google_calendar / microsoft_graph)")
    aud_cmd.add_argument("--batch-id", default=None, help="Lọc theo mã đợt batch_id")
    aud_cmd.add_argument("--limit", type=int, default=20, help="Số bản ghi tối đa (mặc định 20)")
    aud_cmd.add_argument("--db-path", default=None, help="Đường dẫn SQLite tùy chỉnh")
    aud_cmd.add_argument("--json", action="store_true", help="Xuất dạng JSON")

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            with suppress(Exception):
                reconf(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command
    if cmd is None or cmd == "serve":
        return _cmd_serve(args)
    if cmd == "import":
        return _cmd_import(args)
    if cmd == "list":
        return _cmd_list(args)
    if cmd == "search":
        return _cmd_search(args)
    if cmd == "stats":
        return _cmd_stats(args)
    if cmd == "analyze":
        return _cmd_analyze(args)
    if cmd == "export":
        return _cmd_export(args)
    if cmd == "backup":
        return _cmd_backup(args)
    if cmd == "doctor":
        return _cmd_doctor(args)
    if cmd == "export-itip":
        return _cmd_export_itip(args)
    if cmd == "inspect-itip":
        return _cmd_inspect_itip(args)
    if cmd == "reminders":
        return _cmd_reminders(args)
    if cmd == "sync-audit":
        return _cmd_sync_audit(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
