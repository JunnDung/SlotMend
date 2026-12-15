# Build & verify SlotMend release artifacts (wheel, sdist, optional Windows portable zip) + SHA256SUMS.txt
param(
    [string]$OutDir = "D:\temp\slotmend-release",
    [switch]$RebuildWindowsPortable
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$WinZip = "D:\temp\slotmend-exe\slotmend-windows-portable.zip"

if ($RebuildWindowsPortable -or -not (Test-Path $WinZip)) {
    Write-Host "[SlotMend] Building Windows portable onedir zip first..." -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot "build-windows-exe.ps1") -Mode onedir
}

Write-Host "[SlotMend] Generating release artifacts & SHA256SUMS.txt -> $OutDir ..." -ForegroundColor Cyan
& $VenvPy (Join-Path $PSScriptRoot "prepare_release.py") --out-dir $OutDir --windows-zip $WinZip
Write-Host "[SlotMend] Release bundle verified at $OutDir" -ForegroundColor Green
