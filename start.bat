@echo off
rem Double-click to start Career Fit. Keep this window open while you use the app:
rem the daily scan runs only while it is open. Close the window to stop the app.
title Career Fit
cd /d "%~dp0"

rem First time on this computer: install what the app needs (about a minute, asks nothing)
if not exist ".venv\Scripts\python.exe" call setup.bat
if not exist ".venv\Scripts\python.exe" exit /b 1

rem Already running? Just open it.
curl -s -o nul http://127.0.0.1:8000/api/cvs && (
    start "" http://127.0.0.1:8000
    exit /b
)

rem Open the browser a few seconds from now, once the server is up
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep 4; Start-Process 'http://127.0.0.1:8000'"
echo Career Fit is running at http://127.0.0.1:8000
echo Keep this window open. Close it to stop the app.
echo.
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
