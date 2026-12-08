@echo off
setlocal
title HAF - 8811
cd /d "%~dp0" || exit /b 1
set "HAF_PYTHON=D:\pyenv\venvs\haf\Scripts\python.exe"
if not exist "%HAF_PYTHON%" (
    echo Python environment not found: "%HAF_PYTHON%"
    pause
    exit /b 1
)

powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8811 -State Listen -ErrorAction SilentlyContinue) { exit 1 }"
if errorlevel 1 (
    echo Port 8811 is already in use. No new instance was started.
    pause
    exit /b 1
)

curl.exe --noproxy "*" --fail --silent --max-time 5 http://127.0.0.1:8800/api/wuying/windows >nul
if errorlevel 1 (
    echo Start start-8800.bat first and wait for 8800 to respond.
    pause
    exit /b 1
)
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
echo Press Ctrl+C to stop this service.
"%HAF_PYTHON%" -m biz_center.perception.telemetry_service --dialog-port 8811
set "HAF_EXIT_CODE=%ERRORLEVEL%"
echo Service exited with code %HAF_EXIT_CODE%.
pause
exit /b %HAF_EXIT_CODE%
