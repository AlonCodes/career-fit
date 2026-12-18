@echo off
rem One-time setup for Career Fit: installs what the app needs. It asks nothing: everything else happens in the app.
rem start.bat runs it on its own the first time; safe to run again.
title Career Fit setup
cd /d "%~dp0"
echo.
echo  Career Fit setup
echo  ================
echo.

rem 1. Python 3.11 or newer
set PY=
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set PY=py -3
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set PY=python
)
if not defined PY (
    echo  Python is not installed. Install Python 3.12 from https://www.python.org/downloads/
    echo  and tick "Add python.exe to PATH" on the first screen. Then run this setup again.
    start "" https://www.python.org/downloads/
    pause
    exit /b 1
)

rem 2. The app's own Python environment and packages
if not exist ".venv\Scripts\python.exe" (
    echo  Creating the app's Python environment...
    %PY% -m venv .venv || (echo  Could not create it. & pause & exit /b 1)
)
echo  Installing packages, this takes a minute...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || (echo  Install failed: check your internet connection and run setup again. & pause & exit /b 1)

:done
echo.
echo  Setup complete.
echo.
