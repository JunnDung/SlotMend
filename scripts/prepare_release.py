"""Reproducible local release builder & SHA-256 checksum verifier for SlotMend.

Outputs:
- Built Python wheel (.whl) and sdist (.tar.gz)
- Optional Windows portable bundle (.zip) if present in --windows-zip
- Standard GNU `SHA256SUMS.txt`
- Structured `release-manifest.json` (version, git commit, artifact hashes, license & privacy checks)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from slotmend import __version__

PRIVACY_FORBIDDEN_RE = re.compile(
    r"(?:C:\\\\Users|D:\\\\Users|@gmail\.com|@outlook\.com|@yahoo\.com)"
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_release_checksums(release_dir: Path) -> tuple[bool, list[str]]:
    """Verify every artifact listed in SHA256SUMS.txt matches its actual SHA-256 digest."""
    sums_file = release_dir / "SHA256SUMS.txt"
    if not sums_file.exists():
        return False, ["Missing SHA256SUMS.txt"]

    errors: list[str] = []
    checked = 0
    for raw_line in sums_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            errors.append(f"Malformed checksum line: {line}")
            continue
        expected_hash, filename = parts[0].lower(), parts[1].lstrip("*").strip()
        target = release_dir / filename
        if not target.exists():
            errors.append(f"Missing artifact: {filename}")
            continue
        actual_hash = sha256_file(target)
        if actual_hash != expected_hash:
            errors.append(f"Checksum mismatch for {filename}: expected {expected_hash[:12]}..., got {actual_hash[:12]}...")
        checked += 1

    if checked == 0:
        errors.append("SHA256SUMS.txt contained 0 artifacts")
    return len(errors) == 0, errors


def check_release_docs_and_privacy(repo_root: Path) -> dict[str, bool]:
    required_files = ["LICENSE", "README.md", "CHANGELOG.md", "docs/LICENSES.md"]
    docs_ok = all((repo_root / rel).is_file() for rel in required_files)

    changelog_text = (repo_root / "CHANGELOG.md").read_text(encoding="utf-8") if (repo_root / "CHANGELOG.md").exists() else ""
    version_in_changelog = f"[{__version__}]" in changelog_text

    # Scan tracked source/docs/scripts for accidental PII/personal paths
    privacy_clean = True
    for folder in ("src", "tests", "benchmarks", "docs", "scripts", "packaging"):
        base = repo_root / folder
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.suffix.lower() in (".png", ".jpg", ".webp", ".pyc", ".db"):
                continue
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            if PRIVACY_FORBIDDEN_RE.search(content):
                privacy_clean = False
                break

    return {
        "required_docs_present": docs_ok,
        "version_in_changelog": version_in_changelog,
        "privacy_scan_clean": privacy_clean,
    }


def _git_head_short(repo_root: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def prepare_release(
    repo_root: Path,
    out_dir: Path,
    *,
    windows_zip: Path | None = None,
    build_python_dists: bool = True,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Remove previous artifacts in out_dir for deterministic manifest
    for old in out_dir.glob("*"):
        if old.is_file():
            old.unlink()

    if build_python_dists:
        proc = subprocess.run(
            [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(out_dir)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"python -m build failed: {proc.stderr or proc.stdout}")

    if windows_zip is not None and windows_zip.is_file():
        shutil.copy2(windows_zip, out_dir / windows_zip.name)

    artifacts = sorted(
        p for p in out_dir.iterdir()
        if p.is_file() and p.name not in ("SHA256SUMS.txt", "release-manifest.json")
    )
    if not artifacts:
        raise RuntimeError("No release artifacts found to checksum.")

    sum_lines: list[str] = []
    manifest_files: list[dict[str, Any]] = []
    for art in artifacts:
        digest = sha256_file(art)
        sum_lines.append(f"{digest}  {art.name}")
        manifest_files.append(
            {
                "filename": art.name,
                "size_bytes": art.stat().st_size,
                "size_mb": round(art.stat().st_size / (1024 * 1024), 2),
                "sha256": digest,
            }
        )

    (out_dir / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")

    checks = check_release_docs_and_privacy(repo_root)
    verified, verify_errors = verify_release_checksums(out_dir)

    manifest = {
        "project": "SlotMend",
        "version": __version__,
        "commit": _git_head_short(repo_root),
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "checks": checks,
        "checksums_verified": verified,
        "verify_errors": verify_errors,
        "artifacts": manifest_files,
    }
    (out_dir / "release-manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build & verify SlotMend release artifacts and SHA-256 checksums.")
    parser.add_argument("--out-dir", default="D:/temp/slotmend-release", help="Release output directory (default: D:/temp/slotmend-release)")
    parser.add_argument("--windows-zip", default="D:/temp/slotmend-exe/slotmend-windows-portable.zip", help="Optional Windows portable zip to include")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    win_zip = Path(args.windows_zip) if args.windows_zip else None
    manifest = prepare_release(repo_root, Path(args.out_dir), windows_zip=win_zip)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    if not manifest["checksums_verified"] or not all(manifest["checks"].values()):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
