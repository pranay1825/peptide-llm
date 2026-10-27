@echo off
REM Stop the hierarchy copy of PeptideScope (port 8001) only; the main app and the public link keep running.
wsl --cd "%~dp0." bash ./stop_local.sh
pause
