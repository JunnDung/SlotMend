# Build standalone Windows binaries for SlotMend (onefile OR fast-start onedir portable zip).
# Outputs heavy artifacts to D:\temp\slotmend-exe by default to keep drive C: clean.
param(
    [ValidateSet("onefile", "onedir", "both")]
    [string]$Mode = "both",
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

if ($Mode -eq "onefile" -or $Mode -eq "both") {
    Write-Host "[SlotMend] Building 1-file slotmend.exe -> $OutDir ..." -ForegroundColor Cyan
    & $PyInstaller --noconfirm --clean --distpath $OutDir --workpath $WorkDir packaging\slotmend.spec
    $ExePath = Join-Path $OutDir "slotmend.exe"
    $SizeMB = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
    Write-Host "[SlotMend] Built $ExePath ($SizeMB MB)" -ForegroundColor Green
}

if ($Mode -eq "onedir" -or $Mode -eq "both") {
    Write-Host "[SlotMend] Building fast-start onedir portable bundle -> $OutDir ..." -ForegroundColor Cyan
    & $PyInstaller --noconfirm --clean --distpath $OutDir --workpath (Join-Path $WorkDir "onedir") packaging\slotmend_onedir.spec
    $PortableDir = Join-Path $OutDir "slotmend-portable"
    $ZipPath = Join-Path $OutDir "slotmend-windows-portable.zip"
    if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
    Compress-Archive -Path $PortableDir -DestinationPath $ZipPath -CompressionLevel Optimal
    $ZipMB = [math]::Round((Get-Item $ZipPath).Length / 1MB, 2)
    Write-Host "[SlotMend] Built $ZipPath ($ZipMB MB)" -ForegroundColor Green
}
