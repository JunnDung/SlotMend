# Install SlotMend Portable on Windows (user-level, zero Admin rights required).
# Supports opt-in -AutoStart (HKCU Run, headless localhost + local reminders),
# opt-in -DesktopShortcut, and Add/Remove Programs registration.
param(
    [string]$SourceDir = "D:\temp\slotmend-exe\slotmend-portable",
    [string]$InstallDir = "$env:LOCALAPPDATA\SlotMend",
    [switch]$AutoStart,
    [switch]$DesktopShortcut,
    [switch]$SkipShortcuts,
    [switch]$SkipRegistry
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path (Join-Path $SourceDir "slotmend.exe"))) {
    throw "Cannot find slotmend.exe in $SourceDir. Run .\scripts\build-windows-exe.ps1 -Mode onedir first."
}

Write-Host "[SlotMend] Installing portable bundle to $InstallDir ..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Path (Join-Path $SourceDir "*") -Destination $InstallDir -Recurse -Force

$UninstallSource = Join-Path $PSScriptRoot "uninstall-windows-portable.ps1"
$UninstallTarget = Join-Path $InstallDir "uninstall-slotmend.ps1"
if (Test-Path $UninstallSource) {
    Copy-Item -Path $UninstallSource -Destination $UninstallTarget -Force
}

$TargetExe = Join-Path $InstallDir "slotmend.exe"

if (-not $SkipShortcuts) {
    $Wsh = New-Object -ComObject WScript.Shell

    $StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $StartShortcutPath = Join-Path $StartMenuDir "SlotMend.lnk"
    $Shortcut = $Wsh.CreateShortcut($StartShortcutPath)
    $Shortcut.TargetPath = $TargetExe
    $Shortcut.Arguments = "serve --open-browser"
    $Shortcut.WorkingDirectory = $InstallDir
    $Shortcut.Description = "SlotMend — Plans change. Your calendar should keep up."
    $Shortcut.Save()
    Write-Host "[SlotMend] Start Menu shortcut created: $StartShortcutPath" -ForegroundColor Green

    if ($DesktopShortcut) {
        $DesktopDir = [Environment]::GetFolderPath("Desktop")
        $DesktopShortcutPath = Join-Path $DesktopDir "SlotMend.lnk"
        $DShortcut = $Wsh.CreateShortcut($DesktopShortcutPath)
        $DShortcut.TargetPath = $TargetExe
        $DShortcut.Arguments = "serve --open-browser"
        $DShortcut.WorkingDirectory = $InstallDir
        $DShortcut.Description = "SlotMend — Plans change. Your calendar should keep up."
        $DShortcut.Save()
        Write-Host "[SlotMend] Desktop shortcut created: $DesktopShortcutPath" -ForegroundColor Green
    }
}

if (-not $SkipRegistry) {
    $TotalBytes = (Get-ChildItem -Path $InstallDir -Recurse -File | Measure-Object -Property Length -Sum).Sum
    $SizeKB = [int][math]::Ceiling($TotalBytes / 1KB)
    $UninstallRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SlotMend"
    New-Item -Path $UninstallRegPath -Force | Out-Null
    Set-ItemProperty -Path $UninstallRegPath -Name "DisplayName" -Value "SlotMend (Local Calendar Assistant)"
    Set-ItemProperty -Path $UninstallRegPath -Name "DisplayVersion" -Value "1.0.0"
    Set-ItemProperty -Path $UninstallRegPath -Name "Publisher" -Value "SlotMend Local"
    Set-ItemProperty -Path $UninstallRegPath -Name "InstallLocation" -Value $InstallDir
    Set-ItemProperty -Path $UninstallRegPath -Name "EstimatedSize" -Value $SizeKB -Type DWord
    Set-ItemProperty -Path $UninstallRegPath -Name "NoModify" -Value 1 -Type DWord
    Set-ItemProperty -Path $UninstallRegPath -Name "NoRepair" -Value 1 -Type DWord
    if (Test-Path $UninstallTarget) {
        $UninstallCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$UninstallTarget`" -InstallDir `"$InstallDir`""
        Set-ItemProperty -Path $UninstallRegPath -Name "UninstallString" -Value $UninstallCmd
    }

    $RunKeyPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    if ($AutoStart) {
        $RunValue = "`"$TargetExe`" serve --enable-reminders"
        Set-ItemProperty -Path $RunKeyPath -Name "SlotMend" -Value $RunValue
        Write-Host "[SlotMend] Opt-in AutoStart enabled (HKCU Run, localhost + local reminders, no popup)." -ForegroundColor Green
    } else {
        Write-Host "[SlotMend] AutoStart left disabled (pass -AutoStart to enable)." -ForegroundColor DarkGray
    }
}

Write-Host "[SlotMend] Installed cleanly to $InstallDir" -ForegroundColor Green
