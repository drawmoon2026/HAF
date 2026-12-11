@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "REPO_ROOT=%~dp0"
if "%REPO_ROOT:~-1%"=="\" set "REPO_ROOT=%REPO_ROOT:~0,-1%"
set "PYTHON_EXE=D:\pyenv\venvs\haf\Scripts\python.exe"
set "PYTHONUTF8=1"
set "PYTHONPATH=%REPO_ROOT%"

echo ============================================================
echo   HAF Historical Closed-Loop Backtest (Zero-Intervention)
echo   Live Batches : %REPO_ROOT%\biz_center\runs\batches
echo   Output Dir   : %REPO_ROOT%\biz_center\backtest_reports
echo ============================================================

cd /d "%REPO_ROOT%"

REM 支持直接把单个真机批次目录拖到本 bat 上，或传 --batch / 其他参数
if not "%~1"=="" (
    if exist "%~1\audit\actions.jsonl" (
        "%PYTHON_EXE%" -X utf8 -m biz_center.tools.run_historical_backtest --batch "%~1" %2 %3 %4 %5
    ) else (
        "%PYTHON_EXE%" -X utf8 -m biz_center.tools.run_historical_backtest %*
    )
) else (
    "%PYTHON_EXE%" -X utf8 -m biz_center.tools.run_historical_backtest
)

set "EXIT_CODE=%ERRORLEVEL%"
echo.
if "%EXIT_CODE%"=="0" (
    echo [PASS] Backtest completed cleanly. Reports saved under: %REPO_ROOT%\biz_center\backtest_reports\
) else (
    echo [FAIL] Backtest finished with exit code %EXIT_CODE%. Inspect report in: %REPO_ROOT%\biz_center\backtest_reports\
)
exit /b %EXIT_CODE%
