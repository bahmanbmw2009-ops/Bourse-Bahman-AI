@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo BourseAI - Local Customer Preview
echo Live market data, ordinary shares only
echo Telegram delivery is DISABLED
echo ==========================================

where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python was not found. Install Python 3.12 and add it to PATH.
  pause
  exit /b 1
)

set ASSET_CATEGORIES=common_stock
set SEND_TELEGRAM=false
set MAX_SYMBOLS=650
set HISTORY_WORKERS=16
set REQUEST_TIMEOUT_SECONDS=10
set HISTORY_REQUEST_ATTEMPTS=2
set MARKETWATCH_REQUEST_ATTEMPTS=3

echo.
echo [1/2] Running unit tests...
python -m unittest discover -s tests -v
if errorlevel 1 (
  echo.
  echo ERROR: Unit tests failed. Preview stopped.
  pause
  exit /b 1
)

echo.
echo [2/2] Fetching market data and generating reports...
python volume_scan.py
if errorlevel 1 (
  echo.
  echo ERROR: Live scan failed. Check the connection and messages above.
  pause
  exit /b 1
)

echo.
echo SUCCESS: Preview files are in this folder:
echo   volume_report.txt
echo   volume_report.csv
echo   asset_universe_audit.csv
echo   history_failures.csv
echo.
pause
