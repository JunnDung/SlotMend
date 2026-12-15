"""Cross-platform tests for opt-in reminder worker lifecycle & Windows packaging scripts/specs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from slotmend.api.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_app_lifespan_opt_in_reminder_worker_starts_and_stops_cleanly(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "worker.db",
        enable_reminders=True,
        reminder_interval_seconds=60.0,
    )
    with TestClient(app) as client:
        assert app.state.reminder_worker is not None
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["local_only"] is True
    # After lifespan exit, worker thread must be stopped cleanly
    assert app.state.reminder_worker._thread is None


def test_pyinstaller_specs_include_assets_and_exclude_dev_tools() -> None:
    for spec_name in ("slotmend.spec", "slotmend_onedir.spec"):
        text = (REPO_ROOT / "packaging" / spec_name).read_text(encoding="utf-8")
        assert "slotmend/web" in text
        assert "demo_calendar.ics" in text
        assert "tzdata" in text
        for dev_pkg in ("playwright", "pytest", "mypy", "ruff"):
            assert f'"{dev_pkg}"' in text


def test_windows_install_and_uninstall_scripts_syntax_and_safety_guards() -> None:
    install_ps1 = REPO_ROOT / "scripts" / "install-windows-portable.ps1"
    uninstall_ps1 = REPO_ROOT / "scripts" / "uninstall-windows-portable.ps1"
    install_text = install_ps1.read_text(encoding="utf-8")
    uninstall_text = uninstall_ps1.read_text(encoding="utf-8")

    # Safety invariants: opt-in AutoStart, user-level HKCU only (no HKLM), preserves user data by default
    assert "[switch]$AutoStart" in install_text
    assert "HKCU:\\" in install_text
    assert "HKLM:\\" not in install_text
    assert "[switch]$DeleteUserData" in uninstall_text
    assert "User calendar data preserved" in uninstall_text

    # On Windows, parse both PowerShell scripts with the real PowerShell AST parser!
    if sys.platform == "win32":
        for script_path in (install_ps1, uninstall_ps1):
            ps_cmd = (
                "$errs = $null; "
                f"[void][System.Management.Automation.Language.Parser]::ParseFile('{script_path}', [ref]$null, [ref]$errs); "
                "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Error $_.Message }; exit 1 }"
            )
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            assert res.returncode == 0, f"PowerShell syntax error in {script_path.name}: {res.stderr}"
