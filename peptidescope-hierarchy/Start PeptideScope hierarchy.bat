@echo off
REM Start the hierarchy copy of PeptideScope on http://localhost:8001 (the main app uses 8000). Keep this window open while using it.
wsl --cd "%~dp0." env OPEN_BROWSER=1 bash ./run_local.sh
pause
