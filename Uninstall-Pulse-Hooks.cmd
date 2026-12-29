@echo off
setlocal
call "%~dp0Pulse-Python.cmd" -I -B manage_hooks.py uninstall
set "result=%errorlevel%"
pause
exit /b %result%
