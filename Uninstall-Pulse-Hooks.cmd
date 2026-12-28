@echo off
setlocal
cd /d "%~dp0"
python.exe -I -B "%~dp0manage_hooks.py" uninstall
pause
