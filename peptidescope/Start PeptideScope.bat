@echo off
REM Start PeptideScope (Neo4j + local LLM + web app). Keep this window open while using it.
wsl --cd "%~dp0." env OPEN_BROWSER=1 bash ./run_local.sh
pause
