@echo off
REM Add a lab member or reviewer account; prints their password once.
set /p U=Username: 
set /p N=Full name: 
wsl --cd "%~dp0." bash -lc "UV_PROJECT_ENVIRONMENT=$HOME/.venvs/peptide-rag ~/.local/bin/uv run python scripts/manage_users.py add \"%U%\" --name \"%N%\""
pause
