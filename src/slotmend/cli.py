"""CLI entrypoint for SlotMend."""

from __future__ import annotations

import argparse
import os
import threading
import time
import webbrowser

import uvicorn

from slotmend.api.app import create_app


def _open_browser_delayed(url: str) -> None:
    time.sleep(1.2)
    webbrowser.open(url)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="slotmend",
        description="SlotMend — Plans change. Your calendar should keep up.",
    )
    sub = parser.add_subparsers(dest="command")

    serve_cmd = sub.add_parser("serve", help="Run local SlotMend web server on 127.0.0.1")
    serve_cmd.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    serve_cmd.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    serve_cmd.add_argument("--db-path", default=None, help="Override SQLite database path")
    serve_cmd.add_argument(
        "--open-browser",
        action="store_true",
        help="Automatically open http://127.0.0.1:<port> in default browser",
    )
    serve_cmd.add_argument(
        "--enable-reminders",
        action="store_true",
        help="Opt-in local background reminder worker (Windows Toast notifications, zero telemetry)",
    )
    serve_cmd.add_argument(
        "--reminder-interval",
        type=float,
        default=30.0,
        help="Background reminder poll interval in seconds (default: 30)",
    )

    args = parser.parse_args(argv)
    if args.command == "serve" or args.command is None:
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", 8000)
        db_path = getattr(args, "db_path", None)
        open_browser = bool(getattr(args, "open_browser", False))
        enable_reminders = bool(getattr(args, "enable_reminders", False))
        reminder_interval = float(getattr(args, "reminder_interval", 30.0))
        if db_path:
            os.environ["SLOTMEND_DB_PATH"] = db_path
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
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
