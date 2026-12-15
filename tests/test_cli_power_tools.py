"""End-to-end tests for offline SlotMend power-user CLI commands (import, list, search, stats, analyze, export, backup, doctor)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from slotmend.cli import main as cli_main
from slotmend.demo_data import load_demo_ics_bytes


def test_cli_full_offline_workflow_and_safety_gates(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = tmp_path / "cli_test.db"
    ics_file = tmp_path / "sample.ics"
    ics_file.write_bytes(load_demo_ics_bytes())

    # 1. doctor --json (cold, healthy, zero network)
    rc = cli_main(["doctor", "--db-path", str(db), "--json"])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["db_healthy"] is True
    assert doc["local_only"] is True
    assert doc["telemetry"] is False
    assert doc["schema_version"] == doc["expected_schema_version"]

    # 2. import .ics with custom source_calendar
    rc = cli_main(
        ["import", str(ics_file), "--source-calendar", "work", "--db-path", str(db), "--json"]
    )
    assert rc == 0
    imp = json.loads(capsys.readouterr().out)
    assert imp["imported_count"] == 5

    # 3. list & accent-insensitive search
    rc = cli_main(["list", "--source-calendar", "work", "--db-path", str(db), "--json"])
    assert rc == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 5

    rc = cli_main(["search", "an toi", "--db-path", str(db), "--json"])
    assert rc == 0
    found = json.loads(capsys.readouterr().out)
    assert len(found) == 1 and "Ăn tối" in found[0]["summary"]

    # 4. stats --json
    rc = cli_main(["stats", "--db-path", str(db), "--json"])
    assert rc == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["total_events"] == 5 and stats["calendars_count"]["work"] == 5

    # 5. analyze --apply WITHOUT --yes MUST be blocked (exit code 2)
    rc = cli_main(
        [
            "analyze",
            "--text",
            "Minh: Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán CLI Xanh nhé.",
            "--ref-date",
            "2026-12-15",
            "--apply",
            "--db-path",
            str(db),
        ]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "--yes" in err

    # 6. analyze --batch --apply --yes applies 2 events cleanly from 1 chat!
    rc = cli_main(
        [
            "analyze",
            "--text",
            (
                "Minh: Họp rà soát giao diện dời sang 15h30 nhé. "
                "Còn buổi Ăn tối nhóm sản phẩm giữ 19h đổi sang Quán CLI Xanh nha."
            ),
            "--ref-date",
            "2026-12-15",
            "--batch",
            "--apply",
            "--yes",
            "--db-path",
            str(db),
            "--json",
        ]
    )
    assert rc == 0
    an_res = json.loads(capsys.readouterr().out)
    assert len(an_res["proposals"]) == 2
    assert len(an_res["applied"]) == 2
    assert all(a["status"] == "APPLIED" for a in an_res["applied"])

    # 7. export .csv & .ics with duplicate warning
    out_ics = tmp_path / "copy.ics"
    rc = cli_main(["export", str(out_ics), "--format", "ics", "--db-path", str(db), "--json"])
    assert rc == 0
    exp_ics = json.loads(capsys.readouterr().out)
    assert exp_ics["event_count"] == 5 and out_ics.exists() and exp_ics["warning"]

    out_csv = tmp_path / "copy.csv"
    rc = cli_main(["export", str(out_csv), "--format", "csv", "--db-path", str(db), "--json"])
    assert rc == 0
    assert out_csv.read_bytes().startswith(b"\xef\xbb\xbf")
    capsys.readouterr()

    # 8. Encrypted backup export & restore via env var (zero passphrase in stdout/stderr)
    bak = tmp_path / "cli_backup.smbak"
    secret = "CliSecretPass!2026"
    monkeypatch.setenv("SLOTMEND_BACKUP_PASSPHRASE", secret)

    rc = cli_main(["backup", "export", str(bak), "--db-path", str(db), "--json"])
    assert rc == 0
    bk_out = capsys.readouterr()
    assert secret not in bk_out.out and secret not in bk_out.err
    assert bak.exists()

    db2 = tmp_path / "restored.db"
    rc = cli_main(["backup", "restore", str(bak), "--db-path", str(db2), "--json"])
    assert rc == 0
    rst_out = json.loads(capsys.readouterr().out)
    assert rst_out["events_restored"] == 5


def test_cli_doctor_does_not_load_fastapi_or_uvicorn(tmp_path: Path) -> None:
    """Offline CLI commands must stay fast by deferring FastAPI/Uvicorn imports."""
    db = tmp_path / "fast_cli.db"
    code = (
        "import sys; from slotmend.cli import main; "
        f"assert main(['doctor', '--db-path', {str(db)!r}, '--json']) == 0; "
        "assert 'fastapi' not in sys.modules, 'fastapi eagerly loaded'; "
        "assert 'uvicorn' not in sys.modules, 'uvicorn eagerly loaded'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
