@echo off
setlocal
cd /d "%~dp0"
where pythonw.exe >nul 2>&1
if errorlevel 1 (
    echo Pulse requires Python 3.11 with Tkinter.
    pause
    exit /b 1
)
start "" pythonw.exe -B "%~dp0pulse.py"
