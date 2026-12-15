@echo off
setlocal
cd /d "%~dp0"
rem Prefer the packaged build; fall back to the source tree.
if exist "dist\Harmony\Harmony.exe" (
  "dist\Harmony\Harmony.exe" %*
  exit /b %errorlevel%
)
if exist "dist\Harmony.exe" (
  "dist\Harmony.exe" %*
  exit /b %errorlevel%
)
echo Starting Harmony from source...
python run.py %*
if errorlevel 1 pause