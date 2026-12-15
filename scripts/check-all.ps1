# Run full SlotMend quality gate locally on Windows
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$VenvBin = Join-Path $RepoRoot ".venv\Scripts"

Write-Host "== 1. Ruff lint ==" -ForegroundColor Cyan
& (Join-Path $VenvBin "ruff.exe") check src tests benchmarks

Write-Host "== 2. Mypy typecheck ==" -ForegroundColor Cyan
& (Join-Path $VenvBin "mypy.exe") src

Write-Host "== 3. Pytest suite ==" -ForegroundColor Cyan
& (Join-Path $VenvBin "pytest.exe") -v

Write-Host "== 4. JS syntax check ==" -ForegroundColor Cyan
node --check src/slotmend/web/app.js

Write-Host "== 5. Benchmarks (dev, eval, v2_hard, v3_hard, v4_slang) ==" -ForegroundColor Cyan
& (Join-Path $VenvBin "python.exe") -m benchmarks.run_benchmark --split dev
& (Join-Path $VenvBin "python.exe") -m benchmarks.run_benchmark --split eval
& (Join-Path $VenvBin "python.exe") -m benchmarks.run_benchmark --dataset benchmarks/dataset_v2_hard.json --split all
& (Join-Path $VenvBin "python.exe") -m benchmarks.run_benchmark --dataset benchmarks/dataset_v3_multitz.json --split all
& (Join-Path $VenvBin "python.exe") -m benchmarks.run_benchmark --dataset benchmarks/dataset_v4_slang.json --split all
& (Join-Path $VenvBin "python.exe") -m benchmarks.run_benchmark --dataset benchmarks/dataset_v5_multistep.json --split all

Write-Host "== 6. Performance latencies ==" -ForegroundColor Cyan
& (Join-Path $VenvBin "python.exe") -m benchmarks.run_perf

Write-Host "ALL QUALITY GATES GREEN!" -ForegroundColor Green
