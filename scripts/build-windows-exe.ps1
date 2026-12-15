# Build a standalone 1-file Windows executable (slotmend.exe) using PyInstaller.
# Outputs heavy build/dist artifacts to D:\temp\slotmend-exe by default to keep C: clean.
param(
    [string]$OutDir = "D:\temp\slotmend-exe",
    [string]$WorkDir = "D:\temp\slotmend-pyi-build"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$PyInstaller = Join-Path $RepoRoot ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $PyInstaller)) {
    Write-Host "[SlotMend] Installing packaging extra (pyinstaller)..." -ForegroundColor Cyan
    & (Join-Path $RepoRoot ".venv\Scripts\python.exe") -m pip install -e ".[packaging]"
}

Write-Host "[SlotMend] Building standalone slotmend.exe -> $OutDir ..." -ForegroundColor Cyan
& $PyInstaller --noconfirm --clean --distpath $OutDir --workpath $WorkDir packaging\slotmend.spec

$ExePath = Join-Path $OutDir "slotmend.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected output binary not found at $ExePath"
}
$SizeMB = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
Write-Host "[SlotMend] Built $ExePath ($SizeMB MB)" -ForegroundColor Green
