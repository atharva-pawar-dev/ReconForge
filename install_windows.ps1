<#
.SYNOPSIS
  ReconForge Windows Installer & Shortcut Setup (install_windows.ps1)
.DESCRIPTION
  Option A (Default / In-Place Shortcuts):
    Creates branded Desktop ("ReconForge.lnk") and Start Menu shortcuts pointing
    directly to this ReconForge workspace with zero terminal window required.

  Option B (-InstallDir <path>, e.g. "$env:LOCALAPPDATA\ReconForge"):
    Installs ReconForge cleanly into a user-controlled directory (preserving any
    existing data/, runs/, logs/, and backups/ if upgrading), initializes .venv,
    registers user-scope Windows Uninstall metadata (no admin rights needed),
    and creates Desktop + Start Menu shortcuts (Launch, Stop, Uninstall).
#>
[CmdletBinding()]
param(
    [string]$InstallDir = "",
    [int]$Port = 8000,
    [switch]$InitializeVenv,
    [switch]$NoDesktopShortcut,
    [switch]$SkipStartMenu,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"
$SourceRoot = (Resolve-Path (Split-Path -Parent $MyInvocation.MyCommand.Definition)).Path
$TargetRoot = $SourceRoot

function New-ReconShortcut {
    param(
        [string]$ShortcutPath,
        [string]$TargetPath,
        [string]$Arguments,
        [string]$WorkingDirectory,
        [string]$IconLocation,
        [string]$Description
    )
    $parent = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($ShortcutPath)
    $sc.TargetPath = $TargetPath
    $sc.Arguments = $Arguments
    $sc.WorkingDirectory = $WorkingDirectory
    $sc.IconLocation = $IconLocation
    $sc.Description = $Description
    $sc.WindowStyle = 1
    $sc.Save()
}

if ($InstallDir -and ($InstallDir.Trim() -ne "")) {
    $ResolvedDest = [System.IO.Path]::GetFullPath($InstallDir.Trim())
    if ($ResolvedDest.TrimEnd("\").ToLowerInvariant() -ne $SourceRoot.TrimEnd("\").ToLowerInvariant()) {
        if (-not $Quiet) {
            Write-Host "[ReconForge] Installing application files into $ResolvedDest..." -ForegroundColor Cyan
        }
        New-Item -ItemType Directory -Path $ResolvedDest -Force | Out-Null

        # Copy application folders cleanly WITHOUT overwriting user data/, runs/, logs/, or backups/
        $AppDirs = @("backend", "assets", "docs", "scripts", "sbom")
        foreach ($d in $AppDirs) {
            $src = Join-Path $SourceRoot $d
            if (Test-Path $src) {
                $dst = Join-Path $ResolvedDest $d
                if (Test-Path $dst) { Remove-Item -Path $dst -Recurse -Force }
                Copy-Item -Path $src -Destination $dst -Recurse -Force
            }
        }

        $FrontendDistSrc = Join-Path $SourceRoot "frontend\dist"
        if (Test-Path $FrontendDistSrc) {
            $FrontendDistDst = Join-Path $ResolvedDest "frontend\dist"
            New-Item -ItemType Directory -Path (Join-Path $ResolvedDest "frontend") -Force | Out-Null
            if (Test-Path $FrontendDistDst) { Remove-Item -Path $FrontendDistDst -Recurse -Force }
            Copy-Item -Path $FrontendDistSrc -Destination $FrontendDistDst -Recurse -Force
        }

        $RootFiles = @(
            "cli.py",
            "file_comp_optimized.py",
            "run_reconforge.ps1",
            "run_reconforge.bat",
            "launch_reconforge.vbs",
            "install_windows.ps1",
            "uninstall_windows.ps1",
            "requirements-runtime-lock.txt",
            "requirements-lock.txt",
            "README.md"
        )
        foreach ($f in $RootFiles) {
            $srcF = Join-Path $SourceRoot $f
            if (Test-Path $srcF) {
                Copy-Item -Path $srcF -Destination (Join-Path $ResolvedDest $f) -Force
            }
        }

        # Ensure persistent user data directories exist cleanly
        foreach ($userDir in @("data", "runs", "logs")) {
            $p = Join-Path $ResolvedDest $userDir
            if (-not (Test-Path $p)) {
                New-Item -ItemType Directory -Path $p -Force | Out-Null
            }
        }

        $TargetRoot = $ResolvedDest
    }
}

# Ensure branded Windows .ico exists
$IconPath = Join-Path $TargetRoot "assets\reconforge.ico"
if (-not (Test-Path $IconPath)) {
    $pyGen = Join-Path $TargetRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $pyGen)) { $pyGen = "python" }
    & $pyGen (Join-Path $TargetRoot "scripts\generate_windows_icon.py")
}

# Optionally pre-provision .venv in install directory cleanly
if ($InitializeVenv) {
    if (-not $Quiet) { Write-Host "[ReconForge] Verifying virtual environment & startup readiness in $TargetRoot..." -ForegroundColor Cyan }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $TargetRoot "run_reconforge.ps1") -Port $Port -VerifyStartupOnly
    if ($LASTEXITCODE -ne 0) {
        throw "ReconForge readiness pre-check failed in $TargetRoot (exit $LASTEXITCODE)."
    }
}

$WscriptExe = Join-Path $env:WINDIR "System32\wscript.exe"
$VbsPath = Join-Path $TargetRoot "launch_reconforge.vbs"
$LaunchArgs = "//B //NoLogo `"$VbsPath`" -Port $Port"
$StopArgs = "//B //NoLogo `"$VbsPath`" -Port $Port -Stop"

$DesktopDir = [Environment]::GetFolderPath("Desktop")
$StartMenuDir = Join-Path ([Environment]::GetFolderPath("Programs")) "ReconForge"

if (-not $NoDesktopShortcut) {
    $DesktopShortcut = Join-Path $DesktopDir "ReconForge.lnk"
    New-ReconShortcut `
        -ShortcutPath $DesktopShortcut `
        -TargetPath $WscriptExe `
        -Arguments $LaunchArgs `
        -WorkingDirectory $TargetRoot `
        -IconLocation "$IconPath,0" `
        -Description "Launch ReconForge Local Data Validation"
    if (-not $Quiet) { Write-Host "[ReconForge] Desktop shortcut created : $DesktopShortcut" -ForegroundColor Green }
}

if (-not $SkipStartMenu) {
    New-ReconShortcut `
        -ShortcutPath (Join-Path $StartMenuDir "ReconForge.lnk") `
        -TargetPath $WscriptExe `
        -Arguments $LaunchArgs `
        -WorkingDirectory $TargetRoot `
        -IconLocation "$IconPath,0" `
        -Description "Launch ReconForge Local Data Validation"

    New-ReconShortcut `
        -ShortcutPath (Join-Path $StartMenuDir "Stop ReconForge.lnk") `
        -TargetPath $WscriptExe `
        -Arguments $StopArgs `
        -WorkingDirectory $TargetRoot `
        -IconLocation "$IconPath,0" `
        -Description "Stop ReconForge Background Server Safely"

    $UninstallPs1 = Join-Path $TargetRoot "uninstall_windows.ps1"
    New-ReconShortcut `
        -ShortcutPath (Join-Path $StartMenuDir "Uninstall ReconForge.lnk") `
        -TargetPath "powershell.exe" `
        -Arguments "-NoProfile -ExecutionPolicy Bypass -File `"$UninstallPs1`" -InstallDir `"$TargetRoot`"" `
        -WorkingDirectory $TargetRoot `
        -IconLocation "$IconPath,0" `
        -Description "Uninstall ReconForge (preserves reports, history & profiles)"

    if (-not $Quiet) { Write-Host "[ReconForge] Start Menu folder created: $StartMenuDir" -ForegroundColor Green }
}

# Register user-scope Apps & Features uninstall entry when installed outside workspace or always cleanly
$RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ReconForge"
New-Item -Path $RegPath -Force | Out-Null
$UninstallCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $TargetRoot 'uninstall_windows.ps1')`" -InstallDir `"$TargetRoot`""
Set-ItemProperty -Path $RegPath -Name "DisplayName" -Value "ReconForge (Local Enterprise Data Validation)"
Set-ItemProperty -Path $RegPath -Name "DisplayVersion" -Value "2.0.0"
Set-ItemProperty -Path $RegPath -Name "Publisher" -Value "ReconForge"
Set-ItemProperty -Path $RegPath -Name "InstallLocation" -Value $TargetRoot
Set-ItemProperty -Path $RegPath -Name "DisplayIcon" -Value $IconPath
Set-ItemProperty -Path $RegPath -Name "UninstallString" -Value $UninstallCmd
Set-ItemProperty -Path $RegPath -Name "NoModify" -Value 1 -Type DWord
Set-ItemProperty -Path $RegPath -Name "NoRepair" -Value 1 -Type DWord

if (-not $Quiet) {
    Write-Host "[ReconForge] Windows installation & shortcuts ready." -ForegroundColor Green
}
