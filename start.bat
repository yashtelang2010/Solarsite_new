@echo off
rem Starts the whole application and opens it in the default browser.
setlocal
cd /d "%~dp0"
title SolarSite AI - close this window to stop
set "PY=%USERPROFILE%\SolarSiteAI\venv\Scripts\python.exe"
if not exist "%PY%" (echo Run setup.bat first. & pause & exit /b 1)
if not exist frontend\dist\index.html (echo The interface is not built. Run setup.bat first. & pause & exit /b 1)
echo Starting SolarSite AI. The first start can take up to a minute...
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 90;$i++){try{Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/health -TimeoutSec 3 | Out-Null; Start-Process http://127.0.0.1:8000; break}catch{Start-Sleep 2}}"
"%PY%" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
echo.
echo The server has stopped.
pause
