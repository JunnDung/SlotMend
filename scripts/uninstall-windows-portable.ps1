# Uninstall SlotMend Portable on Windows (preserves user calendar data by default).
param(
    [string]$InstallDir = "$env:LOCALAPPDATA\SlotMend",
    [string]$DataDir = "$env:LOCALAPPDATA\SlotMendData",
    [switch]$DeleteUserData,
    [switch]$SkipShortcuts,
    [switch]$SkipRegistry
)

$ErrorActionPreference = "Stop"

# Stop running slotmend.exe instances from this install directory
$Running = Get-Process -Name "slotmend" -ErrorAction SilentlyContinue | Where-Object {
    try { $_.Path -and $_.Path.StartsWith($InstallDir, [System.StringComparison]::OrdinalIgnoreCase) } catch { $false }
}
foreach ($Proc in $Running) {
    Write-Host "[SlotMend] Stopping running process PID $($Proc.Id) ..." -ForegroundColor Yellow
    Stop-Process -Id $Proc.Id -Force -ErrorAction SilentlyContinue
}

if (-not $SkipRegistry) {
    $RunKeyPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    if (Get-ItemProperty -Path $RunKeyPath -Name "SlotMend" -ErrorAction SilentlyContinue) {
        Remove-ItemProperty -Path $RunKeyPath -Name "SlotMend" -ErrorAction SilentlyContinue
        Write-Host "[SlotMend] Removed AutoStart entry (HKCU Run)." -ForegroundColor Green
    }

    $UninstallRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SlotMend"
    if (Test-Path $UninstallRegPath) {
        Remove-Item -Path $UninstallRegPath -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host "[SlotMend] Removed Add/Remove Programs registration." -ForegroundColor Green
    }
}

if (-not $SkipShortcuts) {
    $StartShortcut = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\SlotMend.lnk"
    if (Test-Path $StartShortcut) {
        Remove-Item -Path $StartShortcut -Force -ErrorAction SilentlyContinue
    }
    $DesktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "SlotMend.lnk"
    if (Test-Path $DesktopShortcut) {
        Remove-Item -Path $DesktopShortcut -Force -ErrorAction SilentlyContinue
    }
}

if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force
    Write-Host "[SlotMend] Removed application folder: $InstallDir" -ForegroundColor Green
}

if ($DeleteUserData) {
    if (Test-Path $DataDir) {
        Remove-Item -Path $DataDir -Recurse -Force
        Write-Host "[SlotMend] Removed user data folder: $DataDir" -ForegroundColor Yellow
    }
} else {
    Write-Host "[SlotMend] User calendar data preserved at $DataDir (pass -DeleteUserData to remove)." -ForegroundColor Cyan
}

Write-Host "[SlotMend] Uninstall complete." -ForegroundColor Green
