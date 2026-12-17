<#
.SYNOPSIS
  ReconForge Safe Windows Uninstaller (uninstall_windows.ps1)
.DESCRIPTION
  Stops any running ReconForge background instance, removes Desktop & Start Menu
  shortcuts and user-scope uninstall metadata, and removes application code from
  standalone install directories WHILE PRESERVING user-generated validation data,
  SQLite history, saved profiles, logs, and reports unless -PurgeUserData is passed.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = "",
    [int]$Port = 8000,
    [switch]$PurgeUserData,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
$TargetRoot = if ($InstallDir -and $InstallDir.Trim()) { [System.IO.Path]::GetFullPath($InstallDir.Trim()) } else { $ScriptDir }

# 1. Stop running ReconForge server cleanly if running
$LauncherPs1 = Join-Path $TargetRoot "run_reconforge.ps1"
if (Test-Path $LauncherPs1) {
    try {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $LauncherPs1 -Port $Port -Stop | Out-Null
    } catch {}
}

# 2. Remove Desktop shortcut & Start Menu folder
$DesktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "ReconForge.lnk"
if (Test-Path $DesktopShortcut) {
    Remove-Item -Path $DesktopShortcut -Force
    if (-not $Quiet) { Write-Host "[ReconForge] Removed Desktop shortcut: $DesktopShortcut" -ForegroundColor Cyan }
}

$StartMenuDir = Join-Path ([Environment]::GetFolderPath("Programs")) "ReconForge"
if (Test-Path $StartMenuDir) {
    Remove-Item -Path $StartMenuDir -Recurse -Force
    if (-not $Quiet) { Write-Host "[ReconForge] Removed Start Menu shortcuts: $StartMenuDir" -ForegroundColor Cyan }
}

# 3. Remove HKCU Uninstall registration
$RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ReconForge"
if (Test-Path $RegPath) {
    Remove-Item -Path $RegPath -Recurse -Force
    if (-not $Quiet) { Write-Host "[ReconForge] Removed user-scope Uninstall registry entry." -ForegroundColor Cyan }
}

# 4. If removing a standalone install directory (never remove a Git working tree!)
$IsGitRepo = Test-Path (Join-Path $TargetRoot ".git")
if (-not $IsGitRepo -and (Test-Path $TargetRoot)) {
    $AppEntries = @(
        "backend", "frontend", "assets", "docs", "scripts", "sbom", ".venv",
        "cli.py", "file_comp_optimized.py", "run_reconforge.ps1", "run_reconforge.bat",
        "launch_reconforge.vbs", "install_windows.ps1", "requirements-runtime-lock.txt",
        "requirements-lock.txt", "README.md"
    )
    foreach ($entry in $AppEntries) {
        $p = Join-Path $TargetRoot $entry
        if (Test-Path $p) {
            Remove-Item -Path $p -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    if ($PurgeUserData) {
        foreach ($ud in @("data", "runs", "logs", "backups")) {
            $up = Join-Path $TargetRoot $ud
            if (Test-Path $up) { Remove-Item -Path $up -Recurse -Force -ErrorAction SilentlyContinue }
        }
        Remove-Item -Path $TargetRoot -Recurse -Force -ErrorAction SilentlyContinue
        if (-not $Quiet) { Write-Host "[ReconForge] Standalone install directory and user data purged." -ForegroundColor Yellow }
    } else {
        if (-not $Quiet) {
            Write-Host "[ReconForge] Uninstall complete." -ForegroundColor Green
            Write-Host "  Preserved user data, SQLite history, profiles, and reports remain intact under:" -ForegroundColor Green
            Write-Host "  $TargetRoot (data\, runs\, logs\)" -ForegroundColor Yellow
        }
    }
} elseif (-not $Quiet) {
    Write-Host "[ReconForge] Shortcuts removed cleanly. Source repository & user data remain intact in $TargetRoot." -ForegroundColor Green
}
