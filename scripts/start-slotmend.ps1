# SlotMend One-Click Windows Launcher (localhost only, zero telemetry)
param(
    [int]$Port = 8000,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$SlotMendExe = Join-Path $RepoRoot ".venv\Scripts\slotmend.exe"

if (-not (Test-Path $VenvPy)) {
    Write-Host "[SlotMend] Creating local virtual environment in .venv..." -ForegroundColor Cyan
    python -m venv .venv
}

if (-not (Test-Path $SlotMendExe)) {
    Write-Host "[SlotMend] Installing SlotMend into .venv..." -ForegroundColor Cyan
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install -e .
}

$Url = "http://127.0.0.1:$Port"
Write-Host "[SlotMend] Starting local server at $Url (100% local, zero telemetry)..." -ForegroundColor Green

if (-not $NoBrowser) {
    Start-Job -ScriptBlock {
        param($TargetUrl)
        Start-Sleep -Seconds 2
        Start-Process $TargetUrl
    } -ArgumentList $Url | Out-Null
}

& $SlotMendExe serve --host 127.0.0.1 --port $Port
