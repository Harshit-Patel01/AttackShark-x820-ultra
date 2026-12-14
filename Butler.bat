@echo off
setlocal
cd /d "%~dp0"
echo Starting Harmony (legacy Butler launcher)...
python run.py
if errorlevel 1 pause
