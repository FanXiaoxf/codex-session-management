@echo off
setlocal
call "%~dp0Puppy-Python.cmd" -I -B manage_hooks.py uninstall
set "result=%errorlevel%"
pause
exit /b %result%
