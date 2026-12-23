@echo off
rem One-time setup. Large files go to %USERPROFILE%\SolarSiteAI, outside this (possibly synced) folder.
setlocal
cd /d "%~dp0"
set "RUN=%USERPROFILE%\SolarSiteAI"
set "UV_PYTHON_INSTALL_DIR=%RUN%\python"
set "UV_CACHE_DIR=%RUN%\uv-cache"
set "VIRTUAL_ENV=%RUN%\venv"
set "UV=uv"
where uv >nul 2>nul && goto haveuv
set "UV=%LOCALAPPDATA%\Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe\uv.exe"
if exist "%UV%" goto haveuv
echo Installing uv (Python manager)...
winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements || goto fail
:haveuv
if not exist "%RUN%" mkdir "%RUN%"
if not exist .env copy .env.example .env >nul
if not exist "%RUN%\venv\Scripts\python.exe" "%UV%" venv --python 3.12 "%RUN%\venv" || goto fail
echo Installing Python packages...
"%UV%" pip install --index-strategy unsafe-best-match -r backend\requirements.txt || goto fail
call build_frontend.bat || goto fail
for %%F in (solarsite_unet_resnet34_best.pt) do if %%~zF LSS 1000000 (
  echo The model file is only a Git LFS pointer. Run: git lfs install ^&^& git lfs pull
  goto fail
)
if /i "%~1"=="noimagery" goto done
echo Downloading Mumbai RGB imagery from SpaceNet (about 5 GB, free). Finished tiles are skipped.
"%RUN%\venv\Scripts\python.exe" scripts\download_imagery.py --out "%RUN%\data\mumbai_rgb" || goto fail
:done
echo.
echo Setup finished. Put your Geoapify key in .env, then run start.bat
if not defined NOPAUSE pause
exit /b 0
:fail
echo.
echo Setup stopped because of the error above.
if not defined NOPAUSE pause
exit /b 1
