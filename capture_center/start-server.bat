@echo off
setlocal EnableExtensions DisableDelayedExpansion

if "%~1"=="" goto usage
if /i "%~1"=="--help" goto usage
set "capture_ffmpeg=%~1"
set "capture_roi="
shift /1

if not defined CAPTURE_PYTHON (
    if exist "D:\pyenv\venvs\haf\Scripts\python.exe" (
        set "CAPTURE_PYTHON=D:\pyenv\venvs\haf\Scripts\python.exe"
    ) else (
        set "CAPTURE_PYTHON=python"
    )
)
if not defined CAPTURE_DEVICE set "CAPTURE_DEVICE=UGREEN 25854"
if not defined CAPTURE_MACHINE_ID set "CAPTURE_MACHINE_ID=pc-01"
if not defined CAPTURE_SLOT_ID set "CAPTURE_SLOT_ID=pc01-main"
if not defined CAPTURE_PORT set "CAPTURE_PORT=8810"

if not exist "%capture_ffmpeg%" (
    echo FFmpeg executable not found: "%capture_ffmpeg%" 1>&2
    exit /b 1
)

"%CAPTURE_PYTHON%" -c "import cv2, numpy"
if errorlevel 1 (
    echo Set CAPTURE_PYTHON to a Python executable with OpenCV and NumPy installed. 1>&2
    exit /b 1
)

if not "%~1"=="" (
    if "%~4"=="" goto usage
    if not "%~5"=="" goto usage
    set capture_roi=--roi "%~1" "%~2" "%~3" "%~4"
)

pushd "%~dp0.." || exit /b 1
"%CAPTURE_PYTHON%" -m capture_center.cli --ffmpeg "%capture_ffmpeg%" serve --device "%CAPTURE_DEVICE%" --machine-id "%CAPTURE_MACHINE_ID%" --slot-id "%CAPTURE_SLOT_ID%" --port "%CAPTURE_PORT%" %capture_roi%
set "capture_status=%errorlevel%"
popd
exit /b %capture_status%

:usage
echo Usage: %~nx0 ^<absolute-ffmpeg.exe-path^> [X Y WIDTH HEIGHT]
echo Optional environment: CAPTURE_PYTHON, CAPTURE_DEVICE, CAPTURE_MACHINE_ID, CAPTURE_SLOT_ID, CAPTURE_PORT
echo Airhand BLE HID binding: set CAPTURE_HID_SERIAL and CAPTURE_HID_HOST together
exit /b 2
