@echo off
REM Start PeptideScope, share it at its public link and open it in the browser.
REM Keep the "PeptideScope app" and "PeptideScope public link" windows open while people use it.
REM "Stop PeptideScope.bat" ends both.
set LINK=https://46x5l94n-8000.inc1.devtunnels.ms

curl.exe -s -o nul --noproxy "*" http://localhost:8000/ || start "PeptideScope app" wsl --cd "%~dp0." bash ./run_local.sh
tasklist /FI "IMAGENAME eq devtunnel.exe" | find /i "devtunnel.exe" >nul || start "PeptideScope public link" "%~dp0tools\devtunnel.exe" host peptidescope

echo Loading PeptideScope (about 30 seconds the first time)...
set /a tries=0
:wait
curl.exe -s --noproxy "*" http://localhost:8000/api/health 2>nul | findstr /c:"\"retriever\": {\"ready\": true" /c:"\"retriever\":{\"ready\":true" >nul && goto ready
set /a tries+=1
if %tries% geq 60 goto slow
timeout /t 3 /nobreak >nul
goto wait

:ready
start "" %LINK%
echo.
echo PeptideScope is online at %LINK%
echo Share that link. Visitors click Continue on the Microsoft notice, then sign in.
echo You can close this window; keep the other two open.
pause
exit /b

:slow
echo The app is taking longer than usual. Check the "PeptideScope app" window for errors.
start "" %LINK%
pause
