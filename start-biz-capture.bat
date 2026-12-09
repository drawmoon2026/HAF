@echo off
setlocal EnableExtensions DisableDelayedExpansion
title HAF - Capture Telemetry
cd /d "%~dp0" || exit /b 1

if not defined HAF_CAPTURE_BIZ_PYTHON set "HAF_CAPTURE_BIZ_PYTHON=D:\pyenv\venvs\haf\Scripts\python.exe"
if not defined HAF_CAPTURE_BIZ_URL set "HAF_CAPTURE_BIZ_URL=http://127.0.0.1:8810"
if not defined HAF_CAPTURE_BIZ_ACCOUNT set "HAF_CAPTURE_BIZ_ACCOUNT=acc-01"

if not exist "%HAF_CAPTURE_BIZ_PYTHON%" (
    echo Python environment not found: "%HAF_CAPTURE_BIZ_PYTHON%"
    goto failed
)

set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
"%HAF_CAPTURE_BIZ_PYTHON%" -m tools.check_capture_telemetry
if errorlevel 1 goto failed

"%HAF_CAPTURE_BIZ_PYTHON%" -m biz_center.perception.telemetry_service --rdp-url "%HAF_CAPTURE_BIZ_URL%" --account "%HAF_CAPTURE_BIZ_ACCOUNT%" --db "capture_center\biz-telemetry.sqlite3"
exit /b %errorlevel%

:failed
echo Capture telemetry startup failed.
pause
exit /b 1
