@echo off
rem Builds in %USERPROFILE%\SolarSiteAI so node_modules never lands in a synced folder.
setlocal
cd /d "%~dp0"
set "RUN=%USERPROFILE%\SolarSiteAI"
set "B=%RUN%\frontend-build"
set "PATH=%RUN%\venv\Scripts;%PATH%"
robocopy frontend "%B%" /E /XD node_modules dist /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 exit /b 1
pushd "%B%"
call npm install --no-audit --no-fund || (popd & exit /b 1)
call npm run build || (popd & exit /b 1)
popd
if not exist frontend\package-lock.json copy "%B%\package-lock.json" frontend\ >nul
robocopy "%B%\dist" frontend\dist /E /PURGE /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 exit /b 1
exit /b 0
