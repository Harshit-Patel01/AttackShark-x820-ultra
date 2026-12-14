@echo off
setlocal
cd /d "%~dp0"
echo Starting Harmony...
python run.py
if errorlevel 1 pause
