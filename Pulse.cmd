@echo off
setlocal
call "%~dp0Pulse-Python.cmd" --gui
if errorlevel 1 (
    pause
    exit /b 1
)
