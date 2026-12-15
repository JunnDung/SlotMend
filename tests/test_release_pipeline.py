"""Release readiness, version alignment, CHANGELOG, and SHA-256 checksum verification tests."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

from slotmend import __version__

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_version_alignment_and_release_docs() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__
    assert (REPO_ROOT / "LICENSE").is_file()
    assert (REPO_ROOT / "docs" / "LICENSES.md").is_file()
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"[{__version__}]" in changelog
    assert "[1.0.0]" in changelog


def test_release_checksum_generation_and_tamper_detection(tmp_path: Path) -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        from prepare_release import prepare_release, verify_release_checksums  # type: ignore[import-not-found]
    finally:
        sys.path.pop(0)

    out_dir = tmp_path / "rel"
    manifest = prepare_release(REPO_ROOT, out_dir, windows_zip=None, build_python_dists=True)
    assert manifest["version"] == __version__
    assert manifest["checksums_verified"] is True
    assert all(manifest["checks"].values()), manifest["checks"]
    assert len(manifest["artifacts"]) == 2  # wheel + sdist

    ok, errs = verify_release_checksums(out_dir)
    assert ok is True and errs == []

    # Simulate 1-byte tampering of the built wheel -> MUST fail verification!
    wheel = next(out_dir.glob("*.whl"))
    raw = bytearray(wheel.read_bytes())
    raw[-1] ^= 0xFF
    wheel.write_bytes(bytes(raw))

    ok_tamper, errs_tamper = verify_release_checksums(out_dir)
    assert ok_tamper is False
    assert any("Checksum mismatch" in e for e in errs_tamper)


def test_prepare_release_powershell_syntax() -> None:
    ps1 = REPO_ROOT / "scripts" / "prepare-release.ps1"
    assert ps1.is_file()
    if sys.platform == "win32":
        ps_cmd = (
            "$errs = $null; "
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ps1}', [ref]$null, [ref]$errs); "
            "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"PowerShell syntax error: {res.stderr}"
