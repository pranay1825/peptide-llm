@echo off
REM Stop the PeptideScope web app, the local LLM and the public link (dev tunnel).
wsl --cd "%~dp0." bash ./stop_local.sh
pause
