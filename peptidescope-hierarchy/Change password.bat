@echo off
REM Change the password of a PeptideScope account (type it when asked; leave empty to get a random one).
set /p U=Username: 
wsl --cd "%~dp0." bash -lc "UV_PROJECT_ENVIRONMENT=$HOME/.venvs/peptide-rag ~/.local/bin/uv run python scripts/manage_users.py passwd \"%U%\""
pause
