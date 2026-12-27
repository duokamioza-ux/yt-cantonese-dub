@echo off
setlocal
cd /d "%~dp0"
if "%PORT%"=="" set PORT=3000

if not exist ".venv\Scripts\python.exe" (
  echo [YuetVoice] Creating Python virtual environment...
  python -m venv .venv
)

echo [YuetVoice] Installing / checking dependencies...
.venv\Scripts\pip.exe install --quiet --upgrade pip
.venv\Scripts\pip.exe install --quiet -r requirements.txt

echo.
echo ==========================================================
echo   YuetVoice Studio starting on http://localhost:%PORT%
echo   Close this window or press Ctrl+C to stop.
echo ==========================================================
echo.

start "" "http://localhost:%PORT%"
.venv\Scripts\python.exe server.py
