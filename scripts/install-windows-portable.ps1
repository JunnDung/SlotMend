# Install SlotMend Portable on Windows (no admin required, creates Start Menu / Desktop shortcut)
param(
    [string]$SourceDir = "D:\temp\slotmend-exe\slotmend-portable",
    [string]$InstallDir = "$env:LOCALAPPDATA\SlotMend"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path (Join-Path $SourceDir "slotmend.exe"))) {
    throw "Cannot find slotmend.exe in $SourceDir. Run .\scripts\build-windows-exe.ps1 -Mode onedir first."
}

Write-Host "[SlotMend] Installing portable bundle to $InstallDir ..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Path (Join-Path $SourceDir "*") -Destination $InstallDir -Recurse -Force

$TargetExe = Join-Path $InstallDir "slotmend.exe"
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$ShortcutPath = Join-Path $StartMenuDir "SlotMend.lnk"

$Wsh = New-Object -ComObject WScript.Shell
$Shortcut = $Wsh.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $TargetExe
$Shortcut.Arguments = "serve --open-browser"
$Shortcut.WorkingDirectory = $InstallDir
$Shortcut.Description = "SlotMend — Plans change. Your calendar should keep up."
$Shortcut.Save()

Write-Host "[SlotMend] Installed cleanly to $InstallDir" -ForegroundColor Green
Write-Host "[SlotMend] Start Menu shortcut created: $ShortcutPath" -ForegroundColor Green
