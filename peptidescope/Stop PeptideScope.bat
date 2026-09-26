@echo off
REM Stop the PeptideScope web app, the local LLM and the public link (dev tunnel).
taskkill /IM devtunnel.exe /F >nul 2>&1
wsl --cd "%~dp0." bash ./stop_local.sh
pause
