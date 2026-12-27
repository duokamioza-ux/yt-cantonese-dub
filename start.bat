@echo off
setlocal
cd /d "%~dp0"
if "%PORT%"=="" set PORT=3000

if not exist ".venv\Scripts\python.exe" (
  echo [YuetVoice] Creating Python virtual environment...
  python -m venv .venv
)

echo [YuetVoice] Installing / updating dependencies (including yt-dlp)...
.venv\Scripts\pip.exe install --upgrade pip >nul
.venv\Scripts\pip.exe install --upgrade -r requirements.txt

echo.
echo ==========================================================
echo   YuetVoice Studio starting on http://localhost:%PORT%
echo   Close this window or press Ctrl+C to stop.
echo ==========================================================
echo.

start "" "http://localhost:%PORT%"
.venv\Scripts\python.exe server.py
