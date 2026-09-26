@echo off
REM Start PeptideScope and share it at its public link: https://46x5l94n-8000.inc1.devtunnels.ms
REM Keep both windows open while people use it. "Stop PeptideScope.bat" ends both.
start "PeptideScope app" wsl --cd "%~dp0." bash ./run_local.sh
echo Public link: https://46x5l94n-8000.inc1.devtunnels.ms  (ready about 30 s after the app window says it started)
"%~dp0tools\devtunnel.exe" host peptidescope
pause
