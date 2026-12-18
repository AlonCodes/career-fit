@echo off
rem One-time setup for Career Fit: installs what the app needs. It asks nothing: everything else happens in the app.
rem start.bat runs it on its own the first time; safe to run again.
title Career Fit setup
cd /d "%~dp0"
echo.
echo  Career Fit setup
echo  ================
echo.

rem 1. Python 3.11 or newer. If it's missing, install the official one with winget (built into Windows 10 and 11)
set PY=
set USERPY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
call :findpy
if defined PY goto havepy

echo  Python isn't installed yet. Installing it now (official Python 3.12 from python.org, about 2 minutes)...
where winget >nul 2>nul || goto nowinget
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
rem This window doesn't see the new PATH yet, so look in the install folder too
call :findpy
if defined PY goto havepy

:nowinget
echo.
echo  Couldn't install Python automatically. Install Python 3.12 from https://www.python.org/downloads/
echo  and tick "Add python.exe to PATH" on the first screen. Then double-click start.bat again.
start "" https://www.python.org/downloads/
pause
exit /b 1

:findpy
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY=py -3" && exit /b
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY=python" && exit /b
if exist "%USERPY%" set "PY="%USERPY%""
exit /b

:havepy
echo  Using Python: %PY%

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
