@echo off
setlocal
title HAF - 8800
cd /d "%~dp0" || exit /b 1
set "HAF_PYTHON=D:\pyenv\venvs\haf\Scripts\python.exe"
if not exist "%HAF_PYTHON%" (
    echo Python environment not found: "%HAF_PYTHON%"
    pause
    exit /b 1
)

powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8800 -State Listen -ErrorAction SilentlyContinue) { exit 1 }"
if errorlevel 1 (
    echo Port 8800 is already in use. No new instance was started.
    pause
    exit /b 1
)


set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
echo Press Ctrl+C to stop this service.
"%HAF_PYTHON%" -m rdp_center.core.app
set "HAF_EXIT_CODE=%ERRORLEVEL%"
echo Service exited with code %HAF_EXIT_CODE%.
pause
exit /b %HAF_EXIT_CODE%
