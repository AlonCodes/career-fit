# Starts Career Fit and opens it in the browser. Keep this window open while you use the app:
# the daily scan runs only while the server is running.
Set-Location $PSScriptRoot
Start-Process "http://127.0.0.1:8000"
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
