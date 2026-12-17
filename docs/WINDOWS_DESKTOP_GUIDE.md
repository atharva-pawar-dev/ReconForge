# ReconForge Windows Desktop & One-Click Launcher Guide

ReconForge runs as a local-first Windows 11 desktop web application bound strictly to `127.0.0.1:8000` with zero terminal commands or IDE required during everyday use.

## 1. Launching & Stopping ReconForge

### Desktop Shortcut (Recommended)
1. Double-click **ReconForge** (`ReconForge.lnk`) on your Desktop (or open **Start Menu -> ReconForge**).
2. ReconForge starts quietly in the background (without an open command prompt), waits until `/api/ready` confirms SQLite + DuckDB readiness, places a **ReconForge System Tray icon** in the Windows taskbar notification area, and automatically opens `http://127.0.0.1:8000` in your default browser.
3. **Browser tabs vs. background runs**: Closing the browser window does **not** interrupt an active reconciliation run. Re-opening `ReconForge.lnk` detects the already-running instance and opens a fresh browser tab immediately without launching a duplicate server.

### Stopping ReconForge Safely
- Right-click the **ReconForge** System Tray icon and choose **Stop ReconForge**, **or**
- Click **Start Menu -> ReconForge -> Stop ReconForge**, **or**
- From PowerShell: `powershell -ExecutionPolicy Bypass -File .\run_reconforge.ps1 -Stop`

Shutdown verifies the tracked process command line (`backend.app.main:app` on the target port) before terminating so unrelated Python processes are never affected. All SQLite run history, profiles, and DuckDB reports remain saved under `data/` and `runs/`.

## 2. Installation & Shortcut Management

### Option A — In-Place Shortcuts (Existing Workspace)
```powershell
powershell -ExecutionPolicy Bypass -File .\install_windows.ps1
```
Creates:
- Desktop shortcut: `ReconForge.lnk` (with branded icon `assets\reconforge.ico`)
- Start Menu shortcuts: `ReconForge.lnk`, `Stop ReconForge.lnk`, `Uninstall ReconForge.lnk`
- User-scope Windows uninstall registration (`HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ReconForge` — no Administrator UAC required)

### Option B — Standalone User-Directory Install (`%LOCALAPPDATA%\ReconForge`)
```powershell
powershell -ExecutionPolicy Bypass -File .\install_windows.ps1 -InstallDir "$env:LOCALAPPDATA\ReconForge" -InitializeVenv
```
Copies ReconForge application modules, built `frontend\dist`, lockfiles, and icon into `%LOCALAPPDATA%\ReconForge` (preserving any existing `data/` and `runs/` if upgrading), initializes `.venv` from Python `>= 3.11` with SHA-256 verified packages, and creates Desktop + Start Menu shortcuts.

## 3. Uninstallation (Data-Preserving by Default)

Run **Uninstall ReconForge** from Start Menu, Windows **Installed Apps**, or PowerShell:
```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall_windows.ps1 -InstallDir "$env:LOCALAPPDATA\ReconForge"
```
- Stops any active ReconForge server/tray process.
- Removes Desktop/Start Menu shortcuts and HKCU uninstall registration.
- When removing a standalone install directory, removes application code/`.venv` **while preserving `data/`, `runs/`, `logs/`, and `backups/` by default** so validation history and generated Excel/HTML reports are never silently deleted. Pass `-PurgeUserData` only if you intentionally want user data removed as well.

## 4. Command-Line Options & Troubleshooting

- **Check Status**: `.\run_reconforge.ps1 -Status`
- **Custom Port** (if port `8000` is used by another program): `.\run_reconforge.ps1 -Port 8010`
- **Batch Wrapper**: `run_reconforge.bat` forwards all flags directly to `run_reconforge.ps1`.
- **Logs**:
  - Launcher lifecycle & duplicate/port diagnostics: `logs\reconforge_launcher.log`
  - FastAPI / Uvicorn stdout & stderr: `logs\reconforge_uvicorn.log`, `logs\reconforge_uvicorn.err.log`
- **Common Errors**:
  - *Python 3.11+ not found*: Install Python 3.11+ from `python.org` (ignoring Microsoft Store `WindowsApps` stubs) and re-launch.
  - *Port already in use*: ReconForge names the occupying process/PID before launch; close that program or pass `-Port 8010`.
