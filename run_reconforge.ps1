<#
.SYNOPSIS
  ReconForge Local-First Windows Desktop & CLI Launcher (run_reconforge.ps1)
.DESCRIPTION
  Manages the full Windows lifecycle of ReconForge without requiring a terminal or manual commands:
    - Enforces single-instance startup via a per-port Mutex and readiness checks
    - Detects occupied ports owned by other programs with actionable error messages
    - Discovers Python 3.11+, creates/verifies .venv, installs hash-locked backend deps if needed
    - Verifies/builds frontend\dist automatically when missing or requested
    - Starts Uvicorn cleanly on 127.0.0.1:<Port>, verifies /api/ready, opens browser
    - In -Desktop mode, hosts a branded Windows System Tray icon (Open / Logs / Stop) with zero console windows
    - Supports safe -Stop and -Status commands targeting only verified ReconForge PIDs
#>
[CmdletBinding()]
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$RebuildFrontend,
    [switch]$NoBrowser,
    [switch]$VerifyStartupOnly,
    [switch]$Desktop,
    [switch]$Stop,
    [switch]$Status
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $RepoRoot

$LogDir = Join-Path $RepoRoot "logs"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}
$LauncherLog = Join-Path $LogDir "reconforge_launcher.log"
$ServerLog = Join-Path $LogDir "reconforge_uvicorn.log"
$ServerErrLog = Join-Path $LogDir "reconforge_uvicorn.err.log"
$PidFile = Join-Path $LogDir "reconforge.pid.json"
$IconPath = Join-Path $RepoRoot "assets\reconforge.ico"
$BaseUrl = "http://${BindHost}:${Port}"

function Write-LauncherLog([string]$Level, [string]$Message) {
    $ts = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    $line = "[$ts] [$Level] $Message"
    try {
        if ((Test-Path $LauncherLog) -and ((Get-Item $LauncherLog).Length -gt 2MB)) {
            Move-Item -Path $LauncherLog -Destination "$LauncherLog.prev" -Force -ErrorAction SilentlyContinue
        }
        Add-Content -Path $LauncherLog -Value $line -Encoding UTF8
    } catch {}
    if (-not $Desktop) {
        $color = switch ($Level) {
            "ERROR" { "Red" }
            "WARN"  { "Yellow" }
            "OK"    { "Green" }
            default { "Cyan" }
        }
        Write-Host "[ReconForge] $Message" -ForegroundColor $color
    }
}

function Show-DesktopDialog([string]$Title, [string]$Message, [switch]$IsError) {
    if (-not $Desktop) { return }
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $icon = if ($IsError) { [System.Windows.Forms.MessageBoxIcon]::Error } else { [System.Windows.Forms.MessageBoxIcon]::Information }
        [System.Windows.Forms.MessageBox]::Show($Message, $Title, [System.Windows.Forms.MessageBoxButtons]::OK, $icon) | Out-Null
    } catch {}
}

function Fail-Startup([string]$Summary, [string]$Guidance) {
    $fullMsg = "$Summary`n`n$Guidance`n`nLogs directory: $LogDir"
    Write-LauncherLog "ERROR" "$Summary - $Guidance"
    if ($Desktop) {
        Show-DesktopDialog -Title "ReconForge Startup Error" -Message $fullMsg -IsError
    } else {
        Write-Host "[ReconForge] ERROR: $Summary" -ForegroundColor Red
        Write-Host "  Next steps: $Guidance" -ForegroundColor Yellow
        Write-Host "  Logs: $LauncherLog" -ForegroundColor DarkGray
    }
    exit 1
}

function Get-HealthIdentity([string]$Url) {
    try {
        $resp = Invoke-RestMethod -Uri "$Url/api/health" -Method Get -TimeoutSec 2
        if ($null -ne $resp -and $resp.application -eq "ReconForge") {
            return $resp
        }
    } catch {}
    return $null
}

function Test-ReconForgeReady([string]$Url) {
    try {
        $resp = Invoke-RestMethod -Uri "$Url/api/ready" -Method Get -TimeoutSec 2
        return ($null -ne $resp -and $resp.ready -eq $true)
    } catch {
        return $false
    }
}

function Get-ListeningPortOwner([string]$HostAddr, [int]$TargetPort) {
    # Probe actual exclusive bindability first; avoid false positives from stale/closed Windows socket entries
    $portBusy = $false
    try {
        $ipObj = [System.Net.IPAddress]::Parse($(if ($HostAddr -eq "localhost") { "127.0.0.1" } else { $HostAddr }))
        $probe = [System.Net.Sockets.TcpListener]::new($ipObj, $TargetPort)
        $probe.Server.ExclusiveAddressUse = $true
        $probe.Start()
        $probe.Stop()
        return $null
    } catch {
        $portBusy = $true
    }

    try {
        $conns = Get-NetTCPConnection -LocalPort $TargetPort -State Listen -ErrorAction SilentlyContinue
        if ($conns) {
            foreach ($c in $conns) {
                $ownerPid = [int]$c.OwningProcess
                if ($ownerPid -gt 0) {
                    $proc = Get-Process -Id $ownerPid -ErrorAction SilentlyContinue
                    if ($proc) {
                        $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $ownerPid" -ErrorAction SilentlyContinue
                        return @{
                            pid = $ownerPid
                            name = $proc.ProcessName
                            cmdline = if ($cim) { [string]$cim.CommandLine } else { "" }
                        }
                    }
                }
            }
        }
    } catch {}

    if ($portBusy) {
        return @{
            pid = 0
            name = "another application"
            cmdline = ""
        }
    }
    return $null
}

function Test-IsVerifiedReconForgeProcess([int]$TargetPid) {
    if ($TargetPid -le 0) { return $false }
    try {
        $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $TargetPid" -ErrorAction SilentlyContinue
        if (-not $cim) { return $false }
        $cmd = [string]$cim.CommandLine
        return ($cmd -match "backend\.app\.main:app" -or $cmd -match "run_reconforge\.ps1")
    } catch {
        return $false
    }
}

function Stop-VerifiedProcessTree([int]$TargetPid, [string]$Label) {
    if ($TargetPid -le 0) { return $false }
    if (-not (Test-IsVerifiedReconForgeProcess -TargetPid $TargetPid)) {
        Write-LauncherLog "WARN" "Skipped PID $TargetPid ($Label) because process command line does not match ReconForge."
        return $false
    }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        Write-LauncherLog "INFO" "Stopping verified ReconForge $Label (PID $TargetPid)..."
        # Try gentle window close first if process has a main window (e.g. Tray host)
        $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
        if ($proc -and $proc.MainWindowHandle -ne [IntPtr]::Zero) {
            $null = $proc.CloseMainWindow()
            for ($w = 0; $w -lt 8; $w++) {
                if (-not (Get-Process -Id $TargetPid -ErrorAction SilentlyContinue)) {
                    return $true
                }
                Start-Sleep -Milliseconds 250
            }
        }
        # Force-terminate only this verified ReconForge process tree
        $null = & cmd.exe /c "taskkill /PID $TargetPid /T /F >nul 2>&1"
        if (Get-Process -Id $TargetPid -ErrorAction SilentlyContinue) {
            Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue
        }
        for ($w = 0; $w -lt 25; $w++) {
            if (-not (Get-Process -Id $TargetPid -ErrorAction SilentlyContinue)) {
                return $true
            }
            Start-Sleep -Milliseconds 200
        }
        return (-not (Get-Process -Id $TargetPid -ErrorAction SilentlyContinue))
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Save-PidMetadata([int]$ServerPid, [int]$TrayPid) {
    $meta = [ordered]@{
        server_pid  = $ServerPid
        tray_pid    = $TrayPid
        port        = $Port
        bind_host   = $BindHost
        base_url    = $BaseUrl
        repo_root   = $RepoRoot
        started_at  = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        marker      = "backend.app.main:app"
    } | ConvertTo-Json -Depth 3
    Set-Content -Path $PidFile -Value $meta -Encoding UTF8
}

function Stop-ReconForgeInstance {
    $stoppedAny = $false
    if (Test-Path $PidFile) {
        try {
            $meta = Get-Content -Path $PidFile -Raw | ConvertFrom-Json
            if ($meta.server_pid) {
                if (Stop-VerifiedProcessTree -TargetPid ([int]$meta.server_pid) -Label "server") {
                    $stoppedAny = $true
                }
            }
            if ($meta.tray_pid -and ([int]$meta.tray_pid -ne $PID)) {
                if (Stop-VerifiedProcessTree -TargetPid ([int]$meta.tray_pid) -Label "tray host") {
                    $stoppedAny = $true
                }
            }
        } catch {
            Write-LauncherLog "WARN" "Could not parse $PidFile cleanly: $_"
        }
        if (Test-Path $PidFile) {
            Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
        }
    }

    # Verify any remaining listening or orphaned ReconForge uvicorn process bound to this port
    $owner = Get-ListeningPortOwner -HostAddr $BindHost -TargetPort $Port
    if ($owner -and $owner.pid -gt 0 -and ($owner.cmdline -match "backend\.app\.main:app")) {
        $normRepo = $RepoRoot.ToLowerInvariant()
        $health = Get-HealthIdentity -Url $BaseUrl
        if ($health -or ($owner.cmdline.ToLowerInvariant().Contains($normRepo))) {
            if (Stop-VerifiedProcessTree -TargetPid $owner.pid -Label "listening server") {
                $stoppedAny = $true
            }
        }
    }

    # Fallback: match exact uvicorn backend.app.main:app command line bound to this specific port
    try {
        $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            [string]$_.CommandLine -match "backend\.app\.main:app" -and (
                [string]$_.CommandLine -match "--port\s+$Port(\s|$)" -or ($Port -eq 8000 -and [string]$_.CommandLine -notmatch "--port\s+\d+")
            )
        }
        # Kill parent venv stubs first cleanly with /T, then any direct children
        foreach ($pr in ($procs | Sort-Object ParentProcessId)) {
            $pAlive = Get-Process -Id ([int]$pr.ProcessId) -ErrorAction SilentlyContinue
            if ($pAlive) {
                if (Stop-VerifiedProcessTree -TargetPid ([int]$pr.ProcessId) -Label "uvicorn process") {
                    $stoppedAny = $true
                }
            }
        }
    } catch {}

    if ($stoppedAny) {
        Write-LauncherLog "OK" "ReconForge stopped cleanly. User databases and run history remain preserved."
    } else {
        Write-LauncherLog "INFO" "No running ReconForge instance found on $BaseUrl."
    }
}

# Handle -Status and -Stop flags early
if ($Status) {
    $ready = Test-ReconForgeReady -Url $BaseUrl
    $health = Get-HealthIdentity -Url $BaseUrl
    $pidMeta = if (Test-Path $PidFile) { Get-Content $PidFile -Raw } else { "{}" }
    if ($ready -and $health) {
        Write-Host "[ReconForge] RUNNING at $BaseUrl (DuckDB v$($health.duckdb_version))" -ForegroundColor Green
        Write-Host "  PID Metadata: $($pidMeta.Trim())"
        exit 0
    }
    Write-Host "[ReconForge] STOPPED (not listening on $BaseUrl)" -ForegroundColor Yellow
    exit 1
}

if ($Stop) {
    Stop-ReconForgeInstance
    exit 0
}

function Find-RealPython {
    $candidates = @()
    foreach ($cmd in @("python", "python3")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found -and $found.Source -and ($found.Source -notmatch "WindowsApps")) {
            $candidates += $found.Source
        }
    }
    # Check py.exe launcher (3.11+ preferred)
    $pyExe = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyExe -and $pyExe.Source) {
        foreach ($verFlag in @("-3.11", "-3.12", "-3.13", "-3")) {
            try {
                $resolved = & $pyExe.Source $verFlag -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $resolved -and ($resolved -notmatch "WindowsApps")) {
                    $candidates += $resolved.Trim()
                }
            } catch {}
        }
    }
    $candidates += @(
        "C:\Python311\python.exe",
        "C:\Python312\python.exe",
        "C:\Python313\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
        "C:\Program Files\Python311\python.exe",
        "C:\Program Files\Python312\python.exe"
    )
    foreach ($exe in ($candidates | Select-Object -Unique)) {
        if ($exe -and (Test-Path $exe) -and ($exe -notmatch "WindowsApps")) {
            try {
                $verOut = & $exe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($LASTEXITCODE -eq 0 -and $verOut) {
                    $parts = $verOut.Trim().Split(".")
                    if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11) {
                        return (Resolve-Path $exe).Path
                    }
                }
            } catch {}
        }
    }
    return $null
}

function Find-RealNodeDir {
    $dirs = @()
    $found = Get-Command "node" -ErrorAction SilentlyContinue
    if ($found -and $found.Source -and (Test-Path $found.Source)) {
        $dirs += Split-Path -Parent (Resolve-Path $found.Source).Path
    }
    $portableRoot = Join-Path $RepoRoot ".release-tools"
    if (Test-Path $portableRoot) {
        Get-ChildItem -Path $portableRoot -Directory -Filter "node-*" -ErrorAction SilentlyContinue | ForEach-Object {
            $dirs += $_.FullName
        }
    }
    $dirs += @("C:\Program Files\nodejs", "$env:LOCALAPPDATA\Programs\nodejs")
    foreach ($dir in ($dirs | Select-Object -Unique)) {
        $exe = Join-Path $dir "node.exe"
        if (Test-Path $exe) {
            $versionOutput = & $exe --version 2>$null
            if ($LASTEXITCODE -eq 0 -and $versionOutput -match "^v(?<version>\d+\.\d+\.\d+)") {
                if ([version]$Matches.version -ge [version]"22.13.0") {
                    return (Resolve-Path $dir).Path
                }
            }
        }
    }
    return $null
}

function Start-DesktopTrayHost([System.Diagnostics.Process]$ServerProc) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()

    $script:TrayServerProc = $ServerProc
    $ctxMenu = New-Object System.Windows.Forms.ContextMenuStrip

    $statusItem = New-Object System.Windows.Forms.ToolStripMenuItem "ReconForge Running ($BindHost`:$Port)"
    $statusItem.Enabled = $false
    $ctxMenu.Items.Add($statusItem) | Out-Null
    $ctxMenu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null

    $openItem = New-Object System.Windows.Forms.ToolStripMenuItem "Open ReconForge in Browser"
    $openItem.Add_Click({
        try { Start-Process $script:BaseUrl | Out-Null } catch {}
    })
    $ctxMenu.Items.Add($openItem) | Out-Null

    $logsItem = New-Object System.Windows.Forms.ToolStripMenuItem "Open Logs Folder"
    $logsItem.Add_Click({
        try { Start-Process "explorer.exe" $script:LogDir | Out-Null } catch {}
    })
    $ctxMenu.Items.Add($logsItem) | Out-Null

    $runsDir = Join-Path $RepoRoot "runs"
    if (-not (Test-Path $runsDir)) { New-Item -ItemType Directory -Path $runsDir -Force | Out-Null }
    $script:TrayRunsDir = $runsDir
    $runsItem = New-Object System.Windows.Forms.ToolStripMenuItem "Open Reports & Runs Folder"
    $runsItem.Add_Click({
        try { Start-Process "explorer.exe" $script:TrayRunsDir | Out-Null } catch {}
    })
    $ctxMenu.Items.Add($runsItem) | Out-Null

    $ctxMenu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null

    $stopItem = New-Object System.Windows.Forms.ToolStripMenuItem "Stop ReconForge"
    $script:TrayIcon = New-Object System.Windows.Forms.NotifyIcon
    $loadedIcon = $null
    if (Test-Path $IconPath) {
        try {
            $loadedIcon = New-Object System.Drawing.Icon ($IconPath)
            $script:TrayIcon.Icon = $loadedIcon
        } catch {}
    }
    if (-not $script:TrayIcon.Icon) {
        $script:TrayIcon.Icon = [System.Drawing.SystemIcons]::Application
    }
    $script:TrayIcon.Text = "ReconForge ($BindHost`:$Port)"
    $script:TrayIcon.ContextMenuStrip = $ctxMenu
    $script:TrayIcon.Visible = $true

    $script:TrayIcon.Add_DoubleClick({
        try { Start-Process $script:BaseUrl | Out-Null } catch {}
    })

    $script:TrayCtx = New-Object System.Windows.Forms.ApplicationContext

    $stopItem.Add_Click({
        if ($script:TrayTimer) { $script:TrayTimer.Stop() }
        if ($script:TrayIcon) { $script:TrayIcon.Visible = $false }
        if ($script:TrayServerProc) {
            $null = Stop-VerifiedProcessTree -TargetPid $script:TrayServerProc.Id -Label "server"
        }
        Remove-Item -Path $script:PidFile -Force -ErrorAction SilentlyContinue
        Write-LauncherLog "OK" "ReconForge stopped via System Tray menu."
        if ($script:TrayCtx) { $script:TrayCtx.ExitThread() }
    })
    $ctxMenu.Items.Add($stopItem) | Out-Null

    $script:TrayTimer = New-Object System.Windows.Forms.Timer
    $script:TrayTimer.Interval = 2500
    $script:TrayTimer.Add_Tick({
        if ($script:TrayServerProc -and $script:TrayServerProc.HasExited) {
            $script:TrayTimer.Stop()
            if ($script:TrayIcon) { $script:TrayIcon.Visible = $false }
            Remove-Item -Path $script:PidFile -Force -ErrorAction SilentlyContinue
            Write-LauncherLog "INFO" "Server process exited (code $($script:TrayServerProc.ExitCode)); closing tray host."
            if ($script:TrayCtx) { $script:TrayCtx.ExitThread() }
        }
    })
    $script:TrayTimer.Start()

    try {
        $script:TrayIcon.ShowBalloonTip(3000, "ReconForge Ready", "Running locally at $BaseUrl. Right-click this icon to open or stop.", [System.Windows.Forms.ToolTipIcon]::Info)
    } catch {}

    try {
        [System.Windows.Forms.Application]::Run($script:TrayCtx)
    } finally {
        if ($script:TrayTimer) {
            $script:TrayTimer.Stop()
            $script:TrayTimer.Dispose()
        }
        if ($script:TrayIcon) {
            $script:TrayIcon.Visible = $false
            $script:TrayIcon.Dispose()
        }
        if ($loadedIcon) { $loadedIcon.Dispose() }
        $ctxMenu.Dispose()
    }
}

# ==============================================================================
# Single-Instance Startup Guard & Server Boot
# ==============================================================================
$MutexName = "Local\ReconForge_Startup_${Port}"
$CreatedNew = $false
$StartupMutex = New-Object System.Threading.Mutex($false, $MutexName, [ref]$CreatedNew)
$HasMutex = $false
$ServerProc = $null

try {
    try {
        $HasMutex = $StartupMutex.WaitOne(15000)
    } catch [System.Threading.AbandonedMutexException] {
        $HasMutex = $true
    }

    # 1. Check if ReconForge is ALREADY running and healthy
    $ExistingHealth = Get-HealthIdentity -Url $BaseUrl
    if ($ExistingHealth -and (Test-ReconForgeReady -Url $BaseUrl)) {
        Write-LauncherLog "OK" "Existing healthy ReconForge instance detected at $BaseUrl."
        if (-not $NoBrowser -and (-not $VerifyStartupOnly)) {
            Start-Process $BaseUrl | Out-Null
        }
        exit 0
    }

    # 2. Check if port is occupied by another unrelated program
    $PortOwner = Get-ListeningPortOwner -HostAddr $BindHost -TargetPort $Port
    if ($PortOwner) {
        if ($PortOwner.pid -gt 0 -and ($PortOwner.cmdline -match "backend\.app\.main:app")) {
            Write-LauncherLog "WARN" "Found unresponsive ReconForge server PID $($PortOwner.pid) on port $Port; restarting cleanly..."
            $null = Stop-VerifiedProcessTree -TargetPid $PortOwner.pid -Label "stalled server"
            Start-Sleep -Milliseconds 600
        } else {
            $ownerLabel = if ($PortOwner.pid -gt 0) { "'$($PortOwner.name)' (PID $($PortOwner.pid))" } else { "$($PortOwner.name)" }
            Fail-Startup `
                "Port $Port on $BindHost is already in use by $ownerLabel." `
                "Close that program or start ReconForge on another port (e.g., powershell -File run_reconforge.ps1 -Port 8010)."
        }
    }

    # 3. Verify .venv or system Python 3.11+
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $VenvPython)) {
        $PythonSys = Find-RealPython
        if (-not $PythonSys) {
            Fail-Startup `
                "Python 3.11 or newer was not found on this computer." `
                "Install Python 3.11+ from https://www.python.org/downloads/windows/ (check 'Add python.exe to PATH'), then re-launch ReconForge."
        }
        Write-LauncherLog "INFO" "Using system Python ($PythonSys) to create .venv..."
        & $PythonSys -m venv (Join-Path $RepoRoot ".venv")
        if ($LASTEXITCODE -ne 0) {
            Fail-Startup "Failed to create local virtual environment (.venv)." "Verify write permission in $RepoRoot and ensure Python venv support is installed."
        }
    }

    # 4. Verify & install locked backend dependencies if missing
    & $VenvPython -c "import duckdb, fastapi, uvicorn, pydantic, openpyxl, yaml" 2>$null
    if ($LASTEXITCODE -ne 0) {
        $RuntimeLock = Join-Path $RepoRoot "requirements-runtime-lock.txt"
        $FullLock = Join-Path $RepoRoot "requirements-lock.txt"
        $LockToUse = if (Test-Path $RuntimeLock) { $RuntimeLock } elseif (Test-Path $FullLock) { $FullLock } else { $null }
        if (-not $LockToUse) {
            Fail-Startup "Locked backend dependency files are missing." "Restore requirements-runtime-lock.txt or requirements-lock.txt in $RepoRoot."
        }
        Write-LauncherLog "INFO" "Installing hash-verified backend dependencies from $(Split-Path -Leaf $LockToUse)..."
        & $VenvPython -m pip install --require-hashes -r $LockToUse
        if ($LASTEXITCODE -ne 0) {
            Fail-Startup "Failed to install required Python dependencies." "Verify internet/PyPI mirror access or check $LauncherLog."
        }
    }

    # 5. Verify frontend production bundle (only invoke Node if missing or -RebuildFrontend)
    $DistIndex = Join-Path $RepoRoot "frontend\dist\index.html"
    if ($RebuildFrontend -or (-not (Test-Path $DistIndex))) {
        $NodeDir = Find-RealNodeDir
        if (-not $NodeDir) {
            Fail-Startup `
                "Frontend build bundle (frontend\dist\index.html) is missing and Node.js 22.13+ was not found." `
                "Install Node.js LTS (>= 22.13) from https://nodejs.org or restore pre-built frontend\dist files."
        }
        $NpmCmd = Join-Path $NodeDir "npm.cmd"
        $env:PATH = "$NodeDir;$env:PATH"
        Write-LauncherLog "INFO" "Building frontend bundle with Node from $NodeDir..."
        Push-Location (Join-Path $RepoRoot "frontend")
        try {
            if (-not (Test-Path "node_modules")) {
                if (Test-Path "package-lock.json") { & $NpmCmd ci } else { & $NpmCmd install }
                if ($LASTEXITCODE -ne 0) {
                    Fail-Startup "Frontend npm install failed (exit $LASTEXITCODE)." "Check internet access and $LauncherLog."
                }
            }
            & $NpmCmd run build
            if ($LASTEXITCODE -ne 0) {
                Fail-Startup "Frontend build failed (exit $LASTEXITCODE)." "Inspect TypeScript/Vite errors in frontend/."
            }
        } finally {
            Pop-Location
        }
    }

    # 6. Start Uvicorn strictly on BindHost:Port
    $env:RECONFORGE_HOST = $BindHost
    $env:RECONFORGE_PORT = "$Port"
    Write-LauncherLog "INFO" "Starting ReconForge backend on $BaseUrl..."

    $StartParams = @{
        FilePath               = $VenvPython
        ArgumentList           = @("-m", "uvicorn", "backend.app.main:app", "--host", $BindHost, "--port", "$Port")
        WorkingDirectory       = $RepoRoot
        RedirectStandardOutput = $ServerLog
        RedirectStandardError  = $ServerErrLog
        PassThru               = $true
    }
    if ($Desktop) {
        $StartParams["WindowStyle"] = "Hidden"
    } else {
        $StartParams["NoNewWindow"] = $true
    }
    $ServerProc = Start-Process @StartParams

    # 7. Wait for /api/ready
    $Ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        if ($ServerProc.HasExited) {
            $ServerProc.WaitForExit(1000) | Out-Null
            $errText = if (Test-Path $ServerErrLog) { (Get-Content $ServerErrLog -Tail 15) -join "`n" } else { "" }
            Fail-Startup `
                "ReconForge backend exited unexpectedly during startup (exit code $($ServerProc.ExitCode))." `
                "Last error output:`n$errText"
        }
        if (Test-ReconForgeReady -Url $BaseUrl) {
            $Ready = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }

    if (-not $Ready) {
        Stop-VerifiedProcessTree -TargetPid $ServerProc.Id -Label "timed-out server" | Out-Null
        Fail-Startup `
            "Timed out waiting for ReconForge readiness check at $BaseUrl/api/ready." `
            "Inspect $ServerErrLog for startup errors."
    }

    $TrayPid = if ($Desktop) { $PID } else { 0 }
    Save-PidMetadata -ServerPid $ServerProc.Id -TrayPid $TrayPid
    Write-LauncherLog "OK" "ReconForge ready at $BaseUrl (server PID $($ServerProc.Id))."
} finally {
    if ($HasMutex -and $StartupMutex) {
        try { $StartupMutex.ReleaseMutex() } catch {}
    }
    if ($StartupMutex) { $StartupMutex.Dispose() }
}

# 8. Post-Readiness Mode Execution
if ($VerifyStartupOnly) {
    Write-LauncherLog "INFO" "VerifyStartupOnly succeeded; shutting down cleanly..."
    $null = Stop-VerifiedProcessTree -TargetPid $ServerProc.Id -Label "server"
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
    exit 0
}

if (-not $NoBrowser) {
    Start-Process $BaseUrl | Out-Null
}

if ($Desktop) {
    Start-DesktopTrayHost -ServerProc $ServerProc
    exit 0
}

Write-Host "[ReconForge] Running at $BaseUrl. Press Ctrl+C (or run with -Stop) to shut down cleanly." -ForegroundColor Yellow
try {
    Wait-Process -Id $ServerProc.Id
    exit $ServerProc.ExitCode
} finally {
    if ($ServerProc -and (-not $ServerProc.HasExited)) {
        $null = Stop-VerifiedProcessTree -TargetPid $ServerProc.Id -Label "server"
    }
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
}
