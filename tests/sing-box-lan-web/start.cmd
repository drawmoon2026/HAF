@echo off
setlocal
chcp 65001 >nul
where py.exe >nul 2>&1
if errorlevel 1 goto run_python
py.exe -3 -X utf8 -u "%~dp0serve.py" %*
goto finish

:run_python
python.exe -X utf8 -u "%~dp0serve.py" %*

:finish
if errorlevel 1 pause
