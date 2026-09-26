@echo off
REM Stop the PeptideScope web app and local LLM.
wsl --cd "%~dp0." bash ./stop_local.sh
pause
