@echo off
setlocal
REM Thin, robust Windows batch wrapper around run_reconforge.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_reconforge.ps1" %*
exit /b %ERRORLEVEL%
