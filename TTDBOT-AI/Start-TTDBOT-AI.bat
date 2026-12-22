@echo off
setlocal
cd /d "%~dp0"

set "PY="
if exist "%LOCALAPPDATA%\Python\bin\python.exe" (
    set "PY=%LOCALAPPDATA%\Python\bin\python.exe"
) else (
    where python >nul 2>nul && set "PY=python"
)

if "%PY%"=="" (
    echo ERROR: Python 3.11+ was not found. Please install Python from https://www.python.org/
    pause
    exit /b 1
)

echo Starting TTDBOT-AI Desktop Companion...
"%PY%" "desktop\launch_desktop.py" %*
if errorlevel 1 (
    echo.
    echo TTDBOT-AI exited with an error. Check docs\TROUBLESHOOTING.md
    pause
)
