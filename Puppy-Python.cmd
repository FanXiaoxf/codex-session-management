@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PULSE_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PULSE_PYTHON%" (
    for %%P in (python.exe) do set "PULSE_PYTHON=%%~$PATH:P"
)
if not defined PULSE_PYTHON goto :missing
"%PULSE_PYTHON%" -I -S -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))"
if errorlevel 1 goto :missing
if /i "%~1"=="--gui" goto :gui
"%PULSE_PYTHON%" %*
exit /b %errorlevel%

:gui
for %%P in ("%PULSE_PYTHON%") do set "PULSE_PYTHONW=%%~dpPpythonw.exe"
if not exist "%PULSE_PYTHONW%" (
    echo Puppy needs pythonw.exe alongside the Python 3.12 interpreter. 1>&2
    exit /b 1
)
start "" "%PULSE_PYTHONW%" -B "%~dp0pulse.py"
exit /b %errorlevel%

:missing
echo Puppy requires Python 3.12. Create a 3.12 environment in the project directory. 1>&2
echo   uv venv --python 3.12 .venv 1>&2
echo   or py -3.12 -m venv .venv 1>&2
exit /b 1
