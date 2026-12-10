<#
.SYNOPSIS
  ReconForge Local-First Windows Launcher (run_reconforge.ps1)
.DESCRIPTION
  Discovers Python 3.11+ and, when a frontend build is needed, Node.js 22.13+,
  without relying solely on global PATH,
  creates/reuses .venv, installs locked backend dependencies, builds the frontend
  production bundle when needed, launches Uvicorn bound strictly to 127.0.0.1,
  waits for /api/ready, and opens the browser cleanly without spawning duplicates.
#>
[CmdletBinding()]
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$RebuildFrontend,
    [switch]$NoBrowser,
    [switch]$VerifyStartupOnly
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $RepoRoot

$LogDir = Join-Path $RepoRoot "logs"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}
$ServerLog = Join-Path $LogDir "reconforge_uvicorn.log"
$ServerErrLog = Join-Path $LogDir "reconforge_uvicorn.err.log"

function Find-RealPython {
    $candidates = @()
    foreach ($cmd in @("python", "python3")) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found -and $found.Source -and ($found.Source -notmatch "WindowsApps")) {
            $candidates += $found.Source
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
    throw "Python 3.11+ was not found. Install Python 3.11+ from python.org (ignoring Microsoft Store WindowsApps stubs)."
}

function Find-RealNodeDir {
    $dirs = @()
    $found = Get-Command "node" -ErrorAction SilentlyContinue
    if ($found -and $found.Source -and (Test-Path $found.Source)) {
        $dirs += Split-Path -Parent (Resolve-Path $found.Source).Path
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
    throw "Node.js 22.13+ was not found. Install a supported Node.js LTS release from nodejs.org."
}

function Test-ReconForgeReady([string]$Url) {
    try {
        $resp = Invoke-RestMethod -Uri "$Url/api/ready" -Method Get -TimeoutSec 2
        return ($null -ne $resp -and $resp.ready -eq $true)
    } catch {
        return $false
    }
}

$BaseUrl = "http://${BindHost}:${Port}"

# Avoid launching duplicate server if ReconForge is already serving on target port
if (Test-ReconForgeReady -Url $BaseUrl) {
    Write-Host "[ReconForge] Existing healthy server detected at $BaseUrl" -ForegroundColor Green
    if (-not $NoBrowser -and -not $VerifyStartupOnly) {
        Start-Process $BaseUrl | Out-Null
    }
    exit 0
}

$PythonSys = Find-RealPython
Write-Host "[ReconForge] Python : $PythonSys"

# 1. Virtual environment & locked backend dependencies
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[ReconForge] Creating local virtual environment (.venv)..." -ForegroundColor Cyan
    & $PythonSys -m venv (Join-Path $RepoRoot ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Failed to create .venv (exit code $LASTEXITCODE)." }
}

& $VenvPython -c "import duckdb, fastapi, uvicorn, pydantic, openpyxl, yaml" 2>$null
if ($LASTEXITCODE -ne 0) {
    $LockFile = Join-Path $RepoRoot "requirements-lock.txt"
    if (-not (Test-Path $LockFile)) {
        throw "Hash-locked backend requirements are missing: $LockFile"
    }
    Write-Host "[ReconForge] Installing hash-verified backend dependencies..." -ForegroundColor Cyan
    & $VenvPython -m pip install --require-hashes -r $LockFile
    if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit code $LASTEXITCODE)." }
}

# 2. Frontend production bundle
$DistIndex = Join-Path $RepoRoot "frontend\dist\index.html"
if ($RebuildFrontend -or (-not (Test-Path $DistIndex))) {
    $NodeDir = Find-RealNodeDir
    $NodeExe = Join-Path $NodeDir "node.exe"
    $NpmCmd = Join-Path $NodeDir "npm.cmd"
    $env:PATH = "$NodeDir;$env:PATH"
    Write-Host "[ReconForge] Node   : $NodeExe ($(& $NodeExe --version))"
    Write-Host "[ReconForge] Building frontend production bundle..." -ForegroundColor Cyan
    Push-Location (Join-Path $RepoRoot "frontend")
    try {
        if (-not (Test-Path "node_modules")) {
            if (Test-Path "package-lock.json") {
                & $NpmCmd ci
            } else {
                & $NpmCmd install
            }
            if ($LASTEXITCODE -ne 0) { throw "Frontend npm install failed (exit code $LASTEXITCODE)." }
        }
        & $NpmCmd run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed (exit code $LASTEXITCODE)." }
    } finally {
        Pop-Location
    }
}

# 3. Launch Uvicorn bound strictly to configured loopback address
$env:RECONFORGE_HOST = $BindHost
$env:RECONFORGE_PORT = "$Port"

Write-Host "[ReconForge] Starting server at $BaseUrl (logs: $ServerLog)..." -ForegroundColor Cyan
$ServerProc = Start-Process -FilePath $VenvPython `
    -ArgumentList @("-m", "uvicorn", "backend.app.main:app", "--host", $BindHost, "--port", "$Port") `
    -WorkingDirectory $RepoRoot `
    -RedirectStandardOutput $ServerLog `
    -RedirectStandardError $ServerErrLog `
    -PassThru `
    -NoNewWindow

try {
    $Ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        if ($ServerProc.HasExited) {
            $errText = if (Test-Path $ServerErrLog) { Get-Content $ServerErrLog -Tail 25 | Out-String } else { "" }
            throw "Uvicorn exited prematurely with code $($ServerProc.ExitCode).`n$errText"
        }
        if (Test-ReconForgeReady -Url $BaseUrl) {
            $Ready = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }

    if (-not $Ready) {
        throw "Timed out waiting for $BaseUrl/api/ready after 30 seconds. Check $ServerErrLog."
    }

    Write-Host "[ReconForge] Ready at $BaseUrl (PID $($ServerProc.Id))" -ForegroundColor Green

    if ($VerifyStartupOnly) {
        Write-Host "[ReconForge] VerifyStartupOnly succeeded; stopping server cleanly..." -ForegroundColor Cyan
        Stop-Process -Id $ServerProc.Id -Force -ErrorAction SilentlyContinue
        $ServerProc.WaitForExit(5000) | Out-Null
        exit 0
    }

    if (-not $NoBrowser) {
        Start-Process $BaseUrl | Out-Null
    }

    Write-Host "[ReconForge] Press Ctrl+C to stop ReconForge." -ForegroundColor Yellow
    Wait-Process -Id $ServerProc.Id
    exit $ServerProc.ExitCode
} finally {
    if ($ServerProc -and (-not $ServerProc.HasExited) -and $VerifyStartupOnly) {
        Stop-Process -Id $ServerProc.Id -Force -ErrorAction SilentlyContinue
    }
}
